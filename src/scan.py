"""PokeSniper: conservative, auditable best-effort public-store monitor."""
from __future__ import annotations
import argparse
import concurrent.futures
import csv
import datetime as dt
import html
import heapq
import json
import os
import random
import re
import time
import threading
from collections import Counter, deque, OrderedDict
from functools import lru_cache
from pathlib import Path
from urllib.parse import urljoin, urlparse, urldefrag, parse_qsl
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup, SoupStrainer
import catalog_sources
import release_watch
import market_history
import crawl_guard
import reliability
import store_adapters
import product_checks

ROOT = Path(__file__).resolve().parents[1]
UA = 'PokeSniper/0.1 (+https://github.com/PawelON/PokeSniper; public product price monitor)'
HEADERS = {'User-Agent': UA, 'Accept-Language':'cs-CZ,cs;q=0.9,en;q=0.8', 'Accept':'text/html,application/xhtml+xml'}
BLOCK = ['captcha', 'access denied', 'cloudflare ray id', 'verify you are human', 'přístup odepřen']
PACKS = {'booster_box':36, 'bundle':6, 'etb':9, 'pc_etb':11}
LIMITS = {'booster_box':3700, 'bundle':750, 'etb':1767, 'special_etb':1819, 'pc_etb':3000, 'premium':2500}
BAD_TERMS = ('rámeček','ramecek','rámik','frame','protective box','card holder','stojánek','stojan na','ochranný box','ochranná krabička','obal', 'sleeve', 'protector', 'toploader', 'acrylic', 'akryl', 'pouzdro', 'binder', 'album', 'display stand', 'empty box', 'case only', 'obaly')
TITLE_RE = re.compile(r'(pokemon|pokémon|pok[eé]mon).{0,95}(elite trainer|\betb\b|booster\s*(box|display|bundle)|premium collection|figure collection|ultra premium|\bupc\b)', re.I)
CATEGORY_HINT = re.compile(r'(pokemon|pok[eé]mon|tcg|karty)', re.I)
SITE_HINT = re.compile(r'(elite.trainer|\betb\b|booster.box|booster.bundle|premium.collection|figure.collection|ultra.premium|pitch.black|perfect.order|flowing.fists)', re.I)
CURRENCY = re.compile(r'(?<!\d)([\d\s\xa0]{2,9})(?:,\d{2})?\s*(?:Kč|CZK|,-)',re.I)

# Only confirmed known domain mappings; do not guess store URLs by name.
KNOWN_URLS = {
 'BlackLotus':'https://www.blacklotus.cz/', 'Bambule':'https://www.bambule.cz/',
 'Dráčik':'https://www.dracik.cz/', 'FYFT':'https://www.fyft.cz/',
 'Imago':'https://www.imago.cz/', 'Knihy Dobrovský':'https://www.knihydobrovsky.cz/',
 'Kitstore':'https://www.kitstore.cz/', 'Konzoliště':'https://www.konzoliste.cz/',
 'Luxor':'https://www.luxor.cz/', 'Mironet':'https://www.mironet.cz/',
 'PokeTom':'https://www.poketom.cz/', 'PrintexShop':'https://printexshop.cz/',
 'ShadowBall':'https://shadowball.cz/', 'Sparkys':'https://www.sparkys.cz/',
 'Planeta Her':'https://www.planetaher.cz/', 'Zboží.cz':'https://www.zbozi.cz/',
 'Heureka':'https://www.heureka.cz/',
 'Moje Kartičky':'https://www.hokejovekarticky.cz/',
 'Onderhaus':'https://onderhaus.cz/', 'PokeTCG':'https://pokectcg.cz/',
}


def clean_text(s):
 return ' '.join((s or '').split())

def _get_once(url):
 try:
  def permitted(target):
   allowed=catalog_sources.robots_allowed(target)
   if not allowed and catalog_sources.robots_rate_limited(target):raise crawl_guard.UnsafeURL("HTTP 429 (robots.txt / limit)")
   return allowed
  opts={"allowed":permitted} if getattr(local,"guard_catalog_store",False) or url_key(url) in getattr(local,"guarded_review_urls",set()) else {}
  resp=crawl_guard.public_get(getattr(local,"client",requests),url,timeout=(6,12),headers=HEADERS,**opts)
  if resp.status_code in (403,429): return None, f'HTTP {resp.status_code} (blokace / limit)'
  if resp.status_code>=300:return None, f'HTTP {resp.status_code}'
  if 'text/html' not in resp.headers.get('content-type','text/html'):return None, 'jiný typ obsahu'
  prefix=resp.text[:8000].lower()
  if any(t in prefix for t in BLOCK[1:]) or '<title>captcha' in prefix:return None, 'antibot/ověření návštěvníka'
  return resp, None
 except crawl_guard.UnsafeURL as e:
  return None,str(e)
 except requests.RequestException as e:
  return None, e.__class__.__name__


local=threading.local()

def get_url(url):
 resp,error=_get_once(url)
 if error in ('ConnectTimeout','ReadTimeout','Timeout','HTTP 502','HTTP 503','HTTP 504') and getattr(local,'retries',0)<2:
  local.retries=getattr(local,'retries',0)+1
  time.sleep(random.uniform(.6,1.3))
  return _get_once(url)
 return resp,error

def blocked(err):
 return bool(err and err.startswith(('HTTP 403','HTTP 429','antibot')))

def parse_jsonld(soup):
 products=[]
 for script in soup.select('script[type="application/ld+json"]'):
  try: obj=json.loads(script.string or script.get_text() or '{}')
  except (ValueError,TypeError):continue
  todo=[obj]
  while todo:
   x=todo.pop()
   if isinstance(x,list):todo.extend(x);continue
   if not isinstance(x,dict):continue
   if '@graph' in x:todo.append(x['@graph'])
   if 'itemListElement' in x:todo.append(x['itemListElement'])
   if 'item' in x:todo.append(x['item'])
   kind=x.get('@type') or []
   if not isinstance(kind,list):kind=[kind]
   if any(str(z).lower().endswith('product') for z in kind):products.append(x)
 return products


def accessory_or_single(name):
 n=clean_text(name).lower()
 if re.search(r'\b(?:hrac[íi] podlo[zž]k\w*|play\s?mat|a[ck]ryl\w* (?:box|for|obal)|ochranný pet box|black star promo|promo \(etb exclusive\))',n):return True
 if any(t in n for t in BAD_TERMS):return True
 # Standalone contents of a sealed box are not the box itself.
 if re.search(r'\b(?:kostk[ay]|kock[ay]|dice|coin|coins|mince|minc[ae]|deck box|dividers?|separátory|předělovače|booklet|hráčsk[áý] příručka|player.s guide|energy cards|energetické karty)\b',n):return True
 if re.search(r'\b(?:graded cards?|graded pokemon|psa|bgs|cgc|sgc)\s*(?:[0-9]|card|cert|graded)|\bgraded card\b|\b(?:cert\.?|certificate)\s*#?\s*\d{5,}\b',n):return True
 # Card numbers and explicit single-card titles; preserve sets such as Pokémon 151.
 if re.search(r'\b(?:promo kart[ay]|promo card|single card|kusová karta|jednotlivá karta|samostatná karta|only promo|promo only|bez boosterů|without boosters)\b',n):return True
 if re.search(r'\b(?:mep|svp|swshp?|smp?|xyp?|bwp?)\s*[- ]?\d{2,4}\b|\b\d{2,3}/\d{2,3}\b',n):return True
 if re.search(r'\b(?:sealed|holo|reverse|illustration rare)\b.{0,65}\bpromos?\b',n):return True
 return False

def nonsealed_title(name):
 return bool(re.search(r'\b(?:2\.?\s*jakost|druhá jakost|second quality|poškozen[áýé]|rozbalen[áýé]|bez f[oó]lie|unsealed|opened)\b',clean_text(name),re.I))

def category(name):
 n=clean_text(name).lower()
 n=re.sub(r'(?<=\w)[-–—_]+(?=\w)',' ',n)
 if not re.search(r'\bpok[eé]mon\b',n,re.I) or not re.search(r'elite trainer|\betb\b|booster\s*(?:box|display|bundle)|premium collection|figure collection|ultra premium|\bupc\b',n,re.I) or accessory_or_single(n) or crawl_guard.off_topic(n):return None
 if nonsealed_title(n):return None
 if re.search(r'\b(?:half|poloviční|18\s*(?:ks|packs?|boosterů)|case|prázdn[áýé]|empty|jumbo only)\b',n):return None
 if 'pokemon center' in n or 'pokémon center' in n:return 'pc_etb' if ('elite trainer' in n or re.search(r'\betb\b',n)) else None
 if 'booster box' in n or 'booster display' in n:
  sizes=re.findall(r'\b(\d+)\s*(?:boosters?|boosterů|boosterov|packs?|balíčků|balíčkov)\b',n)
  return None if sizes and any(int(x)!=36 for x in sizes) else 'booster_box'
 if 'booster bundle' in n:
  sizes=re.findall(r'\b(\d+)\s*(?:boosters?|boosterů|boosterov|packs?|balíčků|balíčkov)\b',n)
  return None if 'display' in n or sizes and any(int(x)!=6 for x in sizes) else 'bundle'
 if 'elite trainer' in n or re.search(r'\betb\b',n):
  return 'special_etb' if any(x in n for x in ('30th celebration','black bolt','white flare','prismatic','151','crown zenith','paldean fates','shrouded fable')) else 'etb'
 if 'premium collection' in n or 'figure collection' in n or 'ultra premium' in n or re.search(r'\bupc\b',n):return 'premium'
 return None


def native_amount(v, currency):
 s=re.sub(r'\s+','',str(v)).upper()
 formatted=bool(re.search(r'^(CZK|KČ|EUR|€)|(CZK|KČ|EUR|€)$',s))
 s=re.sub(r'^(CZK|KČ|EUR|€)|(CZK|KČ|EUR|€)$','',s)
 if currency=='CZK' and re.fullmatch(r'\d+,-',s):s=s[:-2]
 if re.fullmatch(r'\d{1,3}(\.\d{3})+,\d{1,2}',s) or (formatted and currency=='CZK' and re.fullmatch(r'\d{1,3}(\.\d{3})+',s)):s=s.replace('.','')
 if re.fullmatch(r'\d{1,3}(,\d{3})+\.\d{1,2}',s):s=s.replace(',','')
 if not re.fullmatch(r'\d+([.,]\d{1,2}|\.0{3,})?',s):return None
 p=float(s.replace(',','.'))
 return round(p,2) if 0<p<=100000 else None

def price_from_value(v):
 p=native_amount(v,'CZK')
 return p if p is not None and p>=100 else None

FX=None

def quote_offer(product):
 o=product.get('offers',{})
 if isinstance(o,list):o=o[0] if len(o)==1 else {}
 if not isinstance(o,dict) or 'aggregateoffer' in str(o.get('@type','')).lower():o={}
 spec=o.get('priceSpecification') or {}
 if isinstance(spec,list):spec=spec[0] if len(spec)==1 and isinstance(spec[0],dict) else {}
 if not isinstance(spec,dict) or spec.get('valueAddedTaxIncluded') is False:spec={}
 data=o if o.get('price') is not None else spec
 currency=str(data.get('priceCurrency') or o.get('priceCurrency') or '').upper()
 currency={'KČ':'CZK','€':'EUR'}.get(currency,currency)
 native=native_amount(data.get('price'),currency) if currency in ('CZK','EUR') else None
 p=None
 if native and currency=='CZK':p=native
 if native and currency=='EUR' and FX:p=round(native*FX['rate'],2)
 if p is not None and not 100<=p<=100000:p=None
 a=re.sub(r'[\s_-]','',str(o.get('availability')).lower().rstrip('/').split('/')[-1])
 if a in ('outofstock','soldout','discontinued','unavailable','vyprodáno','nenískladem','vypredané','niejeskladom','nedostupné'):status,ok='vyprodáno',False
 elif a in ('instock','limitedavailability','available','skladem','skladom'):status,ok='skladem',True
 elif a in ('storeonly','instoreonly'):status,ok='pouze na prodejnách',False
 elif a in ('preorder','presale','předprodej','předobjednávka','predobjednávka','predpredaj'):status,ok='předprodej',True
 else:status,ok='nepotvrzená dostupnost',None
 return p,status,ok,native,currency

def parse_offer(product):
 return quote_offer(product)[:3]

# Country markers in a product title are hard negative evidence even if the
# seller uses an English description template. Codes are case-insensitive in
# explicit language parameters, but uppercase/bracketed in ordinary titles.
FOREIGN_WORDS=r'\b(?:jp|jpn|japan(?:ese)?|jap|japon\w*|japanštin\w*|japonsk\w*|kórej\w*|indon[eé][sz]\w*|chn|kor|kr|korea(?:n)?|kore\w*|cn|china|chinese|čín\w*|čínsk\w*|něme\w*|neme\w*|deutsch|german|francouz\w*|francúz\w*|french|italian|španěl\w*|španiel\w*|spanish|italsk\w*|taliansk\w*|portuguese|česk\w*|čeština|slovenčin\w*|slovensk\w*)\b'
FOREIGN_CODES=r'\b(?:DE|FR|IT|ES|PT|KO|ZH|JA|CZ|CS|SK|CHT|CHS)\b'

def foreign_url(url):
 return bool(re.search(r'(?:^|[-_/])(?:jp|jpn|japan|japanese|korea|korean|china|chinese)(?:[-_/]|$)',urlparse(url).path,re.I))

def foreign_title(title):
 return bool(re.search(FOREIGN_WORDS,title,re.I) or re.search(FOREIGN_CODES,title) or
             re.search(r'[\[(]\s*(?:de|fr|it|es|pt|ko|zh|ja|cz|cs|sk|cht|chs)(?:[-_][a-z]+)?\s*[\])]',title,re.I))

