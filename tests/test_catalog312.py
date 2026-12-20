"""Regression cases for actual catalogue entrypoints, URL identifiers and store-only stock."""
import json,sys,unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import scan
BASE='https://shop.example/'
CAT=BASE+'pokemon'
SKU=BASE+'pokemon-booster-bundle'
SHOP=dict(id=999,name='test',url=BASE)
EMPTY=dict(sources=[],errors=[],requests=0,candidates=[])
def ld(url,title='Pokémon Booster Bundle EN',price=699,availability='InStock'):
    return '<script type="application/ld+json">'+json.dumps({'@type':'Product','url':url,'name':title,'offers':{'price':price,'priceCurrency':'CZK','availability':availability}})+'</script>'
class Catalog312(unittest.TestCase):
    def run_scan(self,pages,links=None,allowed=True,rate=False):
        if links is None:links=[('primary_category',CAT),('product',SKU)]
        calls=[]
        def get(url):
            calls.append(url)
            val=pages[url]
            return (None,val) if val.startswith('HTTP ') else (SimpleNamespace(url=url,text=val),None)
        with patch.object(scan,'get_url',side_effect=get),patch.dict(scan.REVIEWED_LINKS,{999:links},clear=True),patch.object(scan.catalog_sources,'discover',return_value=EMPTY),patch.object(scan.catalog_sources,'robots_allowed',return_value=allowed),patch.object(scan.catalog_sources,'robots_rate_limited',return_value=rate):
            r=scan.scan_store(SHOP,0)
        return r,calls
    def test_primary_before_root(self):
        r,calls=self.run_scan({CAT:'<h1>Pokémon</h1>',SKU:ld(SKU)})
        self.assertEqual(calls,[CAT,SKU]);self.assertEqual(r['primary_catalogs_loaded'],1);self.assertEqual(r['offers'][0]['price'],699)
    def test_primary_403_no_other_requests(self):
        r,calls=self.run_scan({CAT:'HTTP 403'})
        self.assertEqual(calls,[CAT]);self.assertTrue(r['blocked'])
    def test_primary_404_falls_back_to_root(self):
        r,calls=self.run_scan({CAT:'HTTP 404',BASE:'<h1>Shop</h1>',SKU:ld(SKU)})
        self.assertEqual(calls,[CAT,BASE,SKU]);self.assertTrue(r['offers'])
    def test_primary_respects_robots(self):
        r,calls=self.run_scan({},allowed=False)
        self.assertFalse(calls);self.assertFalse(r['offers']);self.assertGreater(r['reviewed_links_skipped'],0)
    def test_primary_robots_429_stops(self):
        r,calls=self.run_scan({},allowed=False,rate=True);self.assertTrue(r['blocked']);self.assertFalse(calls)
    def test_cross_domain_hint_rejected(self):
        r,calls=self.run_scan({BASE:'<h1>Shop</h1>'},[('primary_category','https://other.example/pokemon')])
        self.assertEqual(calls,[BASE])
    def test_smarty_real_ids_not_manufactured(self):
        base='https://www.smarty.cz/elite-trainer-box-4c14603'
        h='<a href="/Pokemon-Delta-Reign-Elite-Trainer-Box-4p282531">Pokémon Delta Reign Elite Trainer Box</a><a href="/pokemon-elite-trainer-box-4c14603">Pokémon Elite Trainer Box</a><a href="/pokemon-elite-trainer-box">Pokémon Elite Trainer Box</a>'
        soup=scan.BeautifulSoup(h,'html.parser')
        self.assertEqual([u for u,n in scan.get_candidates(soup,base,0)],['https://www.smarty.cz/Pokemon-Delta-Reign-Elite-Trainer-Box-4p282531'])
        self.assertIn('https://www.smarty.cz/pokemon-elite-trainer-box-4c14603',scan.category_pages(soup,base,0))
    def test_cardverse_language_display_not_variant(self):
        base='https://cardverse.cz/kategorie/pokemon'
        sku='/produkty/pokemon-tcg-pitch-black-booster-bundle-1152'
        h=f'<a href="{sku}?lang=en">Pokémon Booster Bundle</a><a href="{sku}?nabidka=x">Pokémon Booster Bundle</a>'
        self.assertEqual([u for u,n in scan.get_candidates(scan.BeautifulSoup(h,'html.parser'),base,0)],['https://cardverse.cz'+sku+'?nabidka=x'])
    def test_bscom_images_not_details(self):
        self.assertFalse(scan.store_adapters.valid_candidate_path('https://www.bscom.cz/images/0/pokemon-booster-box'))
        self.assertTrue(scan.store_adapters.valid_candidate_path('https://www.bscom.cz/pokemon-tcg-box-123_d2661075/'))
    def test_alza_paused_never_http(self):
        import csv
        with open(scan.ROOT/'data/stores.csv',encoding='utf-8-sig',newline='') as f:stores={int(r['id']):r for r in csv.DictReader(f)}
        for id in (4,5):
            with patch.object(scan,'get_url',side_effect=AssertionError('manual source')):r=scan.scan_store(stores[id],0)
            self.assertEqual(r['state'],'manual_source');self.assertEqual(r['http_requests'],0);self.assertIn('AlzaPlus+',r['reason'])
    def test_smarty_branch_stock_not_online(self):
        u='https://www.smarty.cz/Pokemon-Delta-Reign-ETB-4p282531'
        title='Pokémon Elite Trainer Box EN'
        h=f'<div class="detail-top-info"><h1 class="detail-title-desktop">{title}</h1><div class="detail-shortDescription">Dostupný pouze na prodejnách.</div></div><div class="buyBox"><div class="buyBox-link">K vyzvednutí Do 60 min na 1 prodejně</div><div>Skladem celkem &gt; 5 ks</div></div>'+ld(u,title,699,'https://schema.org/InStoreOnly')
        with patch.object(scan,'get_url',return_value=(SimpleNamespace(url=u,text=h),None)):p,e=scan.product_detail(u,'Smarty')
        self.assertIsNone(e);self.assertEqual(p['availability'],'pouze na prodejnách');self.assertEqual(p['branch_status'],'hlášený sklad na prodejně');self.assertFalse(p['eligible']);self.assertFalse(p['stock_verified'])
    def test_smarty_unknown_not_local_stock(self):
        u='https://www.smarty.cz/Pokemon-Delta-Reign-ETB-4p282531'
        title='Pokémon Elite Trainer Box EN'
        h=f'<div class="detail-top-info"><h1 class="detail-title-desktop">{title}</h1><div class="detail-shortDescription">K prodeji pouze na prodejnách.</div></div><div class="buyBox"><div class="buyBox-link">Neznámá dostupnost</div><button>Dostupné na prodejně</button></div>'+ld(u,title,699,'OutOfStock')
        with patch.object(scan,'get_url',return_value=(SimpleNamespace(url=u,text=h),None)):p,e=scan.product_detail(u,'Smarty')
        self.assertIsNone(e);self.assertEqual(p['branch_status'],'dostupnost na prodejně nepotvrzena');self.assertFalse(p['stock_verified']);self.assertFalse(p['eligible'])
    def test_digihry_maintenance_is_not_403(self):
        u='https://www.digihry.sk/'
        h='<title>Digihry.sk – Dočasne mimo prevádzky</title><h1>Pracujeme na obnovení e-shopu</h1>'
        with patch.object(scan,'get_url',return_value=(SimpleNamespace(url=u,text=h),None)) as get,patch.object(scan.catalog_sources,'discover',side_effect=AssertionError('maintenance skips feed')):
            r=scan.scan_store(dict(id=33,name='Digihry',url=u),0)
        self.assertEqual(get.call_count,1);self.assertTrue(r['maintenance']);self.assertFalse(r['blocked']);self.assertIn('údržba',r['reason'])
    def test_ordinary_stock_stays_online(self):
        u='https://www.smarty.cz/Pokemon-Delta-Reign-ETB-4p282531'
        title='Pokémon Elite Trainer Box EN'
        h=f'<div class="detail-top-info"><h1 class="detail-title-desktop">{title}</h1></div><div class="buyBox"><div class="buyBox-link">Skladem</div></div>'+ld(u,title,699,'InStock')
        with patch.object(scan,'get_url',return_value=(SimpleNamespace(url=u,text=h),None)):p,e=scan.product_detail(u,'Smarty')
        self.assertTrue(p['eligible']);self.assertIsNone(p['branch_status'])
if __name__=='__main__':unittest.main()
