import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from bs4 import BeautifulSoup
import scan
import store_adapters

def detail(url, data, body):
    doc='<html><head><script type="application/ld+json">'+json.dumps(data,ensure_ascii=False)+'</script></head>'+body+'</html>'
    with patch.object(scan,'get_url',return_value=(SimpleNamespace(url=url,text=doc),None)):
        return scan.product_detail(url,'test')

class PendingCatalogTests(unittest.TestCase):
    def test_cardsworld_proof(self):
        u='https://www.cardsworld.cz/elite-trainer-box-white-flare'
        p={'@type':'Product','name':'Elite trainer box White Flare','description':'9 boosterů z edice Pokémon TCG: White Flare','offers':{'@type':'Offer','price':'1699','priceCurrency':'CZK','availability':'OutOfStock','url':u}}
        html='<body class="page-route-product"><div id="detail" class="detail"><h1>Elite trainer box White Flare</h1><div id="detail-anchor-description">Pokémon TCG: White Flare</div></div></body>'
        o,e=detail(u,p,html)
        self.assertIsNone(e);self.assertEqual(o['price'],1699);self.assertFalse(o['stock_verified'])
        self.assertIsNone(detail(u,p,html.replace('Pokémon TCG: White Flare','Magic: The Gathering'))[0])
    def test_scoped_product_links(self):
        s=BeautifulSoup('<a data-link="product" data-selector="name" href="/elite-trainer-box-white-flare">Elite trainer box White Flare</a><a href="/category">Elite trainer box White Flare</a>','html.parser')
        self.assertEqual(len(scan.get_candidates(s,'https://www.cardsworld.cz/sealed-produkty',0)),1)
        self.assertFalse(store_adapters.valid_candidate_path('https://manavault.cz/karticky/na-objednavku/258621'))
        self.assertTrue(store_adapters.valid_candidate_path('https://manavault.cz/produkt/894475-mega-forces-tins-mega-zeraora-ex-tin'))
        self.assertTrue(store_adapters.valid_candidate_path('https://www.luxor.cz/v/2210989/pokemon-tcg-30th-celebration-elite-trainer-box'))
    def test_marketplace_aggregate(self):
        u='https://colectio.com/cz/database/pokemon/754726'
        p={'@type':'Product','name':'Destined Rivals Elite Trainer Box','url':u,'category':'Pokémon','additionalProperty':[{'name':'Typ produktu','value':'Zabalený produkt'}],'offers':{'@type':'AggregateOffer','lowPrice':'2450','highPrice':'3350','offerCount':'5','priceCurrency':'CZK'}}
        o,e=detail(u,p,'<body><h1>Destined Rivals Elite Trainer Box</h1></body>')
        self.assertIsNone(e);self.assertEqual(o['marketplace_min_price'],2450);self.assertEqual(o['marketplace_offer_count'],5)
        self.assertIsNone(o['price']);self.assertFalse(o['stock_verified']);self.assertFalse(o['eligible']);self.assertFalse(scan.manual_candidate(o))
        p['offers']['offerCount']='0'
        self.assertIsNone(detail(u,p,'<body><h1>Destined Rivals Elite Trainer Box</h1></body>')[0])
    def test_marketplace_reject_seller_and_wrong_type(self):
        u='https://colectio.com/cz/database/pokemon/754726'
        p={'@type':'Product','name':'Pokémon Destined Rivals Elite Trainer Box','url':u,'category':'Pokémon','additionalProperty':[{'name':'Typ produktu','value':'Karta'}],'offers':{'@type':'AggregateOffer','lowPrice':'200','highPrice':'300','offerCount':'1','priceCurrency':'CZK'}}
        self.assertIsNone(detail(u,p,'<body><h1>Pokémon Destined Rivals Elite Trainer Box</h1></body>')[0])
        self.assertFalse(store_adapters.valid_candidate_path('https://colectio.com/cz/marketplace/item/130625/destined-rivals-elite-trainer-box-destined-rivals'))

