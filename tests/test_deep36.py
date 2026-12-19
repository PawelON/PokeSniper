import sys, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import scan
import catalog_sources as cs

BASE='https://shop.example/'
SHOP=dict(id=999,name='Demo',url=BASE)
EMPTY=dict(sources=[],errors=[],requests=0,candidates=[])

def links(start,stop):
    return ''.join(f'<a href="/pokemon-etb-{i}">Pokemon ETB {i}</a>' for i in range(start,stop))

class DeepTests(unittest.TestCase):
    def run_store(self,pages,limit=0,detail=(None,'test'),feed=EMPTY):
        def get(url):
            return SimpleNamespace(url=url,text=pages[url]),None
        with patch.object(scan,'get_url',side_effect=get),patch.object(cs,'discover',return_value=feed),patch.object(scan,'product_detail',return_value=detail):
            return scan.scan_store(SHOP,limit)

    def test_paginated_with_duplicates_and_cycle(self):
        pages={BASE:'<a href="/pokemon/">Pokémon</a>',
               BASE+'pokemon/':links(0,51)+'<a href="?page=2">2</a>',
               BASE+'pokemon/?page=2':links(50,90)+'<link rel="next" href="?cursor=x">',
               BASE+'pokemon/?cursor=x':links(89,101)+'<a href="?page=2">2</a>'}
        r=self.run_store(pages)
        self.assertEqual(r['pages_checked'],4)
        self.assertEqual(r['products_checked'],101)
        self.assertEqual(len(set(x['url'] for x in r['detail_log'])),101)
        self.assertEqual(r['candidates_skipped'],0)

    def test_positive_limit_still_supported(self):
        r=self.run_store({BASE:links(0,85)},37)
        self.assertEqual((r['products_checked'],r['candidates_skipped']),(37,48))

    def test_429_stops_queue(self):
        r=self.run_store({BASE:links(0,85)},detail=(None,'HTTP 429'))
        self.assertEqual((r['products_checked'],r['candidates_skipped']),(1,84))
        self.assertTrue(r['blocked'])

    def test_feed_and_html_union(self):
        candidates=[(BASE+f'pokemon-etb-{i}','Pokemon ETB') for i in range(120)]
        r=self.run_store({BASE:links(10,30)},feed=dict(EMPTY,candidates=candidates))
        self.assertEqual(r['products_checked'],120)

    def test_sitemap_after_10000(self):
        xml='<urlset>'+'<url><loc>https://shop.example/other</loc></url>'*10001+'<url><loc>https://shop.example/pokemon-etb-1</loc></url></urlset>'
        with patch.object(cs,'get_public',return_value=SimpleNamespace(content=xml.encode())):
            self.assertEqual(len(cs.discover(BASE,'unknown',0)['candidates']),1)

    def test_feed_page_three(self):
        def fetch(url,*args):
            if 'sitemap' in url:return None
            products=[{'handle':'pokemon-etb-rare','title':'Pokémon ETB'}] if url.endswith('page=3') else [{}]*250
            return SimpleNamespace(json=lambda:dict(products=products))
        with patch.object(cs,'get_public',side_effect=fetch):
            self.assertEqual(len(cs.discover(BASE,'shopify',0)['candidates']),1)

    def test_pagination_loop_guard(self):
        pages={BASE:'<a href="/pokemon/?page=1">Pokémon</a>'}
        for i in range(1,scan.NAV_PAGE_LIMIT+1):
            pages[BASE+f'pokemon/?page={i}']=f'<a href="?page={i+1}">další</a>'
        r=self.run_store(pages)
        self.assertEqual(r['navigation_pending'],1)
        self.assertEqual(r['pages_checked'],scan.NAV_PAGE_LIMIT+1)
