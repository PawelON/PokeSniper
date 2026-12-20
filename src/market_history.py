"""Small persistent log of actual product observations, without inferring stock from omissions."""
import datetime as dt
import hashlib
import json
import re
from urllib.parse import urlsplit, urlunsplit

CNB_URL = 'https://www.cnb.cz/en/financial-markets/foreign-exchange-market/central-bank-exchange-rate-fixing/central-bank-exchange-rate-fixing/daily.txt'
ECB_URL = 'https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml'
MAX_RATE_AGE_DAYS = 7


def validated_rate(rate, date, today, source):
    date = dt.date.fromisoformat(str(date))
    rate = float(rate)
    if not 0 <= (today - date).days <= MAX_RATE_AGE_DAYS:
        raise ValueError('stale or future exchange rate')
    if not 10 <= rate <= 60:
        raise ValueError('invalid EUR rate')
    return {'rate': rate, 'date': date.isoformat(), 'source': source}


def parse_eur(text, today):
    first, *rows = text.lstrip('\ufeff').strip().splitlines()
    date = dt.datetime.strptime(first.split()[0], '%d.%m.%Y').date()
    for row in rows:
        parts = [p.strip() for p in row.split('|')]
        if len(parts) == 5 and parts[3] == 'EUR':
            return validated_rate(float(parts[4].replace(',', '.')) / int(parts[2]), date, today, CNB_URL)
    raise ValueError('missing EUR rate')


def parse_ecb(text, today):
    import xml.etree.ElementTree as ET
    root = ET.fromstring(text)
    rates = []
    for day in root.iter():
        if not day.get('time'):
            continue
        for child in day:
            if child.get('currency') == 'CZK':
                rates.append((day.get('time'), child.get('rate')))
    if not rates:
        raise ValueError('missing CZK reference rate')
    date, rate = max(rates)
    return validated_rate(rate, date, today, ECB_URL)


def load_eur(previous=None, today=None, report_failure=False):
    """Official daily reference rates, then last known documented rate (max 7 days).
    Never invent a rate or extend its original publication date.
    """
    import requests
    import xml.etree.ElementTree as ET
    from zoneinfo import ZoneInfo
    today = today or dt.datetime.now(ZoneInfo('Europe/Prague')).date()
    failures = []
    for url, parser, label in ((CNB_URL, parse_eur, 'ČNB'), (ECB_URL, parse_ecb, 'ECB')):
        try:
            r = requests.get(url, timeout=(4, 8), headers={'User-Agent':'PokeSniper/3.8 public price monitor'})
            r.raise_for_status()
            rate = parser(r.text, today)
            rate.update(provider=label, cached=False, failures=failures)
            return rate
        except (requests.RequestException, ValueError, TypeError, IndexError, ZeroDivisionError, ET.ParseError) as e:
            failures.append(label+': '+type(e).__name__)
    if isinstance(previous, dict) and previous.get('source') in (CNB_URL, ECB_URL):
        try:
            rate = validated_rate(previous.get('rate'), previous.get('date'), today, previous['source'])
            rate.update(provider='ČNB' if previous['source']==CNB_URL else 'ECB',cached=True,failures=failures)
            return rate
        except (ValueError,TypeError):
            pass
    # Tests deliberately simulate both providers failing. Main logs the actual run's FX status.
    import logging
    if report_failure:
        print('EUR rate unavailable:', ', '.join(failures), flush=True)
    else:
        logging.getLogger(__name__).debug('EUR rate unavailable: %s', ', '.join(failures))
    return None


def key(offer):
    # Preserve query parameters (some identify variants). Treat a changed title as a new
    # identity when the shop reuses a URL. Never combine observations from different stores.
    u = urlsplit(offer['url'])
    url = urlunsplit((u.scheme.lower(), u.netloc.lower(), u.path.rstrip('/') or '/', u.query, ''))
    identity=[offer['store'], url, re.sub(r'\s+', ' ', offer['title']).strip().casefold(), offer['category']]
    if offer.get('variant_code'):identity.append(str(offer['variant_code']))
    raw = json.dumps(identity, ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def observation(o, timestamp):
    return {'at': timestamp, 'price': o['price'], 'native_price': o.get('native_price', o['price']),
            'currency': o.get('native_currency', 'CZK'), 'availability': o['availability'],
            'eligible': bool(o['eligible']), 'english': bool(o['english_verified'])}


def usable(o):
    return bool(not o.get('condition_review') and o.get('english_verified') and o.get('price') and o.get('availability') in ('skladem', 'předprodej', 'vyprodáno'))


def update(state, report, previous=None):
    """Update up to 60 observations per product, pruning entries absent for 120 days.
    Seed from an older report where possible. Missing or ambiguous details create no event.
    """
    state = state if isinstance(state, dict) else {}
    records = state.get('products', {})
    ts = report['generated_at']
    if not records and previous and previous.get('generated_at'):
        for o in previous.get('offers', []):
            if usable(o):
                records[key(o)] = {'samples': [observation(o, previous['generated_at'])]}
    now = dt.datetime.fromisoformat(ts)
    changes, alerts, seen = [], [], set()
    for o in report['offers']:
        if not usable(o):
            continue
        k = key(o)
        if k in seen:
            continue
        seen.add(k)
        obs = observation(o, ts)
        rec = records.setdefault(k, {'samples': []})
        samples = rec['samples']
        last = samples[-1] if samples else None
        events = []
        if not last:
            if o['eligible'] or o.get('value_review_needed'):
                events.append('nově nalezeno')
        else:
            if obs['availability'] == 'skladem' and last['availability'] == 'vyprodáno':
                events.append('restock')
            elif obs['availability'] == 'skladem' and last['availability'] == 'předprodej':
                events.append('předprodej → skladem')
            elif obs['availability'] == 'předprodej' and last['availability'] == 'vyprodáno':
                events.append('nový předprodej')
            if obs['currency'] == last['currency'] and obs['native_price'] < last['native_price']:
                events.append('zlevnění')
            if obs['eligible'] and not last['eligible'] and not events:
                events.append('nově v limitu (kurz EUR)' if obs['currency'] == last['currency'] == 'EUR' and obs['native_price'] == last['native_price'] else 'nově v limitu')
        if not last or last['at'] != ts:
            samples.append(obs)
        rec['samples'] = samples[-60:]
        o['price_history'] = rec['samples']
        if events:
            event = dict(store=o['store'], title=o['title'], url=o['url'], price=o['price'],
                         native_price=obs['native_price'], native_currency=obs['currency'],
                         previous_price=last['price'] if last else None,
                         previous_native_price=last['native_price'] if last else None,
                         previous_currency=last['currency'] if last else None,
                         previous_at=last['at'] if last else None, changes=events,
                         eligible=o['eligible'], availability=o['availability'])
            changes.append(event)
            if o['eligible']:
                alerts.append(dict(o, changes=events))
    cutoff = now - dt.timedelta(days=120)
    records = {k:v for k,v in records.items() if v.get('samples') and dt.datetime.fromisoformat(v['samples'][-1]['at']) >= cutoff}
    report['changes'] = changes
    return {'version': 1, 'products': records}, alerts