def language(soup,prod,name,extra_fields=()):
 fields=list(extra_fields)
 for row in soup.select('tr, .product-property, .parameter, .product__info-container li, dt, .product-parameter, .detail-parameters li'):
  t=clean_text(row.get_text(' ',strip=True))
  if row.name=='dt' and row.find_next_sibling('dd'):t+=' '+row.find_next_sibling('dd').get_text(' ',strip=True)
  if re.match(r'^(jazyk( kariet| karet| produktu| hry| balení)?|language|jazyková verze|jazyková verzia|verze jazyka)\b',t,re.I) and len(t)<100:fields.append(t)
 props=prod.get('additionalProperty',[])
 for x in props if isinstance(props,list) else [props]:
  if isinstance(x,dict) and re.fullmatch(r'jazyk( kariet| karet| produktu)?|language|jazyková verze|jazyková verzia',str(x.get('name')),re.I):fields.append(str(x.get('value')))
 if isinstance(prod.get('inLanguage'),str):fields.append(prod['inLanguage'])
 desc=BeautifulSoup(str(prod.get('description') or ''),'html.parser').get_text(' ',strip=True)
 desc+=' '+' '.join(x.get('content','') for x in soup.select('meta[name="description"],meta[property="og:description"]'))
 # Product-specific descriptions, not footer, recommendations or global navigation.
 desc+=' '+' '.join(x.get_text(' ',strip=True) for x in soup.select('.p-short-description,.woocommerce-product-details__short-description,.product__description,.p-detail-description,.product-description,#description,#tab-description,[itemprop="description"]') if not x.find_parent(class_=re.compile(r'related|recommend|upsell',re.I)))
 desc=clean_text(desc)
 h=soup.find('h1')
 title=name+' '+(h.get_text(' ',strip=True) if h else '')
 title+=' '+' '.join(o.get_text(' ',strip=True) for o in soup.select('select[name="id"] option[value], variant-selects option[value], form.variations_form option[value]') if o.get('value','').strip())
 positive=r'\b(?:en(?:-gb|-us)?|eng|english|anglick\w*|angličtin\w*|anglictin\w*)\b'
 negative=FOREIGN_WORDS
 codes=FOREIGN_CODES
 descriptor=r'(?:verz[ei]|verzi[ae]|kart[yá]|kariet|vyd[aá]ní|vydanie|jazyk|variant[ay]|balení|balenie|edic[eií]|edition|version|cards|language|text)'
 explicit=r'(?:jazyk(?: karet| kariet| produktu)?|language)\s*[:–-]?\s*'
 # A guide/rulebook may be English even when the cards are not.
 positive_desc=re.sub(r'\b(?:anglick\w*|english)\s+(?:průvodce|sprievodca|návod|pravidla|guide|rulebook|manual)\b','',desc,flags=re.I)
 positive_desc=re.sub(r'\b(?:průvodce|sprievodca|návod|pravidla|guide|rulebook|manual)\b[^.!?;:]{0,80}?\b(?:v angličtin[ěe]|v anglickom jazyku|v anglickém jazyce|in english)\b','',positive_desc,flags=re.I)
 affirmative=bool(re.search(r'\b(?:anglick\w*|english)\s+'+descriptor+r'\b|\b(?:v angličtin[ěe]|v anglickom jazyku|v anglickém jazyce|in english|anglick[yěe])\b|\b'+explicit+positive,positive_desc,re.I))
 # A foreign-language mention in an unrelated sentence is not a product-language assertion.
 foreign_desc=bool(re.search(r'\b'+explicit+negative+r'|\b'+negative+r'\s+'+descriptor+r'|\b(?:neanglick\w*|není v angličtině|nie je v angličtine|not in english|non-english)\b',desc,re.I))
 # Remove explicit shop/region references from product names only for standard language codes.
 if foreign_title(title) or product_checks.foreign_section(soup) or foreign_desc or re.search(r'\b'+explicit+r'(?:de|fr|it|es|pt|ko|zh|ja|cz|cs|sk)\b',desc,re.I):return 'jiný jazyk nebo rozpor'
 if re.search(r'\b(?:asian|asia version)\b',title,re.I):return 'neověřená asijská varianta'
 if fields:
  if any(re.search(negative,x,re.I) or re.search(codes,x,re.I) for x in fields):return 'jiný jazyk nebo rozpor'
  if all(re.search(positive,x,re.I) for x in fields):return 'parametr EN'
  return 'nejednoznačný parametr'
 if re.search(positive,title,re.I):return 'název EN'
 if affirmative:return 'popis EN'
 return 'chybí EN'

class FreshPages:
 """Bounded per-store cache of successful HTML fetched during this run only.
 Never reuse yesterday's prices, errors, or a guessed URL alias.
 """
 def __init__(self,max_bytes=16_000_000):
  self.pages=OrderedDict();self.bytes=0;self.limit=max_bytes;self.hits=0
 def remember(self,url,resp,size=None):
  if not same_host(resp.url,url) or crawl_guard.reject_reason(resp.url):return
  if size is None:size=len(resp.text)*4
  if size>self.limit:return
  for key in dict.fromkeys((url_key(url),url_key(resp.url))):
   if key in self.pages:self.bytes-=self.pages.pop(key)[1]
   while self.pages and self.bytes+size>self.limit:
    self.bytes-=self.pages.popitem(last=False)[1][1]
   self.pages[key]=(resp,size);self.bytes+=size
 def get(self,url):
  key=url_key(url)
  if key not in self.pages:return None
  self.pages.move_to_end(key);self.hits+=1
  return self.pages[key][0]


def product_detail(url, shop_name, expected_name=None):
 reason=crawl_guard.reject_reason(url)
 if reason:return None,reason
 if expected_name and crawl_guard.off_topic(expected_name):return None,'mimo Pokémon TCG'
 cache=getattr(local,'fresh_pages',None)
 resp=cache.get(url) if cache is not None else None
 if resp is None:
  resp,error=get_url(url)
  if error:return None,error
  if cache is not None and url_key(url)!=url_key(resp.url):cache.remember(url,resp)
 if not resp.url.startswith(('http://','https://')) or not same_host(resp.url,url):return None,'jiná doména'
 if crawl_guard.reject_reason(resp.url):return None,crawl_guard.reject_reason(resp.url)
 soup=BeautifulSoup(resp.text,'html.parser')
 def val(node):
  return clean_text(node.get('content') or node.get('href') or node.get_text(' ',strip=True)) if node else ''
 def meta(k):return val(soup.select_one(f'meta[property="{k}"],meta[name="{k}"]'))
 adapter=store_adapters.identify(soup,resp.url)
 if adapter and adapter.get('damaged'):return None,'poškozené balení'
 source_host=store_adapters.host(resp.url)
 if source_host in ('onderhaus.cz','pokehall.cz','lidl.cz'):
  if not store_adapters.valid_candidate_path(resp.url) or url_key(url)!=url_key(resp.url):return None,'nesouhlasí URL produktu'
  if source_host!='lidl.cz' and not adapter:return None,'neověřený produkt nebo nabídka'
 if source_host=='allegro.cz':
  offer_id=store_adapters.allegro_id(url)
  if not offer_id or offer_id!=store_adapters.allegro_id(resp.url):return None,'změněná nebo chybějící nabídka Allegro'
 if source_host in ('kaufland.cz','rohlik.cz') and urlparse(url).path.rstrip('/')!=urlparse(resp.url).path.rstrip('/'):return None,'nesouhlasí URL produktu'

 title=(adapter['title'] if adapter else '') or val(soup.find('h1')) or meta('og:title') or val(soup.title)
 if re.search(r'naše stránky se právě opravují|site under maintenance|web je v údržbě',title,re.I):return None,'údržba / neproduktová stránka'
 if store_adapters.najada_listing(resp.url) or store_adapters.listing_hint(soup,resp.url):return None,'seznam / více produktů'
 products=[p for p in parse_jsonld(soup) if not store_adapters.reject_unrelated_schema(soup,resp.url,p)]
 if len(products)>1:
  products=[p for p in products if p.get('url') and store_adapters.same_product_path(resp.url,urljoin(resp.url,str(p['url'])),soup)]
  if len(products)!=1:return None,'seznam / více produktů'
 prod=products[0] if products else {}
 name=clean_text(str(prod.get('name') or title))
 if store_adapters.host(resp.url)=='nakamacards.cz' and soup.select_one('body.single-product') and name.startswith(title+' |'):
  name=title
 if source_host=='manavault.cz':
  m=re.fullmatch(r'/produkt/(-?\d+)-[^/]+/?',urlparse(resp.url).path)
  if not m or m.group(1)!=str(prod.get('sku')) or not store_adapters.pokemon_brand(prod):return None,'neověřené SKU nebo značka'
  if not re.search('pok[eé]mon',name,re.I):name='Pokémon '+name
 if source_host in ('luxor.cz','cernyrytir.cz') and not prod and not soup.find('h1') and not soup.find('a',href=True):return None,'detail vyžaduje JavaScript'
 typ=category(name)
 if not typ and not re.search('pok[eé]mon',name,re.I) and (category(title) or store_adapters.pokemon_detail_evidence(soup,prod,resp.url)):
  if not crawl_guard.off_topic(name) and category('Pokémon '+name):name='Pokémon '+name;typ=category(name)
 if source_host=='kaufland.cz' and typ=='etb' and re.search(r'\b30th\b',name,re.I):typ='special_etb'
 if nonsealed_title(title) or nonsealed_title(name):return None,'jiný stav produktu'
 if accessory_or_single(title) or accessory_or_single(name):return None,'příslušenství / jednotlivá karta'
 if crawl_guard.off_topic(title) or crawl_guard.off_topic(name):return None,'mimo Pokémon TCG'
 if typ in ('booster_box','bundle') and product_checks.loose_pack(soup,prod):return None,'cena za jednotlivý booster'
 extra=None
 if not typ:
  typ=product_checks.extra_product(resp.url,name)
  if typ:extra='tin mimo limity' if typ=='tin' else 'samostatný booster'
 if not typ and source_host=='onderhaus.cz' and re.search(r'\b1 booster balíček\b',name,re.I):
  typ='single_booster';extra='samostatný booster'
 if not typ and source_host=='lidl.cz' and re.fullmatch(r'Pok[eé]mon TCG: 30th Celebration Poster',name,re.I) and str(prod.get('sku'))==urlparse(resp.url).path.rstrip('/').split('/')[-1][1:]:
  typ='poster_collection';extra='online • poster'
 if not typ:return None,'mimo kategorii'
 # Colectio database minimum, not a seller's verified price or sealed condition.
 # Keep it separate from current retailer offers, alerts and historical deals.
 if store_adapters.host(resp.url)=='colectio.com':
  if not store_adapters.valid_candidate_path(resp.url) or not store_adapters.pokemon_detail_evidence(soup,prod,resp.url):return None,'tržiště / neověřený databázový předmět'
  if not isinstance(prod.get('url'),str) or not store_adapters.same_product_path(resp.url,urljoin(resp.url,prod['url']),soup):return None,'nesouhlasí URL produktu'
  summary=prod.get('offers')
  if not isinstance(summary,dict) or summary.get('@type')!='AggregateOffer' or summary.get('priceCurrency')!='CZK':return None,'tržiště / bez doloženého minima'
  count=str(summary.get('offerCount',''))
  minimum=price_from_value(summary.get('lowPrice'))
  maximum=price_from_value(summary.get('highPrice'))
  if not count.isdigit() or int(count)<1 or minimum is None or maximum is None or maximum<minimum:return None,'tržiště / bez doloženého minima'
  lang=language(soup,prod,name)
  if foreign_url(resp.url) or lang=='jiný jazyk nebo rozpor':return None,'jiný jazyk nebo rozpor'
  return dict(store=shop_name,title=name,category=typ,price=None,currency=None,native_price=None,native_currency=None,availability='minimum tržiště / neověřeno',stock_verified=False,english_verified=False,language_evidence=lang,url=resp.url,source='Colectio: souhrn tržiště',threshold=LIMITS[typ],eligible=False,value_review_needed=False,packs=PACKS.get(typ),per_pack=None,marketplace_min_price=minimum,marketplace_offer_count=int(count)),None

 if re.search(r'\b(?:case|half|empty|18\s*(?:ks|packs?|boosterů))\b',title,re.I):return None,'jiné balení'
 if category(title) and category(title)!=typ and not (source_host=='kaufland.cz' and category(title)=='etb' and typ=='special_etb' and re.search(r'\b30th\b',title,re.I)):return None,'rozpor kategorie'
 widgets=soup.select('form.variations_form,variant-selects,variant-radios,select[name="id"],.p-detail-inner .variant-list')
 variant=store_adapters.variant_offer(soup,resp.url) if widgets else None
 for widget in ([] if variant else widgets):
  # Permit only a sole explicitly identified option; no price guess across variants.
  selects=[widget] if widget.name=='select' else widget.select('select')
  if not selects or widget.name=='variant-radios' or widget.select('input[type="radio"]'):return None,'varianty produktu'
  if any(len([o for o in sel.select('option') if o.get('value','').strip() and not o.has_attr('disabled')])!=1 or len([o for o in sel.select('option') if o.get('value','').strip()])!=1 for sel in selects):return None,'varianty produktu' 
 if prod.get('url') and isinstance(prod['url'],str):
  canonical=urljoin(resp.url,prod['url'])
  if not store_adapters.same_product_path(resp.url,canonical,soup):return None,'nesouhlasí URL produktu'
  selected=dict(meaningful_query(resp.url)).get('variant')
  declared=dict(meaningful_query(canonical)).get('variant')
  if selected and declared and selected!=declared:return None,'nesouhlasí varianta URL'
 offers=prod.get('offers')
 condition=offers[0] if isinstance(offers,list) and len(offers)==1 else offers
 seller=(adapter or {}).get('seller')
 if source_host in ('kaufland.cz','allegro.cz'):
  if not isinstance(condition,dict) or condition.get('@type')!='Offer':return None,'tržiště / nejednoznačná nabídka'
  merchant=condition.get('seller')
  seller=merchant.get('name') if isinstance(merchant,dict) else None
  if not isinstance(seller,str) or not seller.strip():return None,'tržiště / chybí prodejce'
  target=urljoin(resp.url,str(condition.get('url') or ''))
  if source_host=='kaufland.cz' and not store_adapters.same_product_path(resp.url,target,soup):return None,'nesouhlasí URL nabídky'
  if source_host=='allegro.cz' and (not condition.get('url') or store_adapters.allegro_id(target)!=offer_id):return None,'neověřené ID nabídky Allegro'
 if isinstance(condition,dict) and condition.get('url') and isinstance(condition['url'],str):
  selected=dict(meaningful_query(resp.url)).get('variant')
  declared=dict(meaningful_query(urljoin(resp.url,condition['url']))).get('variant')
  if selected and declared and selected!=declared:return None,'nesouhlasí varianta URL'
 if isinstance(condition,dict) and condition.get('itemCondition') and str(condition['itemCondition']).lower().rstrip('/').split('/')[-1] in ('usedcondition','damagedcondition','refurbishedcondition'):return None,'jiný stav produktu'
 if not variant and (isinstance(offers,list) and len(offers)>1 or isinstance(offers,dict) and ('lowPrice' in offers or 'aggregateoffer' in str(offers.get('@type')).lower())):return None,'více variant / souhrnná cena'
 if variant and extra:return None,'varianty produktu'
 code=product_checks.identifier(soup,prod)
 if variant:
  # Source price & availability are tied to the same explicit variant, not OG or JSON-LD aggregates.
  p,status,ok,native,currency=quote_offer({'offers':{'price':variant['price'],'priceCurrency':variant['currency'],'availability':variant['availability']}})
  if currency=='EUR' and not FX:return None,'chybí kurz EUR'
  lang=language(soup,prod,name)
  if foreign_url(resp.url):lang='jiný jazyk nebo rozpor'
  en=lang in ('parametr EN','název EN','popis EN')
  qualified=bool(ok and p and p<=LIMITS[typ] and en and not variant['cosmetic_review'])
  packs=PACKS.get(typ)
  return dict(store=shop_name,title=name+' — '+variant['label'],category=typ,price=p,currency='CZK' if p else None,native_price=native,native_currency=currency,fx_date=FX['date'] if currency=='EUR' and FX else None,availability=status,stock_verified=ok is True,english_verified=en,language_evidence=lang,url=resp.url,source='Adaptér: Shoptet varianta',threshold=LIMITS[typ],eligible=qualified and typ!='premium',value_review_needed=qualified and typ=='premium',packs=packs,per_pack=round(p/packs,2) if packs and p else None,variant_code=variant['code'],variant_label=variant['label'],condition_review=variant['cosmetic_review']),None
 sources=[]
 if adapter:
  if adapter['conflict']:return None,'rozpor ceny nebo skladu'
  if adapter['price'] or adapter['availability']:
   sources.append(('Adaptér: '+adapter['label'],quote_offer({'offers':{'price':adapter['price'],'priceCurrency':adapter['currency'],'availability':adapter['availability']}})))
 if prod:sources.append(('JSON-LD',quote_offer(prod)))
 if meta('og:type').lower() in ('product','product.item'):
  sources.append(('OpenGraph',quote_offer({'offers':{'price':meta('product:price:amount') or meta('og:price:amount'),'priceCurrency':meta('product:price:currency') or meta('og:price:currency'),'availability':meta('product:availability') or meta('og:availability')}})))
 blocks=soup.select('[itemtype$="/Offer"]')
 if len(blocks)==1 and (blocks[0].find_parent(attrs={'itemtype': re.compile('/Product$')}) or products or meta('og:type')=='product'):
  b=blocks[0]
  sources.append(('Microdata',quote_offer({'offers':{k:val(b.select_one(f'[itemprop="{k}"]')) for k in ('price','priceCurrency','availability')}})))
 for b in soup.select('.p-detail-inner,.product-info,.summary.entry-summary,.product__info-container')[:1]:
  if not soup.find('h1') or b.find_parent(class_='products'):continue
  def single(selector):
   nodes=b.select(selector)
   return val(nodes[0]) if len(nodes)==1 else ''
  price=single('.price-final-holder,.price-final > strong:not(:has(.price-final-holder)),.price > .woocommerce-Price-amount,.price-item--regular')
  stock=single('.availability-label,.stock,.product__inventory')
  stock=store_adapters.stock_word(stock) or ('instock' if stock.casefold()=='skladem, ihned k odeslání' else stock)
  if re.search(r'^(?:Kč|CZK|€|EUR)|(?:Kč|CZK|€|EUR)$',price,re.I):
   sources.append(('Detail HTML',quote_offer({'offers':{'price':price,'priceCurrency':'EUR' if re.search(r'^(?:€|EUR)|(?:€|EUR)$',price,re.I) else 'CZK','availability':stock}})))
 if not sources:return None,'bez dat nabídky'
 if isinstance(offers,dict) and offers.get('priceCurrency') and str(offers['priceCurrency']).upper() not in ('CZK','KČ','EUR','€'):return None,'jiná měna'
 if isinstance(offers,dict) and str(offers.get('priceCurrency')).upper()=='EUR' and not FX:return None,'chybí kurz EUR'
 if len(soup.select('[itemtype$="/Product"]'))>1 and not products and not meta('og:type')=='product':return None,'seznam / více produktů'
 if len({(n,c) for _,(p,a,k,n,c) in sources if n is not None})>1 or len({a for _,(p,a,k,n,c) in sources if k is not None})>1:return None,'rozpor ceny nebo skladu'
 source,(p,status,ok,native,currency)=max(sources,key=lambda x:(bool(x[1][0]),x[1][2] is not None,bool(x[1][3])))
 if native and not p and currency=='EUR' and not FX:return None,'chybí kurz EUR'
 # The audited NakamaCards page explicitly says backorder in its product body.
 # Generic OpenGraph "in stock" is not sufficient against this exact product signal.
 if store_adapters.host(resp.url)=='nakamacards.cz' and soup.select_one('body.single-product.onbackorder'):
  status,ok='na objednávku / nepotvrzeno',None
 branch_status=store_adapters.branch_purchase_status(soup,resp.url,prod)
 if branch_status:
  status,ok='pouze na prodejnách',False
 lang=language(soup,prod,name,adapter['fields'] if adapter else ())
 if foreign_url(resp.url):lang='jiný jazyk nebo rozpor'
 en=lang in ('parametr EN','název EN','popis EN')
 qualified=bool(not extra and ok and p and p<=LIMITS[typ] and en)
 packs=PACKS.get(typ)
 offer_url=resp.url
 if prod.get('url') and isinstance(prod['url'],str):
  canonical=urljoin(resp.url,prod['url'])
  if urlparse(canonical).path.rstrip('/')!=urlparse(resp.url).path.rstrip('/') and store_adapters.same_product_path(resp.url,canonical,soup):
   # canonical same product path, keep request query; an explicit offer variant must agree.
   from urllib.parse import urlunparse
   q=urlparse(resp.url).query
   if q and urlparse(canonical).query and q!=urlparse(canonical).query:return None,'nesouhlasí varianta URL'
   offer_url=urlunparse(urlparse(canonical)._replace(query=q or urlparse(canonical).query,fragment=''))
   if crawl_guard.reject_reason(offer_url) or (urlparse(resp.url).scheme=='https' and urlparse(offer_url).scheme!='https'):return None,'neplatná kanonická URL'
 if extra or seller or source_host=='rohlik.cz':
  if source_host=='allegro.cz':offer_url='https://allegro.cz/nabidka/'+urlparse(resp.url).path.split('/')[-1] if '/nabidka/' in resp.url else resp.url.split('?')[0]+'?offerId='+offer_id
  return dict(store=shop_name,title=name,category=typ,price=p,currency='CZK' if p else None,native_price=native,native_currency=currency,availability=status,stock_verified=False,english_verified=en,language_evidence=lang,url=offer_url,source=source,threshold=LIMITS.get(typ),eligible=False,value_review_needed=False,packs=packs,per_pack=None,condition_review=True,seller=seller,gtin=code,offer_id=offer_id if source_host=='allegro.cz' else None,review_channel='tržiště' if seller else extra or 'regionální sklad'),None
 return dict(store=shop_name,title=name,category=typ,gtin=code,branch_status=branch_status,price=p,currency='CZK' if p else None,native_price=native,native_currency=currency,fx_date=FX['date'] if currency=='EUR' and FX else None,availability=status,stock_verified=ok is True,english_verified=en,language_evidence=lang,url=offer_url,source=source,threshold=LIMITS[typ],eligible=qualified and typ!='premium',value_review_needed=qualified and typ=='premium',packs=packs,per_pack=round(p/packs,2) if packs and p else None),None


