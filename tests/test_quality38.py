"""Regression cases for issues observed in the deployed 3.7 report."""
import datetime as dt
import gzip
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
import requests

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import scan
import market_history as mh
import catalog_sources as cs
from test_market37 import get_page, report, offer, TITLE, URL

TODAY=dt.date(2026,12,19)
CNB='18.12.2026 #245\nCountry|Currency|Amount|Code|Rate\nEMU|euro|1|EUR|24.50\n'
ECB='''<?xml version="1.0"?><gesmes:Envelope xmlns:gesmes="http://www.gesmes.org/xml/2002-08-01" xmlns="http://www.ecb.int/vocabulary/2002-08-01/eurofxref"><Cube><Cube time="2026-12-18"><Cube currency="USD" rate="1.10"/><Cube currency="CZK" rate="24.50"/></Cube></Cube></gesmes:Envelope>'''
BASE='https://shop.example/'
EMPTY=dict(sources=[],errors=[],requests=0,candidates=[])

def response(text):
    return SimpleNamespace(text=text,raise_for_status=lambda:None)

def scan_pages(pages,shop=None):
    def get(url):
        return SimpleNamespace(url=url,text=pages[url]),None
    with patch.object(scan,'get_url',side_effect=get),patch.object(cs,'discover',return_value=EMPTY),patch.object(scan,'product_detail',return_value=(None,'test')):
        return scan.scan_store(shop or dict(id=999,name='Shop',url=BASE),0)

