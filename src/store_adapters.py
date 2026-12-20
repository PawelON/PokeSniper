"""Small, host-scoped product adapters. Never use category prices or shop-wide stock."""
import re
import json
from urllib.parse import urlsplit, urljoin, parse_qs

def host(url):
    return (urlsplit(url).hostname or '').removeprefix('www.').lower()

def txt(node):
    return ' '.join(node.get_text(' ',strip=True).split()) if node else ''

def one(root,selector):
    nodes=root.select(selector) if root else []
    return nodes[0] if len(nodes)==1 else None

def stock_word(value):
    s=' '.join(value.lower().split()).strip(' .')
    if s in ('poslední kus skladem','posledný kus skladom'):return 'instock'
    if re.fullmatch(r'(?:produkt\s+)?(?:není\s+skladem|nie\s+je\s+skladom)|vyprodáno|vypredané|(?:dočasně\s+|dočasne\s+|momentálně\s+|momentálne\s+)?nedostupn[éý]|na eshopu nemáme dostupné',s):
        return 'outofstock'
    if re.fullmatch(r'(?:skladem|skladom)\s*[:–-]?\s*(?:\(?\s*0\s*(?:ks|kusů|kusy|kusov)?\s*\)?)',s):
        return 'outofstock'
    if re.fullmatch(r'(?:skladem|skladom)(?:\s*[:–-]?\s*\(?\s*>?\s*[1-9]\d*\+?\s*(?:ks|kusů|kusy|kusov)?\s*\)?)?',s):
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
    if h=='onderhaus.cz' and valid_candidate_path(url):
        root=one(soup,'.product-detail-info')
        if txt(one(root,'.detail-category')).casefold() not in ('pokémon tcg','pokemon tcg'):return None
        fields=[];stocks=[]
        for row in root.select('.detail-facts p,.detail-extra p'):
            label=txt(one(row,'span')).rstrip(':').casefold()
            value=txt(one(row,'strong'))
            if label=='jazyk':fields.append(value)
            if label=='dostupnost':stocks.append(stock_word(value.replace('/',' ')))
        return result(root,txt(one(root,'h1.detail-title')),txt(one(root,'.detail-price')),stocks,fields,'Onderhaus')
    if h=='pokehall.cz' and valid_candidate_path(url):
        if txt(one(soup,'.ele-tcgBar-item.active .ele-tcgBar-name')).casefold() not in ('pokémon','pokemon'):return None
        title=txt(one(soup,'li.breadcrumb-item.active'))
        if not title or re.search(r'break|rip.?(&|and)?.?ship|opening',title,re.I):return None
        if not any(txt(c)=='Sealed' for c in soup.select('.cube-chip-label')):return None
        headers=[node for node in soup.select('h4') if txt(node).endswith(' nabízí produkt '+title)]
        if len(headers)!=1:return None
        seller=txt(headers[0]).removesuffix(' nabízí produkt '+title).strip()
        prices={txt(x)[3:] for x in soup.select('h6,.cube-card-header > span.subtitle1') if re.fullmatch(r'za [\d ]+ Kč',txt(x))}
        if not seller or len(prices)!=1:return None
        flag=headers[0].find_next_sibling()
        fields=['English'] if flag and flag.name=='img' and flag.get('data-src','').endswith('/ENGLISH.svg') else []
        item=result(soup,'Pokémon '+title,prices.pop(),[],fields,'PokeHall')
        item['seller']=seller
        return item
    if h in ('cheapgame.cz','logomaty.cz') and re.fullmatch(r'/p-[^/]+/?',path):
        root=one(soup,'.product-detail')
        info=one(root,'.product-detail-info')
        title=one(root,':scope > .container > h2' if h=='cheapgame.cz' else ':scope > .container > h1')
        if not info or not title:return None
        price=txt(one(info,'#snippet--price .product-detail-price'))
        if not re.search(r'\bs DPH$',price,re.I):return None
        stock=txt(one(info,'#snippet--productInfo .product-detail-in-stock-info'))
        fields=[]
        for row in info.select('tr'):
            cells=row.select('td,th')
            if len(cells)!=2:continue
            key=txt(cells[0]).rstrip(':').casefold()
            if key=='lokalizace':fields.append(txt(cells[1]))
            if key=='dostupnost' and h=='cheapgame.cz':stock=txt(cells[1])
        status=stock_word(stock)
        if re.fullmatch(r'Skladem (?:[1-9]\d* a více kusů|poslední kus|– pouze na našem e-shopu)',stock,re.I):status='instock'
        item=result(root,txt(title),price,[status],fields,h)
        if item and re.search(r'natr[žh]ená fólie|natrhlá fólie|poškozen[áýé] (?:obal|fólie|balení)|pomačkaný obal',txt(info)+' '+txt(one(root,'#tab-1')),re.I):
            item['damaged']=True
        return item
    if h=='megaknihy.cz' and re.search(r'/\d+-[^/]+\.html$',path) and soup.select_one('body#product'):
        root=one(soup,'#primary_block')
        title=one(soup,'h1.product-name:not(.hidden)')
        if not root or not title:return None
        price=txt(one(root,'#our_price_display'))+' '+txt(one(root,'#our_price_currency'))
        sticky=txt(one(root,'#our-price-display-sticky'))+' '+txt(one(root,'#our-price-currency-sticky'))
        signals=[]
        for n in root.select('.avail_list_item.avail_new [itemprop="availability"]'):
            value=str(n.get('href') or n.get('content') or '').rstrip('/').split('/')[-1].lower()
            parent=n.find_parent(class_='avail_new')
            if value=='outofstock' and parent and 'out-of-stock' in parent.get('class',[]):signals.append('outofstock')
            # Online stock must be explicitly stated, not a cart button or shipping ad.
            if value=='instock' and parent and stock_word(txt(parent))=='instock':signals.append('instock')
        r=result(root,txt(title),price,signals,[],'Megaknihy')
        if r and current_price(sticky)[0] and current_price(sticky)!=current_price(price):r['conflict']=True
        return r
    if h=='dazzle.sk' and soup.select_one('body[class*="product-product-"]'):
        root=one(soup,'[itemtype="http://data-vocabulary.org/Offer"]')
        if not root:return None
        stocks=[]
        desc=one(root,'.description')
        for label in desc.select('.label') if desc else []:
            if txt(label).rstrip(':').casefold()!='dostupnosť':continue
            val=label.find_next_sibling()
            if val and val.name=='span' and 'label' not in val.get('class',[]):
                value=txt(val)
                if re.fullmatch(r'\d+',value):stocks.append('instock' if int(value)>0 else 'outofstock')
                else:stocks.append(stock_word(value))
        return result(root,txt(one(root,'.product-name')),txt(one(root,'.price-new #price-old')),stocks,[],'Dazzle')
    if h in ('bambule.cz','sparkys.cz','sparkys.sk'):
        root=one(soup,'.rf-ProductDetailLayout-additional:has(h1)')
        if not root:return None
        stock=one(root,'.Product-stock')
        stock_text=txt(stock)
        # Branch-only inventory is not availability for online purchase.
        if re.search(r'(?:pouze|jen|iba|len)\s+na\s+(?:prodejnách|predajniach|pobočkách)',stock_text,re.I):
            stocks=['storeonly']
        else:stocks=[stock_word(txt(one(stock,'.rf-Stock-count')))]
        return result(root,txt(one(root,'h1')),txt(one(root,'.Product-priceFinal .rf-Price-content')),stocks,[],'Bambule/Sparkys')
    if h=='zapdyo.cz' and path.startswith('/produkty/'):
        title=one(soup,'main h1')
        root=title.find_parent(class_='wide:sticky') if title else None
        if not root:return None
        stocks=[stock_word(txt(n)) for n in root.select('p.text-stock,p.text-error')]
        fields=[]
        main=title.find_parent('main')
        for d in main.select('dt') if main else []:
            if txt(d).casefold()=='jazyk' and d.find_next_sibling('dd'):fields.append('Jazyk '+txt(d.find_next_sibling('dd')))
        return result(root,txt(title),txt(one(root,'p.price.text-hero')),stocks,fields,'Zapdyo')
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