def manual_candidate(o):
 return bool(o.get('stock_verified') and o.get('price') and o['price']<=o['threshold'] and (o.get('condition_review') or o.get('language_evidence') in ('chybí EN','nejednoznačný parametr')) and o.get('language_evidence')!='jiný jazyk nebo rozpor')

def outcome(o):
 if o.get('gtin_conflict'):return 'rozpor GTIN'
 if o.get('marketplace_min_price') is not None:return 'minimum tržiště / neověřeno'
 if o.get('review_channel'):return o['review_channel']+' / '+o['availability']+' / '+o['language_evidence']
 if not o['price']:return 'chybí cena v Kč'
 if not o['stock_verified']:return o['availability'] or 'chybí sklad'
 if o.get('condition_review'):return 'ověřit stav varianty'
 if not o['english_verified']:return o['language_evidence']
 if o['value_review_needed']:return 'k ocenění'
 return 'v limitu' if o['eligible'] else 'nad limitem'

# Crawl only category/listing pages; every price still comes from a distinct product detail.
CATEGORY_LINK = re.compile(r'(pokemon|pok[eé]mon|\betb\b|elite.trainer|booster|sealed|karetn[ií]|kart[iy]|tcg)', re.I)
EXCLUDE_LINK = re.compile(r'(singles|kusov[eé]|jednotliv[eé]|p[oó]ukaz|obaly|doplnky|p[rř][ií]slu[sš]enstv[ií]|blog|contact|kontakt|login|registrace|\?add-to-cart)', re.I)
PAGINATION = re.compile(r'(?:[?&](?:page|paged|pagenumber|strana|offset)=|/(?:strana-|pg-|page/)\d+(?:/|[?#]|$))', re.I)
NAV_PAGE_LIMIT = 60
NAV_CATEGORY_LIMIT = 12
NAV_FACET_LIMIT = 8
NAV_CARRY_LIMIT = 6
NAV_BACKLOG_LIMIT = 1000
TRACKING_KEYS = {'gclid','fbclid','msclkid','yclid','referrer'}
DISPLAY_KEYS = {'sort','sortby','sorting','order','orderby','direction','view','display','layout','per_page','perpage','pagesize','limit'}
PAGE_KEYS = {'page','paged','pagenumber','strana','offset','cursor','page_token','pagetoken','after','before'}
OFF_TOPIC_GAMES = {'mtg','magic','magic-the-gathering','yugioh','yu-gi-oh','lorcana','one-piece','onepiece','digimon','flesh-and-blood','star-wars','starwars'}

def meaningful_query(url):
 return [(k,v) for k,v in parse_qsl(urlparse(url).query,keep_blank_values=True) if k.lower() not in TRACKING_KEYS and not k.lower().startswith('utm_')]

@lru_cache(maxsize=32768)
def url_key(url):
 """Deduplicate fragments, tracking parameters and reordered unique query keys.
 Keep all unknown/variant parameters and the original URL for actual requests.
 """
 u=urlparse(url);q=meaningful_query(url)
 if store_adapters.host(url)=='allegro.cz':
  ident=store_adapters.allegro_id(url)
  if ident:return (u.scheme,'allegro.cz','/offer/'+ident,())
 if len({k for k,v in q})==len(q):q=sorted(q)
 return (u.scheme.lower(),u.netloc.lower(),u.path,tuple(q))

def navigation_ignored(url):
 if crawl_guard.reject_reason(url):return True
 u=urlparse(url)
 q=meaningful_query(url)
 # Explicitly unrelated game collections and non-product page display modes.
 if any(k.lower() in ('game','tcg','brand') and v.lower().replace(' ','-') in OFF_TOPIC_GAMES for k,v in q):return True
 if any(k.lower() in DISPLAY_KEYS for k,v in q):return True
 if store_adapters.host(url)=='cardverse.cz' and any(k.lower()=='lang' for k,v in q):return True
 if store_adapters.host(url)=='bscom.cz' and u.path.startswith('/images/'):return True
 if store_adapters.host(url)=='megaknihy.cz' and (re.search(r'/(?:recenze|hodnoceni|diskuze)\.html$',u.path,re.I) or u.path.rstrip('/')=='/autentifikace'):return True
 return bool(re.search(r'(?:^|/|[-_])(?:single-karty|single-cards|lego-pokemon|etb-sleeves)(?:/|[-_]|$)',u.path,re.I) or
             re.search(r'(?:^|/)(?:pokemon-)?(?:alba|albumy|albums?|binders?|kostky|dice|obaly|sleeves|pouzdra|toploaders?|prislusenstvi|prislusenstvo|doplnky|clanky|articles?|recenze)(?:/|$)',u.path,re.I))

def navigation_bucket(url,rank):
 q=meaningful_query(url)
 if any(k.lower() not in PAGE_KEYS for k,v in q):return 'facet'
 return 'page' if rank<2 else 'category'


def same_host(a,b):
 return crawl_guard.same_host(a,b)


def listing_url(url):
 path=urlparse(url).path.lower().rstrip('/')
 return bool(store_adapters.listing_path(url) or store_adapters.najada_listing(url) or re.search(r'/product-category/|/kategorie-produktu/',path) or re.search(r'/collections/[^/]+$',path) or
             (store_adapters.host(url)=='toredo.cz' and path in ('/edice','/booster-boxy','/elite-trainer-boxy')) or
             (store_adapters.host(url) in ('nerdius.cz','zardo.cards') and not path.startswith('/p/')))

def get_candidates(soup,base,max_items,products=None):
 seen=set();candidates=[]
 for prod in (parse_jsonld(soup) if products is None else products):
  n=clean_text(prod.get('name',''))
  if not category(n) and not ((store_adapters.pokemon_brand(prod) or store_adapters.scoped_listing(base)) and not crawl_guard.off_topic(n) and category('Pokémon '+n)):continue
  u=prod.get('url') or ''
  if not u and isinstance(prod.get('offers'),dict):u=prod['offers'].get('url','')
  if isinstance(u,str) and u:
   link=crawl_guard.resolve_link(base,u)
   if link:candidates.append((link,n))
 for a in soup.find_all('a',href=True):
  name=clean_text(a.get_text(' ',strip=True) or (a.find('img').get('alt','') if a.find('img') else ''))
  href=a.get('href','')
  if not href or href.startswith(('javascript:','mailto:','#')):continue
  if EXCLUDE_LINK.search(href) or accessory_or_single(name) or crawl_guard.off_topic(name):continue
  sku_label=a.find(attrs={'data-micro':'name'}) if a.get('data-micro')=='url' else None
  scoped_sku=bool(sku_label and store_adapters.scoped_listing(base) and category('Pokémon '+clean_text(sku_label.get_text(' ',strip=True))))
  scoped_woo=bool(store_adapters.scoped_listing(base) and store_adapters.woo_card(a,base) and category('Pokémon '+name))
  scoped_product=bool(store_adapters.scoped_listing(base) and store_adapters.host(base)=='nakamacards.cz' and re.match(r'^/produkt/[^/]+/?$',urlparse(urljoin(base,href)).path) and category('Pokémon '+name))
  scoped_verified_card=bool(store_adapters.scoped_listing(base) and category('Pokémon '+name) and ((store_adapters.host(base)=='cardsworld.cz' and a.get('data-link')=='product' and a.get('data-selector')=='name') or (store_adapters.host(base)=='colectio.com' and 'card__name__link' in a.get('class',[]) and store_adapters.valid_candidate_path(urljoin(base,href)))))
  local_card=(store_adapters.host(base)=='onderhaus.cz' and re.search('pok[eé]mon',name,re.I) or store_adapters.host(base)=='pokehall.cz' and category('Pokémon '+name)) and store_adapters.valid_candidate_path(urljoin(base,href))
  mana_stock=store_adapters.host(base)=='manavault.cz' and dict(meaningful_query(base)).get('game')=='pokemon' and href.startswith('/produkt/') and bool(re.search(r'booster|tin\b|elite trainer|collection|bundle',name,re.I))
  if not (mana_stock or product_checks.extra_product(base,name) or local_card or category(name) or (SITE_HINT.search(href) and CATEGORY_HINT.search(href)) or scoped_sku or scoped_woo or scoped_product or scoped_verified_card):continue
  url=crawl_guard.resolve_link(base,href)
  if not url.startswith(('http://','https://')) or not same_host(url,base):continue
  candidates.append((url,name))
 result=[]
 for u,n in candidates:
  u=urldefrag(u)[0]
  if crawl_guard.reject_reason(u) or url_key(u) in seen or listing_url(u) or PAGINATION.search(u) or navigation_ignored(u) or not u.startswith(('https://','http://')) or not same_host(u,base):continue
  if not store_adapters.valid_candidate_path(u):continue
  seen.add(url_key(u));result.append((u,n))
  if max_items and len(result)>=max_items:break
 return result


