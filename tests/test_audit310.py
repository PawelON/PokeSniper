"""Regression cases for audited product markup. All HTTP is mocked."""
import csv, json, sys, unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import scan
import store_adapters as a
import market_history as mh
import reliability
import crawl_guard

TITLE='Pokémon Delta Reign Elite Trainer Box EN'
BASE='https://shop.example/'
EMPTY=dict(sources=[],errors=[],requests=0,candidates=[])

def detail(url, html):
    with patch.object(scan,'get_url',return_value=(SimpleNamespace(url=url,text=html),None)),patch.object(scan,'FX',{'rate':25.0,'date':'TEST'}):
        return scan.product_detail(url,'test')

def ld(u,title=TITLE,**kw):
    return '<script type="application/ld+json">'+json.dumps({'@type':'Product','url':u,'name':title,'offers':{'price':1500,'priceCurrency':'CZK','availability':'InStock'},**kw},ensure_ascii=False)+'</script>'

def dazzle(price='59,90€',stock='2',title=TITLE):
    return f'<body class="product-product-3722"><div itemtype="http://data-vocabulary.org/Offer"><div class="product-name">{title}</div><div class="description"><span class="label">Dostupnosť:</span><span class="text-success">{stock}</span></div><div class="price-new"><span id="price-old">{price}</span></div><div class="price-tax">49,90€</div></div></body>'

def sparkys(price='1 499 Kč',stock='Skladem 2 kusy',extra=''):
    return f'<div class="rf-ProductDetailLayout-additional"><h1>{TITLE}</h1><div class="Product-priceFinal"><span class="rf-Price-content">{price}</span></div><div class="Product-stock"><span class="rf-Stock-count">{stock}</span>{extra}</div></div><div class="rf-ProductDetailLayout-additional">Related products</div>'

def zap(stock='Skladem',price='1 499 Kč',lang='Anglický'):
    return f'<main><div class="wide:sticky"><h1>Pokémon Delta Reign Elite Trainer Box</h1><p class="price text-hero">{price}</p><p class="text-stock">{stock}</p></div><dl><dt>Jazyk</dt><dd>{lang}</dd></dl></main>'

def simple_variant(price='1759',dom_price='1 759 Kč',stock='Skladem',disabled='',label='Kondice: Standardní balení'):
    return f'''<body class="type-product type-detail"><div class="p-detail-inner"><h1>{TITLE}</h1>
    <div class="variant-list"><select name="priceId"><option value="">Zvolte variantu</option><option data-codeid="1" data-index="1" data-customerprice="{price}" value="1" {disabled}>{label} - Skladem (1 759 Kč)</option><option data-codeid="2" data-index="2" value="2">Poškozené balení - Skladem (999 Kč)</option></select></div>
    <span class="price-final-holder choose-variant 1">{dom_price}</span><span class="price-final-holder choose-variant 2">999 Kč</span><span class="price-final-holder choose-variant default-variant">od 999 Kč</span>
    <span class="choose-variant 1"><span class="availability-label">{stock}</span></span><span class="choose-variant 2"><span class="availability-label">Skladem</span></span></div></body>'''

def split_variant(label='TOP stav (sběratelský)',price='1 500 Kč',stock='Skladem'):
    return f'''<body class="type-product type-detail"><div class="p-detail-inner"><h1>{TITLE}</h1>
    <div class="variant-list"><select data-parameter-id="29" name="parameterValueId[29]"><option value="">Zvolte variantu</option><option value="20">{label}</option><option value="17">Na rozbalení</option></select></div>
    <span class="p-code"><span class="parameter-dependent 29-20">ABC/TOP</span><span class="parameter-dependent 29-17">ABC/NA</span></span>
    <span class="price-final-holder parameter-dependent 29-20">{price}</span><span class="price-final-holder parameter-dependent 29-17">999 Kč</span>
    <span class="parameter-dependent 29-20"><span class="availability-label">{stock}</span></span><span class="parameter-dependent 29-17"><span class="availability-label">Skladem</span></span></div></body>'''

