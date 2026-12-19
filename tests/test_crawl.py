import sys,unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
from bs4 import BeautifulSoup
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import scan

class CrawlTests(unittest.TestCase):
 def test_nav_categories_not_mistaken_for_full_audit(self):
  html='''<a href="/pokemon/">Pokémon TCG</a>
    <a href="/pokemon/etb/">Pokémon TCG Elite Trainer Box</a>
    <a href="/kusove-karty-pokemon/">Pokémon kusové karty</a>
    <a href="https://other.example/pokemon">Pokémon TCG</a>'''
  soup=BeautifulSoup(html,'html.parser')
  links=scan.category_pages(soup,'https://shop.example/')
  self.assertIn('https://shop.example/pokemon/',links)
  self.assertIn('https://shop.example/pokemon/etb/',links)
  self.assertEqual(len(links),2)

 def test_store_searches_category_and_product_details(self):
  pages={
   'https://shop.example/':'<a href="/pokemon/">Pokémon TCG</a>',
   'https://shop.example/pokemon/':'<a href="/pokemon/delta-reign-etb/">Pokémon Delta Reign Elite Trainer Box EN</a>',
   'https://shop.example/pokemon/delta-reign-etb/':'''<script type="application/ld+json">{"@type":"Product","name":"Pokémon Delta Reign Elite Trainer Box EN","offers":{"@type":"Offer","price":"1700","priceCurrency":"CZK","availability":"https://schema.org/InStock"}}</script>''',
  }
  def fake_get(url):
   if url not in pages:return (None,'not found')
   return (SimpleNamespace(text=pages[url],url=url,headers={'content-type':'text/html'}),None)
  with patch.object(scan,'get_url',side_effect=fake_get),patch.dict(scan.ENTRYPOINTS,{},clear=True),patch.object(scan.catalog_sources,'discover',return_value={'candidates':[],'sources':[],'requests':0,'errors':[]}):
   result=scan.scan_store({'id':'999','name':'Sample','url':'https://shop.example/'},8)
  self.assertEqual(result['state'],'partial_products')
  self.assertEqual(result['pages_checked'],2)
  self.assertEqual(len(result['offers']),1)
  self.assertTrue(result['offers'][0]['eligible'])
  self.assertEqual(result['category_pages_checked'],1)

 def test_html_buttons_persist(self):
  result=scan.dashboard({'generated_at':'2026-12-15T00:00:00Z','stores':[],'offers':[],'counts':{}},[])
  self.assertIn('Aktualizovat ceny (GitHub Actions)',result)
  self.assertIn('Obnovit dashboard',result)
  self.assertIn('github.com/PawelON/PokeSniper/actions/workflows/scan.yml',result)

 def test_store_without_url_explicitly_missing(self):
  with patch.dict(scan.KNOWN_URLS,{},clear=True),patch.dict(scan.ENTRYPOINTS,{},clear=True):
   result=scan.scan_store({'id':'999','name':'Unknown','url':''},8)
  self.assertEqual(result['state'],'missing_url')

if __name__=='__main__':unittest.main()