def category_pages(soup,base,max_items=6):
 """Discover relevant navigation/category/pagination links, without blindly crawling entire shops."""
 found=[];seen=set()
 for a in soup.find_all('a',href=True):
  href=a.get('href','');name=clean_text(a.get_text(' ',strip=True))
  if not href or href.startswith(('javascript:','mailto:','#')) or crawl_guard.off_topic(name):continue
  link=crawl_guard.resolve_link(base,href)
  if crawl_guard.reject_reason(link) or not link.startswith(('https://','http://')) or url_key(link) in seen or not same_host(link,base) or EXCLUDE_LINK.search(link) or navigation_ignored(link):continue
  # A navigation entry such as 'Pokémon ETB' may look like a product name.
  # The candidate list will inspect it as a product if appropriate; still visit as category.
  if not (CATEGORY_LINK.search(name) or CATEGORY_LINK.search(urlparse(link).path) or PAGINATION.search(link)):continue
  if url_key(link)==url_key(base):continue
  if store_adapters.host(base)=='colectio.com' and not store_adapters.listing_path(link):continue
  if PAGINATION.search(link) and not CATEGORY_LINK.search(link+' '+base):continue
  seen.add(url_key(link));found.append(link)
  if max_items and len(found)>=max_items:break
 return found


def load_entrypoints():
 p=ROOT/'data/entrypoints.csv'
 if not p.exists():return {}
 with p.open(encoding='utf-8-sig',newline='') as f:
  out={}
  for r in csv.DictReader(f):
   if r['category_url'].strip():out.setdefault(int(r['id']),[]).append(r['category_url'].strip())
  return out


def load_reviewed_links():
 """URL-only research hints. No price, language, identity or inventory from search."""
 p=ROOT/'data/reviewed_links.csv'
 if not p.exists():return {}
 out={}
 with p.open(encoding='utf-8-sig',newline='') as f:
  for row in csv.DictReader(f):
   link=row['url'].strip();kind=row['kind']
   if kind not in ('product','category','primary_category') or not link.startswith('https://') or crawl_guard.reject_reason(link) or navigation_ignored(link):continue
   if kind=='product' and (listing_url(link) or PAGINATION.search(link) or not store_adapters.valid_candidate_path(link)):continue
   out.setdefault(int(row['id']),[]).append((kind,link))
 return out


def prioritize_candidates(found, max_products):
 """Spread limited detail checks across product types instead of first 8 sitemap links.

 Candidate discovery is a partial index; never count a candidate as a verified offer.
 Stable order within each type keeps repeated scans reproducible.
 """
 order=('etb','bundle','booster_box','pc_etb','premium','other')
 max_products=max_products or len(found)
 groups={key:deque() for key in order}
 for link,label in found:
  # Slugs often carry the product type even when the sitemap has no title.
  name=clean_text(label+' '+urlparse(link).path.replace('-',' ').replace('_',' ').replace('/',' ')).lower()
  if 'pokemon center' in name and ('etb' in name or 'elite trainer' in name):kind='pc_etb'
  elif re.search(r'elite\s+trainer|\betb\b',name):kind='etb'
  elif re.search(r'booster\s+bundle',name):kind='bundle'
  elif re.search(r'booster\s+(box|display)',name):kind='booster_box'
  elif re.search(r'premium\s+collection|figure\s+collection|ultra\s+premium|\bupc\b',name):kind='premium'
  else:kind='other'
  groups[kind].append((link,label))
 result=[]
 while len(result)<max_products and any(groups.values()):
  for kind in order:
   if groups[kind] and len(result)<max_products:
    result.append(groups[kind].popleft())
 return result


def mark_duplicate_stores(stores):
 """Preserve all checklist IDs but avoid rescanning the confirmed 121 -> 107 alias."""
 by_id={int(row['id']):row for row in stores}
 alias=by_id.get(121);primary=by_id.get(107)
 if alias and primary and alias['url'] and primary['url'] and same_host(alias['url'],'https://pokectcg.cz/') and same_host(primary['url'],alias['url']):
  alias['_duplicate_of']=107


def scan_store(shop,max_products):
 # One worker per store. Reuse its TCP/TLS connections, never share cookies across stores.
 with requests.Session() as client:
  local.client=client;local.fresh_pages=FreshPages();local.guarded_review_urls=set();local.guard_catalog_store=False
  try:
   with catalog_sources.use_session(client),crawl_guard.count_requests() as requests_count:
    result=_scan_store(shop,max_products)
    result['http_requests']=requests_count[0]
    if result.get('site') and result['state'] not in ('manual_source','duplicate_store','invalid_url'):
     until=crawl_guard.retry_until(result['site'])
     if until>time.time():result['retry_after_until']=until
    return result
  finally:
   del local.client,local.fresh_pages,local.guarded_review_urls,local.guard_catalog_store

def _scan_store(shop,max_products):
 started=time.monotonic()
 local.retries=0;shop=dict(shop)
 name=shop['name'];url=shop['url'].strip() or KNOWN_URLS.get(name,'')
 result={'id':int(shop['id']),'store':name,'site':url,'state':'not_checked','reason':'','candidates':0,'products_checked':0,'offers':[], 'pages_checked':0,'category_pages_checked':0,'checked_urls':[], 'platform':'unknown', 'catalog_endpoints':[], 'feed_candidates':0, 'discovery_requests':0, 'discovery_errors':[], 'elapsed_seconds':0.0, 'candidates_skipped':0,'detail_log':[],'blocked':False}
 if shop.get('_duplicate_of'):
  result.update(state='duplicate_store',duplicate_of=shop['_duplicate_of'],reason=f'Duplicitní záznam – skenuje se pod ID {shop["_duplicate_of"]}',elapsed_seconds=round(time.monotonic()-started,2))
  return result
 if not url:
  result.update(state='missing_url',reason='V databázi není doložená URL prodejce; chybí a nelze ji bezpečně odhadovat')
  result['elapsed_seconds']=round(time.monotonic()-started,2)
  return result
 if not url.startswith(('http://','https://')):
  result.update(state='invalid_url',reason='Neplatná URL');result['elapsed_seconds']=round(time.monotonic()-started,2);return result
 if shop.get('type')=='Ruční zdroj':
  reason='Pouze Instagram, potvrzeno uživatelem; bez automatického skenu.' if store_adapters.host(url)=='instagram.com' else shop.get('notes') or 'Ruční ověření; bez automatického skenu.'
  result.update(state='manual_source',reason=reason,elapsed_seconds=round(time.monotonic()-started,2))
  return result
 if isinstance(shop.get('_retry_after_until'),(float,int)) and shop['_retry_after_until']>time.time():
  crawl_guard.pause_until(url,shop['_retry_after_until'])
  result.update(state='unavailable',blocked=True,reason='HTTP 429/503 – čeká se na Retry-After',navigation_backlog=shop.get('_navigation_backlog',[]),detail_backlog=shop.get('_detail_backlog',[]))
  return result
 # Confirmed category seeds; keep all checklist entries and always retain root as fallback.
 entries=ENTRYPOINTS.get(int(shop['id']),[])
 if isinstance(entries,str):entries=[entries]
 seeds=list(dict.fromkeys(entries+[url]))
 categories={};queued={};visited=set();errors=[];found=[];found_set=set();any_page=False;platform='unknown'
 # A heap per budget avoids repeatedly sorting/re-parsing thousands of pending URLs.
 heaps={bucket:[] for bucket in ('page','category','facet')};serial={};product_keys=set()
 result['navigation_product_skips']=0
 result['reviewed_links_added']=0
 result['reviewed_links_skipped']=0
 result['maintenance']=False
 reviewed=False
 def push(link,rank):
  if link not in serial:serial[link]=len(serial)
  categories[link]=rank
  heapq.heappush(heaps[navigation_bucket(link,rank)],(rank,serial[link],link))
 def is_product_nav(link,rank):
  # Only skip normal navigation to a URL positively identified by product data.
  # Pagination, unknown sitemap entries, variants and ambiguous categories stay.
  return rank>=2 and url_key(link) in product_keys and not listing_url(link) and not PAGINATION.search(link)
 def next_link(bucket):
  heap=heaps[bucket]
  while heap:
   rank,_,link=heap[0]
   if categories.get(link)!=rank:heapq.heappop(heap);continue
   if url_key(link) in visited or is_product_nav(link,rank):
    heapq.heappop(heap);categories.pop(link)
    if is_product_nav(link,rank) and url_key(link) not in visited:result['navigation_product_skips']+=1
    continue
   return link,rank
  return None
 def enqueue(link,rank):
  if not link or not link.startswith(('https://','http://')) or not same_host(link,url) or EXCLUDE_LINK.search(link) or navigation_ignored(link):return
  key=url_key(link)
  if key in visited:return
  old=queued.get(key)
  if old is not None:
   if old in categories and rank<categories[old]:push(old,rank)
   return
  if is_product_nav(link,rank):
   queued[key]=link;result['navigation_product_skips']+=1;return
  queued[key]=link;push(link,rank)
 def inspect_page(page,is_category=False):
  nonlocal any_page,platform
  if not page or crawl_guard.reject_reason(page) or url_key(page) in visited or result['blocked'] or not same_host(page,url):return
  visited.add(url_key(page))
  resp,err=get_url(page)
  if err:
   result['navigation_errors']=result.get('navigation_errors',0)+1
   result['blocked']=blocked(err);errors.append(f'{page}: {err}')
   return
  if not same_host(resp.url,url) or crawl_guard.reject_reason(resp.url):
   result['navigation_errors']=result.get('navigation_errors',0)+1
   errors.append(f'{page}: jiná doména');return
  any_page=True;result['pages_checked']+=1
  if is_category:result['category_pages_checked']+=1
  result['checked_urls'].append(resp.url)
  page_text=resp.text
  if store_adapters.host(resp.url) in ('digihry.sk','bhakti.cz') and urlparse(resp.url).path in ('','/'):
   raw=getattr(resp,'content',None)
   probe=raw.decode('utf-8',errors='replace') if isinstance(raw,bytes) else page_text
   title=BeautifulSoup(probe,'html.parser',parse_only=SoupStrainer(['title','h1'])).get_text(' ',strip=True)
   if re.search(r'dočasne mimo prevádzky|pracujeme na obnovení e-shopu|naše stránky se opravují',title,re.I):
    result['maintenance']=True
    return
  local.fresh_pages.remember(page,resp,len(page_text)*4)
  # Only these tags are used for navigation; detail still parses full HTML.
  soup=BeautifulSoup(page_text,'html.parser',parse_only=SoupStrainer(['a','link','script','h1']))
  products=parse_jsonld(soup)
  if platform=='unknown':platform=catalog_sources.detect_platform(page_text)
  # Candidate URLs are only *candidates*: price/availability are read from product detail.
  visited.add(url_key(resp.url))
  # Explicit SKU URLs in Product data are not useful catalogue navigation, even
  # for accessories/singles. Real category pages and pagination stay eligible.
  for prod in products:
   link=prod.get('url')
   if not link and isinstance(prod.get('offers'),dict):link=prod['offers'].get('url')
   if isinstance(link,str) and link and prod.get('name') and (prod.get('offers') or prod.get('sku') or prod.get('gtin') or prod.get('gtin13')):
    resolved=crawl_guard.resolve_link(resp.url,link)
    if resolved and same_host(resolved,url) and not listing_url(resolved) and not PAGINATION.search(resolved):product_keys.add(url_key(resolved))
  if platform=='shoptet':
   # Official Shoptet product listing markup: the named data-micro URL is a SKU,
   # not a category. Do not rely on generic CSS classes or arbitrary slugs.
   # https://developers.shoptet.com/home/shoptet-tools/editing-templates/structured-data/
   for a in soup.find_all('a',attrs={'data-micro':'url','href':True}):
    label=a.find(attrs={'data-micro':'name'})
    if label is None or not clean_text(label.get_text(' ',strip=True)):continue
    resolved=crawl_guard.resolve_link(resp.url,a['href'])
    if resolved and same_host(resolved,url) and not listing_url(resolved) and not PAGINATION.search(resolved):product_keys.add(url_key(resolved))
  for link,label in get_candidates(soup,resp.url,0,products):
   if url_key(link) not in found_set:
    found_set.add(url_key(link));found.append((link,label))
  # Follow explicit next links even when pagination uses a cursor.
  for node in soup.select('a[rel~="next"][href],link[rel~="next"][href]'):
   link=crawl_guard.resolve_link(resp.url,node['href'])
   if not crawl_guard.reject_reason(link) and (is_category or CATEGORY_LINK.search(resp.url)) and link.startswith(('https://','http://')) and same_host(link,url) and not EXCLUDE_LINK.search(link) and url_key(link) not in visited:
    enqueue(link,0)
  for link in category_pages(soup,resp.url,0):
   if url_key(link) in visited:continue
   if PAGINATION.search(link):enqueue(link,1)
   elif url_key(link) not in found_set:
    enqueue(link,2 if SITE_HINT.search(link) else 3 if re.search('pok[eé]mon',link,re.I) else 4)
  if len(products)==1 and store_adapters.valid_candidate_path(resp.url) and not listing_url(resp.url) and category(clean_text(soup.h1.get_text(' ',strip=True) if soup.h1 else '')):
   if url_key(resp.url) not in found_set:
    found_set.add(url_key(resp.url));found.insert(0,(resp.url,''))

 def discover_feed():
  # Platform-specific public sources discover candidates; product details still require
  # independently verified CZK price, availability and explicit EN language.
  if any_page and not result['blocked'] and not result['maintenance']:
   discovered=catalog_sources.discover(url,platform,max_candidates=0)
   result['feed_limits']=discovered.get('limits',[])
   # A restricted API is not the same as a blocked HTML catalogue. Stop all
   # requests after 429 or an explicit challenge, but preserve public HTML links
   # already gathered when a feed merely returns HTTP 403.
   result['feed_blocked']=bool(discovered.get('blocked'))
   result['blocked']=bool(discovered.get('rate_limited') or discovered.get('challenge'))
   result['feed_rate_limited']=bool(discovered.get('rate_limited'))
   result['catalog_endpoints']=discovered['sources']
   result['feed_candidates']=len(discovered['candidates'])
   result['discovery_requests']=discovered['requests']
   result['discovery_errors']=discovered['errors']
   for link in discovered.get('product_urls',[]):
    if isinstance(link,str) and not crawl_guard.reject_reason(link) and same_host(link,url) and not listing_url(link) and not PAGINATION.search(link):
     product_keys.add(url_key(link))
   preferred=[]
   for link,title in discovered['candidates']:
    if not crawl_guard.reject_reason(link) and same_host(link,url) and store_adapters.valid_candidate_path(link) and not crawl_guard.off_topic(title) and url_key(link) not in found_set and not listing_url(link) and not PAGINATION.search(link) and not navigation_ignored(link) and not accessory_or_single(title.replace('-',' ').replace('_',' ')):
     found_set.add(url_key(link));preferred.append((link,title))
   found.extend(preferred)

 # Interleave detail attempts with catalogue navigation. Never continue after a block.
 seen_offers=set();attempted=set()
 def drain_details(batch=0,only_reviewed=False):
  if result['blocked'] or result['maintenance']:return
  remaining_budget=max_products-result['products_checked'] if max_products else None
  if remaining_budget is not None and remaining_budget<=0:return
  pending=[(u,n) for u,n in found if url_key(u) not in attempted and (not only_reviewed or url_key(u) in local.guarded_review_urls)]
  cap=min(batch,remaining_budget) if batch and remaining_budget is not None else (batch or remaining_budget or 0)
  for target,label in prioritize_candidates(pending,cap):
   if result['blocked']:break
   attempted.add(url_key(target))
   try:p,err=product_detail(target,name,label)
   except (TypeError,AttributeError,ValueError,KeyError) as exc:p,err=None,'chyba dat '+type(exc).__name__
   result['blocked']=blocked(err)
   if p and url_key(p['url']) in seen_offers:p,err=None,'duplicitní detail'
   result['detail_log'].append(dict(url=target,reason=outcome(p) if p else err))
   result['products_checked']+=1
   if p:
    seen_offers.add(url_key(p['url']));result['offers'].append(p)
    product_keys.add(url_key(target))
   elif err:
    errors.append(f'{target}: {err}')
    # A misclassified category must still be crawled as navigation. Do not lose
    # its catalogue simply because the label looked like a SKU.
    if err=='seznam / více produktů' and not result['blocked']:enqueue(target,2)
 def add_reviewed_links():
  # Only after a successful ordinary shop page, never after access denial.
  # Check robots before any extra request; do not treat indexed text as product data.
  nonlocal reviewed
  if reviewed or not any_page or result['blocked'] or result['maintenance']:return
  reviewed=True
  links=[(kind,link) for kind,link in REVIEWED_LINKS.get(int(shop['id']),[]) if kind!='primary_category']
  # Previously interrupted details get a fresh request, never a cached price.
  for link in shop.get('_detail_backlog',[])[:60]:
   if isinstance(link,str) and not crawl_guard.reject_reason(link) and ('product',link) not in links:links.append(('product',link))
  categories_to_visit=[]
  for kind,link in links:
   if not same_host(link,url) or not link.startswith('https://') or crawl_guard.reject_reason(link) or navigation_ignored(link):continue
   key=url_key(link)
   if kind=='product' and (listing_url(link) or PAGINATION.search(link) or not store_adapters.valid_candidate_path(link)):continue
   local.guarded_review_urls.add(key)
   if not catalog_sources.robots_allowed(link):
    result['reviewed_links_skipped']+=1
    if catalog_sources.robots_rate_limited(link):
     result['blocked']=True;errors.append('robots.txt HTTP 429');return
    # Hold these extra hints, not an instruction to request a disallowed URL.
    continue
   if kind=='category':
    if key not in visited:categories_to_visit.append(link);result['reviewed_links_added']+=1
   elif kind=='product':
    # Move a researched product forward, even if ordinary navigation found it.
    if key not in found_set:found_set.add(key);result['reviewed_links_added']+=1
    else:found[:]=[(u,n) for u,n in found if url_key(u)!=key]
    found.insert(0,(link,''))
  # Prioritize actual product checks before lengthy category/feed enumeration.
  if not max_products:drain_details(len(links),only_reviewed=True)
  for link in categories_to_visit:
   if result['blocked']:break
   inspect_page(link,is_category=True)
   if not max_products:drain_details(8)
 # Start on real, observed public catalog URLs rather than a generic homepage.
 # Existing entries are only a fallback after ordinary failures, never after access denial.
 primary=[link for kind,link in REVIEWED_LINKS.get(int(shop['id']),[]) if kind=='primary_category' and same_host(link,url)]
 def permitted_primary(link):
  if not link.startswith('https://') or crawl_guard.reject_reason(link) or navigation_ignored(link):return False
  local.guarded_review_urls.add(url_key(link))
  if not catalog_sources.robots_allowed(link):
   result['reviewed_links_skipped']+=1
   if catalog_sources.robots_rate_limited(link):
    result['blocked']=True;errors.append('robots.txt HTTP 429')
   return False
  return True
 result['primary_catalogs_loaded']=0
 local.guard_catalog_store=bool(primary)
 for seed in primary:
  if result['blocked'] or result['maintenance']:break
  if not permitted_primary(seed):continue
  before=result['pages_checked']
  inspect_page(seed,is_category=True)
  result['primary_catalogs_loaded']+=int(result['pages_checked']>before)
  add_reviewed_links()
  if not max_products:drain_details(8)
 if any_page and primary:seeds=[]
 for seed in seeds:
  if result['blocked'] or result['maintenance']:break
  if primary and not permitted_primary(seed):continue
  inspect_page(seed,is_category=seed in entries)
  add_reviewed_links()
  # Limited scans preserve global product-type balance; production is unlimited.
  if not max_products:drain_details(8)
 feed_done=any_page and not result['blocked'] and platform!='unknown'
 if feed_done:
  discover_feed()
  if not max_products:drain_details(8)
 # Independent budgets: a full pagination queue must not prevent other
 # category roots from being explored. Facets cannot crowd out clean navigation.
 budget={'page':NAV_PAGE_LIMIT,'category':NAV_CATEGORY_LIMIT,'facet':NAV_FACET_LIMIT}
 used=Counter()
 # Carry unresolved *public same-store* navigation from the last successful run
 # into a separate small budget. Refresh today's seeds first, never skip them.
 carried=0
 previous_keys=set()
 if not result['maintenance']:
  for item in shop.get('_navigation_backlog',[])[:NAV_BACKLOG_LIMIT]:
   if not isinstance(item,dict) or not isinstance(item.get('url'),str):continue
   link=item['url'];rank=item.get('rank',3)
   if not isinstance(rank,int) or not 0<=rank<=4:continue
   if crawl_guard.reject_reason(link) or not same_host(link,url):continue
   previous_keys.add(url_key(link))
   enqueue(link,rank)
   if any_page and not result['blocked'] and carried<NAV_CARRY_LIMIT and link in categories and not is_product_nav(link,rank) and navigation_bucket(link,rank)!='facet':
    categories.pop(link);carried+=1;inspect_page(link,is_category=True)
    if not max_products:drain_details(8)
 result['navigation_carried']=carried
 while categories and not result['blocked'] and not result['maintenance']:
  prefer_category=used['page']>=4*(used['category']+1)
  order=('category','page','facet') if prefer_category else ('page','category','facet')
  option=None
  for bucket in order:
   if used[bucket]<budget[bucket]:
    option=next_link(bucket)
    if option:break
  if not option:break
  link,rank=option
  categories.pop(link);used[bucket]+=1
  inspect_page(link,is_category=True)
  if not max_products:drain_details(8)
 # Target-product URLs removed from navigation still appear in the detail queue.
 # Known unrelated SKUs need neither catalogue traversal nor a detail scan.
 remaining=[]
 for u,r in categories.items():
  if url_key(u) in visited:continue
  if is_product_nav(u,r):result['navigation_product_skips']+=1;continue
  remaining.append((u,r))
 remaining.sort(key=lambda item:(navigation_bucket(*item)=='facet',url_key(item[0]) not in previous_keys,item[1]))
 result['navigation_pending']=len(remaining)
 result['navigation_budget_used']=dict(used)
 result['navigation_backlog']=[dict(url=u,rank=r) for u,r in remaining[:NAV_BACKLOG_LIMIT]]
 result['navigation_backlog_omitted']=max(0,len(remaining)-NAV_BACKLOG_LIMIT)
 result['platform']=platform
 if not feed_done:discover_feed()
 result['candidates']=len(found)
 drain_details()
 result['detail_backlog']=[u for u,n in found if url_key(u) not in attempted][:60]
 if result['blocked']:
  for u in [x['url'] for x in result['detail_log'] if blocked(x['reason'])]+[v for v in shop.get('_detail_backlog',[]) if isinstance(v,str) and not crawl_guard.reject_reason(v) and url_key(v) not in attempted]:
   if isinstance(u,str) and not crawl_guard.reject_reason(u) and same_host(u,url) and u not in result['detail_backlog'] and len(result['detail_backlog'])<60:result['detail_backlog'].append(u)
 result['parser_counts']=dict(Counter(p['source'] for p in result['offers']))
 result['reused_product_pages']=local.fresh_pages.hits
 result['retries']=local.retries
 result['page_errors']=errors[:6]
 result['candidates_skipped']=len(found)-result['products_checked']
 if result.get('maintenance'):
  result['navigation_backlog']=shop.get('_navigation_backlog',[])
  result['detail_backlog']=shop.get('_detail_backlog',[])
 if not any_page:
  result.update(state='unavailable',reason='; '.join(errors[:2]) or 'Nedostupná stránka')
 elif result['offers']:
  result.update(state='partial_products',reason=f'{result["pages_checked"]} načtených stránek, {result["products_checked"]} produktů; není to celý katalog')
 elif found:
  result.update(state='products_unverified',reason=f'{result["pages_checked"]} stránek, {len(found)} kandidátů, bez ověřitelných nabídek; '+(errors[0] if errors else ''))
 else:
  result.update(state='no_products_discovered',reason=f'{result["pages_checked"]} stránek načteno, bez odpovídajících produktů (neznamená bez nabídky)')
 if result.get('maintenance'):result['reason']='Obchod oznámil dočasné přerušení provozu (údržba); produktový katalog momentálně nepřístupný.'
 if result.get('reviewed_links_added'):result['reason']+=f" • auditované vstupy {result['reviewed_links_added']}"
 if result.get('reviewed_links_skipped'):result['reason']+=f" • neověřená pravidla / robots: {result['reviewed_links_skipped']}"
 if result.get('feed_blocked'):result['reason']+=' • feed nepřístupný'
 if result['blocked'] and any_page:result['reason']+=' • zastaveno po blokaci'
 if result['candidates_skipped']:result['reason']+=f" • bez pokusu {result['candidates_skipped']}"
 if result['navigation_pending']:result['reason']+=f" • zbývající navigace {result['navigation_pending']}"
 if result.get('feed_limits'):result['reason']+=' • limit '+', '.join(result['feed_limits'])
 result['elapsed_seconds']=round(time.monotonic()-started,2)
 return result


