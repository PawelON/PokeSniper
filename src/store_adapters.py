"""Small, host-scoped product adapters. Never use category prices or shop-wide stock."""
import re
import json
from urllib.parse import urlsplit, urljoin

def host(url):
    return (urlsplit(url).hostname or '').removeprefix('www.').lower()

def txt(node):
    return ' '.join(node.get_text(' ',strip=True).split()) if node else ''

def one(root,selector):
    nodes=root.select(selector) if root else []
    return nodes[0] if len(nodes)==1 else None

def stock_word(value):
    s=' '.join(value.lower().split()).strip(' .')
    if re.fullmatch(r'(?:produkt\s+)?(?:není\s+skladem|nie\s+je\s+skladom)|vyprodáno|vypredané|(?:dočasně\s+|dočasne\s+)?nedostupn[éý]|na eshopu nemáme dostupné',s):
        return 'outofstock'
    if re.fullmatch(r'(?:skladem|skladom)\s*[:–-]?\s*(?:\(?\s*0\s*(?:ks|kusů|kusov)?\s*\)?)',s):
        return 'outofstock'
    if re.fullmatch(r'(?:skladem|skladom)(?:\s*[:–-]?\s*\(?\s*>?\s*[1-9]\d*\+?\s*(?:ks|kusů|kusov)?\s*\)?)?',s):
        return 'instock'
    return None

def current_price(value):
    s=re.sub(r'^Cena\s*:?\s*','',value,flags=re.I)
    s=re.sub(r'\s+s\s+DPH$','',s,flags=re.I).strip()
    if not re.fullmatch(r'(?:(?:€|EUR|CZK|Kč)\s*[\d.,\s]+|[\d.,\s]+(?:-\s*)?\s*(?:Kč|CZK|€|EUR))',s,re.I):
        return None,None
    return s,'EUR' if re.search(r'€|EUR',s,re.I) else 'CZK'

def result(root,title,price,stocks,fields,name):
    if not root or not title:return None
    price,currency=current_price(price)
    statuses={s for s in stocks if s}
    return {'title':title,'label':name,'fields':fields,'price':price,'currency':currency,
            'availability':next(iter(statuses)) if len(statuses)==1 else None,
            'conflict':len(statuses)>1}

def identify(soup,url):
    h=host(url); path=urlsplit(url).path
    if h=='vesely-drak.cz' and re.search(r'/produkty/[^/]+/\d+-[^/]+/?$',path):
        root=one(soup,'.detail-header')
        if not root:return None
        stocks=[stock_word(txt(n)) for n in root.select('.quick-info-list span')]
        fields=[txt(n) for n in root.select('.info-icon-item .icon-label') if re.match(r'^Jazyk\b',txt(n),re.I)]
        return result(root,txt(one(root,'h1.product-name')),txt(one(root,'.price-block strong.price .price-num')),stocks,fields,'Veselý Drak')
    if h=='geekhall.cz' and path.startswith('/produkt/'):
        title=one(soup,'h1.oxy-product-title.product_title')
        root=title.find_parent(class_='ct-section') if title else None
        if not root:return None
        signals=[stock_word(txt(n)) for n in root.select('.oxy-product-cart-button .stock,.termin-doruceni-content .skladem,.termin-doruceni-content .neni_skladem')]
        fields=[txt(n) for n in soup.select('.oxy-product-description li') if re.match(r'^Jazyk\b',txt(n),re.I)]
        return result(root,txt(title),txt(one(root,'.cena-produktu-wrapper .aktualni-cena')),signals,fields,'GeekHall')
    if h in ('dracik.cz','dracik.sk'):
        root=one(soup,'.ProductDetailLayout')
        if not root:return None
        info=one(root,'.ProductDetailInfoBox')
        return result(root,txt(one(root,'.ProductDetailTitle')),txt(one(info,'.ProductDetail-currentPrice')),[stock_word(txt(one(info,'.Stock')))],[],'Dráčik')
    if h=='pikaboom.cz' and path.startswith('/produkt/') and soup.select_one('body.single-product'):
        root=one(soup,'article.product.type-product')
        if not root:return None
        summary=one(root,'.summary.entry-summary')
        if not summary:return None
        price=one(summary,':scope > .price ins .woocommerce-Price-amount') or one(summary,':scope > .price > .woocommerce-Price-amount')
        cls=set(root.get('class',[])); button=one(summary,'form.cart .single_add_to_cart_button')
        signals=[]
        if 'outofstock' in cls:signals.append('outofstock')
        if 'instock' in cls and 'product-type-simple' in cls and button and not button.has_attr('disabled') and 'disabled' not in button.get('class',[]) and button.get('aria-disabled')!='true':signals.append('instock')
        return result(root,txt(one(summary,'h2.product_title')),txt(price),signals,[],'PikaBoom')
    if h=='blindbox.cz' and path.endswith('.html'):
        root=one(soup,'#produktDET')
        if not root:return None
        signals=[stock_word(txt(one(root,'.buy .basket')))]
        for label in root.find_all(['strong','b']):
            if txt(label).lower().rstrip(':')=='centrální sklad':
                value=txt(label.parent)
                m=re.fullmatch(r'Centrální sklad:\s*(.+)',value,re.I)
                if m:signals.append(stock_word(m[1]))
        # A purchase button is not proof of online availability.
        signals=[s for s in signals if s!='instock'] if not any(s=='instock' for s in signals[1:]) else signals
        return result(root,txt(one(root,'h1.dettitle')),txt(one(root,'.trueprice.fs-1')),signals,[],'Blindbox')
    if h=='kuma.cz':
        root=one(soup,'form#frm-product_detail-detailForm')
        if not root:return None
        return result(root,txt(one(root,'.info-section h1')),txt(one(root,'#JS_price')),[stock_word(txt(one(root,'strong.JSStockTop')))],[],'Kuma')
    if h=='nemtoys.cz' and path.startswith('/produkt/'):
        root=one(soup,'section#block_productdetail')
        if not root:return None
        stock=one(root,'#dostupnost_vypis b')
        first=next((str(s).strip() for s in stock.find_all(string=True,recursive=False) if str(s).strip()),'') if stock else ''
        return result(root,txt(one(root,'h1')),txt(one(root,'#cena_vypis_jq')),[stock_word(first)],[],'Nemtoys')
    return None