def listing_path(url):
    h=host(url);p=urlsplit(url).path.rstrip('/')
    if h in ('smarty.cz','smarty.sk'):
        return bool(re.search(r'-4c\d+(?:/|$)',p,re.I))
    if h=='bscom.cz':
        return bool(re.search(r'-c\d+(?:/|$)',p,re.I))
    if h=='kidero.cz':
        return bool(re.match(r'^/kategorie-\d+(?:/|$)',p))
    if h=='cardverse.cz':
        return p in ('/produkty','/en/produkty') or p.startswith(('/kategorie/','/en/kategorie/'))
    if h=='pokectcg.cz':
        return bool(p and not p.startswith('/shop/'))
    if h in ('cheapgame.cz','logomaty.cz'):return p.startswith('/c-')
    if h=='kaufland.cz':return p.startswith('/t/')
    if h=='rohlik.cz':return bool(re.match(r'/c\d+-',p))
    if h=='krakencards.eu':return bool(re.fullmatch(r'/(?:[a-z]{2}/)?products',p))
    if h=='cardsworld.cz':return p=='/sealed-produkty'
    if h=='manavault.cz':return p=='/sealed' or p.startswith('/sealed/')
    if h=='luxor.cz':return bool(re.fullmatch(r'/serie/\d+',p))
    if h=='colectio.com':return p=='/cz/database/pokemon' or p.startswith('/cz/database/pokemon/theme:')

    return False