# Explicit category URL overrides supplied and maintained in data/entrypoints.csv.
ENTRYPOINTS=load_entrypoints()
REVIEWED_LINKS=load_reviewed_links()


def scan_snapshot(report):
 c=report.get('counts',{})
 # Missing historical measurements stay missing, not zero.
 fields=('pages_loaded','verified_offers','eligible','premium_to_review','detail_checks','candidates_total','scan_duration_seconds','discovery_limited','market_changes','stale_offers','unavailable_stores','automatic_stores','stores_with_prices','stores_with_verified','manual_sources')
 row={'timestamp':report.get('generated_at'),**{k:c[k] for k in fields if k in c}}
 if c.get('candidates_total') and isinstance(c.get('detail_checks'),(int,float)):
  row['detail_coverage_pct']=round(100*c['detail_checks']/c['candidates_total'],2)
 if report.get('stores'):row['stores_count']=len(report['stores'])
 if 'offers' in report:row['eligible_urls']=[o['url'] for o in report['offers'] if o.get('eligible')]
 return row

def extend_scan_history(history,previous,report):
 rows={r['timestamp']:r for r in history if isinstance(r,dict) and r.get('timestamp')} if isinstance(history,list) else {}
 for source in (previous,report):
  if not source or not source.get('generated_at') or source.get('sample_only'):continue
  row=scan_snapshot(source)
  stamp=row['timestamp']
  rows[stamp]={**rows.get(stamp,{}),**row}
 return sorted(rows.values(),key=lambda r:r['timestamp'])[-60:]

def event_counts(events):
 names={'new_findings':'nově nalezeno','discounts':'zlevnění','restocks':'restock','preorder_arrivals':'předprodej → skladem'}
 return {k:sum(v in e.get('changes',[]) for e in events) for k,v in names.items()}


def historical_offer_valid(o):
 return bool(category(o.get('title',''))==o.get('category') and o.get('category') and not accessory_or_single(o['title']) and not o.get('gtin_conflict') and o.get('language_evidence')!='jiný jazyk nebo rozpor' and not foreign_title(o['title']) and not crawl_guard.reject_reason(o.get('url')) and not foreign_url(o['url']))

def load_recovery(root):
 try:
  r=json.loads((root/'data/recovery_v381.json').read_text(encoding='utf-8'))
  return r if isinstance(r,dict) else {}
 except (OSError,ValueError):return {}


