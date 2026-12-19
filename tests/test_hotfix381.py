"""Regression tests for the actual 3.8 failures; all requests are fake."""
import copy
import datetime as dt
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch,Mock
from types import SimpleNamespace
import requests

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
import scan
import crawl_guard as cg
import reliability as rl
import catalog_sources as cs
from test_market37 import get_page, offer

BASE='https://shop.example/'
TARGET=BASE+'pokemon-etb'
TS1='2026-12-19T19:06:03+00:00'
TS2='2026-12-19T19:51:03+00:00'
TS3='2026-12-20T08:00:00+00:00'
EMPTY={'sources':[],'errors':[],'requests':0,'candidates':[]}

def make_shop(name='Shop',state='partial_products',blocked=False,logs=()):
    return {'store':name,'id':999,'site':BASE,'state':state,'blocked':blocked,'detail_log':list(logs),'page_errors':['HTTP 403 (blokace / limit)'] if blocked else []}

def make_report(ts,offers=(),shops=None,counts=None):
    return {'generated_at':ts,'offers':list(offers),'stores':shops if shops is not None else [make_shop()],'counts':counts or {'pages_loaded':1,'blocked_stores':0,'missing_url':0}}

def old_offer(**kw):
    d=offer(url=TARGET,store='Shop')
    d.update(kw)
    return d

class GuardTests(unittest.TestCase):
    def test_actual_ofs_cart_link_rejected_everywhere(self):
        target='https://ofscards.com/page/2/?swoof=1&product_cat=pokemon-karty&add-to-cart=29222'
        self.assertIn('akční URL',cg.reject_reason(target))
        soup=scan.BeautifulSoup(f'<a href="{target}">Pokemon ETB</a>','html.parser')
        self.assertEqual(scan.category_pages(soup,'https://ofscards.com/',0),[])
        self.assertEqual(scan.get_candidates(soup,'https://ofscards.com/',0),[])

    def test_mutation_params_encoded_bracketed_and_secondary(self):
        for suffix in ('?x=1&ADD_TO_CART=12','?x=1;add-to-cart=22','?%61dd-to-cart=1',
                       '?add-to-cart%5B%5D=1','?x=1&wc-ajax=add_to_cart',
                       '?action=checkout','?action%5Btype%5D=cart','?x=1&remove_item=abc',
                       '/cart/','/checkout/','/kosik/','/my-account/'):
            self.assertIsNotNone(cg.reject_reason(TARGET+suffix),suffix)
        for suffix in ('?page=2','?variant=17','?cursor=abc%3D%3D','?filter=etb&page=3'):
            self.assertIsNone(cg.reject_reason(TARGET+suffix),suffix)

    def test_wiky_nested_pagination_and_duplicate_page_rejected(self):
        base='https://www.wikyhracky.cz/karetni-hry'
        for suffix in ('?page=1?page=2?page=2','?page=1%3Fpage=2','?page=0&page=2','?page=abc'):
            self.assertIsNotNone(cg.reject_reason(base+suffix))
        self.assertIsNone(cg.reject_reason(base+'?page=2'))
        self.assertIsNone(cg.reject_reason(base+'?cursor=x'))

    def test_explicit_other_tcg(self):
        mtg='https://www.vesely-drak.cz/produkty/booster-box/18852-magic-the-gathering-reality-fracture-play-booster-box/'
        self.assertEqual(cg.reject_reason(mtg),'mimo Pokémon TCG')
        self.assertIsNone(cg.reject_reason(BASE+'pokemon-booster-box'))
        soup=scan.BeautifulSoup(f'<a href="{mtg}">Magic The Gathering Booster Box</a>','html.parser')
        self.assertFalse(scan.category_pages(soup,'https://www.vesely-drak.cz/',0))

    def test_bad_href_does_not_crash_valid_candidates(self):
        soup=scan.BeautifulSoup('<a href="http://[">Pokemon ETB</a><a href="/pokemon-etb">Pokemon ETB</a>','html.parser')
        self.assertEqual(scan.get_candidates(soup,BASE,0),[(TARGET,'Pokemon ETB')])

    def test_initial_request_guard_never_calls_client(self):
        c=Mock()
        with self.assertRaises(cg.UnsafeURL):cg.public_get(c,TARGET+'?x=1&add-to-cart=1',headers={},timeout=1)
        c.get.assert_not_called()

    def test_redirect_to_action_never_requested(self):
        c=Mock()
        c.get.return_value=SimpleNamespace(status_code=302,headers={'Location':'/pokemon-etb?x=1&add-to-cart=12'})
        with patch.object(cg,'pace'):
            with self.assertRaises(cg.UnsafeURL):cg.public_get(c,TARGET,headers={},timeout=1)
        self.assertEqual(c.get.call_count,1)
        self.assertFalse(c.get.call_args.kwargs['allow_redirects'])

    def test_redirect_external_or_downgrade_never_requested(self):
        for dest in ('https://elsewhere.example/pokemon','http://shop.example/pokemon'):
            c=Mock()
            c.get.return_value=SimpleNamespace(status_code=302,headers={'Location':dest})
            with patch.object(cg,'pace'):
                with self.assertRaises(cg.UnsafeURL):cg.public_get(c,TARGET,headers={},timeout=1)
            self.assertEqual(c.get.call_count,1)

    def test_valid_same_host_redirect_and_robots_validation(self):
        c=Mock()
        ok=SimpleNamespace(status_code=200,url=BASE+'pokemon-etb/')
        c.get.side_effect=[SimpleNamespace(status_code=301,headers={'Location':'/pokemon-etb/'}),ok]
        with patch.object(cg,'pace'):
            self.assertIs(cg.public_get(c,TARGET,headers={},timeout=1),ok)
        self.assertEqual(c.get.call_count,2)
        c=Mock()
        c.get.return_value=SimpleNamespace(status_code=302,headers={'Location':'/pokemon-etb/'})
        with patch.object(cg,'pace'):
            with self.assertRaises(cg.UnsafeURL):cg.public_get(c,TARGET,headers={},timeout=1,allowed=lambda u:u==TARGET)
        self.assertEqual(c.get.call_count,1)

    def test_feed_and_backlog_and_rel_next_guard(self):
        html='<a href="/pokemon-category">Pokémon</a><a href="/pokemon-etb">Pokémon ETB</a>'
        more='<a rel="next" href="?page=2?page=3">Další</a><a href="?x=1&add-to-cart=11">Pokémon ETB</a>'
        pages={BASE:html,BASE+'pokemon-category':more}
        shop=dict(id=999,name='Shop',url=BASE,_navigation_backlog=[{'url':BASE+'pokemon?page=1?page=2','rank':1},{'url':BASE+'cart','rank':2}])
        def fake(u):return SimpleNamespace(url=u,text=pages[u]),None
        feed=dict(EMPTY,candidates=[(TARGET+'?x=1&add-to-cart=1','Pokémon ETB'),(TARGET,'Pokémon ETB')])
        with patch.object(scan,'get_url',side_effect=fake) as get,patch.object(cs,'discover',return_value=feed),patch.object(scan,'product_detail',return_value=(None,'test')) as detail:
            r=scan.scan_store(shop,0)
        self.assertEqual(get.call_count,2)
        self.assertEqual(detail.call_count,1)
        self.assertEqual(r['products_checked'],1)

    def test_403_and_429_are_not_retried(self):
        for status in (403,429):
            fake=SimpleNamespace(status_code=status,headers={},url=TARGET)
            with patch.object(cg,'public_get',return_value=fake) as call:
                self.assertTrue(scan.blocked(scan.get_url(TARGET)[1]))
            self.assertEqual(call.call_count,1)

    def test_graded_single_card_not_sealed_collection(self):
        name='Graded Card 2026 Pokémon Mega Evolution Black Star Promos 30th Celebration Ultra-Premium Collection Night #109 Pikachu ex PSA 10 (cert. 182113609)'
        self.assertIsNone(scan.category(name))
        self.assertEqual(get_page(name=name)[1],'příslušenství / jednotlivá karta')
        self.assertEqual(scan.category('Pokémon TCG Greninja ex Ultra-Premium Collection EN'),'premium')

