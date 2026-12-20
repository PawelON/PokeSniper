"""Scan quality and last-observed deals. Old records are never current offers."""
from __future__ import annotations
import datetime as dt
from collections import Counter
from urllib.parse import urlsplit, parse_qsl
import crawl_guard

MAX_STALE_DAYS=7
TRACKING={'gclid','fbclid','msclkid','yclid','referrer'}
CONCLUSIVE={
 'HTTP 404','HTTP 410','mimo kategorii','mimo Pokémon TCG','příslušenství / jednotlivá karta',
 'jiné balení','rozpor kategorie','vyprodáno','jiný jazyk nebo rozpor','nad limitem',
 'v limitu','k ocenění','duplicitní detail',
}


def _time(ts):
    try:
        value=dt.datetime.fromisoformat(ts)
        return value if value.tzinfo else None
    except (TypeError,ValueError):
        return None


def identity(store,url):
    """Match URL aliases without collapsing actual variant query parameters."""
    u=urlsplit(url)
    q=[(k,v) for k,v in parse_qsl(u.query,keep_blank_values=True) if k.lower() not in TRACKING and not k.lower().startswith('utm_')]
    if len({k for k,v in q})==len(q):q.sort()
    return (store,(u.hostname or '').lower().removeprefix('www.'),u.path.rstrip('/') or '/',tuple(q))


def qualified(o):
    return bool((o.get('eligible') or o.get('value_review_needed')) and not o.get('condition_review') and o.get('english_verified') and o.get('stock_verified') and (o.get('price') or 0)>0 and o.get('availability') in ('skladem','předprodej'))


def snapshot(o,ts):
    r={key:o.get(key) for key in ('store','url','title','category','price','native_price','native_currency','availability','fx_date')}
    r.update(last_seen=ts,kind='deal' if o.get('eligible') else 'premium')
    return r


def _valid_record(o,valid):
    return isinstance(o,dict) and bool(o.get('store') and o.get('title') and o.get('url') and o.get('kind') in ('deal','premium') and (o.get('price') or 0)>0 and _time(o.get('last_seen')) and not crawl_guard.reject_reason(o['url']) and valid(o))


def _apply(records,report,valid):
    ts=report.get('generated_at')
    if not _time(ts):return
    # Qualified or conclusively contradictory product observations supersede an old offer at
    # the same store + URL, regardless of whether the current price is attractive.
    # An unvisited / failed detail is not evidence that the old offer disappeared.
    for s in report.get('stores',[]):
        name=s.get('store')
        for d in s.get('detail_log',[]):
            if d.get('reason') in CONCLUSIVE and d.get('url') and not crawl_guard.reject_reason(d['url']):
                records.pop(identity(name,d['url']),None)
    for o in report.get('offers',[]):
        if not o.get('url') or crawl_guard.reject_reason(o['url']):continue
        k=identity(o.get('store'),o['url'])
        if qualified(o) and valid(o):
            records[k]=snapshot(o,ts)
        elif (not valid(o) or o.get('availability') in ('vyprodáno','pouze na prodejnách')
              or o.get('language_evidence')=='jiný jazyk nebo rozpor' or o.get('condition_review')
              or (o.get('price') and o.get('threshold') and o['price']>o['threshold'])
              or (o.get('price') and o.get('stock_verified') and o.get('english_verified'))):
            records.pop(k,None)
        # Missing price, an uncertain language or uncertain stock is not a
        # conclusive observation. Keep the old record visibly historical.


def retain(previous,report,recovery,valid):
    """Persist the archive inside docs/report.json, already committed by CI.

    Bootstrap once from documented previous observations. Never replay a seed
    after the archive has been initialized, even when the archive is empty.
    """
    now=_time(report['generated_at'])
    if now is None:return [],[]
    initialized='last_known_offers' in previous
    source=previous.get('last_known_offers',[]) if initialized else recovery.get('last_known_offers',[])
    records={}
    for o in source:
        if _valid_record(o,valid):
            k=identity(o['store'],o['url'])
            former=records.get(k)
            if not former or _time(o['last_seen'])>_time(former['last_seen']):records[k]=dict(o)
    if not initialized:
        _apply(records,previous,valid)
    _apply(records,report,valid)
    shops={s['store']:s for s in report.get('stores',[])}
    active=[]
    for o in records.values():
        last=_time(o['last_seen'])
        if not last or not dt.timedelta(0)<=now-last<=dt.timedelta(days=MAX_STALE_DAYS):continue
        if o['store'] not in shops or shops[o['store']].get('state') in ('manual_source','duplicate_store'):continue
        # Always recompute stale/current from the original observed timestamp.
        r=dict(o)
        r['stale']=o['last_seen']!=report['generated_at']
        if r['stale']:
            s=shops[o['store']]
            r['stale_reason']='přístup odmítnut / sken zastaven' if s.get('blocked') else 'obchod při tomto skenu nedostupný' if s.get('state') in ('unavailable','error','invalid_url','missing_url') else 'nabídka při tomto skenu neověřena'
        else:r.pop('stale_reason',None)
        active.append(r)
    active.sort(key=lambda x:(x['stale'],x['price'],x['store'],x['url']))
    return active,[x for x in active if x['stale']]


def scan_health(previous,report,recovery):
    counts=report.get('counts',{})
    known=max(0,len(report.get('stores',[]))-counts.get('missing_url',0)-counts.get('duplicate_stores',0)-counts.get('manual_sources',0))
    loaded=counts.get('pages_loaded',0)
    blocked=counts.get('blocked_stores',0)
    reference=max(loaded,previous.get('counts',{}).get('pages_loaded',0),
                  previous.get('previous_counts',{}).get('pages_loaded',0),
                  previous.get('scan_health',{}).get('reference_pages_loaded',0),
                  recovery.get('reference_pages_loaded',0))
    unavailable=[s for s in report.get('stores',[]) if s.get('state')=='unavailable']
    def reason(s):
        why=' '.join(s.get('page_errors',[]) or [s.get('reason','')])
        if 'HTTP 429' in why:return 'HTTP 429'
        if 'HTTP 403' in why:return 'HTTP 403'
        if 'antibot' in why or 'CAPTCHA' in why:return 'antibot / CAPTCHA'
        if 'Timeout' in why:return 'timeout'
        if 'ConnectionError' in why:return 'chyba připojení'
        return 'ostatní'
    failures=dict(Counter(reason(s) for s in unavailable))
    degraded=bool(known and (loaded<0.75*reference or loaded<0.6*known or blocked>=0.2*known))
    return dict(status='sample' if report.get('sample_only') else 'degraded' if degraded else 'normal',
                reference_pages_loaded=reference,known_urls=known,loaded=loaded,
                blocked=blocked,unavailable=len(unavailable),unavailable_reasons=failures)
