"""PokeSniper: conservative, auditable best-effort public-store monitor."""
from __future__ import annotations
import argparse
import concurrent.futures
import csv
import datetime as dt
import html
import json
import os
import random
import re
import time
from collections import Counter
from pathlib import Path
from urllib.parse import urljoin, urlparse, urldefrag
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup
import catalog_sources
import release_watch

ROOT = Path(__file__).resolve().parents[1]
UA = 'PokeSniper/0.1 (+https://github.com/PawelON/PokeSniper; public product price monitor)'
HEADERS = {'User-Agent': UA, 'Accept-Language':'cs-CZ,cs;q=0.9,en;q=0.8', 'Accept':'text/html,application/xhtml+xml'}
BLOCK = ['captcha', 'access denied', 'cloudflare ray id', 'verify you are human', 'přístup odepřen']
PACKS = {'booster_box':36, 'bundle':6, 'etb':9, 'pc_etb':11}
LIMITS = {'booster_box':3700, 'bundle':750, 'etb':1767, 'special_etb':1819, 'pc_etb':3000, 'premium':2500}
BAD_TERMS = ('obal', 'sleeve', 'protector', 'toploader', 'acrylic', 'akryl', 'pouzdro', 'binder', 'album', 'display stand', 'empty box', 'case only', 'obaly')
TITLE_RE = re.compile(r'(pokemon|pokémon|pok[eé]mon).{0,95}(elite trainer|\betb\b|booster\s*(box|bundle)|premium collection|figure collection|ultra premium|\bupc\b)', re.I)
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
}


def clean_text(s):
 return ' '.join((s or '').split())

def get_url(url):
 try:
  resp=requests.get(url,timeout=(6,12),headers=HEADERS,allow_redirects=True)
  if resp.status_code in (403,429): return None, f'HTTP {resp.status_code} (blokace / limit)'
  if resp.status_code>=400:return None, f'HTTP {resp.status_code}'
  if 'text/html' not in resp.headers.get('content-type','text/html'):return None, 'jiný typ obsahu'
  if any(t in resp.text[:8000].lower() for t in BLOCK):return None, 'antibot/ověření návštěvníka'
  return resp, None
 except requests.RequestException as e:
  return None, e.__class__.__name__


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
   kind=x.get('@type',[])
   if isinstance(kind,str):kind=[kind]
   if any(str(z).lower().endswith('product') for z in kind):products.append(x)
 return products


def category(name):
 n=clean_text(name).lower()
 if not TITLE_RE.search(n) or any(t in n for t in BAD_TERMS):return None
 if 'pokemon center' in n or 'pokémon center' in n:return 'pc_etb' if ('elite trainer' in n or re.search(r'\betb\b',n)) else None
 if 'booster box' in n or 'booster display' in n:return 'booster_box'
 if 'booster bundle' in n:return 'bundle'
 if 'elite trainer' in n or re.search(r'\betb\b',n):
  return 'special_etb' if any(x in n for x in ('destined rivals','prismatic','151','crown zenith','paldean fates','shrouded fable')) else 'etb'
 if 'premium collection' in n or 'figure collection' in n or 'ultra premium' in n or re.search(r'\bupc\b',n):return 'premium'
 return None


def price_from_value(v):
 try:
  s=str(v).replace('\xa0','').replace(' ','').replace(',','.')
  s=re.sub(r'[^\d.]','',s)
  p=float(s)
  return round(p,2) if 100<=p<=100000 else None
 except (ValueError,TypeError):return None


def parse_offer(product):
 offers=product.get('offers',{})
 if isinstance(offers,list):offers=offers[0] if offers else {}
 if not isinstance(offers,dict):return None,'',None
 price=price_from_value(offers.get('price') or offers.get('lowPrice'))
 currency=str(offers.get('priceCurrency','')).upper()
 avail=str(offers.get('availability','')).lower()
 if currency not in ('CZK','KČ'):return None,'',None
 if 'outofstock' in avail or 'soldout' in avail or 'discontinued' in avail:return price,'vyprodáno',False
 if 'instock' in avail or 'preorder' in avail or 'presale' in avail or 'limitedavailability' in avail:
  return price,'předprodej' if ('preorder' in avail or 'presale' in avail) else 'skladem',True
 return price,'nepotvrzená dostupnost',None


