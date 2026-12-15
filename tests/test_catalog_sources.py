import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import catalog_sources as cs
import release_watch

class Response:
 def __init__(self,url,text='',payload=None,status=200):
  self.url=url;self.text=text;self.content=text.encode();self.payload=payload;self.status_code=status
 def json(self):
  if self.payload is None:raise ValueError('no json')
  return self.payload

class CatalogSourceTests(unittest.TestCase):
 def test_detect_platforms(self):
  self.assertEqual(cs.detect_platform('<script src="https://cdn.shopify.com/assets/theme.js"></script>'),'shopify')
  self.assertEqual(cs.detect_platform('<script src="https://cdn.myshoptet.com/cdn/shoptet.js"></script>'),'shoptet')
  self.assertEqual(cs.detect_platform('<body class="woocommerce-page">'),'woocommerce')
  self.assertEqual(cs.detect_platform('hello world'),'unknown')

 def test_shopify_is_discovery_only(self):
  def fake_get(u,base,err,metric):
   metric['requests']+=1
   if '/products.json?' in u:return Response(u,payload={'products':[{'title':'Pokémon Delta Reign Elite Trainer Box EN','handle':'delta-reign-etb'}, {'title':'Baseball cap','handle':'hat'}]})
   return None
  with patch.object(cs,'get_public',side_effect=fake_get):
   found=cs.discover('https://shop.example/', 'shopify')
  self.assertEqual(found['platform'],'shopify')
  self.assertEqual(found['candidates'],[('https://shop.example/products/delta-reign-etb','Pokémon Delta Reign Elite Trainer Box EN')])
  self.assertEqual(found['sources'],['https://shop.example/products.json?limit=250&page=1'])

 def test_woo_store_api(self):
  def fake_get(u,base,err,metric):
   metric['requests']+=1
   if '/wc/store/v1/products' in u:return Response(u,payload=[{'name':'Pokémon Pitch Black Booster Bundle (6x)','permalink':'https://woo.example/product/pitch-black-bundle/'}])
   return None
  with patch.object(cs,'get_public',side_effect=fake_get):
   found=cs.discover('https://woo.example/', 'woocommerce')
  self.assertEqual(len(found['candidates']),1)

 def test_indexed_sitemap(self):
  xmlidx='<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><sitemap><loc>https://shoptet.example/products-sitemap.xml</loc></sitemap></sitemapindex>'
  xmlproducts='<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>https://shoptet.example/pokemon-pitch-black-booster-box/</loc></url><url><loc>https://shoptet.example/about/</loc></url></urlset>'
  def fake_get(u,base,err,metric):
   metric['requests']+=1
   if u.endswith('/sitemap.xml'):return Response(u,text=xmlidx)
   if u.endswith('/products-sitemap.xml'):return Response(u,text=xmlproducts)
   return None
  with patch.object(cs,'get_public',side_effect=fake_get):
   found=cs.discover('https://shoptet.example/', 'shoptet')
  self.assertEqual(found['candidates'],[('https://shoptet.example/pokemon-pitch-black-booster-box/', '/pokemon-pitch-black-booster-box/')])

 def test_no_external_links(self):
  xml='<urlset><url><loc>https://evil.example/pokemon-pitch-black-booster-box/</loc></url></urlset>'
  def fake_get(u,base,err,metric):return Response(u,text=xml)
  with patch.object(cs,'get_public',side_effect=fake_get):
   found=cs.discover('https://shop.example/','shoptet')
  self.assertEqual(found['candidates'],[])

 def test_news_official_community_baseline_then_update(self):
  root=Path(__file__).resolve().parents[1]
  def fake_fetch(url,**kwargs):
   article_url=urljoin(url,'/us/news/the-pokemon-tcg-mega-evolution-flowing-fists-expansion-arrives-february-6-2027') if 'pokemon.com' in url else url+'2026/12/pokemon-tcg-new-expansion-announced/'
   return Response(url,f'<a href="{article_url}">Pokémon TCG new expansion announced</a>')
  from urllib.parse import urljoin
  with patch.object(release_watch,'robots_allowed',return_value=True):
   initial=release_watch.watch(root,previous={},fetch=fake_fetch,now='2026-12-15T00:00:00Z')
   follow=release_watch.watch(root,previous=initial,fetch=fake_fetch,now='2026-12-16T00:00:00Z')
  self.assertTrue(initial['baseline_created'])
  self.assertEqual(initial['new'],[])
  self.assertFalse(follow['baseline_created'])
  self.assertEqual(follow['new'],[])

if __name__=='__main__':unittest.main()

# Additional integration coverage: public API finds candidates but detail must confirm.
class IntegrationTest(unittest.TestCase):
 def test_shopping_api_candidate_requires_valid_product_detail(self):
  from unittest.mock import patch
  from types import SimpleNamespace
  import scan
  pages={
   'https://shop.example/':'<script src="https://cdn.shopify.com/theme.js"></script>',
   'https://shop.example/products/pokemon-elite-trainer-box/':'''<script type="application/ld+json">{"@type":"Product","name":"Pokémon Elite Trainer Box EN","offers":{"price":"1700","priceCurrency":"CZK","availability":"https://schema.org/InStock"}}</script>''',
  }
  def fake_html(url):
   if url not in pages:return (None,'not found')
   return (SimpleNamespace(text=pages[url],url=url,headers={'content-type':'text/html'}),None)
  with patch.object(scan,'get_url',side_effect=fake_html), patch.object(scan.catalog_sources,'discover',return_value={'candidates':[('https://shop.example/products/pokemon-elite-trainer-box/','Pokémon Elite Trainer Box EN')],'sources':['https://shop.example/products.json'],'requests':1,'errors':[]}):
   s=scan.scan_store({'id':'999','name':'Example','url':'https://shop.example/'},8)
  self.assertEqual(s['platform'],'shopify')
  self.assertEqual(s['feed_candidates'],1)
  self.assertEqual(s['state'],'partial_products')
  self.assertEqual(s['offers'][0]['price'],1700)

 def test_dashboard_health_and_news_renderers_present(self):
  import scan
  html=scan.dashboard({'generated_at':'2026-12-15T00:00:00Z','stores':[],'offers':[],'counts':{},'release_watch':{'entries':[]}},[])
  self.assertIn('Stav automatizace',html)
  self.assertIn('Novinky a možné nadcházející sety',html)
  self.assertIn('workflow-health',html)