def valid_candidate_path(url):
    """Keep actual hrefs intact; never manufacture a product identifier."""
    h=host(url);p=urlsplit(url).path.rstrip('/')
    if h=='onderhaus.cz':
        ids=parse_qs(urlsplit(url).query,keep_blank_values=True).get('id',[])
        return p=='/product' and len(ids)==1 and bool(re.fullmatch('[0-9]+',ids[0]))
    if h=='pokehall.cz':return bool(re.fullmatch('/Offer/[^/]+',p))
    if h=='lidl.cz':return bool(re.fullmatch(r'/p/[^/]+/p\d+',p))
    if h in ('smarty.cz','smarty.sk'):return bool(re.search(r'-4p\d+$',p,re.I))
    if h=='bscom.cz':return bool(re.search(r'_d\d+$',p,re.I))
    if h=='kidero.cz':return bool(re.match(r'^/produkt/\d+(?:-|$)',p))
    if h=='pokectcg.cz':return bool(re.fullmatch(r'/shop/[^/]+',p))
    if h in ('cheapgame.cz','logomaty.cz'):return bool(re.fullmatch(r'/p-[^/]+',p))
    if h=='kaufland.cz':return bool(re.fullmatch(r'/product/\d+',p))
    if h=='rohlik.cz':return bool(re.fullmatch(r'/\d+-[^/]+',p))
    if h=='mironet.cz':return bool(re.search(r'(?:\+|%2[Bb])dp\d+$',p))
    if h=='krakencards.eu':return bool(re.fullmatch(r'/(?:[a-z]{2}/)?products/sku_[^/]+',p))
    if h=='allegro.cz':return bool(allegro_id(url))
    if h=='manavault.cz':return bool(re.fullmatch(r'/produkt/-?\d+-[^/]+',p))
    if h=='luxor.cz':return bool(re.fullmatch(r'/v/\d+/[^/]+',p))
    if h=='cernyrytir.cz':return bool(re.fullmatch(r'/merch/detail/[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}',p,re.I))
    if h=='colectio.com':return bool(re.fullmatch(r'/cz/database/pokemon/\d+',p))

    # Cardverse has just migrated. Preserve actual observed legacy redirects and
    # new SKU links; the selected offer query (nabidka) is not a display setting.
    return True

