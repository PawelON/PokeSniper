"""Reviewed discovery links are hints only. Real HTTP is never used in tests."""
import csv, json, sys, unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import scan
BASE='https://shop.example/'
SKU=BASE+'pokemon-booster-bundle'
CAT=BASE+'pokemon-boxy'
SHOP=dict(id=999,name='test',url=BASE)
EMPTY=dict(sources=[],errors=[],requests=0,candidates=[])
def ld(url,title='Pokémon Booster Bundle EN',price=699):
    return '<script type="application/ld+json">'+json.dumps({'@type':'Product','url':url,'name':title,'offers':{'price':price,'priceCurrency':'CZK','availability':'InStock'}})+'</script>'
class Coverage311(unittest.TestCase):
    def run_scan(self,links,pages,allowed=True,rate=False,limit=0):
        calls=[]
        def get(url):
            calls.append(url)
            val=pages[url]
            return (None,val) if val.startswith('HTTP ') else (SimpleNamespace(url=url,text=val),None)
        with patch.object(scan,'get_url',side_effect=get),patch.dict(scan.REVIEWED_LINKS,{999:links},clear=True),patch.object(scan.catalog_sources,'discover',return_value=EMPTY),patch.object(scan.catalog_sources,'robots_allowed',return_value=allowed),patch.object(scan.catalog_sources,'robots_rate_limited',return_value=rate):
            r=scan.scan_store(SHOP,limit)
        return r,calls
    def test_seed_recovers_hidden_product(self):
        r,calls=self.run_scan([('product',SKU)],{BASE:'<h1>Shop</h1>',SKU:ld(SKU)})
        self.assertEqual(calls,[BASE,SKU]);self.assertEqual(r['offers'][0]['price'],699);self.assertEqual(r['reviewed_links_added'],1)
    def test_no_hint_after_block(self):
        r,calls=self.run_scan([('product',SKU)],{BASE:'HTTP 403'})
        self.assertEqual(calls,[BASE]);self.assertFalse(r['offers']);self.assertTrue(r['blocked'])
    def test_stop_after_seed_429(self):
        other=BASE+'pokemon-elite-trainer-box'
        r,calls=self.run_scan([('product',other),('product',SKU)],{BASE:'<h1>Shop</h1>',other:'HTTP 429',SKU:'HTTP 429'})
        self.assertEqual(len(calls),2);self.assertTrue(r['blocked'])
    def test_robots_denied(self):
        r,calls=self.run_scan([('product',SKU)],{BASE:'<h1>Shop</h1>'},allowed=False)
        self.assertEqual(calls,[BASE]);self.assertEqual(r['reviewed_links_skipped'],1)
    def test_robots_429(self):
        r,calls=self.run_scan([('product',SKU)],{BASE:'<h1>Shop</h1>'},allowed=False,rate=True)
        self.assertEqual(calls,[BASE]);self.assertTrue(r['blocked'])
    def test_cross_host_and_action_not_used(self):
        r,calls=self.run_scan([('product','https://other.example/x'),('product',SKU+'?add-to-cart=4'),('category',BASE+'cart')],{BASE:'<h1>Shop</h1>'})
        self.assertEqual(calls,[BASE])
    def test_category_seed_discovers_real_detail(self):
        r,calls=self.run_scan([('category',CAT)],{BASE:'<h1>Shop</h1>',CAT:f'<a href="{SKU}">Pokémon Booster Bundle</a>',SKU:ld(SKU)})
        self.assertEqual(calls,[BASE,CAT,SKU]);self.assertEqual(len(r['offers']),1)
    def test_no_cached_offer_or_language_assumption(self):
        r,calls=self.run_scan([('product',SKU)],{BASE:'<h1>Shop</h1>',SKU:ld(SKU,'Pokémon Booster Bundle',850)})
        self.assertEqual(r['offers'][0]['price'],850);self.assertFalse(r['offers'][0]['english_verified']);self.assertFalse(r['offers'][0]['eligible'])
    def test_duplicate_found_only_once(self):
        r,calls=self.run_scan([('product',SKU)],{BASE:f'<a href="{SKU}">Pokémon Booster Bundle</a>',SKU:ld(SKU)})
        self.assertEqual(calls.count(SKU),1);self.assertEqual(r['candidates'],1)
    def test_review_urls_not_product_or_navigation(self):
        self.assertTrue(scan.navigation_ignored('https://www.megaknihy.cz/123-pokemon-booster-bundle/recenze.html'))
        self.assertFalse(scan.navigation_ignored('https://www.megaknihy.cz/booster-boxy/123-pokemon-booster-bundle.html'))
    def test_all_shipped_seed_domains_match_store(self):
        with open(scan.ROOT/'data/stores.csv',encoding='utf-8-sig',newline='') as f:
            stores={int(r['id']):r['url'] for r in csv.DictReader(f)}
        for id,links in scan.REVIEWED_LINKS.items():
            for kind,url in links:self.assertTrue(scan.same_host(url,stores[id]),(id,url))
        self.assertGreaterEqual(len(scan.REVIEWED_LINKS),7)
    def test_limited_scan_respects_budget(self):
        other=BASE+'pokemon-elite-trainer-box'
        r,calls=self.run_scan([('product',other),('product',SKU)],{BASE:'<h1>Shop</h1>',other:ld(other),SKU:ld(SKU)},limit=1)
        self.assertEqual(r['products_checked'],1)

class Megaknihy311(unittest.TestCase):
    def detail(self,price='1 893',sticky='1 893',stock='OutOfStock',label='Produkt momentálně není dostupný.',cls='out-of-stock',body='product'):
        u='https://www.megaknihy.cz/booster-boxy/123-pokemon-booster-bundle.html'
        h=f'''<body id="{body}"><h1 class="product-name">Pokémon Booster Bundle</h1><h1 class="product-name hidden">Pokémon Booster Bundle</h1><div id="primary_block">
        <span id="our_price_display">{price}</span><span id="our_price_currency">Kč</span>
        <span id="our-price-display-sticky">{sticky}</span><span id="our-price-currency-sticky">Kč</span>
        <div class="avail_list_item avail_new {cls}"><link itemprop="availability" href="https://schema.org/{stock}"/><strong>{label}</strong></div>
        <div class="avail_list_item argumentace">Sleva 10 Kč</div></div></body>'''
        with patch.object(scan,'get_url',return_value=(SimpleNamespace(url=u,text=h),None)):
            return scan.product_detail(u,'Megaknihy')
    def test_exact_price_unavailable(self):
        p,e=self.detail();self.assertEqual(p['price'],1893);self.assertEqual(p['availability'],'vyprodáno');self.assertFalse(p['eligible'])
    def test_in_stock_explicit_only(self):
        p,e=self.detail(stock='InStock',cls='in-stock',label='Skladem');self.assertTrue(p['stock_verified'])
        p,e=self.detail(stock='InStock',cls='in-stock',label='U dodavatele');self.assertFalse(p['stock_verified'])
    def test_reject_conflict(self):
        p,e=self.detail(sticky='1 999');self.assertIsNone(p);self.assertEqual(e,'rozpor ceny nebo skladu')
    def test_not_product(self):
        p,e=self.detail(body='category');self.assertIsNone(p)

if __name__=='__main__':unittest.main()
