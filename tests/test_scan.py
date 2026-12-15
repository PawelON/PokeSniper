import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from scan import category,parse_offer,price_from_value,get_candidates
from bs4 import BeautifulSoup
class ScanTest(unittest.TestCase):
 def test_types(self):
  self.assertEqual(category('Pokemon Pitch Black Elite Trainer Box'),'etb')
  self.assertEqual(category('Pokemon Pitch Black Booster Box'),'booster_box')
  self.assertEqual(category('Pokemon Pitch Black Booster Bundle'),'bundle')
  self.assertIsNone(category('Pokemon Elite Trainer Box Acrylic Case'))
 def test_price(self):
  self.assertEqual(price_from_value('1 599,00 Kč'),1599)
 def test_stock(self):
  self.assertEqual(parse_offer({'offers':{'price':'699','priceCurrency':'CZK','availability':'https://schema.org/InStock'}})[2],True)
  self.assertEqual(parse_offer({'offers':{'price':'699','priceCurrency':'CZK','availability':'https://schema.org/OutOfStock'}})[2],False)
 def test_links(self):
  soup=BeautifulSoup('<a href="/pokemon-pitch-black-booster-box">Pokemon Pitch Black Booster Box</a>','html.parser')
  self.assertEqual(len(get_candidates(soup,'https://example.cz',4)),1)
if __name__=='__main__':unittest.main()