def looks_english(name, description):
 s=(name+' '+description).lower()
 if re.search(r'\b(jp|jpn|japanese|japonština|japonské|japonská|kor|korean|čínská|chinese|německé|deutsch|german)\b',s):return False
 return True  # Unknown language is not considered verified EN; see field language_verified


def product_detail(url, shop_name, expected_name=None):
 resp,error=get_url(url)
 if error:return None,error
 soup=BeautifulSoup(resp.text,'html.parser')
 structured=parse_jsonld(soup)
 meta=soup.select_one('meta[property="og:title"]')
 title=clean_text((meta.get('content') if meta else '') or (soup.title.get_text() if soup.title else '') or expected_name or '')
 if expected_name and category(expected_name):title=expected_name
 desc=' '.join(x.get('content','') for x in soup.select('meta[name="description"], meta[property="og:description"]')[:2])
 # Strictly rely on structured product offer; heuristic currency scraping is intentionally not an alert.
 for prod in structured:
  name=clean_text(prod.get('name') or title)
  typ=category(name)
  if typ is None:continue
  p,availability,ok=parse_offer(prod)
  link=prod.get('url') or resp.url
  if isinstance(link,dict):link=resp.url
  if not str(link).startswith('http'):link=urljoin(resp.url,str(link))
  explicit_en=bool(re.search(r'\b(english|anglick[aáéýí]*|\bEN\b|en verze)\b',name+' '+desc,re.I))
  foreign=not looks_english(name,desc)
  threshold=LIMITS[typ]
  price_qualified=bool(ok is True and p and p<=threshold and not foreign and explicit_en)
  # Premium collections need valuation of guaranteed packs/promos before calling them deals.
  eligible=bool(price_qualified and typ!='premium')
  value_review_needed=bool(price_qualified and typ=='premium')
  return {'store':shop_name,'title':name,'category':typ,'price':p,'currency':'CZK','availability':availability,'stock_verified':ok is True,'english_verified':explicit_en and not foreign,'url':link,'source':'JSON-LD Product/Offer','threshold':threshold,'eligible':eligible,'value_review_needed':value_review_needed,'packs':PACKS.get(typ),'per_pack':round(p/PACKS[typ],2) if p and typ in PACKS else None},None
 # Secondary strictly-confirmed path: OpenGraph product metadata (common on Shopify/WooCommerce).
 # Do not infer price/stock from arbitrary page text, which regularly yields false deals.
 def meta_value(*keys):
  for key in keys:
   m=soup.select_one(f'meta[property="{key}"],meta[name="{key}"]')
   if m and m.get('content'):return clean_text(m['content'])
  return ''
 og_type=meta_value('og:type').lower()
 og_price=price_from_value(meta_value('product:price:amount','og:price:amount'))
 og_curr=meta_value('product:price:currency','og:price:currency').upper()
 og_avail=meta_value('product:availability','og:availability').lower().replace(' ','')
 og_title=meta_value('og:title') or title
 typ=category(og_title)
 if typ and og_type in ('product','product.item') and og_price and og_curr=='CZK' and og_avail:
  status='vyprodáno' if any(t in og_avail for t in ('outofstock','out_of_stock','unavailable','soldout','sold_out')) else ('předprodej' if 'preorder' in og_avail else ('skladem' if any(t in og_avail for t in ('instock','in_stock','available')) else 'nepotvrzená dostupnost'))
  stock_ok=status in ('skladem','předprodej')
  english=bool(re.search(r'\b(english|anglick[aáéýí]*|EN|en verze)\b',og_title+' '+desc,re.I)) and looks_english(og_title,desc)
  return {'store':shop_name,'title':og_title,'category':typ,'price':og_price,'currency':'CZK','availability':status,'stock_verified':stock_ok,'english_verified':english,'url':resp.url,'source':'OpenGraph product/price/availability','threshold':LIMITS[typ],'eligible':bool(stock_ok and english and og_price<=LIMITS[typ] and typ!='premium'),'value_review_needed':bool(stock_ok and english and og_price<=LIMITS[typ] and typ=='premium'),'packs':PACKS.get(typ),'per_pack':round(og_price/PACKS[typ],2) if typ in PACKS else None},None
 return None,'bez ověřitelného strukturovaného produktu / ceny'