class Audit310(unittest.TestCase):
    def test_dazzle_native_currency_and_status(self):
        p,e=detail('https://www.dazzle.sk/test',dazzle());self.assertIsNone(e);self.assertEqual((p['native_price'],p['price'],p['stock_verified']),(59.9,1497.5,True))
    def test_dazzle_zero_and_soldout(self):
        for v in ['0','Vypredané']:
            p,e=detail('https://www.dazzle.sk/test',dazzle(stock=v));self.assertFalse(p['eligible']);self.assertEqual(p['availability'],'vyprodáno')
    def test_dazzle_listing_is_not_offer(self):
        p,e=detail('https://www.dazzle.sk/pokemon/booster-boxy',dazzle().replace('product-product-3722','product-category-3'));self.assertIsNone(p)
    def test_sparkys_ignore_related(self):
        p,e=detail('https://www.sparkys.cz/test/',sparkys());self.assertTrue(p['eligible']);self.assertEqual(p['price'],1499)
    def test_sparkys_eur_last_piece(self):
        p,e=detail('https://www.sparkys.sk/test/',sparkys('59,99 €','Posledný kus skladom'));self.assertTrue(p['eligible']);self.assertEqual(p['native_price'],59.99)
    def test_branch_only_not_online(self):
        p,e=detail('https://www.bambule.cz/test/',sparkys(extra='Nyní dostupné pouze na prodejnách'));self.assertFalse(p['eligible']);self.assertEqual(p['availability'],'pouze na prodejnách')
    def test_branch_only_conflict_rejected(self):
        u='https://www.bambule.cz/test/';p,e=detail(u,sparkys(extra='Nyní dostupné pouze na prodejnách')+ld(u));self.assertIsNone(p)
    def test_zapdyo_language_and_stock(self):
        u='https://zapdyo.cz/produkty/test'
        p,e=detail(u,zap());self.assertTrue(p['eligible']);self.assertEqual(p['language_evidence'],'parametr EN')
        p,e=detail(u,zap(stock='Momentálně nedostupné'));self.assertFalse(p['stock_verified'])
        p,e=detail(u,zap(lang='Japonský'));self.assertFalse(p['english_verified'])
    def test_adapter_is_host_scoped(self):
        self.assertIsNone(detail(BASE+'test',dazzle())[0])
    def test_standalone_accessories(self):
        for title in ['Pokémon ETB kostky','Pokémon UPC Dice Set','Pokémon ETB Coin (mince)','Pokémon UPC Deck Box']:
            self.assertIsNone(scan.category(title),title)
    def test_pack_count_strict_when_explicit(self):
        self.assertEqual(scan.category('Pokémon Booster Bundle (6 boosterů)'),'bundle')
        for title in ['Pokémon Booster Bundle 3 boosters','Pokémon Booster Box (24 boosterů)']:
            self.assertIsNone(scan.category(title))
    def test_collection_alias_only_explicit_same_handle(self):
        u='https://kralkaret.cz/collections/pokemon/products/x?variant=123'
        c='https://kralkaret.cz/products/x'
        h=f'<link rel="canonical" href="{c}"><h1>{TITLE}</h1>'+ld(c)
        p,e=detail(u,h);self.assertEqual(p['url'],c+'?variant=123')
        self.assertIsNone(detail(u,h.replace(c,c+'different'))[0])
        self.assertIsNone(detail(u,h.replace('rel="canonical"','rel="alternate"'))[0])
        self.assertIsNone(detail(u,h.replace('kralkaret.cz','different.example'))[0])
    def test_variant_url_mismatch(self):
        u='https://kralkaret.cz/products/x?variant=1'
        self.assertIsNone(detail(u,ld(u.replace('variant=1','variant=2')))[0])
    def test_simple_variant_price_not_cheapest(self):
        p,e=detail('https://www.chaotit.cz/test/',simple_variant());self.assertEqual(p['price'],1759);self.assertTrue(p['eligible']);self.assertEqual(p['variant_code'],'1')
    def test_simple_variant_conflicting_price(self):
        self.assertIsNone(detail('https://www.chaotit.cz/test/',simple_variant(dom_price='999 Kč'))[0])
    def test_simple_variant_disabled_and_soldout(self):
        u='https://www.chaotit.cz/test/'
        self.assertIsNone(detail(u,simple_variant(disabled='data-disable-button="1"'))[0])
        p,e=detail(u,simple_variant(stock='Vyprodáno',disabled='data-disable-button="1"'));self.assertFalse(p['eligible'])
    def test_poring_variant_currency(self):
        p,e=detail('https://www.poringcards.eu/test/',simple_variant(price='59',dom_price='€59',label='Žiadne poškodenie'));self.assertTrue(p['eligible']);self.assertEqual(p['native_price'],59)
    def test_split_variant_exact_sku(self):
        p,e=detail('https://www.pokemall.cz/test/',split_variant());self.assertEqual(p['price'],1500);self.assertEqual(p['variant_code'],'ABC/TOP');self.assertTrue(p['eligible'])
    def test_split_variant_cosmetic_never_alert(self):
        p,e=detail('https://www.poke-garage.cz/test/',split_variant(label='Běžný stav'));self.assertFalse(p['eligible']);self.assertTrue(p['condition_review']);self.assertTrue(scan.manual_candidate(p));self.assertFalse(mh.usable(p))
    def test_variant_history_not_combined(self):
        p,e=detail('https://www.pokemall.cz/test/',split_variant());self.assertNotEqual(mh.key(p),mh.key(dict(p,variant_code='different')))
    def test_multi_dimensions_stay_unverified(self):
        h=split_variant().replace('</select>','</select><select name="parameterValueId[88]"><option value="1">JP</option></select>')
        self.assertIsNone(detail('https://www.pokemall.cz/test/',h)[0])
    def test_guide_language_alone_not_en(self):
        u=BASE+'box';p,e=detail(u,ld(u,'Pokémon Delta Reign ETB')+'<div id="description">Obsahuje průvodce sadou v angličtině.</div>');self.assertFalse(p['english_verified'])
    def test_dragon_missing_pokemon_title(self):
        u='https://dragon-world.store/produkt/x/'
        h='<body class="single-product"><h1>Delta Reign Elite Trainer Box</h1>'+ld(u,'Delta Reign Elite Trainer Box',description='Pokémon TCG balení')+'</body>'
        p,e=detail(u,h);self.assertIsNotNone(p);self.assertTrue(p['title'].startswith('Pokémon '))
        self.assertIsNone(detail(u,h.replace('Pokémon TCG balení','Other game'))[0])
    def test_listing_woo_product_card(self):
        h='<a class="woocommerce-LoopProduct-link" href="/produkt/x/">Delta Reign Elite Trainer Box</a>'
        self.assertEqual(len(scan.get_candidates(scan.BeautifulSoup(h,'html.parser'),'https://dragon-world.store/kategorie-produktu/pokemon/',0)),1)
    def test_toredo_specific_context(self):
        u='https://www.toredo.cz/test/'
        h='<body class="type-product type-detail"><div class="p-detail-inner"><h1>Delta Reign Booster Box</h1><span class="price-final-holder">4 699 Kč</span><span class="availability-label">Skladem</span></div><div id="description">36 boosterů a kód pro Pokémon TCG Live</div></body>'
        self.assertIsNotNone(detail(u,h)[0]);self.assertIsNone(detail(u,h.replace('Pokémon TCG Live','jinou hru'))[0])
    def test_konzoliste_reviews_schema_not_product(self):
        u='https://www.konzoliste.cz/test/'
        h='<body class="type-product type-detail"><div class="p-detail-inner"><h1>'+TITLE+'</h1><span class="price-final-holder">1 499 Kč</span><span class="availability-label">Momentálně nedostupné</span></div><script type="application/ld+json">'+json.dumps({'@type':'Product','name':'KONZOLIŠTĚ.cz - https://www.konzoliste.cz/hodnoceni-obchodu/'})+'</script></body>'
        p,e=detail(u,h);self.assertEqual(p['price'],1499);self.assertEqual(p['availability'],'vyprodáno')
    def test_category_not_offer(self):
        u='https://www.nerdius.cz/pokemon-elite-trainer-boxy';self.assertIsNone(detail(u,'<body class="is-product-list">'+ld(u)+'</body>')[0])
    def test_skip_album_and_verification(self):
        self.assertTrue(scan.navigation_ignored('https://www.vesely-drak.cz/produkty/pokemon-alba/?page=21'))
        self.assertTrue(crawl_guard.reject_reason('https://www.mironet.cz/altcha/verify'))
    def test_check_details_before_later_429(self):
        candidate=BASE+'pokemon-etb';nextpage=BASE+'pokemon/?page=2'
        pages={BASE:f'<a href="{candidate}">{TITLE}</a><a href="{nextpage}">Pokémon</a>',candidate:ld(candidate)}
        calls=[]
        def get(u):
            calls.append(u)
            return (None,'HTTP 429') if u==nextpage else (SimpleNamespace(url=u,text=pages[u]),None)
        with patch.object(scan,'get_url',side_effect=get),patch.object(scan.catalog_sources,'discover',return_value=EMPTY):
            r=scan.scan_store(dict(id=999,name='test',url=BASE),0)
        self.assertEqual(calls,[BASE,candidate,nextpage]);self.assertEqual(r['products_checked'],1);self.assertTrue(r['blocked']);self.assertEqual(len(r['offers']),1)
    def test_manual_instagram_no_requests(self):
        with patch.object(scan,'get_url',side_effect=AssertionError('manual source must not fetch')):
            r=scan.scan_store(dict(id=105,name='Poke Boss',url='https://www.instagram.com/poke.boss.ms/',type='Ruční zdroj'),0)
        self.assertEqual(r['state'],'manual_source');self.assertEqual(r['http_requests'],0)
        self.assertEqual(reliability.scan_health({},dict(stores=[r],counts={'manual_sources':1}),{})['known_urls'],0)
    def test_listing_candidate_is_requeued(self):
        category=BASE+'pokemon-etb';sku=BASE+'pokemon-etb-x'
        pages={BASE:f'<a href="{category}">Pokémon ETB</a>',category:f'<body class="type-category"><a href="{sku}">{TITLE}</a></body>',sku:ld(sku)}
        def get(u):return SimpleNamespace(url=u,text=pages[u]),None
        with patch.object(scan,'get_url',side_effect=get),patch.object(scan.catalog_sources,'discover',return_value=EMPTY):
            r=scan.scan_store(dict(id=999,name='test',url=BASE),0)
        self.assertEqual(len(r['offers']),1)
        self.assertEqual(r['candidates'],2)
    def test_robots_429_stops_feed(self):
        cs=scan.catalog_sources
        with patch.dict(cs.ROBOTS_CACHE,{},clear=True),patch.object(cs,'ROBOTS_RATE_LIMITED',set()),patch.object(crawl_guard,'public_get',return_value=SimpleNamespace(status_code=429)):
            f=cs.discover('https://shop.example/','woocommerce',0)
            self.assertTrue(f['rate_limited'])
    def test_multi_entrypoints_confirmed(self):
        self.assertGreaterEqual(len(scan.ENTRYPOINTS[35]),3)
        self.assertGreaterEqual(len(scan.ENTRYPOINTS[159]),3)

if __name__=='__main__':unittest.main()