class ReliabilityTests(unittest.TestCase):
    def test_blocked_preserves_last_known_only(self):
        before=make_report(TS1,[old_offer()])
        after=make_report(TS2,[],[make_shop(state='unavailable',blocked=True)])
        archive,stale=rl.retain(before,after,{},scan.historical_offer_valid)
        self.assertEqual(len(stale),1)
        self.assertEqual(stale[0]['last_seen'],TS1)
        self.assertTrue(stale[0]['stale'])
        self.assertNotIn('eligible',stale[0])
        self.assertEqual(after['offers'],[])
        self.assertEqual(archive,stale)

    def test_repeated_outages_keep_original_date(self):
        before=make_report(TS1,[old_offer()])
        blocked=make_report(TS2,[],[make_shop(state='unavailable',blocked=True)])
        blocked['last_known_offers'],_=rl.retain(before,blocked,{},scan.historical_offer_valid)
        next_report=make_report(TS3,[],[make_shop(state='unavailable',blocked=True)])
        _,stale=rl.retain(blocked,next_report,{},scan.historical_offer_valid)
        self.assertEqual(stale[0]['last_seen'],TS1)

    def test_recovered_offer_is_current_not_duplicate(self):
        before=make_report(TS1,[old_offer()])
        after=make_report(TS2,[old_offer(price=1650,url=TARGET+'?utm_source=new')])
        archive,stale=rl.retain(before,after,{},scan.historical_offer_valid)
        self.assertFalse(stale)
        self.assertEqual(len(archive),1)
        self.assertEqual(archive[0]['last_seen'],TS2)
        self.assertEqual(archive[0]['price'],1650)

    def test_current_sold_out_or_over_limit_supersedes(self):
        for o in (old_offer(eligible=False,availability='vyprodáno',stock_verified=False),
                  old_offer(eligible=False,price=2200),
                  old_offer(eligible=False,english_verified=False,language_evidence='jiný jazyk nebo rozpor')):
            archive,stale=rl.retain(make_report(TS1,[old_offer()]),make_report(TS2,[o]),{},scan.historical_offer_valid)
            self.assertFalse(archive)
            self.assertFalse(stale)

    def test_ambiguous_current_detail_stays_historical(self):
        for o in (old_offer(eligible=False,price=None),
                  old_offer(eligible=False,english_verified=False,language_evidence='chybí EN'),
                  old_offer(eligible=False,stock_verified=False,availability='nepotvrzená dostupnost')):
            archive,stale=rl.retain(make_report(TS1,[old_offer()]),make_report(TS2,[o]),{},scan.historical_offer_valid)
            self.assertEqual(len(stale),1)
            self.assertEqual(stale[0]['last_seen'],TS1)

    def test_404_supersedes_but_403_does_not(self):
        before=make_report(TS1,[old_offer()])
        for reason,total in [('HTTP 404',0),('HTTP 403 (blokace / limit)',1),('ReadTimeout',1)]:
            now=make_report(TS2,[],[make_shop(logs=[{'url':TARGET,'reason':reason}])])
            archive,_=rl.retain(before,now,{},scan.historical_offer_valid)
            self.assertEqual(len(archive),total)

    def test_expiration_never_resurrect_seed_after_initialization(self):
        before=make_report(TS1,[old_offer()])
        archived,_=rl.retain({},before,{},scan.historical_offer_valid)
        seed={'last_known_offers':archived}
        initialized=make_report(TS2,[]);initialized['last_known_offers']=[]
        archive,_=rl.retain(initialized,make_report(TS3,[]),seed,scan.historical_offer_valid)
        self.assertFalse(archive)
        end=make_report('2026-12-28T19:00:00+00:00',[],[make_shop(state='unavailable')])
        archive,_=rl.retain(before,end,{},scan.historical_offer_valid)
        self.assertFalse(archive)

    def test_variants_not_collapsed(self):
        before=make_report(TS1,[old_offer(url=TARGET+'?variant=1'),old_offer(url=TARGET+'?variant=2')])
        after=make_report(TS2,[old_offer(url=TARGET+'?variant=1')])
        archive,stale=rl.retain(before,after,{},scan.historical_offer_valid)
        self.assertEqual(len(archive),2)
        self.assertEqual(stale[0]['url'],TARGET+'?variant=2')

    def test_foreign_and_graded_not_bootstrapped(self):
        before=make_report(TS1,[old_offer(title='Pokémon Booster Box JAPAN',category='booster_box'),old_offer(title='Graded Card Pokémon Ultra Premium Collection PSA 10',category='premium')])
        now=make_report(TS2,[])
        archive,_=rl.retain(before,now,{},scan.historical_offer_valid)
        self.assertFalse(archive)

    def test_real_degraded_threshold_and_recovery(self):
        shops=[dict(make_shop(str(i),state='unavailable' if i<91 else 'partial_products',blocked=i<88),id=i) for i in range(172)]
        current=make_report(TS2,[],shops,{'pages_loaded':78,'blocked_stores':91,'missing_url':3})
        bad=rl.scan_health({'counts':{'pages_loaded':154}},current,{})
        self.assertEqual(bad['status'],'degraded')
        self.assertEqual(bad['reference_pages_loaded'],154)
        self.assertEqual(bad['unavailable'],91)
        current['scan_health']=bad
        good=make_report(TS3,[],shops,{'pages_loaded':153,'blocked_stores':5,'missing_url':3})
        self.assertEqual(rl.scan_health(current,good,{})['status'],'normal')

    def test_seed_provenance_exact_six_lost_deals(self):
        seed=scan.load_recovery(ROOT)
        self.assertEqual(seed['reference_pages_loaded'],154)
        self.assertEqual(sum(o['kind']=='deal' and o['stale'] for o in seed['last_known_offers']),6)
        self.assertTrue(all('JAPAN' not in o['title'] for o in seed['last_known_offers']))

    def test_dashboard_panels_present_without_merging_offers(self):
        page=scan.dashboard(make_report(TS2,[]),[])
        for marker in ('Omezené pokrytí tohoto skenu','Poslední známé nabídky (neověřeno nyní)','stale-offers','Nepřístupné skeneru'):
            self.assertIn(marker,page)

if __name__=='__main__':unittest.main()