# Crawl only category/listing pages; every price still comes from a distinct product detail.
CATEGORY_LINK = re.compile(r'(pokemon|pok[eé]mon|\betb\b|elite.trainer|booster|sealed|karetn[ií]|kart[iy]|tcg)', re.I)
EXCLUDE_LINK = re.compile(r'(singles|kusov[eé]|jednotliv[eé]|p[oó]ukaz|obaly|doplnky|p[rř][ií]slu[sš]enstv[ií]|blog|contact|kontakt|login|registrace|\?add-to-cart)', re.I)
PAGINATION = re.compile(r'(?:[?&]page=|/strana-\d+/|/page/\d+/)', re.I)


def same_host(a,b):
 return urlparse(a).hostname and urlparse(a).hostname.removeprefix('www.') == urlparse(b).hostname.removeprefix('www.')


def get_candidates(soup,base,max_items):
 seen=set();candidates=[]
 for prod in parse_jsonld(soup):
  n=clean_text(prod.get('name',''))
  if not category(n):continue
  u=prod.get('url') or ''
  if not u and isinstance(prod.get('offers'),dict):u=prod['offers'].get('url','')
  if isinstance(u,str) and u:candidates.append((urljoin(base,u),n))
 for a in soup.select('a[href]'):
  name=clean_text(a.get_text(' ',strip=True) or (a.find('img').get('alt','') if a.find('img') else ''))
  href=a.get('href','')
  if not href or href.startswith(('javascript:','mailto:','#')):continue
  if EXCLUDE_LINK.search(href):continue
  if not (category(name) or (SITE_HINT.search(href) and CATEGORY_HINT.search(href))):continue
  url=urljoin(base,href)
  if not same_host(url,base):continue
  candidates.append((url,name))
 result=[]
 for u,n in candidates:
  u=urldefrag(u)[0]
  if u in seen:continue
  seen.add(u);result.append((u,n))
  if len(result)>=max_items:break
 return result


def category_pages(soup,base,max_items=6):
 """Discover relevant navigation/category/pagination links, without blindly crawling entire shops."""
 found=[];seen=set()
 for a in soup.select('a[href]'):
  href=a.get('href','');name=clean_text(a.get_text(' ',strip=True))
  if not href or href.startswith(('javascript:','mailto:','#')):continue
  link=urldefrag(urljoin(base,href))[0]
  if link in seen or not same_host(link,base) or EXCLUDE_LINK.search(link):continue
  # A navigation entry such as 'Pokémon ETB' may look like a product name.
  # The candidate list will inspect it as a product if appropriate; still visit as category.
  if not (CATEGORY_LINK.search(name) or CATEGORY_LINK.search(urlparse(link).path)):continue
  if link.rstrip('/')==base.rstrip('/'):continue
  if PAGINATION.search(link) and not re.search(r'(pokemon|tcg|karty)',link,re.I):continue
  seen.add(link);found.append(link)
  if len(found)>=max_items:break
 return found


def load_entrypoints():
 p=ROOT/'data/entrypoints.csv'
 if not p.exists():return {}
 with p.open(encoding='utf-8-sig',newline='') as f:
  return {int(r['id']):r['category_url'].strip() for r in csv.DictReader(f) if r['category_url'].strip()}


def prioritize_candidates(found, max_products):
 """Spread limited detail checks across product types instead of first 8 sitemap links.

 Candidate discovery is a partial index; never count a candidate as a verified offer.
 Stable order within each type keeps repeated scans reproducible.
 """
 order=('etb','bundle','booster_box','pc_etb','premium','other')
 groups={key:[] for key in order}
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
    result.append(groups[kind].pop(0))
 return result


