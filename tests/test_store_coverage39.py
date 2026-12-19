"""Small synthetic fixtures for the product-specific structures observed in 3.8.2."""
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import scan
import store_adapters as adapters
import crawl_guard

TITLE='Pokémon Example Elite Trainer Box'
VES='https://www.vesely-drak.cz/produkty/pokemon-elite-trainer-box/123-example/'
GEEK='https://geekhall.cz/produkt/example/'
PIKA='https://pikaboom.cz/produkt/example/'
NAJ='https://www.najada.games/en/product/example-X123'
POKE='https://eshop.pokelearning.com/example/'

def ld(obj):return '<script type="application/ld+json">'+json.dumps(obj)+'</script>'
def schema(url,name=TITLE,**kw):
    return {'@type':'Product','url':url,'name':name,'offers':{'price':1500,'priceCurrency':'CZK','availability':'InStock'},**kw}

def detail(url,markup):
    with patch.object(scan,'get_url',return_value=(SimpleNamespace(url=url,text=markup),None)):
        with patch.object(scan,'FX',{'rate':25.0,'date':'test'}):
            return scan.product_detail(url,'test')

def ves(title=TITLE,price='1 500 Kč',stock='Skladem: 4 ks',lang='Angličtina'):
    return f'<div class="detail-header"><h1 class="product-name">{title}</h1><div class="price-block"><strong class="price"><span class="price-num">{price}</span></strong></div><div class="quick-info-list"><span>{stock}</span><span>Na prodejně: 10 ks</span></div><div class="info-icon-item"><div class="icon-label">Jazyk {lang}</div></div></div>'

def geek(stock='Skladem',price='1 500 Kč',extra=''):
    return f'<section class="ct-section"><h1 class="oxy-product-title product_title">{TITLE}</h1><div class="cena-produktu-wrapper"><div class="aktualni-cena">{price}</div></div><div class="oxy-product-cart-button"><p class="stock">{stock}</p></div>{extra}</section><div class="related"><p class="stock">Skladem</p><p class="aktualni-cena">100 Kč</p></div>'

def pika(cls='instock product-type-simple',disabled='',lang='Anglický'):
    return f'<body class="single-product"><h1>Detaily produktu</h1><article class="product type-product {cls}"><div class="summary entry-summary"><h2 class="product_title">{TITLE}</h2><p class="price"><del><span class="woocommerce-Price-amount">2 999 Kč</span></del><ins><span class="woocommerce-Price-amount">1 500 Kč</span></ins></p><form class="cart"><button class="single_add_to_cart_button" {disabled}>Buy</button></form></div><table class="woocommerce-product-attributes"><tr><th>Jazyk</th><td>{lang}</td></tr></table></article></body>'

def najada(name='Example Elite Trainer Box',first='Pokémon',last=NAJ):
    crumb={'@type':'BreadcrumbList','itemListElement':[{'item':{'@id':'https://www.najada.games/en/pokemon','name':first}},{'item':{'@id':last,'name':name}}]}
    return '<h1>'+name+'</h1>'+ld(crumb)+ld(schema(NAJ,name,offers={'availability':'InStock','priceSpecification':[{'price':1500,'priceCurrency':'CZK','valueAddedTaxIncluded':True}]}))

