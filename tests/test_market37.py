import copy, datetime as dt, json, sys, unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import scan
import market_history as mh
import catalog_sources as cs

URL='https://shop.example/pokemon-etb'
TITLE='Pokémon Delta Reign ETB'
P={'price':'1699','priceCurrency':'CZK','availability':'https://schema.org/InStock'}
FX={'rate':25.0,'date':'2026-12-18','source':mh.CNB_URL}
def get_page(extra='',name=TITLE,offer=None,props=None,h1=None):
    product={'@type':'Product','name':name,'offers':offer or P}
    if props:product.update(props)
    page='<h1>'+ (h1 or name) +'</h1><script type="application/ld+json">'+json.dumps(product)+'</script>'+extra
    with patch.object(scan,'get_url',return_value=(SimpleNamespace(url=URL,text=page),None)):
        return scan.product_detail(URL,'Shop')

def offer(**kw):
    d=dict(store='Shop',title=TITLE,url=URL,category='etb',price=1600,stock_verified=True,english_verified=True,eligible=True,availability='skladem',value_review_needed=False)
    d.update(kw);return d

def report(day,offers):
    return {'generated_at':f'2026-12-{day:02d}T12:00:00+00:00','offers':offers}

class MarketTests(unittest.TestCase):
    def test_bad_products(self):
        for name in ['Pokémon TCG Ditto Premium Collection (Rámeček)','Zarude MEP 088 Sealed – Mega Evolution Promos – Pokémon TCG Pitch Black ETB','Pokémon ETB promo karta','Pokémon Booster Box empty']:
            self.assertIsNone(scan.category(name))
        self.assertEqual(scan.category('Pokémon 151 Elite Trainer Box EN'),'special_etb')
        self.assertIsNone(get_page(name=TITLE,h1='Pokémon ETB Rámeček')[0])

    def test_lang_description(self):
        self.assertTrue(get_page(extra='<div id="description">Karty sú v anglickom jazyku.</div>')[0]['eligible'])
        self.assertTrue(get_page(props={'inLanguage':'en-GB'})[0]['eligible'])
        self.assertTrue(get_page(extra='<div class="p-detail-description">Anglická verzia produktu. Japonsko je populárne.</div>')[0]['eligible'])
        self.assertFalse(get_page(extra='<footer>English version</footer>')[0]['eligible'])
        self.assertFalse(get_page(name=TITLE+' EN',extra='<div id="description">Jazyk: JP</div>')[0]['eligible'])
        self.assertFalse(get_page(extra='<table><tr><td>Jazyk kariet</td><td>EN / DE</td></tr></table>')[0]['eligible'])
        self.assertTrue(scan.manual_candidate(get_page()[0]))

    def test_eur(self):
        with patch.object(scan,'FX',FX):
            o,e=get_page(name=TITLE+' EN',offer=dict(P,price='66,99',priceCurrency='EUR'))
            self.assertIsNone(e)
            self.assertEqual(o['price'],1674.75)
            self.assertEqual(o['native_price'],66.99)
            self.assertTrue(o['eligible'])
            self.assertEqual(o['native_currency'],'EUR')
        with patch.object(scan,'FX',None):
            self.assertEqual(get_page(offer=dict(P,price='66,99',priceCurrency='EUR'))[1],'chybí kurz EUR')

    def test_price_stock(self):
        self.assertEqual(scan.price_from_value('1.699 Kč'),1699)
        self.assertEqual(scan.price_from_value('1,699.50 CZK'),1699.5)
        with patch.object(scan,'FX',FX):
            p='<div class="p-detail-inner"><span class="price-final-holder">66,99 €</span><span class="availability-label">Skladom: 2 ks</span></div>'
            self.assertTrue(get_page(name=TITLE+' EN',offer={'priceCurrency':'EUR'},extra=p)[0]['eligible'])
        self.assertFalse(get_page(name=TITLE+' EN',offer=dict(P,availability='vypredané'))[0]['stock_verified'])

    def test_single_variant_only(self):
        self.assertTrue(get_page(name=TITLE+' EN',extra='<select name="id"><option value="1">English</option></select>')[0]['eligible'])
        self.assertFalse(get_page(name=TITLE+' EN',extra='<select name="id"><option value="1">Japanese</option></select>')[0]['eligible'])
        self.assertIsNone(get_page(name=TITLE+' EN',extra='<select name="id"><option value="1">EN</option><option value="2">JP</option></select>')[0])

    def test_cnb(self):
        doc='18.12.2026 #245\nCountry|Currency|Amount|Code|Rate\nEMU|euro|1|EUR|25.123\n'
        self.assertEqual(mh.parse_eur(doc,dt.date(2026,12,19))['rate'],25.123)
        with self.assertRaises(ValueError):mh.parse_eur(doc,dt.date(2026,12,31))
        with self.assertRaises(ValueError):mh.parse_eur(doc,dt.date(2026,12,17))

    def test_api_403_vs_429(self):
        for rate in (False,True):
            base='https://shop.example/'
            page='<a href="/pokemon-etb">Pokémon ETB</a>'
            f=dict(candidates=[],errors=['API HTTP 429' if rate else 'API HTTP 403'],requests=1,sources=[],blocked=True,rate_limited=rate)
            with patch.object(scan,'get_url',return_value=(SimpleNamespace(url=base,text=page),None)),patch.object(cs,'discover',return_value=f),patch.object(scan,'product_detail',return_value=(None,'test')):
                r=scan.scan_store(dict(id=999,name='Shop',url=base),0)
            # Today’s HTML candidates are checked before feed discovery; no requests after HTTP 429.
            self.assertEqual(r['products_checked'],1)
            self.assertTrue(r['feed_blocked'])
            self.assertEqual(r['blocked'],rate)

    def test_history_baseline_price_and_restock(self):
        old=report(18,[offer(price=1900,eligible=False,stock_verified=False,availability='vyprodáno')])
        new=report(19,[offer()])
        state,alerts=mh.update({},new,old)
        self.assertEqual(new['changes'][0]['changes'],['restock','zlevnění'])
        self.assertEqual(len(alerts),1)
        self.assertEqual(len(new['offers'][0]['price_history']),2)
        again=report(20,[offer()])
        state,alerts=mh.update(state,again)
        self.assertFalse(alerts)
        self.assertFalse(again['changes'])
        state,alerts=mh.update(state,report(21,[]))
        last=report(22,[offer()])
        state,alerts=mh.update(state,last)
        self.assertFalse(alerts)
        self.assertFalse(last['changes'])

    def test_history_native_fx_not_price_cut(self):
        a=report(18,[offer(native_price=65,native_currency='EUR',price=1625)])
        state,_=mh.update({},a)
        b=report(19,[offer(native_price=65,native_currency='EUR',price=1600)])
        _,alerts=mh.update(state,b)
        self.assertFalse(alerts)
        self.assertFalse(b['changes'])

    def test_history_unknown_and_product_identity(self):
        state,_=mh.update({},report(18,[offer()]))
        state,_=mh.update(state,report(19,[offer(stock_verified=False,availability='nepotvrzená dostupnost',eligible=False)]))
        b=report(20,[offer(title=TITLE+' different')])
        state,alerts=mh.update(state,b)
        self.assertEqual(b['changes'][0]['changes'],['nově nalezeno'])
        self.assertEqual(len(state['products']),2)

    def test_history_manual_not_alerted(self):
        state,alerts=mh.update({},report(19,[offer(english_verified=False,eligible=False)]))
        self.assertFalse(alerts)
        self.assertFalse(state['products'])

    def test_dashboard_new_panels(self):
        page=scan.dashboard(report(19,[]),[])
        for marker in ('Kandidáti k ručnímu ověření','Historie cen','Co se změnilo','previous_counts','variant-summary'):
            self.assertIn(marker,page)

    def test_collection_navigation_not_product(self):
        soup=scan.BeautifulSoup('<a href="/collections/pokemon-etb">Pokemon ETB</a><a href="/collections/pokemon-etb/products/pokemon-etb-item">Pokemon ETB item</a>','html.parser')
        self.assertEqual(len(scan.get_candidates(soup,'https://shop.example/',0)),1)
        self.assertTrue(any('/collections/pokemon-etb' in x for x in scan.category_pages(soup,'https://shop.example/',0)))
