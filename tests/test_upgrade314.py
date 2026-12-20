import sys,unittest,time
from pathlib import Path
from unittest.mock import patch,Mock
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import scan,product_checks as pc,crawl_guard as guard
from test_catalog312 import BASE,SKU,SHOP,EMPTY,ld
from test_catalog_working import detail

class Release314(unittest.TestCase):
    def offer(self,title,body=''):
        p={'@type':'Product','name':title,'description':'English cards','offers':{'price':145,'priceCurrency':'CZK','availability':'InStock'}}
        return detail(SKU,p,body)[0]

    def test_foreign_wins_over_english_description(self):
        for marker in ('Kórejský','CHN','Indonézsky','Asian'):
            o=self.offer('Pokémon Booster Box '+marker)
            self.assertFalse(o['eligible'] or o['english_verified'] or scan.manual_candidate(o))

    def test_japanese_breadcrumb(self):
        self.assertFalse(self.offer('Pokémon Ninja Spinner Booster Box','<div class="breadcrumbs"><a>Japonské booster boxy</a></div>')['eligible'])
        self.assertTrue(self.offer('Pokémon Booster Box EN','<footer>Japonské</footer>')['eligible'])

    def test_accessories(self):
        for title in ('Hrací Podložka Pokémon Ultra-Premium Collection','Premium Acryl for Pokémon Booster Box','Ochranný PET box na Pokémon Booster Box','Pokémon Black Star Promo 151 UPC','Pokémon Kyogre Promo (ETB Exclusive)'):
            self.assertIsNone(scan.category(title))

    def test_pack_not_box(self):
        self.assertIsNone(self.offer('Pokémon Booster Box EN','<div id="block_productdesc">Cena je uvedena za 1 booster balíček, nikoliv za celý box.</div>'))

    def test_ean_upc(self):
        self.assertEqual(pc.gtin('196214143906'),'00196214143906')
        self.assertEqual(pc.gtin('0196214143906'),pc.gtin('196214143906'))
        for code in ('0196214143907','000000000000','abc'):self.assertIsNone(pc.gtin(code))

    def test_no_language_copy(self):
        one=self.offer('Pokémon ETB EN')
        two=dict(one,english_verified=False,language_evidence='chybí EN',eligible=False,store='other')
        one['gtin']=two['gtin']='00196214143906'
        self.assertEqual(pc.group_identifiers([one,two]),1)
        self.assertFalse(two['english_verified'])
        self.assertTrue(one['eligible'])
        two['language_evidence']='jiný jazyk nebo rozpor'
        pc.group_identifiers([one,two])
        self.assertFalse(one['eligible'] or scan.market_history.usable(one))
        self.assertTrue(one['gtin_conflict'])

    def test_mana_requires_matching_sku_and_brand(self):
        u='https://manavault.cz/produkt/-1000000299-mini-tin'
        p={'@type':'Product','sku':'-1000000299','name':'30th Celebration Mini Tin','brand':{'name':'The Pokémon Company'},'offers':{'price':405,'priceCurrency':'CZK','availability':'InStock'}}
        self.assertTrue(scan.store_adapters.valid_candidate_path(u))
        o,e=detail(u,p,'')
        self.assertIsNone(e)
        self.assertFalse(o['eligible'] or o['stock_verified'])
        self.assertIsNone(detail(u,dict(p,sku='123'),'')[0])
        self.assertIsNone(detail(u,dict(p,brand='Magic'),'')[0])

    def test_navigation_completion(self):
        s=dict(offers=[1],products_checked=2,candidates=2,category_pages_checked=1)
        self.assertTrue(pc.queue_complete(s))
        for key in ('feed_limits','navigation_pending','blocked','discovery_errors','navigation_errors'):
            self.assertFalse(pc.queue_complete(dict(s,**{key:1})))

    def test_deadlines(self):
        self.assertEqual(guard.retry_deadline('120',10),130)
        self.assertEqual(guard.retry_deadline('Thu, 01 Jan 1970 00:01:00 GMT',10),60)
        self.assertEqual(guard.retry_deadline('bad',10),70)

    def test_host_pause(self):
        client=Mock()
        client.get.return_value=SimpleNamespace(status_code=429,headers={'Retry-After':'60'})
        with patch.dict(guard.RETRY_UNTIL,{},clear=True),patch.object(guard,'pace'):
            guard.public_get(client,BASE,headers={},timeout=1)
            with self.assertRaises(guard.UnsafeURL):guard.public_get(client,SKU,headers={},timeout=1)
            self.assertEqual(client.get.call_count,1)
            self.assertEqual(guard.retry_until('https://else.example/'),0)

    def test_carry_on_pause(self):
        with patch.dict(guard.RETRY_UNTIL,{},clear=True),patch.object(scan,'get_url') as get:
            s=scan.scan_store(dict(SHOP,_retry_after_until=time.time()+180,_detail_backlog=[SKU]),0)
            get.assert_not_called()
            self.assertEqual(s['detail_backlog'],[SKU])

    def test_resume_skipped_detail(self):
        def get(url):
            self.assertIn(url,[BASE,SKU])
            return SimpleNamespace(url=url,text=ld(url) if url==SKU else '<h1>Shop</h1>'),None
        with patch.object(scan,'get_url',side_effect=get),patch.object(scan.catalog_sources,'discover',return_value=EMPTY):
            s=scan.scan_store(dict(SHOP,_detail_backlog=[SKU,'https://other.example/cart']),0)
            self.assertEqual(s['products_checked'],1)
            self.assertEqual(s['detail_backlog'],[])