def branch_purchase_status(soup,url,prod):
    """Smarty local-only stock. This never confirms online availability."""
    if host(url) not in ('smarty.cz','smarty.sk') or not valid_candidate_path(url):return None
    top=one(soup,'.detail-top-info')
    box=one(soup,'.buyBox')
    if not top or not one(top,'h1.detail-title-desktop') or not box:return None
    offers=prod.get('offers',{})
    declared=offers.get('availability','') if isinstance(offers,dict) else ''
    short=txt(one(top,'.detail-shortDescription'))
    restricted=bool(re.search(r'(?:pouze|jen|iba|len)\s+(?:na|v)\s+(?:prodejnách|predajniach|pobočkách)',short,re.I) or str(declared).rstrip('/').split('/')[-1].lower()=='instoreonly')
    if not restricted:return None
    signal=txt(one(box,'.buyBox-link'))
    if re.search(r'neznám[áa]\s+dostupnost|neznám[áa]\s+dostupnosť|nedostupn|není skladem|nie je na sklade',signal,re.I):return 'dostupnost na prodejně nepotvrzena'
    # Actual local stock signal, not the generic "Dostupné na prodejně" button.
    if re.search(r'(?:skladem|na sklade|skladom)\s+(?:celkem\s+|na prodejně\s+|v predajni\s+)?(?:>\s*)?[1-9]\d*(?:\s*[-–+]\s*\d*)?\s*(?:ks|kus)',txt(box),re.I) or re.search(r'k vyzvednutí\s+do\s+\d+\s+min\s+na\s+[1-9]\d*\s+prodejn',signal,re.I):return 'hlášený sklad na prodejně'
    return 'dostupnost na prodejně nepotvrzena'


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
    if host(url)=='cardsworld.cz' and soup.select_one('body.page-route-product div#detail.detail h1'):
        off=prod.get('offers')
        off=off if isinstance(off,dict) else {}
        description=txt(one(soup,'#detail-anchor-description'))
        schema_desc=str(prod.get('description') or '')
        if off.get('url') and same_product_path(url,urljoin(url,str(off['url'])),soup) and re.search(r'\bPok[eé]mon TCG\b',description,re.I) and re.search(r'\bPok[eé]mon TCG\b',schema_desc,re.I):return True
    if host(url)=='colectio.com' and valid_candidate_path(url) and str(prod.get('category')).casefold()=='pokémon':
        props=prod.get('additionalProperty',[])
        if isinstance(props,list) and any(isinstance(x,dict) and x.get('name')=='Typ produktu' and x.get('value')=='Zabalený produkt' for x in props):
            return True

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
    if host(url)=='toredo.cz' and body and one(body,'.p-detail-inner h1'):
        content=one(body,'#description')
        if content and re.search(r'\bPok[eé]mon TCG Live\b',txt(content),re.I):return True
    if host(url) in ('dragon-world.store','nakamacards.cz') and soup.select_one('body.single-product') and re.match(r'^/produkt/[^/]+/?$',urlsplit(url).path):
        crumbs=one(soup,'.woocommerce-breadcrumb') or one(soup,'.wp-block-woocommerce-breadcrumbs')
        if crumbs and re.search(r'\bPok[eé]mon\b',txt(crumbs),re.I):return True
        if host(url)=='dragon-world.store' and prod.get('url') and urljoin(url,str(prod['url'])).rstrip('/')==url.rstrip('/'):
            if re.search(r'\bPok[eé]mon\b',str(prod.get('description','')),re.I):return True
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


def listing_hint(soup,url):
    body=soup.body
    classes=set(body.get('class',[])) if body else set()
    return bool(classes & {'is-product-list','type-category','category-page','archive','tax-product_cat'} or any(c.startswith('product-category-') for c in classes))

def scoped_listing(url):
    h=host(url);p=urlsplit(url).path.lower().rstrip('/')
    if h=='toredo.cz' and p in ('/edice','/booster-boxy','/elite-trainer-boxy'):
        # This shop also sells non-Pokémon games; candidate identity checked at detail.
        return True
    if h=='dragon-world.store' and p=='/kategorie-produktu/booster-bundle':return True
    if h=='cardsworld.cz' and p=='/sealed-produkty':return True
    if h=='colectio.com' and (p=='/cz/database/pokemon' or p.startswith('/cz/database/pokemon/theme:')):return True

    return pokemon_listing(url) or bool(re.search(r'/pokemoni(?:/|$)',p))

def woo_card(a,base):
    # Positive product-card markup, not an arbitrary category with "ETB" in its title.
    if host(base) not in ('dragon-world.store','nakamacards.cz'):return False
    return bool(set(a.get('class',[])) & {'woocommerce-LoopProduct-link','woocommerce-loop-product__link','wc-block-components-product-name','wp-block-post-title'} or a.find(class_='woocommerce-loop-product__title'))

def same_product_path(actual,declared,soup):
    """Only permit explicit Shopify collection aliases; preserve variant query."""
    a,b=urlsplit(actual),urlsplit(declared)
    if host(actual)!=host(declared):return False
    if a.path.rstrip('/')==b.path.rstrip('/'):return True
    m=re.fullmatch(r'/collections/[^/]+(/products/[^/]+)/?',a.path)
    canon=one(soup,'link[rel="canonical"][href]')
    if not (host(actual)=='kralkaret.cz' and m and m[1]==b.path.rstrip('/') and canon):return False
    c=urlsplit(urljoin(actual,canon['href']))
    return host(c.geturl())==host(actual) and c.path.rstrip('/')==b.path.rstrip('/')

