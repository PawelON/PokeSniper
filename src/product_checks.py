"""Conservative product-level evidence, independent of price or website locale."""
import re
from collections import defaultdict
from urllib.parse import urlsplit

def gtin(value):
    """Return GTIN-14 for comparisons, preserving leading zeros. Validate check digit."""
    code=str(value).strip()
    if len(code) not in (8,12,13,14) or not re.fullmatch('[0-9]+',code) or len(set(code))==1:
        return None
    if sum(int(d)*(3 if i%2 else 1) for i,d in enumerate(reversed(code)))%10:
        return None
    return code.zfill(14)

def identifier(soup,prod):
    values=[prod.get(k) for k in ('gtin','gtin8','gtin12','gtin13','gtin14')]
    for el in soup.select('.productEan__value,meta[itemprop^="gtin"],.product_meta .ean'):
        if not el.find_parent(class_=re.compile('related|recommend|upsell|carousel',re.I)):
            values.append(el.get('content') or el.get_text(strip=True))
    codes={gtin(v) for v in values if v}
    return next(iter(codes)) if len(codes)==1 else None

def group_identifiers(offers):
    # Same identifier is a cross-check only. Never copy stock, price or language.
    groups=defaultdict(list)
    for o in offers:
        if o.get('gtin') and not o.get('review_channel') and not o.get('branch_status'):
            groups[o['gtin']].append(o)
    for rows in groups.values():
        conflict=(len({o['category'] for o in rows})>1 or
                  (any(o['english_verified'] for o in rows) and
                   any(o['language_evidence']=='jiný jazyk nebo rozpor' for o in rows)))
        for o in rows:
            o['gtin_stores']=len({o['store'] for o in rows})
            if conflict:
                o.update(condition_review=True,eligible=False,value_review_needed=False,gtin_conflict=True)
    return len(groups)

def foreign_section(soup):
    for node in soup.select('.breadcrumbs a, .breadcrumb a, [itemtype$="/BreadcrumbList"] [itemprop="name"]'):
        text=' '.join(node.stripped_strings)
        if re.search(r'\b(japonsk\w*|k[oó]rejsk\w*|čínsk\w*|indon[eé][sz]\w*|japanese|korean|chinese|indonesian)\b',text,re.I) and not re.search(r'\b(anglick\w*|english|en)\b',text,re.I):
            return True
    return False

def loose_pack(soup,prod):
    desc=' '.join(n.get_text(' ',strip=True) for n in soup.select('#block_productdesc,.p-short-description,#description,.product-description'))
    desc+=' '+str(prod.get('description') or '')
    return bool(re.search(r'\b(?:cena (?:je )?(?:uvedena )?za (?:1|jeden)\s*(?:ks )?(?:booster|balíček)|nikoliv za celý box|price (?:is )?per (?:single )?pack)\b',desc,re.I))

def extra_product(url,name):
    h=urlsplit(url).hostname or ''
    if h.removeprefix('www.') not in ('toysshop.cz','manavault.cz'):return None
    if not re.search(r'\bpok[eé]mon\b',name,re.I):return None
    if re.search(r'\bmega forces tins?\b|\b30th celebration mini tin\b',name,re.I):return 'tin'
    if re.search(r'\bbooster(?: pack)?\s*$',name,re.I):return 'single_booster'

def queue_complete(s):
    return bool(s.get('offers') and s.get('category_pages_checked') and s.get('products_checked')
                and s['products_checked']==s.get('candidates')
                and not any(s.get(k) for k in ('blocked','maintenance','feed_blocked','feed_limits',
                    'navigation_pending','discovery_errors','reviewed_links_skipped','navigation_errors'))
                and not any(re.search('HTTP |Timeout|ConnectionError|chyba dat|antibot|přesměrování',x['reason'])
                            for x in s.get('detail_log',[])))