def dashboard(report,history):
 # Embedded escaped JSON, no remote scripts/assets/third party access needed.
 view=dict(report,stores=[{k:v for k,v in x.items() if k not in ('offers','navigation_backlog')} for x in report.get('stores',[])])
 payload=json.dumps({'report':view,'history':history},ensure_ascii=False).replace('<','\\u003c')
 template='''<!doctype html><html lang="cs"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>PokéSniper • TCG deal radar</title><style>
:root{color-scheme:dark;font-family:Inter,system-ui,Arial,sans-serif;background:#080e1a;color:#ecf3ff}*{box-sizing:border-box}body{max-width:1180px;margin:0 auto;padding:36px 22px}header{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:12px;margin-bottom:25px}h1{font-size:clamp(2rem,4vw,3rem);margin:0}h1 span{color:#fbcc59}.muted{color:#a7b3c9}a{color:#80c8ff}.chip{padding:7px 12px;border:1px solid #33425d;border-radius:20px;font-size:13px}.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:13px}.delta{font-size:13px;font-weight:600;min-height:18px}.stat,.panel{background:#121c2c;border:1px solid #2b3b56;border-radius:18px;padding:20px}.number{font-size:32px;font-weight:800;margin:8px 0}.panel{margin-top:22px}h2{font-size:20px;margin-top:0}table{width:100%;border-collapse:collapse;font-size:14px}th{text-align:left;color:#a7b3c9}th,td{padding:12px 8px;border-bottom:1px solid #283951;vertical-align:top}tr:last-child td{border:0}.scroll{overflow-x:auto}.filter{width:100%;padding:12px 15px;border-radius:12px;background:#0c1625;color:white;border:1px solid #36465c}small{color:#a7b3c9}.yes{color:#86e2ae}.no{color:#ffb7a5}.warning{color:#ffce66}.footer{margin-top:26px;font-size:13px;color:#a7b3c9}a:hover{text-decoration:none}.scan-alert{margin:18px 0;padding:16px 18px;background:#30251a;border:1px solid #986738;border-radius:14px;color:#ffdf9a}.scan-alert strong{display:block;color:#ffcf77;font-size:17px;margin-bottom:5px}.scan-alert[hidden]{display:none}.stale-panel{border-color:#705833}.trend-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:14px}.trend{border:1px solid #2b3b56;border-radius:13px;padding:13px;background:#0c1625}.trend h3{margin:0 0 8px;color:#a7b3c9;font-size:14px;font-weight:500}.trend-current{font-size:23px;font-weight:750}.bars{height:94px;display:flex;align-items:end;gap:3px;border-bottom:1px solid #36465c;padding-top:8px}.bar{flex:1;min-width:2px;max-width:28px;background:#487fbb;border-radius:3px 3px 0 0}.bar.last{background:#75dcab}.bar.missing{background:transparent;height:0!important}.trend-labels{display:flex;justify-content:space-between;margin-top:8px;font-size:11px;color:#a7b3c9}.event-chip{display:inline-block;font-size:12px;border:1px solid #405675;border-radius:12px;padding:4px 8px;margin:2px 3px 2px 0}.event-hot{color:#86e2ae;border-color:#376a53}.event-new{color:#8acbff}.coverage{margin:16px 0 0;font-size:14px;color:#a7b3c9}button{background:#1b324d;color:white;border:1px solid #365173;border-radius:10px;padding:9px 14px;cursor:pointer}
</style></head><body><header><div><h1>🎯 Poké<span>Sniper</span></h1><p class="muted">Pokémon TCG • veřejné nabídky • evidence skutečně prověřených obchodů</p></div><div class="chip" id="stamp">Čeká na první sken</div></header><p class="muted" id="comparison"></p><div id="scan-alert" class="scan-alert" role="status" hidden></div><section class="stats" id="stats"></section><p id="coverage-note" class="coverage"></p><section class="panel"><h2>🔥 Ověřené nabídky pod limitem</h2><p class="muted">Pouze zboží s potvrzenou cenou (EUR orientačně přepočteno), dostupností a anglickým jazykem. Nález není automatické doporučení k investici.</p><div class="scroll"><table><thead><tr><th>Produkt</th><th>Obchod</th><th>Cena</th><th>Kus / booster</th><th>Stav</th></tr></thead><tbody id="deals"></tbody></table></div></section><section class="panel"><h2>🔍 Prémiové kolekce k ocenění</h2><p class="muted">Cena je pod sledovaným limitem, ale zatím NEMÁME ověřenou hodnotu garantovaných boosterů a promo karet. Nejde o potvrzené výhodné nabídky.</p><div class="scroll"><table><thead><tr><th>Produkt</th><th>Obchod</th><th>Cena</th><th>Stav</th></tr></thead><tbody id="premium"></tbody></table></div></section><section class="panel" id="branch-panel" hidden><h2>🏬 Pouze na prodejnách</h2><p class="muted">Není ověřený online nákup. Stav a jazyk zkontroluj před návštěvou prodejny.</p><div class="scroll"><table><thead><tr><th>Produkt</th><th>Obchod</th><th>Cena</th><th>Dostupnost</th><th>Jazyk</th></tr></thead><tbody id="branches"></tbody></table></div></section><section class="panel" id="review-channel" hidden><h2>Tržiště, regionální sklad a další produkty</h2><p class="muted">Samostatné nabídky mimo automatické cenové upozornění. Ověř dostupnost, jazyk a balení.</p><div class="scroll"><table><thead><tr><th>Produkt</th><th>Zdroj</th><th>Cena</th><th>Stav na webu</th><th>Jazyk</th></tr></thead><tbody id="channel-items"></tbody></table></div></section><section class="panel" id="marketplace-panel"  hidden><h2>🛒 Tržiště – ceny od</h2><p class="muted">Nejnižší cena z databázového souhrnu. Není ověřen konkrétní prodejce, sklad, jazyk ani neporušené balení; nezapočítává se jako potvrzená nabídka a nevytváří upozornění.</p><div class="scroll"><table><thead><tr><th>Produkt</th><th>Obchod</th><th>Cena od</th><th>Počet nabídek</th></tr></thead><tbody id="marketplace"></tbody></table></div></section><section class="panel stale-panel" id="stale-panel" hidden><h2>⏳ Poslední známé nabídky (neověřeno nyní)</h2><p class="muted">Dříve potvrzené nabídky z posledních 7 dní, které se při tomto skenu nepodařilo znovu ověřit. Cena i dostupnost mohou být jiné; nejsou součástí aktuálních nabídek ani upozornění.</p><div class="scroll"><table><thead><tr><th>Produkt</th><th>Obchod</th><th>Poslední známá cena</th><th>Poslední ověření</th><th>Důvod</th></tr></thead><tbody id="stale-offers"></tbody></table></div></section><section class="panel"><h2>🕵️ Kandidáti k ručnímu ověření</h2><p class="muted">Cena v limitu a dostupnost zjištěna. Ověř jazyk nebo stav konkrétní varianty. Tyto nabídky nevytvářejí Discord upozornění.</p><div class="scroll"><table><thead><tr><th>Produkt</th><th>Obchod</th><th>Cena</th><th>Limit</th><th>Jazyk / stav</th></tr></thead><tbody id="manual"></tbody></table></div><details><summary id="variant-summary">Nejednoznačné varianty</summary><p class="muted">Odkazy bez ověřené ceny konkrétní varianty.</p><div id="variants"></div></details></section>
<section class="panel"><h2>🔔 Co se změnilo</h2><p class="muted">Restock vyžaduje předchozí potvrzený stav vyprodáno. Zlevnění porovnává cenu v původní měně. Chybějící produkt v reportu není vyprodání.</p><p id="fx-info" class="muted"></p><div id="event-summary" aria-label="Typy změn nabídek"></div><div class="scroll"><table><thead><tr><th>Produkt</th><th>Obchod</th><th>Změna</th><th>Předchozí cena</th><th>Aktuální cena</th></tr></thead><tbody id="market-changes"></tbody></table></div></section>
<section class="panel"><h2>📊 Historie skenů</h2><p class="muted">Posledních až 14 běhů; chybějící starší metriky zůstávají prázdné. Rozbal tabulku pro až 60 běhů.</p><div id="trend-grid" class="trend-grid"></div><details><summary>Všechny uložené běhy</summary><div class="scroll"><table><thead><tr><th>Sken</th><th>Obchody</th><th>Potvrzené produkty</th><th>V limitu</th><th>Pokrytí detailů</th><th>Doba</th></tr></thead><tbody id="scan-history"></tbody></table></div></details></section><section class="panel"><h2>📈 Historie cen</h2><p class="muted">Až 60 skutečně pozorovaných hodnot u aktuálně zachycených produktů s potvrzeným EN. Rozbal řádek a zobraz vývoj i dostupnost.</p><input class="filter" id="price-filter" placeholder="Hledej produkt nebo obchod"><div class="scroll"><table><thead><tr><th>Produkt / historie</th><th>Obchod</th><th>Aktuální cena</th><th>Nejnižší pozorovaná cena v Kč</th></tr></thead><tbody id="price-history"></tbody></table></div></section><section class="panel"><h2>⏱️ Výkon skeneru</h2><p id="perf-line" class="muted">Načítání metrik…</p><p class="muted">Nejpomalejší obchody z posledního skenu (včetně požadavků na jejich katalogy):</p><div class="scroll"><table><thead><tr><th>Obchod</th><th>Čas</th></tr></thead><tbody id="slow"></tbody></table></div></section><section class="panel"><h2>🩺 Stav automatizace</h2><p id="health-line" class="muted">Kontrola stáří reportu…</p><p id="workflow-health" class="muted">Zjišťuji poslední GitHub Actions běh…</p></section><section class="panel"><h2>📰 Novinky a možné nadcházející sety</h2><p class="muted">Oficiální zprávy a komunitní informace jsou oddělené. Nový článek neznamená potvrzenou edici ani dostupný předprodej.</p><div id="newswatch" class="muted">Zatím bez záznamů.</div></section><section class="panel" id="manual-source-panel" hidden><h2>📌 Ruční / pozastavené zdroje</h2><p class="muted">Tyto obchody zůstávají v evidenci, automatický sken je vynechá.</p><div id="manual-sources"></div></section><section class="panel"><h2>🧾 Audit všech obchodů</h2><input class="filter" id="filter" placeholder="Filtrovat obchod, stav nebo důvod…"><p class="muted">Načtená stránka není totéž jako kompletní prověření katalogu. Nevynucujeme falešné 100% pokrytí.</p><div class="scroll"><table><thead><tr><th>ID</th><th>Obchod</th><th>Stav</th><th>Produkty</th><th>Vysvětlení</th></tr></thead><tbody id="audit"></tbody></table></div></section><div class="footer">Zdroj: <a href="https://github.com/PawelON/PokeSniper">GitHub</a> • bez cookies a analytiky • údaje mohou zastarat.</div><script>
const DATA=__DATA__;const r=DATA.report||{};let shops=r.stores||[], offers=r.offers||[];const el=(s)=>document.getElementById(s);const safe=(s)=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
el('stamp').textContent=r.generated_at ? 'v'+(r.version||'—')+' • Poslední sken: '+new Date(r.generated_at).toLocaleString('cs-CZ',{timeZone:'Europe/Prague'}) : 'Čeká na první sken';
const counts=r.counts||{},prev=r.previous_counts||{};el('comparison').textContent=r.previous_generated_at?'Změny oproti skenu '+new Date(r.previous_generated_at).toLocaleString('cs-CZ',{timeZone:'Europe/Prague'}):'První srovnatelný sken';
const metrics=[
['pages_loaded','Obchody s načtenou stránkou','Alespoň jedna načtená stránka.'],['verified_offers','Potvrzené produkty','Cena, sklad nebo předprodej a explicitní EN.'],['eligible','Nabídky v limitu','Splňují současné filtry; prémiovky se oceňují zvlášť.'],['premium_to_review','Prémiovky k ocenění','Potvrzené EN, cena a dostupnost; hodnotu obsahu je nutné ověřit.'],['manual_candidates','Kandidáti k ověření','Dostupné v cenovém limitu; ověř jazyk nebo stav varianty.'],['market_changes','Změny nabídek','Nové nálezy, zlevnění nebo restocky podle historie.'],['detail_coverage_pct','Pokrytí nalezených detailů','Pokusy o detail / objevené URL, nikoli celý katalog.'],['missing_fx','Bez kurzu EUR','Detail odmítnut, chybí doložený kurz.'],['stale_offers','Historické neověřené nabídky','Poslední známé nabídky mimo aktuální výsledky.'],['unavailable_stores','Nepřístupné skeneru','Nepodařilo se načíst ani jednu stránku; neznamená ukončený provoz obchodu.'],
['candidates_total','Nalezené odkazy','Kandidáti, včetně možných nerelevantních odkazů.'],['detail_checks','Pokusy o detail','Všechny pokusy včetně chyb.'],['parsed','Rozpoznané nabídky','Získané produktové záznamy, včetně nedostupných.'],['candidates_skipped','Bez pokusu o detail','Zjištěné kandidáty bez pokusu o načtení.'],['stores_queue_done','Obchody s dokončenou frontou','Pokus o všechny nalezené detaily; katalog může být neúplný.'],['discovery_limited','Neprošlá navigace / limit feedu','Zbývající navigační odkazy nebo dosažený limit feedu.'],
['blocked_stores','Zastavené obchody','Při zjištěné blokaci HTML, CAPTCHA nebo HTTP 429.'],['feed_blocked_stores','Blokované feedy','API či sitemap omezeny; HTML mohlo být dostupné.'],['missing_url','Chybějící URL','Nedohledané adresy obchodů.'],['retries','Opakované požadavky','Dodatečné pokusy po přechodných chybách.'],['stores_count','Obchody v databázi','Položky checklistu včetně explicitně označených duplicit.'],['automatic_stores','Automaticky sledované zdroje','Bez duplicit a ručních zdrojů.'],['stores_with_prices','Obchody s cenou','Alespoň jeden produkt s ověřenou cenou CZK.'],['stores_with_verified','Obchody s potvrzeným EN','Alespoň jeden produkt s cenou, dostupností a explicitním EN.'],['manual_sources','Ruční zdroje','Ruční či pozastavené zdroje, nepočítají se jako nedostupné.'],['pages_total','Načtené stránky celkem','Vstupní a katalogové stránky bez detailů.'],['category_pages','Katalogové podstránky','Úspěšně načtená navigace a stránkování.'],['completed_navigation','Dokončená navigace','Obchody s nabídkou a zkontrolovanou kategorií bez zbývající navigace, chyb přístupu či limitů. Úplnost sortimentu nelze doložit.'],['unique_gtins','Unikátní GTIN','Ověřený kontrolní součet EAN/UPC u běžných produktů.'],['gtin_conflicts','Nabídky s rozporem GTIN','Odlišná kategorie nebo rozpor jazyka u stejného kódu. Bez upozornění.'],['unverified_stores','Obchody bez záznamů','Nebyl získán produktový záznam.']];
const lowerBetter=new Set(['candidates_skipped','discovery_limited','blocked_stores','feed_blocked_stores','missing_url','retries','unverified_stores','missing_fx','unavailable_stores']);const neutralMetrics=new Set(['parsed','pages_total','category_pages','candidates_total','detail_checks','market_changes','discovery_limited','discounts','restocks','stores_count','stale_offers','automatic_stores','manual_sources']);
const fmt=n=>n==null?'—':Number(n).toLocaleString('cs-CZ',{maximumFractionDigits:2});const price=o=>fmt(o.price)+' Kč'+(o.native_currency==='EUR'?' (originál '+fmt(o.native_price)+' EUR)':'');
const link=o=>'<a href="'+safe(o.url)+'" target="_blank" rel="noopener noreferrer">'+safe(o.title)+'</a>';
function delta(k,v){if(r.previous_version==='3.13'&&['verified_offers','eligible','manual_candidates','stores_with_verified'].includes(k))return '<div class="muted">nová kontrola jazyka</div>';if(r.version==='3.14'&&typeof prev.manual_sources==='number'&&prev.manual_sources!==counts.manual_sources&&['automatic_stores','manual_sources','unavailable_stores','unverified_stores'].includes(k))return '<div class="delta muted">změna rozsahu</div>';if(v==null)return '<div class="delta muted">—</div>';if(k==='discovery_limited'&&r.version==='3.8'&&!('navigation_pending_total' in prev))return '<div class="delta muted">nová metodika</div>';if(k==='blocked_stores'&&r.version==='3.7'&&!('feed_blocked_stores' in prev))return '<div class="delta muted">nová metodika</div>';if(r.version==='3.10'&&!('manual_sources' in prev)&&['unavailable_stores','unverified_stores','verified_offers','manual_candidates'].includes(k))return '<div class="delta muted">nová metodika</div>';if(typeof prev[k]!=='number')return '<div class="delta muted">—</div>';const d=v-prev[k],sign=d>0?'+':'';let cls=d===0||neutralMetrics.has(k)?'muted':lowerBetter.has(k)?(d<0?'yes':'no'):(d>0?'yes':'no');return '<div class="delta '+cls+'">'+(d>0?'▲ ':d<0?'▼ ':'')+sign+fmt(d)+(k==='detail_coverage_pct'?' p. b.':prev[k]!==0?' ('+sign+fmt(100*d/prev[k])+' %)':'')+'</div>'}
el('stats').innerHTML=metrics.map(([k,n,tip])=>{const v=k==='stores_count'?shops.length:(counts[k]??null);return '<div class="stat" title="'+safe(tip)+'"><div class="muted">'+safe(n)+'</div><div class="number">'+fmt(v)+(k==='detail_coverage_pct'&&v!=null?' %':'')+'</div>'+delta(k,v)+'</div>'}).join('');

const health=r.scan_health||{};
if(health.status==='degraded'){
 const alert=el('scan-alert');alert.hidden=false;
 const reasons=Object.entries(health.unavailable_reasons||{}).map(([k,v])=>safe(k)+': '+fmt(v)).join(' • ');
 alert.innerHTML='<strong>⚠ Omezené pokrytí tohoto skenu</strong><div>Načteno '+fmt(health.loaded)+' z '+fmt(health.known_urls)+' obchodů s URL (referenční běh: '+fmt(health.reference_pages_loaded)+'). '+fmt(health.blocked)+' zastavených po blokaci. '+reasons+'</div><div>Výsledky nejsou úplné. Historické nabídky jsou níže oddělené; nedostupnost skeneru neznamená vyprodání nebo zavření e-shopu.</div>';
}
const stale=(r.last_known_offers||[]).filter(o=>o.stale);
el('stale-panel').hidden=!stale.length;
el('stale-offers').innerHTML=stale.map(o=>'<tr><td>'+link(o)+'<br><small>'+safe(o.kind==='premium'?'prémiovka k ocenění':o.category)+'</small></td><td>'+safe(o.store)+'</td><td>'+safe(price(o))+'</td><td>'+safe(new Date(o.last_seen).toLocaleString('cs-CZ',{timeZone:'Europe/Prague'}))+'<br><small>Dříve: '+safe(o.availability)+'</small></td><td class="warning">'+safe(o.stale_reason||'neověřeno nyní')+'</td></tr>').join('');
const stateLabels={unavailable:'Nepřístupný skeneru',partial_products:'Částečně prověřeno',products_unverified:'Bez ověřeného detailu',no_products_discovered:'Bez nalezených produktů',missing_url:'Chybí URL',invalid_url:'Neplatná URL',error:'Chyba skenu',duplicate_store:'Duplicitní záznam',manual_source:'Ruční / dočasně pozastavený zdroj'};
const shortDate=ts=>new Date(ts).toLocaleString('cs-CZ',{timeZone:'Europe/Prague',day:'numeric',month:'numeric',hour:'2-digit',minute:'2-digit'});
const amount=(n,suffix='')=>n==null?'—':fmt(n)+suffix;
const historyRows=(Array.isArray(DATA.history)?DATA.history:[]).filter(x=>x.timestamp).slice(-60);
const trendRows=historyRows.slice(-14);
const trendSpecs=[['verified_offers','Potvrzené produkty','',1],['eligible','Nabídky v limitu','',1],['detail_coverage_pct','Pokrytí detailů',' %',1],['scan_duration_seconds','Doba skenu',' min',60],['pages_loaded','Načtené obchody','',1]];
el('trend-grid').innerHTML=trendSpecs.map(([k,label,unit,divisor])=>{
 const values=trendRows.map(x=>typeof x[k]==='number'&&Number.isFinite(x[k])?x[k]/divisor:null);
 const max=k==='detail_coverage_pct'?100:Math.max(1,...values.filter(x=>x!=null));
 const bars=values.map((v,i)=>v==null?'<div class="bar missing" title="'+safe(shortDate(trendRows[i].timestamp)+' • bez hodnoty')+'"></div>':'<div class="bar '+(i===values.length-1?'last':'')+'" style="height:'+Math.max(3,100*v/max)+'%" title="'+safe(shortDate(trendRows[i].timestamp)+' • '+amount(v,unit))+'"></div>').join('');
 return '<div class="trend"><h3>'+safe(label)+'</h3><div class="trend-current">'+safe(amount(values.at(-1),unit))+'</div><div class="bars">'+bars+'</div><div class="trend-labels"><span>'+safe(trendRows.length?shortDate(trendRows[0].timestamp):'')+'</span><span>'+safe(trendRows.length?shortDate(trendRows.at(-1).timestamp):'')+'</span></div></div>';
}).join('');
el('scan-history').innerHTML=historyRows.slice().reverse().map(x=>'<tr><td>'+safe(shortDate(x.timestamp))+'</td><td>'+amount(x.pages_loaded)+(x.stores_count?' / '+fmt(x.stores_count):'')+'</td><td>'+amount(x.verified_offers)+'</td><td>'+amount(x.eligible)+'</td><td>'+amount(x.detail_coverage_pct,' %')+'</td><td>'+amount(x.scan_duration_seconds==null?null:x.scan_duration_seconds/60,' min')+'</td></tr>').join('')||'<tr><td colspan="6" class="muted">Zatím bez uložených běhů.</td></tr>';
el('coverage-note').textContent='Pokus o '+amount(counts.detail_checks)+' z '+amount(counts.candidates_total)+' objevených detailů. '+(counts.navigation_pending_total==null?'':fmt(counts.navigation_pending_total)+' katalogových odkazů zůstalo ve frontách; '+fmt(counts.navigation_carried||0)+' odkazů převzato z minulého běhu. ')+'Úplnost katalogů tím není prokázána.';
const eventsByOffer=new Map((r.changes||[]).map(o=>[o.store+'|'+o.url+'|'+o.title,o]));
function eventBadges(o){const e=eventsByOffer.get(o.store+'|'+o.url+'|'+o.title);return e?'<br>'+e.changes.map(v=>'<span class="event-chip '+(v==='nově nalezeno'?'event-new':'event-hot')+'">'+safe(v)+'</span>').join(''):'';}

let deals=offers.filter(o=>o.eligible).sort((a,b)=>a.price-b.price);el('deals').innerHTML=deals.length?deals.map(o=>`<tr><td><a href="${safe(o.url)}" rel="noopener noreferrer" target="_blank">${safe(o.title)}</a><br><small>${safe(o.category)}</small>${eventBadges(o)}</td><td>${safe(o.store)}</td><td><b>${safe(price(o))}</b></td><td>${o.per_pack?safe(o.per_pack)+' Kč':'—'}</td><td class="yes">${safe(o.availability)}</td></tr>`).join(''):'<tr><td colspan="5" class="muted">Zatím žádné plně ověřené nabídky. To neznamená, že obchody žádné nemají.</td></tr>';
// Local freshness indicator also detects a missed scheduled run without private tokens.
(function(){
 const age=(Date.now()-Date.parse(r.generated_at||''))/3600000;
 let v=el('health-line');
 v.textContent= !Number.isFinite(age) ? 'Dosud nemáme platný čas posledního skenu.' :
   age>36 ? '⚠️ Report je starší než 36 hodin ('+Math.round(age)+' h). Zkontroluj GitHub Actions.' :
   '✅ Report je '+Math.max(0,Math.round(age))+' hodin starý. Pozor: to samo nepotvrzuje kompletní kontrolu všech katalogů.';
 fetch('https://api.github.com/repos/PawelON/PokeSniper/actions/workflows/scan.yml/runs?per_page=1',{headers:{'Accept':'application/vnd.github+json'}})
  .then(v=>v.ok?v.json():Promise.reject(new Error('GitHub API unavailable')))
  .then(info=>{let last=(info.workflow_runs||[])[0];el('workflow-health').textContent=last ?
   'Poslední GitHub Actions běh: '+(last.conclusion||last.status)+' ('+(last.event||'')+').' : 'Zatím žádný zaznamenaný běh.';})
  .catch(()=>{el('workflow-health').textContent='Stav GitHub Actions nelze právě načíst (např. API limit).';});
 let items=(r.release_watch||{}).entries||[];
 el('newswatch').innerHTML=items.slice(0,12).map(x=>'<div style="padding:8px 0;border-bottom:1px solid #283951">'+
  '<a href="'+safe(x.url)+'" target="_blank" rel="noopener noreferrer">'+safe(x.title)+'</a> <small>('+safe(x.source)+' • '+
  (x.reliability==='official'?'oficiální zdroj':'komunitní signál')+')</small></div>').join('') ||
  'Zatím žádné články; seznam se naplní po prvním úspěšném běhu sledování novinek.';
})();
let review=offers.filter(o=>o.value_review_needed).sort((a,b)=>a.price-b.price);
el('premium').innerHTML=review.length?review.map(o=>`<tr><td><a href="${safe(o.url)}" rel="noopener noreferrer" target="_blank">${safe(o.title)}</a></td><td>${safe(o.store)}</td><td>${safe(price(o))}</td><td class="warning">${safe(o.availability)} • nutné ocenění obsahu</td></tr>`).join(''):'<tr><td colspan="4" class="muted">Zatím žádné kolekce k ocenění.</td></tr>';
const manual=offers.filter(o=>o.stock_verified&&o.price&&o.price<=o.threshold&&(o.condition_review||['chybí EN','nejednoznačný parametr'].includes(o.language_evidence))&&o.language_evidence!=='jiný jazyk nebo rozpor').sort((a,b)=>a.price/a.threshold-b.price/b.threshold);
const localOnly=offers.filter(o=>o.availability==='pouze na prodejnách'&&o.price).sort((a,b)=>a.price-b.price);
el('branch-panel').hidden=!localOnly.length;
el('branches').innerHTML=localOnly.map(o=>'<tr><td>'+link(o)+'</td><td>'+safe(o.store)+'</td><td>'+safe(price(o))+'</td><td class="warning">'+safe(o.branch_status||'sklad na pobočce neověřen')+'</td><td>'+safe(o.language_evidence)+'</td></tr>').join('');
const channelItems=offers.filter(o=>o.review_channel&&o.price).sort((a,b)=>a.review_channel.localeCompare(b.review_channel,'cs')||a.price-b.price);
el('review-channel').hidden=!channelItems.length;
el('channel-items').innerHTML=channelItems.map(o=>'<tr><td>'+link(o)+(o.gtin?'<br>GTIN '+safe(o.gtin):'')+'</td><td>'+safe(o.store)+' · '+safe(o.review_channel)+(o.seller?' · '+safe(o.seller):'')+'</td><td>'+safe(price(o))+'</td><td>'+safe(o.availability)+'</td><td>'+safe(o.language_evidence)+'</td></tr>').join('');
const marketplace=offers.filter(o=>Number.isFinite(o.marketplace_min_price)).sort((a,b)=>a.marketplace_min_price-b.marketplace_min_price);
el('marketplace-panel').hidden=!marketplace.length;
el('marketplace').innerHTML=marketplace.map(o=>'<tr><td>'+link(o)+'</td><td>'+safe(o.store)+'</td><td>od '+fmt(o.marketplace_min_price)+' Kč</td><td>'+fmt(o.marketplace_offer_count)+'</td></tr>').join('');
const manualSources=shops.filter(s=>s.state==='manual_source');
el('manual-source-panel').hidden=!manualSources.length;
el('manual-sources').innerHTML=manualSources.map(s=>'<div style="padding:8px 0">'+link({url:s.site,title:s.store})+' · '+safe(s.reason)+'</div>').join('');
const empty=(n,msg)=>'<tr><td colspan="'+n+'" class="muted">'+safe(msg)+'</td></tr>';
el('manual').innerHTML=manual.map(o=>'<tr><td>'+link(o)+(o.gtin?'<br><small>GTIN '+safe(o.gtin)+' · obchodů '+safe(o.gtin_stores||1)+(o.gtin_conflict?' · rozpor':'')+'</small>':'')+'<br><small>'+safe(o.category)+'</small></td><td>'+safe(o.store)+'</td><td>'+safe(price(o))+'</td><td>'+fmt(o.threshold)+' Kč</td><td class="warning">'+safe(o.condition_review?'ověřit stav varianty • '+o.language_evidence:o.language_evidence)+' • '+safe(o.availability)+'</td></tr>').join('')||empty(5,'Žádní kandidáti.');
const variants=shops.flatMap(s=>(s.detail_log||[]).filter(x=>['varianty produktu','více variant / souhrnná cena'].includes(x.reason)).map(x=>({...x,store:s.store})));
el('variant-summary').textContent='Nejednoznačné varianty ('+variants.length+')';
el('variants').innerHTML=variants.map(x=>'<div style="overflow-wrap:anywhere;padding:4px 0">'+safe(x.store)+' · '+link({url:x.url,title:x.url})+'</div>').join('');
el('fx-info').textContent=r.fx_eur?'Přepočet '+(r.fx_eur.provider||'ČNB')+': 1 EUR = '+fmt(r.fx_eur.rate)+' Kč • kurz '+r.fx_eur.date+(r.fx_eur.cached?' • uložený poslední platný kurz':'')+' • bez dopravy a směnných poplatků.'+(r.fx_eur.failures?.length?' Nedostupné zdroje: '+r.fx_eur.failures.join(', '):''):'⚠ Přepočet EUR není dostupný; eurové ceny nejsou automaticky potvrzeny.';
if(!r.fx_eur||r.fx_eur.cached)el('fx-info').className='warning';
const eventTypes=[['discounts','Zlevnění'],['restocks','Restocky'],['preorder_arrivals','Předprodej → skladem'],['new_findings','Nově nalezeno']];
el('event-summary').innerHTML=eventTypes.map(([k,l])=>'<span class="event-chip '+(k==='new_findings'?'event-new':'event-hot')+'">'+safe(l)+': '+fmt(counts[k])+'</span>').join('');
const eventPriority=o=>o.changes.some(v=>['restock','zlevnění','předprodej → skladem'].includes(v))?0:o.changes.includes('nově nalezeno')?2:1;
el('market-changes').innerHTML=(r.changes||[]).slice().sort((a,b)=>eventPriority(a)-eventPriority(b)||Number(b.eligible)-Number(a.eligible)||a.price-b.price).map(o=>'<tr><td>'+link(o)+'</td><td>'+safe(o.store)+'</td><td class="'+(eventPriority(o)===0?'yes':eventPriority(o)===2?'event-new':'warning')+'">'+safe(o.changes.join(' • '))+(o.changes.includes('zlevnění')&&o.previous_native_price>0?'<br><small>−'+fmt(100*(o.previous_native_price-o.native_price)/o.previous_native_price)+' % v původní měně</small>':'')+'</td><td>'+(o.previous_price==null?'—':fmt(o.previous_native_price)+' '+safe(o.previous_currency))+(o.previous_at?'<br><small>'+safe(new Date(o.previous_at).toLocaleDateString('cs-CZ'))+'</small>':'')+'</td><td>'+safe(price(o))+'</td></tr>').join('')||empty(5,'Zatím žádná pozorovaná změna.');
function historyTable(){
 const q=el('price-filter').value.toLocaleLowerCase('cs'),rows=offers.filter(o=>o.price_history?.length&&(o.title+' '+o.store).toLocaleLowerCase('cs').includes(q)).sort((a,b)=>Number(b.eligible)-Number(a.eligible)||a.title.localeCompare(b.title));
 el('price-history').innerHTML=rows.map(o=>{const h=o.price_history,lo=Math.min(...h.map(x=>x.price));const trend=h.slice().reverse().map(x=>'<div>'+safe(new Date(x.at).toLocaleString('cs-CZ',{timeZone:'Europe/Prague'}))+' · '+fmt(x.native_price)+' '+safe(x.currency)+' · '+safe(x.availability)+'</div>').join('');
 return '<tr><td>'+link(o)+'<details><summary>'+h.length+' pozorování</summary>'+trend+'</details></td><td>'+safe(o.store)+'</td><td>'+safe(price(o))+'</td><td>'+fmt(lo)+' Kč</td></tr>'}).join('')||empty(4,'Pro tento filtr není historie.');
}
el('price-filter').addEventListener('input',historyTable);historyTable();
el('perf-line').textContent='Čas samotného skenování: '+(counts.scan_duration_seconds??'—')+' s • '+(counts.detail_checks??'—')+' pokusů o kontrolu detailu • '+(counts.candidates_skipped??'—')+' nezkontrolovaných kandidátů.'+(counts.http_requests==null?'':' HTTP požadavků na obchody: '+fmt(counts.http_requests)+' • detailů z dnešní paměti: '+fmt(counts.reused_product_pages)+' • produktových odkazů vyřazených z navigace: '+fmt(counts.navigation_product_skips)+'.')+(counts.duplicate_stores?' Duplicitních záznamů: '+fmt(counts.duplicate_stores)+'.':'');
el('slow').innerHTML=(counts.slow_stores||[]).map(o=>`<tr><td>${safe(o.store)}</td><td>${safe(o.seconds)} s</td></tr>`).join('')||'<tr><td colspan="2" class="muted">Metriky zatím nejsou dostupné.</td></tr>';
el('perf-line').insertAdjacentHTML('afterend','<h3>Výsledek každého pokusu</h3><p>Limit souběžných obchodů '+(counts.worker_limits||[]).join(' → ')+'</p>'+Object.entries(counts.outcomes||{}).sort((a,b)=>b[1]-a[1]).map(([k,v])=>'<div style="margin:5px 0">'+safe(k)+' <b>'+safe(v)+'</b> <progress max="'+counts.detail_checks+'" value="'+v+'"></progress></div>').join(''));
function audit(){let q=el('filter').value.toLocaleLowerCase('cs');el('audit').innerHTML=shops.filter(s=>(JSON.stringify(s)+' '+(stateLabels[s.state]||'')).toLocaleLowerCase('cs').includes(q)).map(s=>`<tr><td>${safe(s.id)}</td><td>${s.site?`<a href="${safe(s.site)}" target="_blank" rel="noopener noreferrer">${safe(s.store)}</a>`:safe(s.store)}</td><td class="${s.state==='partial_products'?'yes':s.state==='missing_url'?'no':'warning'}">${safe(stateLabels[s.state]||s.state)}</td><td>${safe(s.products_checked)}</td><td><small>${safe(s.reason)}</small>${s.detail_log?.length?'<details><summary>Detaily ('+s.detail_log.length+')</summary>'+s.detail_log.map(x=>'<div style="overflow-wrap:anywhere">'+safe(x.reason)+' · <a target="_blank" rel="noopener noreferrer" href="'+safe(x.url)+'">'+safe(x.url)+'</a></div>').join('')+'</details>':''}</td></tr>`).join('')}el('filter').addEventListener('input',audit);audit();
</script></body></html>'''
 controls = '''<div style="display:flex;gap:10px;flex-wrap:wrap;margin:15px 0">
  <a href="https://github.com/PawelON/PokeSniper/actions/workflows/scan.yml" target="_blank" rel="noopener noreferrer" style="background:#2563eb;color:#fff;padding:12px 18px;border-radius:12px;text-decoration:none;font-weight:bold">⚡ Aktualizovat ceny (GitHub Actions)</a>
  <button onclick="window.location.replace('?refresh='+Date.now())" style="background:#1b324d;color:#fff;padding:12px 18px;border-radius:12px">🔄 Obnovit dashboard</button>
 </div>'''
 template=template.replace('</header>',controls+'</header>',1)
 return template.replace('__DATA__',payload)