class StoreIdentityTests(unittest.TestCase):
    def test_allegro_ads_and_sellers(self):
        base='https://allegro.cz/produkt/pokemon-etb-abc?offerId='
        self.assertEqual(scan.url_key(base+'123'),scan.url_key('https://allegro.cz/nabidka/pokemon-etb-123?bi_s=ads&referrer=proxy'))
        self.assertNotEqual(scan.url_key(base+'123'),scan.url_key(base+'124'))
        self.assertIsNone(store_adapters.allegro_id(base+'123&offerId=456'))
        self.assertIsNone(store_adapters.allegro_id('https://allegro.cz/nabidka/etb-123?offerId=456'))
    def test_allegro_redirect(self):
        u='https://allegro.cz/produkt/etb?offerId=123'
        with patch.object(scan,'get_url',return_value=(SimpleNamespace(url=u+'4',text=''),None)):
            self.assertIn('Allegro',scan.product_detail(u,'Allegro')[1])
    def test_kaufland_single_seller(self):
        u='https://www.kaufland.cz/product/123/'
        p={'@type':'Product','name':'Pokémon Elite Trainer Box 30th EN','gtin13':'0196214144828','offers':{'@type':'Offer','seller':{'name':'A'},'availability':'InStock','price':1200,'priceCurrency':'CZK','url':u}}
        o,e=detail(u,p,'<h1>Pokémon Elite Trainer Box 30th EN</h1>')
        self.assertIsNone(e);self.assertEqual(o['seller'],'A');self.assertEqual(o['category'],'special_etb')
        self.assertFalse(o['eligible']);self.assertFalse(scan.market_history.usable(o))
        del p['offers']['seller']
        self.assertIsNone(detail(u,p,'')[0])
    def test_regional_stock(self):
        u='https://www.rohlik.cz/123-pokemon-etb'
        p={'@type':'Product','name':'Pokémon ETB EN','offers':{'@type':'Offer','availability':'InStock','price':1200,'priceCurrency':'CZK'}}
        o,e=detail(u,p,'')
        self.assertFalse(o['stock_verified']);self.assertFalse(o['eligible']);self.assertEqual(o['review_channel'],'regionální sklad')
    def test_shared_template(self):
        for h,tag,stock in [('cheapgame.cz','h2','<table><tr><td>Dostupnost:</td><td>Skladem – pouze na našem e-shopu</td></tr></table>'),('logomaty.cz','h1','<div class="product-detail-in-stock-info">Skladem 5 a více kusů</div>')]:
            u='https://www.'+h+'/p-pokemon-etb'
            html=f'<div class="product-detail"><div class="container"><{tag}>Pokémon ETB</{tag}><div class="product-detail-info"><div id="snippet--productInfo">{stock}</div><table><tr><td>Lokalizace:</td><td>Anglická verze</td></tr></table><div id="snippet--price"><span class="product-detail-price">1 599 Kč s DPH</span> 1 321 Kč bez DPH</div></div></div></div>'
            o,e=detail(u,{},html)
            self.assertEqual(o['price'],1599);self.assertTrue(o['eligible'])
            self.assertIsNone(detail(u,{},html.replace('s DPH','bez DPH'))[0])
            self.assertIsNone(detail(u,{},html.replace('1 321','Natrhlá fólie 1 321'))[0])
    def test_specific_paths(self):
        self.assertTrue(store_adapters.valid_candidate_path('https://www.mironet.cz/etb+dp1022477/'))
        self.assertTrue(store_adapters.valid_candidate_path('https://www.mironet.cz/etb%2Bdp1022477/'))
        self.assertTrue(store_adapters.valid_candidate_path('https://www.krakencards.eu/en/products/sku_man:ab%20cd%7Cen_MARGIN_PERFECT__'))
        self.assertFalse(store_adapters.valid_candidate_path('https://www.krakencards.eu/en/products?category=pokemon'))

    def test_https_without_robot_request(self):
        cs=scan.catalog_sources
        with patch.object(scan.crawl_guard,'public_get') as get:
            self.assertTrue(cs.robots_allowed('https://shop.example/etb'))
            self.assertFalse(cs.robots_allowed('http://shop.example/etb'))
            get.assert_not_called()
            get.return_value=SimpleNamespace(status_code=429)
            self.assertIn('429',scan._get_once('https://shop.example/etb')[1])
            self.assertEqual(get.call_count,1)
            self.assertEqual(get.call_args.args[1],'https://shop.example/etb')

    def test_onderhaus_scope(self):
        u='https://onderhaus.cz/product?id=14'
        body='<div class="product-detail-info"><p class="detail-category">Pokémon TCG</p><h1 class="detail-title">Pokémon TCG Pitch Black – 1 booster balíček</h1><p class="detail-price">138 Kč</p></div>'
        o,e=detail(u,{},body)
        self.assertIsNone(e)
        self.assertFalse(o['eligible'])
        self.assertIsNone(detail(u,{},body.replace('Pokémon TCG</p>','Obrazy</p>'))[0])
        self.assertFalse(store_adapters.valid_candidate_path(u+'&id=15'))
        with patch.object(scan,'get_url',return_value=(SimpleNamespace(url=u,text=body),None)):
            self.assertIsNone(scan.product_detail(u.replace('14','22'),'test')[0])

    def test_lidl_online_only(self):
        u='https://www.lidl.cz/p/pokemon-tcg-30th-celebration-poster/p100418298'
        data={'@type':'Product','name':'Pokémon TCG: 30th Celebration Poster','sku':'100418298','url':u,'offers':{'price':899.90,'priceCurrency':'CZK','availability':'OnlineOnly'}}
        o,e=detail(u,data,'<h1>Pokémon TCG: 30th Celebration Poster</h1>')
        self.assertIsNone(e)
        self.assertFalse(o['stock_verified'] or o['eligible'] or scan.manual_candidate(o))

    def test_pokehall_seller(self):
        u='https://www.pokehall.cz/Offer/2026-saper-ascended-heroes-elite-trainer-box'
        body='<div class="ele-tcgBar-item active"><span class="ele-tcgBar-name">Pokémon</span></div><li class="breadcrumb-item active">Ascended Heroes Elite Trainer Box</li><span class="cube-chip-label">Sealed</span><h4>sapér nabízí produkt Ascended Heroes Elite Trainer Box</h4><h6>za 3 300 Kč</h6>'
        o,e=detail(u,{},body)
        self.assertIsNone(e)
        self.assertEqual(o['seller'],'sapér')
        self.assertFalse(o['eligible'])
        self.assertIsNone(detail(u,{},body.replace('Sealed','Opened'))[0])
