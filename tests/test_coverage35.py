import csv, json, sys, unittest, tempfile, contextlib, io
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
import scan
URL='https://shop.example/pokemon-etb'
TITLE='<h1>Pokémon Delta Reign ETB</h1>'
OFFER=dict(price='1699',priceCurrency='CZK',availability='https://schema.org/InStock')
PARAM='<table><tr><th>Jazyk karet:</th><td>Angličtina</td></tr></table>'

def ld(offer=OFFER,name='Pokémon Delta Reign ETB'):
    return '<script type="application/ld+json">'+json.dumps({'@type':'Product','name':name,'offers':offer})+'</script>'

def read(page):
    with patch.object(scan,'get_url',return_value=(SimpleNamespace(text=TITLE+page,url=URL),None)):
        return scan.product_detail(URL,'Test')

class Coverage(unittest.TestCase):
    def test_parameter(self):
        self.assertTrue(read(ld()+PARAM)[0]['eligible'])
    def test_unknown(self):
        self.assertEqual(scan.outcome(read(ld())[0]),'chybí EN')
    def test_foreign(self):
        self.assertFalse(read(ld(name='Pokemon ETB JP')+PARAM)[0]['eligible'])
    def test_aggregate(self):
        self.assertIsNone(read(ld([OFFER,OFFER])+PARAM)[0])
    def test_other_currency(self):
        self.assertEqual(read(ld(dict(OFFER,priceCurrency='EUR'))+PARAM)[1],'chybí kurz EUR')
    def test_og_fallback(self):
        og=''.join(f'<meta property="{k}" content="{v}">' for k,v in [('og:type','product'),('product:price:amount','1699'),('product:price:currency','CZK'),('product:availability','in stock')])
        self.assertTrue(read(ld({})+PARAM+og)[0]['eligible'])
        self.assertIsNone(read(ld(dict(OFFER,availability='OutOfStock'))+PARAM+og)[0])
    def test_micro(self):
        page='<div itemtype="https://schema.org/Product"><div itemtype="https://schema.org/Offer">'+''.join(f'<meta itemprop="{k}" content="{v}">' for k,v in OFFER.items())+'</div></div>'
        self.assertTrue(read(PARAM+page)[0]['eligible'])
    def test_html(self):
        for css,price,stock in [('p-detail-inner','price-final-holder','availability-label'),('summary entry-summary','price','stock'),('product__info-container','price-item--regular','product__inventory')]:
            amount='<span class="woocommerce-Price-amount">1 699 Kč</span>' if price=='price' else '1 699 Kč'
            page=f'<div class="{css}"><div class="{price}">{amount}</div><span class="{stock}">Skladem</span></div>'
            self.assertTrue(read(PARAM+page)[0]['eligible'])
            self.assertFalse(read(PARAM+page.replace('Skladem','Není skladem'))[0]['eligible'])
    def test_partial_sources(self):
        page='<div class="p-detail-inner"><span class="price-final-holder">1 699 Kč</span></div>'
        self.assertFalse(read(page+ld(dict(OFFER,price=''))+PARAM)[0]['eligible'])
    def test_variants(self):
        self.assertIsNone(read(ld()+PARAM+'<variant-selects></variant-selects>')[0])
    def test_categories(self):
        self.assertIsNone(scan.category('Pokémon Half Booster Box 18 packs'))
        self.assertEqual(scan.category('Pokémon Booster Display'),'booster_box')
    def test_backoff(self):
        scan.local.retries=0
        with patch.object(scan.time,'sleep'),patch.object(scan,'_get_once',side_effect=[(None,'HTTP 503'),('ok',None),(None,'HTTP 403 (blokace / limit)')]) as m:
            self.assertEqual(scan.get_url(URL)[0],'ok')
            self.assertIsNone(scan.get_url(URL)[0])
            self.assertEqual(m.call_count,3)
        self.assertEqual(scan.adapt(8,8,3),6)
        self.assertEqual(scan.adapt(6,8,0),7)
    def test_full_simulated(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            (root/'data').mkdir()
            (root/'data/stores.csv').write_bytes((ROOT/'data/stores.csv').read_bytes())
            with patch.object(scan.market_history,'load_eur',return_value=None),patch.object(scan,'ROOT',root),patch.object(scan,'get_url',return_value=(None,'HTTP 403 (blokace / limit)')),patch.object(scan.catalog_sources,'robots_allowed',return_value=True),patch.object(scan.release_watch,'watch',return_value={}),patch.object(scan,'notify_discord'),patch.object(sys,'argv',['scan']),contextlib.redirect_stdout(io.StringIO()):
                scan.main()
            r=json.loads((root/'docs/report.json').read_text())
            self.assertEqual([x['id'] for x in r['stores']],list(range(1,173)))
            self.assertEqual(r['counts']['blocked_stores']+r['counts']['missing_url']+r['counts']['duplicate_stores']+r['counts']['manual_sources'],172)
            self.assertEqual(r['counts']['duplicate_stores'],1)
            self.assertEqual(r['counts']['manual_sources'],7)
            self.assertEqual(r['counts']['automatic_stores'],164)
            self.assertEqual(r['counts']['missing_url'],0)
            self.assertEqual(r['counts']['eligible'],0)
            self.assertIn('detail_log',(root/'docs/index.html').read_text())
    def test_partial_with_log(self):
        def fake(url):
            page=TITLE+PARAM+ld() if url==URL else '<a href="/pokemon-etb">Pokemon ETB</a>'
            return SimpleNamespace(text=page,url=url),None
        empty=dict(sources=[],candidates=[],requests=0,errors=[])
        with patch.object(scan,'get_url',side_effect=fake),patch.object(scan.catalog_sources,'discover',return_value=empty):
            r=scan.scan_store(dict(id=999,name='test',url='https://shop.example/'),12)
        self.assertEqual(r['detail_log'],[dict(url=URL,reason='v limitu')])
        self.assertEqual(r['products_checked'],1)
        self.assertTrue(r['offers'][0]['eligible'])
    def test_skip_case(self):
        self.assertIsNone(scan.category('Pokémon Center Elite Trainer Box case'))
        self.assertIsNone(scan.category('Pokémon Booster Bundle Display'))