class Quality38(unittest.TestCase):
    def test_primary_cnb(self):
        with patch.object(requests,'get',return_value=response('\ufeff'+CNB)) as m:
            fx=mh.load_eur(today=TODAY)
        self.assertEqual((fx['rate'],fx['provider'],fx['cached']),(24.5,'ČNB',False))
        self.assertEqual(m.call_count,1)

    def test_fallback_ecb(self):
        with patch.object(requests,'get',side_effect=[requests.Timeout(),response(ECB)]) as m:
            fx=mh.load_eur(today=TODAY)
        self.assertEqual((fx['provider'],fx['rate'],fx['date']),('ECB',24.5,'2026-12-18'))
        self.assertEqual(m.call_count,2)
        self.assertTrue(fx['failures'])

    def test_fx_cache_expires_does_not_refresh_date(self):
        old={'rate':24.5,'date':'2026-12-18','source':mh.ECB_URL}
        with patch.object(requests,'get',side_effect=requests.ConnectionError()):
            fx=mh.load_eur(old,today=TODAY)
            self.assertTrue(fx['cached'])
            self.assertEqual(fx['date'],old['date'])
            self.assertIsNone(mh.load_eur(old,today=dt.date(2026,12,26)))
            self.assertIsNone(mh.load_eur(dict(old,source='unknown'),today=TODAY))
            self.assertIsNone(mh.load_eur(dict(old,rate=float('nan')),today=TODAY))
            self.assertIsNone(mh.load_eur(dict(old,date='2026-12-20'),today=TODAY))

    def test_ecb_rejects_bad_rates(self):
        for xml in (ECB.replace('24.50','999'),ECB.replace('2026-12-18','2026-12-01'),ECB.replace('currency="CZK"','currency="JPY"')):
            with self.assertRaises(ValueError):mh.parse_ecb(xml,TODAY)

    def test_actual_false_positives_japan(self):
        for n in ('Cyber Judge','Wild Force'):
            name=f'Pokémon Scarlet and Violet {n} Booster Box - JAPAN'
            product,_=get_page(name=name,extra='<div id="description">English version</div>')
            self.assertFalse(product['english_verified'])
            self.assertFalse(product['eligible'])
            self.assertEqual(product['language_evidence'],'jiný jazyk nebo rozpor')

    def test_conflicting_title_override_and_real_en(self):
        for suffix in ('JAPAN','KOREA','CHINA','(ja)','KO'):
            product,_=get_page(name=TITLE+' '+suffix,props={'inLanguage':'en-US'})
            self.assertFalse(product['english_verified'],suffix)
        product,_=get_page(name=TITLE,props={'inLanguage':'ja'})
        self.assertFalse(product['english_verified'])
        product,_=get_page(name=TITLE+' EN',extra='<div id="description">Made in Japan. English version.</div>')
        self.assertTrue(product['english_verified'])

    def test_url_explicit_foreign_marker(self):
        page='<h1>Pokémon Booster Box EN</h1><script type="application/ld+json">'+json.dumps({'@type':'Product','name':'Pokémon Booster Box EN','offers':{'price':1700,'priceCurrency':'CZK','availability':'InStock'}})+'</script>'
        url=BASE+'pokemon-booster-box-japan/'
        with patch.object(scan,'get_url',return_value=(SimpleNamespace(url=url,text=page),None)):
            found,_=scan.product_detail(url,'Shop')
        self.assertFalse(found['eligible'])

    def test_gzip_sitemap(self):
        xml=b'<urlset><url><loc>https://shop.example/pokemon-etb-1</loc></url></urlset>'
        with patch.object(cs,'get_public',return_value=SimpleNamespace(content=gzip.compress(xml))):
            found=cs.discover(BASE,'unknown',0)
        self.assertEqual(len(found['candidates']),1)

    def test_reject_gzip_bomb_and_invalid_gzip(self):
        with patch.object(cs,'MAX_SITEMAP_BYTES',1000):
            with self.assertRaises(ValueError):cs.sitemap_xml(gzip.compress(b'x'*10000))
        with patch.object(cs,'get_public',return_value=SimpleNamespace(content=b'\x1f\x8bnot gzip')):
            found=cs.discover(BASE,'unknown',0)
        self.assertFalse(found['candidates'])
        self.assertTrue(found['errors'])

    def test_sitemap_nested_image_not_product(self):
        xml=b'<urlset><url><loc>https://shop.example/pokemon-etb-a</loc><image><loc>https://shop.example/pokemon-etb.jpg</loc></image></url></urlset>'
        with patch.object(cs,'get_public',return_value=SimpleNamespace(content=xml)):
            found=cs.discover(BASE,'unknown',0)
        self.assertEqual(len(found['candidates']),1)

    def test_tracking_dedup_without_losing_variants(self):
        html=''.join(f'<a href="{u}">Pokemon ETB</a>' for u in ['/pokemon-etb?variant=1&utm_source=a','/pokemon-etb?variant=1&utm_source=b','/pokemon-etb?variant=2'])
        found=scan.get_candidates(scan.BeautifulSoup(html,'html.parser'),BASE,0)
        self.assertEqual(len(found),2)
        self.assertNotEqual(scan.url_key(found[0][0]),scan.url_key(found[1][0]))

    def test_navigation_excludes_foreign_game_sort_but_keeps_page(self):
        html='<a href="/sealed?game=mtg&type=etb&page=3">Pokémon ETB</a><a href="/pokemon?sort=price">Pokémon</a><a href="/pokemon?page=2">2</a><a href="/sealed?game=pokemon&type=etb">ETB</a>'
        urls=scan.category_pages(scan.BeautifulSoup(html,'html.parser'),BASE+'pokemon',0)
        self.assertEqual(set(urls),{BASE+'pokemon?page=2',BASE+'sealed?game=pokemon&type=etb'})

    def test_pagination_not_candidate(self):
        soup=scan.BeautifulSoup('<a href="/pokemon-etb?page=2">Pokemon ETB</a>','html.parser')
        self.assertFalse(scan.get_candidates(soup,BASE,0))
        self.assertEqual(scan.category_pages(soup,BASE,0),[BASE+'pokemon-etb?page=2'])

    def test_independent_pagination_and_category_budgets(self):
        pages={BASE:'<a href="/pokemon?page=2">Pokémon</a><a href="/pokemon-category">Pokémon</a>',
               BASE+'pokemon?page=2':'<a href="?page=3">3</a>',
               BASE+'pokemon-category':'<a href="/pokemon-etb-1">Pokemon ETB item</a>'}
        with patch.object(scan,'NAV_PAGE_LIMIT',1):
            result=scan_pages(pages)
        self.assertEqual(result['products_checked'],1)
        self.assertEqual(result['navigation_pending'],1)
        self.assertEqual(result['navigation_backlog'],[{'url':BASE+'pokemon?page=3','rank':1}])

    def test_carry_previous_backlog_same_host_only(self):
        pages={BASE:'<a href="/pokemon">Pokémon</a>',BASE+'pokemon':'',
               BASE+'pokemon?page=3':'<a href="/pokemon-etb-1">Pokemon ETB</a>'}
        shop=dict(id=999,name='Shop',url=BASE,_navigation_backlog=[{'url':'https://elsewhere.example/pokemon','rank':1},{'url':BASE+'pokemon?page=3','rank':1}])
        result=scan_pages(pages,shop)
        self.assertEqual(result['navigation_carried'],1)
        self.assertEqual(result['products_checked'],1)

    def test_scan_history_does_not_invent_old_metrics(self):
        old={'generated_at':'2026-12-18T10:00:00+00:00','counts':{'eligible':4,'candidates_total':100,'detail_checks':90}}
        latest={'generated_at':'2026-12-19T10:00:00+00:00','counts':{'eligible':9,'verified_offers':224,'candidates_total':200,'detail_checks':195}}
        legacy=[{'timestamp':'2026-12-17T10:00:00+00:00','eligible':1}]
        result=scan.extend_scan_history(legacy,old,latest)
        self.assertEqual(len(result),3)
        self.assertNotIn('verified_offers',result[0])
        self.assertEqual(result[1]['detail_coverage_pct'],90)
        self.assertEqual(result[2]['detail_coverage_pct'],97.5)
        self.assertEqual(len(scan.extend_scan_history(result,old,latest)),3)

    def test_fx_only_threshold_change_not_seller_discount(self):
        a=report(18,[offer(native_price=73,native_currency='EUR',price=1825,eligible=False)])
        state,_=mh.update({},a)
        b=report(19,[offer(native_price=73,native_currency='EUR',price=1752,eligible=True)])
        _,alerts=mh.update(state,b)
        self.assertEqual(b['changes'][0]['changes'],['nově v limitu (kurz EUR)'])
        self.assertEqual(scan.event_counts(b['changes'])['discounts'],0)

    def test_event_disaggregated(self):
        self.assertEqual(scan.event_counts([{'changes':['restock','zlevnění']},{'changes':['nově nalezeno']}]),{'new_findings':1,'discounts':1,'restocks':1,'preorder_arrivals':0})

if __name__=='__main__':unittest.main()