def reject_unrelated_schema(soup,url,p):
    # Konzoliště embeds a Product for store reviews, not item data.
    if host(url)!='konzoliste.cz' or not soup.select_one('body.type-product.type-detail .p-detail-inner h1'):return False
    return bool(re.fullmatch(r'KONZOLIŠTĚ\.cz\s*-\s*https://(?:www\.)?konzoliste\.cz/hodnoceni-obchodu/?',str(p.get('name','')),re.I) and not p.get('offers'))

def variant_offer(soup,url):
    """One deterministic audited condition per detail, never a 'from' price.

    Return None on any ambiguous/multidimensional mapping. The variant label and
    SKU are stored with the result. Cosmetic condition is not treated as mint.
    """
    if host(url) not in ('chaotit.cz','poringcards.eu','poke-garage.cz','pokemall.cz'):return None
    root=one(soup,'body.type-product.type-detail .p-detail-inner')
    if not root:return None
    sel=one(root,'.variant-list select')
    if not sel or root.select('form.variations_form,variant-selects,variant-radios,select[name="id"]'):return None
    h=host(url); opts=[o for o in sel.select('option[value]') if o['value'].strip()]
    if not opts:return None
    def label(o):
        return re.split(r'\s+-\s+',txt(o),maxsplit=1)[0].strip()
    allowed={'chaotit.cz':{'kondice: standardní balení':0,'standardní balení':0},
             'poringcards.eu':{'žiadne poškodenie':0},
             'poke-garage.cz':{'top stav':0,'běžný stav':1},
             'pokemall.cz':{'top stav (sběratelský)':0,'top stav':0}}[h]
    candidates=[(allowed[label(o).casefold()],o) for o in opts if label(o).casefold() in allowed]
    if not candidates:return None
    rank=min(r for r,o in candidates)
    selected=[o for r,o in candidates if r==rank]
    if len(selected)!=1:return None
    o=selected[0]
    simple=sel.get('name')=='priceId'
    if simple:
        idx=o.get('data-index','')
        code=o.get('data-codeid','')
        if not (idx.isdigit() and code.isdigit() and o['value']==code):return None
        cls='choose-variant'; key=idx
    else:
        param=sel.get('data-parameter-id','')
        if not (param.isdigit() and o['value'].isdigit() and re.fullmatch(r'parameterValueId\[\d+\]',sel.get('name','')) and sel['name']==f'parameterValueId[{param}]'):return None
        cls='parameter-dependent';key=param+'-'+o['value']
        codes={txt(x) for x in root.select('.p-code .parameter-dependent') if key in x.get('class',[]) and txt(x)}
        if len(codes)!=1:return None
        code=next(iter(codes))
    # Duplicate sticky price/stock elements may be identical; conflicts are rejected.
    prices={txt(x) for x in root.select('.price-final-holder') if cls in x.get('class',[]) and key in x.get('class',[])}
    stocks={stock_word(txt(x)) for x in root.select('.availability-label') if x.parent and cls in x.parent.get('class',[]) and key in x.parent.get('class',[])}
    if len(prices)!=1 or len(stocks)!=1:return None
    price,currency=current_price(next(iter(prices)))
    if not price:return None
    status=next(iter(stocks))
    if simple:
        raw=o.get('data-customerprice','')
        try:
            number=float(re.sub(r'[^0-9.,]','',price).replace(',','.'))
            if not raw or abs(float(raw)-number)>0.001:return None
        except ValueError:return None
        if o.has_attr('disabled') or o.get('data-disable-button')=='1':
            if status=='instock':return None
            # "Ordered" is not in stock, not necessarily conclusively sold out.
            status=status if status=='outofstock' else None
    return {'price':price,'currency':currency,'availability':status,'label':label(o),
            'code':code,'cosmetic_review':rank>0}

def allegro_id(url):
    from urllib.parse import parse_qs
    if host(url)!='allegro.cz':return None
    u=urlsplit(url)
    ids=parse_qs(u.query,keep_blank_values=True).get('offerId',[])
    m=re.fullmatch(r'/nabidka/[^/]+-(\d+)/?',u.path)
    if m:return m[1] if not ids or ids==[m[1]] else None
    if re.fullmatch(r'/produkt/[^/]+/?',u.path) and len(ids)==1 and re.fullmatch(r'\d+',ids[0]):return ids[0]
    return None
