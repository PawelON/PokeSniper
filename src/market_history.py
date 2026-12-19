"""Small persistent log of actual product observations, without inferring stock from omissions."""
import datetime as dt
import hashlib
import json
import re
from urllib.parse import urlsplit, urlunsplit

CNB_URL = 'https://www.cnb.cz/en/financial-markets/foreign-exchange-market/central-bank-exchange-rate-fixing/central-bank-exchange-rate-fixing/daily.txt'


def parse_eur(text, today):
    first, *rows = text.strip().splitlines()
    date = dt.datetime.strptime(first.split()[0], '%d.%m.%Y').date()
    if not 0 <= (today - date).days <= 7:
        raise ValueError('stale or future exchange rate')
    for row in rows:
        parts = row.split('|')
        if len(parts) == 5 and parts[3] == 'EUR':
            rate = float(parts[4].replace(',', '.')) / int(parts[2])
            if not 10 <= rate <= 60:
                raise ValueError('invalid EUR rate')
            return {'rate': rate, 'date': date.isoformat(), 'source': CNB_URL}
    raise ValueError('missing EUR rate')


def load_eur():
    import requests
    from zoneinfo import ZoneInfo
    try:
        r = requests.get(CNB_URL, timeout=(4, 8))
        r.raise_for_status()
        return parse_eur(r.text, dt.datetime.now(ZoneInfo('Europe/Prague')).date())
    except (requests.RequestException, ValueError, IndexError, ZeroDivisionError):
        return None


def key(offer):
    # Preserve query parameters (some identify variants). Treat a changed title as a new
    # identity when the shop reuses a URL. Never combine observations from different stores.
    u = urlsplit(offer['url'])
    url = urlunsplit((u.scheme.lower(), u.netloc.lower(), u.path.rstrip('/') or '/', u.query, ''))
    raw = json.dumps([offer['store'], url, re.sub(r'\s+', ' ', offer['title']).strip().casefold(), offer['category']], ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def observation(o, timestamp):
    return {'at': timestamp, 'price': o['price'], 'native_price': o.get('native_price', o['price']),
            'currency': o.get('native_currency', 'CZK'), 'availability': o['availability'],
            'eligible': bool(o['eligible']), 'english': bool(o['english_verified'])}


def usable(o):
    return bool(o.get('english_verified') and o.get('price') and o.get('availability') in ('skladem', 'předprodej', 'vyprodáno'))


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
                events.append('nově v limitu')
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
