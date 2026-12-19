import sys,unittest,csv,json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from bs4 import BeautifulSoup,SoupStrainer
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import scan
import catalog_sources as cs
import crawl_guard
import reliability

BASE='https://shop.example/'
SHOP=dict(id=999,name='Demo',url=BASE)
TARGET=BASE+'special-pokemon-etb'
EMPTY=dict(sources=[],errors=[],requests=0,candidates=[])
PRODUCT={'@type':'Product','name':'Pokémon Delta Reign Elite Trainer Box EN','url':TARGET,'offers':{'price':'1700','priceCurrency':'CZK','availability':'https://schema.org/InStock'}}
DETAIL='<h1>Pokémon Delta Reign Elite Trainer Box EN</h1><script type="application/ld+json">'+json.dumps(PRODUCT)+'</script>'

def response(url,text):return SimpleNamespace(url=url,text=text)

class SpeedTests(unittest.TestCase):
 def test_loaded_detail_is_reused_and_price_rechecked_every_scan(self):
  # The root references a product as navigation (not a recognized candidate yet).
  pages={BASE:'<a href="'+TARGET+'">Pokémon</a>',TARGET:DETAIL}
  # /special-pokemon-etb itself matches slug; supply it explicitly as an entrypoint.
  for price,eligible in [(1700,True),(2200,False)]:
   with patch.dict(scan.ENTRYPOINTS,{999:TARGET},clear=True),patch.object(scan,'get_url',side_effect=lambda u:(response(u,pages[u].replace('1700',str(price))),None)) as get,patch.object(cs,'discover',return_value=EMPTY):
    r=scan.scan_store(SHOP,0)
   self.assertEqual(get.call_count,2)
   self.assertEqual(r['reused_product_pages'],1)
   self.assertEqual(r['products_checked'],1)
   self.assertEqual(r['offers'][0]['price'],price)
   self.assertEqual(r['offers'][0]['eligible'],eligible)
  self.assertFalse(hasattr(scan.local,'fresh_pages'))

 def test_fresh_cache_exact_variants_and_eviction(self):
  cache=scan.FreshPages(max_bytes=32)
  first=response(TARGET+'?variant=1','abcd')
  cache.remember(TARGET+'?variant=1',first)
  self.assertIs(cache.get(TARGET+'?variant=1'),first)
  self.assertIsNone(cache.get(TARGET+'?variant=2'))
  cache.remember(TARGET+'?variant=2',response(TARGET+'?variant=2','abcdefgh'))
  self.assertIsNone(cache.get(TARGET+'?variant=1'))
  self.assertLessEqual(cache.bytes,cache.limit)

 def test_feed_first_avoids_irrelevant_sku_crawls_without_losing_categories(self):
  singles=[BASE+f'pokemon-card-{i}' for i in range(40)]
  html='<script src="https://cdn.shopify.com/theme.js"></script>'+''.join(f'<a href="{u}">Pokémon kartička</a>' for u in singles)+'<a href="/pokemon/">Pokémon</a>'
  more=BASE+'pokemon/new-etb'
  pages={BASE:html,BASE+'pokemon/':f'<a href="{more}">Pokémon ETB EN</a>',TARGET:DETAIL,more:DETAIL.replace(TARGET,more)}
  feed=dict(EMPTY,candidates=[(TARGET,PRODUCT['name'])],product_urls=[TARGET]+singles)
  with patch.object(scan,'get_url',side_effect=lambda u:(response(u,pages[u]),None)) as get,patch.object(cs,'discover',return_value=feed):
   r=scan.scan_store(SHOP,0)
  self.assertEqual(r['products_checked'],2)
  self.assertEqual(len(r['offers']),2)
  self.assertEqual(r['navigation_product_skips'],40)
  self.assertEqual(r['navigation_pending'],0)
  self.assertEqual(get.call_count,4)

 def test_product_metadata_avoids_singles_but_keeps_paginated_category(self):
  single=BASE+'pokemon-single-1'
  structured={'@type':'Product','name':'Pokémon single card','url':single,'sku':'1'}
  pages={BASE:'<script type="application/ld+json">'+json.dumps(structured)+'</script><a href="'+single+'">Pokémon</a><a href="/pokemon/pg-2">Pokémon</a>',BASE+'pokemon/pg-2':f'<a href="{TARGET}">Pokémon ETB EN</a>',TARGET:DETAIL}
  with patch.object(scan,'get_url',side_effect=lambda u:(response(u,pages[u]),None)) as get,patch.object(cs,'discover',return_value=EMPTY):
   r=scan.scan_store(SHOP,0)
  self.assertEqual(r['navigation_product_skips'],1)
  self.assertEqual(r['products_checked'],1)
  self.assertEqual(r['navigation_budget_used']['page'],1)
  self.assertEqual(get.call_count,3)

 def test_shoptet_product_cards_not_navigation(self):
  html='<script src="https://cdn.myshoptet.com/shoptet.js"></script>'
  for i in range(40):
   html+=f'<div data-micro="product" data-micro-identifier="{i}"><a data-micro="url" href="/pokemon-karta-{i}/"><span data-micro="name">Pokémon kartička</span></a></div>'
  html+=f'<div data-micro="product" data-micro-identifier="99"><a data-micro="url" href="{TARGET}"><span data-micro="name">Pokémon ETB EN</span></a></div><a href="/pokemon/">Pokémon</a>'
  pages={BASE:html,BASE+'pokemon/':'<h1>Pokémon</h1>',TARGET:DETAIL}
  with patch.object(scan,'get_url',side_effect=lambda u:(response(u,pages[u]),None)) as get,patch.object(cs,'discover',return_value=EMPTY):
   r=scan.scan_store(SHOP,0)
  self.assertEqual(r['platform'],'shoptet');self.assertEqual(r['navigation_product_skips'],40)
  self.assertEqual(r['products_checked'],1);self.assertEqual(len(r['offers']),1)
  self.assertEqual(get.call_count,3)

 def test_429_feed_stops_before_navigation(self):
  pages={BASE:'<script src="https://cdn.shopify.com/theme.js"></script><a href="/pokemon/">Pokémon</a>'}
  with patch.object(scan,'get_url',side_effect=lambda u:(response(u,pages[u]),None)) as get,patch.object(cs,'discover',return_value=dict(EMPTY,blocked=True,rate_limited=True)):
   r=scan.scan_store(SHOP,0)
  self.assertTrue(r['blocked']);self.assertEqual(get.call_count,1)
  self.assertEqual(r['navigation_pending'],1)

 def test_sitemap_does_not_claim_category_is_product(self):
  xml=f'<urlset><url><loc>{BASE}pokemon-etb</loc></url></urlset>'
  with patch.object(cs,'get_public',return_value=SimpleNamespace(content=xml.encode())):
   r=cs.discover(BASE,'unknown',0)
  self.assertEqual(len(r['candidates']),1)
  self.assertEqual(r['product_urls'],[])

 def test_api_records_product_urls_without_adding_unsupported_candidates(self):
  records=[{'handle':'pokemon-single','title':'Pokémon single'},{'handle':'pokemon-etb','title':'Pokémon ETB EN'}]
  def get(url,*args):return SimpleNamespace(json=lambda:{'products':records}) if 'products.json' in url else None
  with patch.object(cs,'get_public',side_effect=get):r=cs.discover(BASE,'shopify',0)
  self.assertEqual(len(r['candidates']),1)
  self.assertEqual(set(r['product_urls']),{BASE+'products/pokemon-single',BASE+'products/pokemon-etb'})

 def test_same_store_feed_session_and_http_counter(self):
  client=SimpleNamespace(get=lambda url,**kwargs: SimpleNamespace(status_code=200,url=url,headers={}))
  with cs.use_session(client),crawl_guard.count_requests() as n,patch.object(crawl_guard,'pace'):
   self.assertIs(cs.client(),client)
   crawl_guard.public_get(cs.client(),BASE,headers={},timeout=1)
   self.assertEqual(n[0],1)
  self.assertIs(cs.client(),cs.requests)
  self.assertFalse(hasattr(crawl_guard.LOCAL,'requests'))

 def test_checklist_keeps_all_ids_and_duplicate_does_not_request(self):
  with (scan.ROOT/'data/stores.csv').open(encoding='utf-8',newline='') as f:stores=list(csv.DictReader(f))
  self.assertEqual(len(stores),172)
  self.assertTrue(all(s['url'] or s['name'] in scan.KNOWN_URLS for s in stores))
  scan.mark_duplicate_stores(stores)
  with patch.object(scan,'get_url',side_effect=AssertionError('duplicate must not request')):
   r=scan.scan_store(stores[120],0)
  self.assertEqual(r['state'],'duplicate_store');self.assertEqual(r['duplicate_of'],107)
  self.assertEqual(r['http_requests'],0)
  h=reliability.scan_health({},dict(stores=[r],counts={'duplicate_stores':1}),{})
  self.assertEqual(h['known_urls'],0)

 def test_navigation_strainer_matches_full_parse(self):
  html='<main><div><h1>Pokémon</h1><a href="/pokemon-etb"><img alt="Pokémon ETB EN"></a><a href="/pokemon/pg-2"><span>další</span></a><link rel="next" href="/pokemon/pg-3"></div></main>'
  full=BeautifulSoup(html,'html.parser');small=BeautifulSoup(html,'html.parser',parse_only=SoupStrainer(['a','link','script','h1']))
  self.assertEqual(scan.get_candidates(full,BASE,0),scan.get_candidates(small,BASE,0))
  self.assertEqual(scan.category_pages(full,BASE,0),scan.category_pages(small,BASE,0))
  self.assertEqual([x['href'] for x in full.select('[rel~="next"][href]')],[x['href'] for x in small.select('[rel~="next"][href]')])

if __name__=='__main__':unittest.main()