def scan_store(shop,max_products):
 started=time.monotonic()
 shop=dict(shop)
 name=shop['name'];url=shop['url'].strip() or KNOWN_URLS.get(name,'')
 result={'id':int(shop['id']),'store':name,'site':url,'state':'not_checked','reason':'','candidates':0,'products_checked':0,'offers':[], 'pages_checked':0,'category_pages_checked':0,'checked_urls':[], 'platform':'unknown', 'catalog_endpoints':[], 'feed_candidates':0, 'discovery_requests':0, 'discovery_errors':[], 'elapsed_seconds':0.0, 'candidates_skipped':0}
 if not url:
  result.update(state='missing_url',reason='V databázi není doložená URL prodejce; chybí a nelze ji bezpečně odhadovat')
  result['elapsed_seconds']=round(time.monotonic()-started,2)
  return result
 if not url.startswith(('http://','https://')):
  result.update(state='invalid_url',reason='Neplatná URL');result['elapsed_seconds']=round(time.monotonic()-started,2);return result
 # If a category entrypoint is supplied, prefer it; fall back to store URL.
 entry=ENTRYPOINTS.get(int(shop['id']))
 seeds=[entry,url] if entry and entry!=url else [url]
 categories=[];visited=set();errors=[];found=[];found_set=set();any_page=False;platform='unknown'
 def inspect_page(page,is_category=False):
  nonlocal any_page,platform
  if not page or page in visited:return
  visited.add(page)
  resp,err=get_url(page)
  if err:
   errors.append(f'{page}: {err}')
   return
  any_page=True;result['pages_checked']+=1
  if is_category:result['category_pages_checked']+=1
  result['checked_urls'].append(resp.url)
  soup=BeautifulSoup(resp.text,'html.parser')
  if platform=='unknown':platform=catalog_sources.detect_platform(resp.text)
  # Candidate URLs are only *candidates*: price/availability are read from product detail.
  for link,label in get_candidates(soup,resp.url,max_products*3):
   if link not in found_set:
    found_set.add(link);found.append((link,label))
  for link in category_pages(soup,resp.url,6):
   if link not in visited and link not in categories:categories.append(link)
  if any(category(str(prod.get('name',''))) for prod in parse_jsonld(soup)):
   if resp.url not in found_set:
    found_set.add(resp.url);found.insert(0,(resp.url,''))

 for seed in seeds:inspect_page(seed,is_category=(seed==entry))
 # Inspect at most four additional navigation/category pages. Never claim complete coverage.
 for target in categories[:4]:inspect_page(target,is_category=True)
 # Platform-specific public sources discover candidates; product details still require
 # independently verified CZK price, availability and explicit EN language.
 result['platform']=platform
 if any_page:
  discovered=catalog_sources.discover(url,platform,max_candidates=max_products*3)
  result['catalog_endpoints']=discovered['sources']
  result['feed_candidates']=len(discovered['candidates'])
  result['discovery_requests']=discovered['requests']
  result['discovery_errors']=discovered['errors']
  preferred=[]
  for link,title in discovered['candidates']:
   if link not in found_set:
    found_set.add(link);preferred.append((link,title))
  found=preferred+found
 result['candidates']=len(found)
 result['candidates_skipped']=max(0,len(found)-max_products)
 for target,label in prioritize_candidates(found,max_products):
  p,err=product_detail(target,name,label)
  result['products_checked']+=1
  if p:result['offers'].append(p)
  elif err:errors.append(f'{target}: {err}')
 if not any_page:
  result.update(state='unavailable',reason='; '.join(errors[:2]) or 'Nedostupná stránka')
 elif result['offers']:
  result.update(state='partial_products',reason=f'{result["pages_checked"]} načtených stránek, {result["products_checked"]} produktů; není to celý katalog')
 elif found:
  result.update(state='products_unverified',reason=f'{result["pages_checked"]} stránek, {len(found)} kandidátů, bez ověřitelných nabídek; '+(errors[0] if errors else ''))
 else:
  result.update(state='no_products_discovered',reason=f'{result["pages_checked"]} stránek načteno, bez odpovídajících produktů (neznamená bez nabídky)')
 result['elapsed_seconds']=round(time.monotonic()-started,2)
 return result


# Explicit category URL overrides supplied and maintained in data/entrypoints.csv.
ENTRYPOINTS=load_entrypoints()


