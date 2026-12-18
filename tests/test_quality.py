import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import scan


class QualityTests(unittest.TestCase):
    def test_premium_requires_value_verification(self):
        page='''<meta name="description" content="Anglická verze EN"/>
        <script type="application/ld+json">{"@type":"Product", "name":"Pokemon Ditto Premium Collection EN", "offers":{"@type":"Offer","price":"1699", "priceCurrency":"CZK", "availability":"https://schema.org/InStock"}}</script>'''
        response=SimpleNamespace(text=page,url='https://shop.example/ditto',headers={'content-type':'text/html'})
        with patch.object(scan,'get_url',return_value=(response,None)):
            got,error=scan.product_detail(response.url,'Demo')
        self.assertIsNone(error)
        self.assertEqual(got['price'],1699)
        self.assertTrue(got['stock_verified'])
        self.assertTrue(got['english_verified'])
        self.assertTrue(got['value_review_needed'])
        self.assertFalse(got['eligible'])

    def test_etb_still_eligible(self):
        page='''<meta name="description" content="Anglická verze EN"/>
        <script type="application/ld+json">{"@type":"Product", "name":"Pokemon Delta Reign Elite Trainer Box EN", "offers":{"price":"1690", "priceCurrency":"CZK", "availability":"https://schema.org/InStock"}}</script>'''
        response=SimpleNamespace(text=page,url='https://shop.example/etb',headers={'content-type':'text/html'})
        with patch.object(scan,'get_url',return_value=(response,None)):
            got,error=scan.product_detail(response.url,'Demo')
        self.assertIsNone(error)
        self.assertTrue(got['eligible'])
        self.assertFalse(got['value_review_needed'])

    def test_candidate_selection_mixes_categories(self):
        found=[('https://shop.example/pokemon-etb-'+str(n),'Pokemon Elite Trainer Box EN') for n in range(10)]
        found += [('https://shop.example/pokemon-bundle','Pokemon Booster Bundle EN'),
                  ('https://shop.example/pokemon-box','Pokemon Booster Box EN'),
                  ('https://shop.example/pokemon-premium','Pokemon Premium Collection EN')]
        got=scan.prioritize_candidates(found,4)
        self.assertEqual([x[1] for x in got],
                         ['Pokemon Elite Trainer Box EN','Pokemon Booster Bundle EN','Pokemon Booster Box EN','Pokemon Premium Collection EN'])

    def test_dashboard_contains_premium_review_and_performance(self):
        example={'generated_at':'2026-12-15T00:00:00Z','stores':[],'offers':[], 'counts':{},'release_watch':{'entries':[]}}
        page=scan.dashboard(example,[])
        self.assertIn('Prémiové kolekce k ocenění',page)
        self.assertIn('Nejpomalejší obchody',page)
        self.assertIn('value_review_needed',page)
        self.assertIn('Aktualizovat ceny (GitHub Actions)',page)


if __name__=='__main__':
    unittest.main()