def notify_discord(new_items,report):
 hook=os.environ.get('DISCORD_WEBHOOK_URL','').strip()
 if not hook or not new_items:return
 lines=[f'🎯 **PokéSniper** • {len(new_items)} nových / změněných nabídek v limitu']
 for x in new_items[:12]:lines.append(f"• **{x['title']}** ({', '.join(x.get('changes',[]))}) — {x['price']:.0f} Kč{' (přepočet EUR)' if x.get('native_currency')=='EUR' else ''} | {x['store']}\n{x['url']}")
 lines.append(f"Audit: {report['counts']['pages_loaded']}/{len(report['stores'])} stránek načteno; úplný audit katalogů 0 (omezení scraperu).")
 try:requests.post(hook,json={'content':'\n'.join(lines)[:1950]},timeout=10).raise_for_status()
 except requests.RequestException as e:print('Discord not delivered:',type(e).__name__)


def adapt(limit,ceiling,failures):
 if failures>=3:return max(min(ceiling,3),limit-2)
 return min(ceiling,limit+1) if failures==0 else limit

def main():
 global FX
 scan_started=time.monotonic()
 ap=argparse.ArgumentParser();ap.add_argument('--max-workers',type=int,default=8);ap.add_argument('--max-products',type=int,default=0,help='0 = all discovered details per store');ap.add_argument('--limit-stores',type=int,default=0);ap.add_argument('--dry-run',action='store_true');args=ap.parse_args()
 with (ROOT/'data/stores.csv').open(encoding='utf-8',newline='') as f:stores=list(csv.DictReader(f))
 if len(stores)!=172 or [int(s['id']) for s in stores]!=list(range(1,173)):raise RuntimeError('Neúplný checklist 1–172')
 if args.limit_stores:stores=stores[:args.limit_stores]
 mark_duplicate_stores(stores)
 if args.max_products<0:ap.error('--max-products must be >= 0')
 previous={}
 # Start previously expensive shops early to reduce tail latency.
 try:
  previous=json.loads((ROOT/'docs/report.json').read_text(encoding='utf-8'))
  weights={r['id']:r.get('elapsed_seconds',0) or 0.65*r.get('candidates',0) for r in previous['stores']}
  stores.sort(key=lambda r:weights.get(int(r['id']),0),reverse=True)
 except (OSError,ValueError,TypeError,KeyError,AttributeError):previous={}
 if previous.get('sample_only'):previous={}
 FX=market_history.load_eur(previous.get('fx_eur'),report_failure=True)
 print('FX EUR:', f"{FX['rate']} CZK ({FX.get('provider','ČNB')}, {FX['date']})" if FX else 'unavailable; EUR offers will not be qualified',flush=True)
 if not args.limit_stores:
  backlog={s['id']:s for s in previous.get('stores',[])}
  for shop in stores:
   old=backlog.get(int(shop['id']),{})
   if old.get('site') and same_host(old['site'],shop['url'] or KNOWN_URLS.get(shop['name'],'')):
    shop['_navigation_backlog']=old.get('navigation_backlog',[])
    shop['_retry_after_until']=old.get('retry_after_until')
    shop['_detail_backlog']=old.get('detail_backlog',[])
 out=[]
 ceiling=max(1,min(8,args.max_workers))
 limit=ceiling;changes=[limit];pending=iter(stores);futures={};window=[]
 with concurrent.futures.ThreadPoolExecutor(max_workers=ceiling) as pool:
  while True:
   while len(futures)<limit:
    shop=next(pending,None)
    if shop is None:break
    futures[pool.submit(scan_store,shop,args.max_products)]=shop
   if not futures:break
   done,_=concurrent.futures.wait(futures,return_when=concurrent.futures.FIRST_COMPLETED)
   for future in done:
    shop=futures.pop(future)
    try:r=future.result()
    except Exception as e:
     r={'id':int(shop['id']),'store':shop['name'],'site':shop['url'],'state':'error','reason':type(e).__name__,'candidates':0,'products_checked':0,'offers':[]}
    out.append(r);print(f"[{r['id']:>3}] {r['store']}: {r['state']} ({r['products_checked']} detail attempts)",flush=True)
    if r['state'] in ('missing_url','duplicate_store','manual_source'):continue
    window.append(bool(r.get('blocked') or r.get('retries') or r.get('feed_rate_limited') or any('429' in x['reason'] for x in r.get('detail_log',[])) or 'Timeout' in r['reason'] or '429' in r['reason']))
    if len(window)==10:
     limit=adapt(limit,ceiling,sum(window));window=[]
     if limit!=changes[-1]:changes.append(limit)
 out.sort(key=lambda s:s['id'])
 scan_duration=round(time.monotonic()-scan_started,1)
 offers=[x for s in out for x in s['offers']]
 codes=product_checks.group_identifiers(offers)
 for s in out:
  for o in s['offers']:
   if o.get('gtin_conflict'):
    for row in s.get('detail_log',[]):
     if row['url']==o['url']:row['reason']=outcome(o)
 counts={'pages_loaded':sum(s['state'] in ('no_products_discovered','partial_products','products_unverified') for s in out),'completed_navigation':sum(product_checks.queue_complete(s) for s in out),'unique_gtins':codes,'gtin_conflicts':sum(bool(o.get('gtin_conflict')) for o in offers),'verified_offers':sum(bool(o['stock_verified'] and o['english_verified'] and o['price'] and not o.get('condition_review')) for o in offers),'eligible':sum(bool(o['eligible']) for o in offers),'unverified_stores':sum(s['state'] not in ('partial_products','duplicate_store','manual_source') for s in out), 'duplicate_stores':sum(s['state']=='duplicate_store' for s in out),'missing_url':sum(s['state']=='missing_url' for s in out),'states':dict(Counter(s['state'] for s in out)), 'category_pages':sum(s.get('category_pages_checked',0) for s in out),'pages_total':sum(s.get('pages_checked',0) for s in out), 'feed_candidates':sum(s.get('feed_candidates',0) for s in out), 'discovery_requests':sum(s.get('discovery_requests',0) for s in out), 'platforms':dict(Counter(s.get('platform','unknown') for s in out)),
         'scan_duration_seconds':scan_duration,
         'detail_checks':sum(s.get('products_checked',0) for s in out),
         'stores_with_candidates':sum(s.get('candidates',0)>0 for s in out),
         'candidates_skipped':sum(s.get('candidates_skipped',0) for s in out),
         'premium_to_review':sum(bool(o.get('value_review_needed')) for o in offers),
         'slow_stores':[{'id':s['id'],'store':s['store'],'seconds':s.get('elapsed_seconds',0)} for s in sorted(out,key=lambda r:r.get('elapsed_seconds',0),reverse=True)[:8] if s.get('elapsed_seconds',0)>0]}
 counts.update(worker_limits=changes,retries=sum(s.get('retries',0) for s in out),parsed=len(offers),blocked_stores=sum(bool(s.get('blocked')) for s in out),outcomes=dict(Counter(x['reason'] for s in out for x in s.get('detail_log',[]))))
 counts.update(candidates_total=sum(s.get('candidates',0) for s in out),
               stores_queue_done=sum(0<s.get('candidates',0)==s['products_checked'] for s in out),
               discovery_limited=sum(bool(s.get('navigation_pending') or s.get('feed_limits')) for s in out))
 counts.update(manual_candidates=sum(manual_candidate(o) for o in offers),feed_blocked_stores=sum(bool(s.get('feed_blocked')) for s in out),
               missing_fx=counts['outcomes'].get('chybí kurz EUR',0),
               detail_coverage_pct=round(100*counts['detail_checks']/counts['candidates_total'],2) if counts['candidates_total'] else None,
               navigation_pending_total=sum(s.get('navigation_pending',0) for s in out),
               navigation_carried=sum(s.get('navigation_carried',0) for s in out),
               reused_product_pages=sum(s.get('reused_product_pages',0) for s in out),
               navigation_product_skips=sum(s.get('navigation_product_skips',0) for s in out),
               http_requests=sum(s.get('http_requests',0) for s in out))
 counts.update(manual_sources=sum(s['state']=='manual_source' for s in out),
               automatic_stores=sum(s['state'] not in ('duplicate_store','manual_source') for s in out),
               stores_with_prices=sum(any(o.get('price') for o in s['offers']) for s in out),
               stores_with_verified=sum(any(o.get('price') and o.get('stock_verified') and o.get('english_verified') and not o.get('condition_review') for o in s['offers']) for s in out))
 counts['parser_counts']=dict(Counter(o['source'] for o in offers))
 previous_counts=dict(previous.get('counts',{}))
 if previous_counts.get('candidates_total') and isinstance(previous_counts.get('detail_checks'),(int,float)):
  previous_counts['detail_coverage_pct']=round(100*previous_counts['detail_checks']/previous_counts['candidates_total'],2)
 if 'outcomes' in previous_counts:previous_counts['missing_fx']=previous_counts['outcomes'].get('chybí kurz EUR',0)
 if 'states' in previous_counts:previous_counts['unavailable_stores']=previous_counts['states'].get('unavailable',0)
 report={'version':'3.14','previous_version':previous.get('version'),'fx_eur':FX,'previous_counts':previous_counts,'previous_generated_at':previous.get('generated_at'),'detail_limit':args.max_products,'generated_at':dt.datetime.now(dt.timezone.utc).isoformat(),'stores':out,'offers':offers,'counts':counts,'sample_only':bool(args.limit_stores),'methodology':'Best-effort: veřejný Shopify katalog, WooCommerce Store API, sitemap, kategoriové stránky a auditované vstupní URL a primární katalogy; Počet pokusů o detail se vztahuje pouze k objeveným URL. Navigace a feedy mají ochranné limity. Detaily se ověřují průběžně mezi navigačními kroky. Ruční zdroje a duplicity jsou oddělené. Objevená URL není dostupná nabídka. 0 plně auditovaných katalogů.'}
 recovery=load_recovery(ROOT)
 report['scan_health']=reliability.scan_health(previous,report,recovery)
 report['last_known_offers'],stale=reliability.retain(previous,report,recovery,historical_offer_valid)
 counts['stale_offers']=len(stale)
 counts['unavailable_stores']=report['scan_health']['unavailable']
 if report['scan_health']['status']=='degraded':
  print('SCAN DEGRADED: coverage reduced; retained historical deals remain separate from current results.',flush=True)
 data_dir=ROOT/'data';docs=ROOT/'docs';docs.mkdir(exist_ok=True)
 history_path=data_dir/'history.json'
 try:history=json.loads(history_path.read_text(encoding='utf-8'))
 except (OSError,ValueError):history=[]
 # Optional watch: official announcements and community signals. These are article links,
 # NEVER automatically confirmed product releases or preorder stock.
 watch_path=data_dir/'release_watch.json'
 try: previous_watch=json.loads(watch_path.read_text(encoding='utf-8'))
 except (OSError,ValueError):previous_watch={}
 try: release_info=release_watch.watch(ROOT,previous_watch)
 except Exception as e:
  release_info={'initialized':bool(previous_watch.get('initialized')),'entries':previous_watch.get('entries',[]),'new':[], 'sources':[], 'errors':[type(e).__name__], 'baseline_created':False}
 report['release_watch']={key:value for key,value in release_info.items() if key != 'initialized'}
 price_path=data_dir/'product_history.json'
 try:price_state=json.loads(price_path.read_text(encoding='utf-8'))
 except (OSError,ValueError):price_state={}
 seed=dict(previous,offers=[o for o in previous.get('offers',[]) if category(o['title'])==o['category'] and not accessory_or_single(o['title']) and not foreign_title(o['title']) and not o.get('condition_review')])
 if isinstance(price_state,dict) and isinstance(price_state.get('products'),dict):
  for o in previous.get('offers',[]):
   if foreign_title(o['title']) or accessory_or_single(o['title']):price_state['products'].pop(market_history.key(o),None)
 price_state,new=market_history.update(price_state,report,seed)
 counts['market_changes']=len(report['changes'])
 counts.update(event_counts(report['changes']))
 history=extend_scan_history(history,previous,report)
 if not args.dry_run and not args.limit_stores:
  price_path.write_text(json.dumps(price_state,ensure_ascii=False,separators=(',',':'))+'\n',encoding='utf-8')
  history_path.write_text(json.dumps(history,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
  watch_path.write_text(json.dumps({key:value for key,value in release_info.items() if key != 'new'},ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
  (docs/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
  (docs/'index.html').write_text(dashboard(report,history),encoding='utf-8')
  notify_discord(new,report)
 print('SUMMARY',json.dumps(counts,ensure_ascii=False))

if __name__=='__main__':main()