class StoreCoverage39(unittest.TestCase):
    def test_vesely_stock_en(self):
        p,e=detail(VES,ves());self.assertIsNone(e);self.assertTrue(p['eligible']);self.assertEqual(p['price'],1500)
    def test_vesely_store_stock_not_online(self):
        p,e=detail(VES,ves(stock='Na eshopu nemáme dostupné'));self.assertFalse(p['eligible']);self.assertEqual(p['availability'],'vyprodáno')
    def test_vesely_zero_not_deal(self):
        p,e=detail(VES,ves(price='0 Kč'));self.assertFalse(p['eligible'])
    def test_vesely_unknown_stock_not_deal(self):
        p,e=detail(VES,ves(stock='na dotaz'));self.assertFalse(p['stock_verified'])
    def test_vesely_damaged(self):
        self.assertIsNone(detail(VES,ves(title=TITLE+' - 2. jakost'))[0])
    def test_vesely_foreign_field(self):
        p,e=detail(VES,ves(lang='Japonština'));self.assertFalse(p['english_verified'])
    def test_geek_price_scope(self):
        p,e=detail(GEEK,geek()+ '<div class="oxy-product-description"><ul><li>Jazyk: angličtina</li></ul></div>');self.assertEqual(p['price'],1500);self.assertTrue(p['eligible'])
    def test_geek_missing_language(self):
        p,e=detail(GEEK,geek());self.assertFalse(p['english_verified']);self.assertTrue(scan.manual_candidate(p))
    def test_geek_conflict(self):
        p,e=detail(GEEK,geek(extra='<div class="termin-doruceni-content"><div class="neni_skladem">Vyprodáno</div></div>'));self.assertIsNone(p);self.assertIn('rozpor',e)
    def test_adapter_not_on_other_host(self):
        p,e=detail('https://other.example/produkty/pokemon-elite-trainer-box/123-example/',ves());self.assertIsNone(p)
    def test_pika_h2_sale(self):
        p,e=detail(PIKA,pika());self.assertTrue(p['eligible']);self.assertEqual(p['price'],1500)
    def test_pika_out_of_stock(self):
        p,e=detail(PIKA,pika('outofstock product-type-simple'));self.assertFalse(p['stock_verified'])
    def test_pika_disabled_button(self):
        p,e=detail(PIKA,pika(disabled='disabled'));self.assertFalse(p['stock_verified'])
    def test_pika_japanese(self):
        p,e=detail(PIKA,pika(lang='Japonsky'));self.assertFalse(p['english_verified'])
    def test_dracik_price_and_eur(self):
        html=f'<div class="ProductDetailLayout"><h1 class="ProductDetailTitle">{TITLE}</h1><div class="ProductDetailInfoBox"><div class="ProductDetail-currentPrice">Cena € 29,99</div><div class="ProductDetailLoyaltyPrice-value">€ 9,99</div><span class="Stock">Produkt nie je skladom</span></div></div>'
        p,e=detail('https://www.dracik.sk/example/',html);self.assertEqual(p['native_price'],29.99);self.assertEqual(p['availability'],'vyprodáno')
    def test_blindbox_sold_out(self):
        html=f'<div id="produktDET"><h1 class="dettitle">{TITLE}</h1><span class="trueprice fs-1">1 749 Kč</span><div class="buy"><span class="basket">Vyprodáno</span></div></div>'
        p,e=detail('https://www.blindbox.cz/example.html',html);self.assertEqual(p['price'],1749);self.assertFalse(p['stock_verified'])
    def test_nemtoys_price_and_stock(self):
        html=f'<section id="block_productdetail"><h1>{TITLE}</h1><span id="cena_vypis_jq">1 499,- Kč</span><span id="dostupnost_vypis"><b class="c_outstock">Skladem &gt; 10ks<br>Expedice ihned</b></span></section>'
        p,e=detail('https://www.nemtoys.cz/produkt/example',html);self.assertEqual(p['price'],1499);self.assertTrue(p['stock_verified'])
    def test_kuma_price(self):
        html=f'<form id="frm-product_detail-detailForm"><div class="info-section"><h1>{TITLE}</h1></div><span id="JS_price">1 499 Kč s DPH</span><strong class="JSStockTop">Skladem 1 ks</strong></form>'
        p,e=detail('https://www.kuma.cz/example/',html);self.assertEqual(p['price'],1499)
    def test_brand_required_for_missing_title(self):
        url='https://mysterypack.cz/products/example'
        p,e=detail(url,ld(schema(url,'Example Elite Trainer Box',brand={'name':'Pokémon TCG'})));self.assertIsNotNone(p);self.assertTrue(p['title'].startswith('Pokémon '))
        self.assertIsNone(detail(url,ld(schema(url,'Example Elite Trainer Box',brand={'name':'Other'})))[0])
    def test_shoptet_product_meta(self):
        html='<body class="type-product type-detail"><meta property="og:title" content="Example Premium Collection: oficiální Pokémon karty | Shop"><div class="p-detail-inner"><h1>Example Premium Collection</h1><span class="price-final-holder">1 500 Kč</span><span class="availability-label">Skladem</span></div></body>'
        p,e=detail(POKE,html);self.assertIsNotNone(p);self.assertFalse(p['english_verified'])
        self.assertIsNone(detail('https://else.example/example/',html)[0])
    def test_najada_breadcrumb_and_price_list(self):
        p,e=detail(NAJ,najada());self.assertEqual(p['price'],1500);self.assertFalse(p['english_verified'])
        self.assertIsNone(detail(NAJ,najada(first='Magic'))[0])
        self.assertIsNone(detail(NAJ,najada(last=NAJ+'other'))[0])
    def test_najada_listing_candidates_not_offer(self):
        url='https://www.najada.games/en/pokemon/elite-trainer-boxes'
        html=ld(schema(NAJ,'Example Elite Trainer Box'))
        self.assertEqual(len(scan.get_candidates(scan.BeautifulSoup(html,'html.parser'),url,0)),1)
        self.assertIsNone(detail(url,html)[0])
    def test_ambiguous_price_spec(self):
        for spec in ([{'price':700,'priceCurrency':'CZK'},{'price':1500,'priceCurrency':'CZK'}],[{'price':700,'priceCurrency':'CZK','valueAddedTaxIncluded':False}]):
            self.assertIsNone(scan.quote_offer({'offers':{'priceSpecification':spec}})[0])
    def test_damaged_schema(self):
        url='https://shop.example/etb'
        obj=schema(url);obj['offers']['itemCondition']='https://schema.org/UsedCondition'
        self.assertIsNone(detail(url,ld(obj))[0])
    def test_broken_action_and_assets(self):
        for path in ('/pokemon-etb:dotaz','/pokemon-etb:hlidat-cenu','/pokemon-etb:moznosti-dopravy','/pokemon-etb.webp'):
            self.assertTrue(crawl_guard.reject_reason('https://shop.example'+path))
        self.assertIsNone(crawl_guard.reject_reason('https://shop.example/sitemap.xml.gz'))
    def test_ultra_premium(self):
        self.assertEqual(scan.category('Pokémon Team A Ultra-Premium Collection'),'premium')
    def test_maintenance(self):
        self.assertEqual(detail('https://bhakti.cz/obchod/example/', '<h1>Naše stránky se právě opravují</h1>')[1],'údržba / neproduktová stránka')