def dashboard(report,history):
 # Embedded escaped JSON, no remote scripts/assets/third party access needed.
 payload=json.dumps({'report':report,'history':history},ensure_ascii=False).replace('<','\\u003c')
 template='''<!doctype html><html lang="cs"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>PokéSniper • TCG deal radar</title><style>
:root{color-scheme:dark;font-family:Inter,system-ui,Arial,sans-serif;background:#080e1a;color:#ecf3ff}*{box-sizing:border-box}body{max-width:1180px;margin:0 auto;padding:36px 22px}header{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:12px;margin-bottom:25px}h1{font-size:clamp(2rem,4vw,3rem);margin:0}h1 span{color:#fbcc59}.muted{color:#a7b3c9}a{color:#80c8ff}.chip{padding:7px 12px;border:1px solid #33425d;border-radius:20px;font-size:13px}.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:13px}.stat,.panel{background:#121c2c;border:1px solid #2b3b56;border-radius:18px;padding:20px}.number{font-size:32px;font-weight:800;margin:8px 0}.panel{margin-top:22px}h2{font-size:20px;margin-top:0}table{width:100%;border-collapse:collapse;font-size:14px}th{text-align:left;color:#a7b3c9}th,td{padding:12px 8px;border-bottom:1px solid #283951;vertical-align:top}tr:last-child td{border:0}.scroll{overflow-x:auto}.filter{width:100%;padding:12px 15px;border-radius:12px;background:#0c1625;color:white;border:1px solid #36465c}small{color:#a7b3c9}.yes{color:#86e2ae}.no{color:#ffb7a5}.warning{color:#ffce66}.footer{margin-top:26px;font-size:13px;color:#a7b3c9}a:hover{text-decoration:none}button{background:#1b324d;color:white;border:1px solid #365173;border-radius:10px;padding:9px 14px;cursor:pointer}
</style></head><body><header><div><h1>🎯 Poké<span>Sniper</span></h1><p class="muted">Pokémon TCG • veřejné nabídky • evidence skutečně prověřených obchodů</p></div><div class="chip" id="stamp">Čeká na první sken</div></header><section class="stats" id="stats"></section><section class="panel"><h2>🔥 Ověřené nabídky pod limitem</h2><p class="muted">Pouze zboží s potvrzenou cenou CZK, dostupností a anglickým jazykem. Nález není automatické doporučení k investici.</p><div class="scroll"><table><thead><tr><th>Produkt</th><th>Obchod</th><th>Cena</th><th>Kus / booster</th><th>Stav</th></tr></thead><tbody id="deals"></tbody></table></div></section><section class="panel"><h2>🔍 Prémiové kolekce k ocenění</h2><p class="muted">Cena je pod sledovaným limitem, ale zatím NEMÁME ověřenou hodnotu garantovaných boosterů a promo karet. Nejde o potvrzené výhodné nabídky.</p><div class="scroll"><table><thead><tr><th>Produkt</th><th>Obchod</th><th>Cena</th><th>Stav</th></tr></thead><tbody id="premium"></tbody></table></div></section><section class="panel"><h2>⏱️ Výkon skeneru</h2><p id="perf-line" class="muted">Načítání metrik…</p><p class="muted">Nejpomalejší obchody z posledního skenu (včetně požadavků na jejich katalogy):</p><div class="scroll"><table><thead><tr><th>Obchod</th><th>Čas</th></tr></thead><tbody id="slow"></tbody></table></div></section><section class="panel"><h2>🩺 Stav automatizace</h2><p id="health-line" class="muted">Kontrola stáří reportu…</p><p id="workflow-health" class="muted">Zjišťuji poslední GitHub Actions běh…</p></section><section class="panel"><h2>📰 Novinky a možné nadcházející sety</h2><p class="muted">Oficiální zprávy a komunitní informace jsou oddělené. Nový článek neznamená potvrzenou edici ani dostupný předprodej.</p><div id="newswatch" class="muted">Zatím bez záznamů.</div></section><section class="panel"><h2>🧾 Audit všech obchodů</h2><input class="filter" id="filter" placeholder="Filtrovat obchod, stav nebo důvod…"><p class="muted">Načtená stránka není totéž jako kompletní prověření katalogu. Nevynucujeme falešné 100% pokrytí.</p><div class="scroll"><table><thead><tr><th>ID</th><th>Obchod</th><th>Stav</th><th>Produkty</th><th>Vysvětlení</th></tr></thead><tbody id="audit"></tbody></table></div></section><div class="footer">Zdroj: <a href="https://github.com/PawelON/PokeSniper">GitHub</a> • bez cookies a analytiky • údaje mohou zastarat.</div><script>
const DATA=__DATA__;const r=DATA.report||{};let shops=r.stores||[], offers=r.offers||[];const el=(s)=>document.getElementById(s);const safe=(s)=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
el('stamp').textContent=r.generated_at ? 'Poslední sken: '+new Date(r.generated_at).toLocaleString('cs-CZ',{timeZone:'Europe/Prague'}) : 'Čeká na první sken';
const counts=r.counts||{};let stat=[['Obchodů v databázi',shops.length],['Obchody s načtenou stránkou',counts.pages_loaded||0],['Načtené stránky celkem',counts.pages_total||0],['Katalogové podstránky',counts.category_pages||0],['Kompletně prověřené katalogy',counts.fully_audited||0],['Detailně kontrolované produkty',counts.detail_checks||0],['Potvrzené produkty',counts.verified_offers||0],['Nabídky pod limitem',counts.eligible||0],['Prémiovky k ocenění',counts.premium_to_review||0],['Obchody bez získaných produktů',counts.unverified_stores||0]];el('stats').innerHTML=stat.map(([n,v])=>`<div class="stat"><div class="muted">${safe(n)}</div><div class="number">${safe(v)}</div></div>`).join('');
let deals=offers.filter(o=>o.eligible).sort((a,b)=>a.price-b.price);el('deals').innerHTML=deals.length?deals.map(o=>`<tr><td><a href="${safe(o.url)}" rel="noopener noreferrer" target="_blank">${safe(o.title)}</a><br><small>${safe(o.category)}</small></td><td>${safe(o.store)}</td><td><b>${safe(o.price)} Kč</b></td><td>${o.per_pack?safe(o.per_pack)+' Kč':'—'}</td><td class="yes">${safe(o.availability)}</td></tr>`).join(''):'<tr><td colspan="5" class="muted">Zatím žádné plně ověřené nabídky. To neznamená, že obchody žádné nemají.</td></tr>';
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
el('premium').innerHTML=review.length?review.map(o=>`<tr><td><a href="${safe(o.url)}" rel="noopener noreferrer" target="_blank">${safe(o.title)}</a></td><td>${safe(o.store)}</td><td>${safe(o.price)} Kč</td><td class="warning">${safe(o.availability)} • nutné ocenění obsahu</td></tr>`).join(''):'<tr><td colspan="4" class="muted">Zatím žádné kolekce k ocenění.</td></tr>';
el('perf-line').textContent='Čas samotného skenování: '+(counts.scan_duration_seconds??'—')+' s • detailně prověřeno '+(counts.detail_checks??'—')+' produktových stránek • '+(counts.candidates_skipped??'—')+' kandidátů mimo limit výběru.';
el('slow').innerHTML=(counts.slow_stores||[]).map(o=>`<tr><td>${safe(o.store)}</td><td>${safe(o.seconds)} s</td></tr>`).join('')||'<tr><td colspan="2" class="muted">Metriky zatím nejsou dostupné.</td></tr>';
function audit(){let q=el('filter').value.toLocaleLowerCase('cs');el('audit').innerHTML=shops.filter(s=>JSON.stringify(s).toLocaleLowerCase('cs').includes(q)).map(s=>`<tr><td>${safe(s.id)}</td><td>${s.site?`<a href="${safe(s.site)}" target="_blank" rel="noopener noreferrer">${safe(s.store)}</a>`:safe(s.store)}</td><td class="${s.state==='partial_products'?'yes':s.state==='missing_url'?'no':'warning'}">${safe(s.state)}</td><td>${safe(s.products_checked)}</td><td><small>${safe(s.reason)}</small></td></tr>`).join('')}el('filter').addEventListener('input',audit);audit();
</script></body></html>'''
 controls = '''<div style="display:flex;gap:10px;flex-wrap:wrap;margin:15px 0">
  <a href="https://github.com/PawelON/PokeSniper/actions/workflows/scan.yml" target="_blank" rel="noopener noreferrer" style="background:#2563eb;color:#fff;padding:12px 18px;border-radius:12px;text-decoration:none;font-weight:bold">⚡ Aktualizovat ceny (GitHub Actions)</a>
  <button onclick="window.location.reload()" style="background:#1b324d;color:#fff;padding:12px 18px;border-radius:12px">🔄 Obnovit dashboard</button>
 </div>'''
 template=template.replace('</header>',controls+'</header>',1)
 return template.replace('__DATA__',payload)