def pokemon_brand(prod):
    b=prod.get('brand')
    if isinstance(b,dict):b=b.get('name')
    return bool(re.search(r'\bpok[eé]mon\b',str(b or ''),re.I))

def pokemon_listing(url):
    p=urlsplit(url)
    return bool(re.search(r'(?:^|/)pokemon(?:/|[-_]|$)',p.path,re.I) or re.search(r'(?:^|/)pokémon(?:/|[-_]|$)',p.path,re.I))

def najada_listing(url):
    return host(url)=='najada.games' and bool(re.match(r'^/(?:en/)?pokemon(?:/|$)',urlsplit(url).path,re.I))

def pokemon_detail_evidence(soup,prod,url):
    if pokemon_brand(prod):return True
    # Shoptet product detail only; category names in navigation do not count.
    body=soup.select_one('body.type-product.type-detail')
    if body and one(body,'.p-detail-inner h1'):
        crumbs=one(body,'.breadcrumbs')
        if re.search(r'\bpok[eé]mon\b',txt(crumbs),re.I):return True
        if any(re.search(r'^in-.*(?:pokemon|pokémon)',c,re.I) for c in body.get('class',[])):return True
        if host(url)=='eshop.pokelearning.com':
            meta=one(soup,'meta[property="og:title"]')
            title=txt(one(body,'.p-detail-inner h1'))
            if meta and title and re.match(re.escape(title)+r':\s*oficiální Pokémon karty(?:\s*\||$)',meta.get('content',''),re.I):return True
    # Najáda: only product URLs with product-specific breadcrumb evidence.
    if host(url)=='najada.games' and re.match(r'^/(?:en/)?product/',urlsplit(url).path):
        for node in soup.select('script[type="application/ld+json"]'):
            try:
                data=json.loads(node.string or '')
            except (TypeError,ValueError):continue
            if not isinstance(data,dict) or data.get('@type')!='BreadcrumbList':continue
            elements=data.get('itemListElement')
            if not isinstance(elements,list) or len(elements)<2:continue
            items=[el.get('item') for el in elements if isinstance(el,dict)]
            if any(not isinstance(i,dict) for i in items) or len(items)!=len(elements):continue
            first,last=items[0],items[-1]
            start=first.get('@id'); end=last.get('@id')
            if not isinstance(start,str) or not isinstance(end,str):continue
            start,end=urljoin(url,start),urljoin(url,end)
            if str(first.get('name','')).lower() in ('pokémon','pokemon') and najada_listing(start) and host(end)==host(url) and urlsplit(end).path.rstrip('/')==urlsplit(url).path.rstrip('/'):return True
    return False