def notify_discord(new_items,report):
 hook=os.environ.get('DISCORD_WEBHOOK_URL','').strip()
 if not hook or not new_items:return
 lines=[f'🎯 **PokéSniper** • {len(new_items)} nových ověřených nabídek']
 for x in new_items[:12]:lines.append(f"• **{x['title']}** — {x['price']:.0f} Kč | {x['store']}\n{x['url']}")
 lines.append(f"Audit: {report['counts']['pages_loaded']}/{len(report['stores'])} stránek načteno; úplný audit katalogů 0 (omezení scraperu).")
 try:requests.post(hook,json={'content':'\n'.join(lines)[:1950]},timeout=10).raise_for_status()
 except requests.RequestException as e:print('Discord not delivered:',type(e).__name__)


def main():
 scan_started=time.monotonic()
 ap=argparse.ArgumentParser();ap.add_argument('--max-workers',type=int,default=5);ap.add_argument('--max-products',type=int,default=8);ap.add_argument('--limit-stores',type=int,default=0);ap.add_argument('--dry-run',action='store_true');args=ap.parse_args()
 with (ROOT/'data/stores.csv').open(encoding='utf-8',newline='') as f:stores=list(csv.DictReader(f))
 if len(stores)!=172 or [int(s['id']) for s in stores]!=list(range(1,173)):raise RuntimeError('Neúplný checklist 1–172')
 if args.limit_stores:stores=stores[:args.limit_stores]
 out=[]
 with concurrent.futures.ThreadPoolExecutor(max_workers=max(1,min(10,args.max_workers))) as pool:
  futures={pool.submit(scan_store,s,max(1,min(30,args.max_products))):s for s in stores}
  for future in concurrent.futures.as_completed(futures):
   try:r=future.result()
   except Exception as e:
    s=futures[future];r={'id':int(s['id']),'store':s['name'],'site':s['url'],'state':'error','reason':type(e).__name__,'candidates':0,'products_checked':0,'offers':[]}
   out.append(r);print(f"[{r['id']:>3}] {r['store']}: {r['state']} ({r['products_checked']} items)",flush=True)
 out.sort(key=lambda s:s['id'])
 scan_duration=round(time.monotonic()-scan_started,1)
 offers=[x for s in out for x in s['offers']]
 counts={'pages_loaded':sum(s['state'] in ('no_products_discovered','partial_products','products_unverified') for s in out),'fully_audited':0,'verified_offers':sum(bool(o['stock_verified'] and o['english_verified'] and o['price']) for o in offers),'eligible':sum(bool(o['eligible']) for o in offers),'unverified_stores':sum(s['state'] not in ('partial_products',) for s in out),'missing_url':sum(s['state']=='missing_url' for s in out),'states':dict(Counter(s['state'] for s in out)), 'category_pages':sum(s.get('category_pages_checked',0) for s in out),'pages_total':sum(s.get('pages_checked',0) for s in out), 'feed_candidates':sum(s.get('feed_candidates',0) for s in out), 'discovery_requests':sum(s.get('discovery_requests',0) for s in out), 'platforms':dict(Counter(s.get('platform','unknown') for s in out)),
         'scan_duration_seconds':scan_duration,
         'detail_checks':sum(s.get('products_checked',0) for s in out),
         'stores_with_candidates':sum(s.get('candidates',0)>0 for s in out),
         'candidates_skipped':sum(s.get('candidates_skipped',0) for s in out),
         'premium_to_review':sum(bool(o.get('value_review_needed')) for o in offers),
         'slow_stores':[{'id':s['id'],'store':s['store'],'seconds':s.get('elapsed_seconds',0)} for s in sorted(out,key=lambda r:r.get('elapsed_seconds',0),reverse=True)[:8] if s.get('elapsed_seconds',0)>0]}
 report={'generated_at':dt.datetime.now(dt.timezone.utc).isoformat(),'stores':out,'offers':offers,'counts':counts,'sample_only':bool(args.limit_stores),'methodology':'Best-effort: veřejný Shopify katalog, WooCommerce Store API, sitemap a kategoriové stránky; omezený počet produktových detailů. Objevená URL není dostupná nabídka. 0 plně auditovaných katalogů.'}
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
 prev=history[-1].get('eligible_urls',[]) if history else []
 new=[o for o in offers if o['eligible'] and o['url'] not in prev]
 if not args.dry_run:
  history.append({'timestamp':report['generated_at'],'pages_loaded':counts['pages_loaded'],'eligible':counts['eligible'],'eligible_urls':[o['url'] for o in offers if o['eligible']]})
  history=history[-60:]
  history_path.write_text(json.dumps(history,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
  watch_path.write_text(json.dumps({key:value for key,value in release_info.items() if key != 'new'},ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
  (docs/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
  (docs/'index.html').write_text(dashboard(report,history),encoding='utf-8')
  notify_discord(new,report)
 print('SUMMARY',json.dumps(counts,ensure_ascii=False))

if __name__=='__main__':main()
