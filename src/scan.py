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
  eligible=bool(ok is True and p and p<=threshold and not foreign and explicit_en)
  return {'store':shop_name,'title':name,'category':typ,'price':p,'currency':'CZK','availability':availability,'stock_verified':ok is True,'english_verified':explicit_en and not foreign,'url':link,'source':'JSON-LD Product/Offer','threshold':threshold,'eligible':eligible,'packs':PACKS.get(typ),'per_pack':round(p/PACKS[typ],2) if p and typ in PACKS else None},None
 return None,'bez ověřitelného strukturovaného produktu / ceny'


def get_candidates(soup,base,max_items):
 seen=set();candidates=[]
 for prod in parse_jsonld(soup):
  n=clean_text(prod.get('name',''))
  if not category(n):continue
  u=prod.get('url') or ''
  if not u and isinstance(prod.get('offers'),dict):u=prod['offers'].get('url','')
  if isinstance(u,str) and u:candidates.append((urljoin(base,u),n))
 for a in soup.select('a[href]'):
  name=clean_text(a.get_text(' ',strip=True))
  href=a.get('href','')
  if not href or href.startswith(('javascript:','mailto:','#')):continue
  # Don't treat navigation/category links as verified products.
  if not (category(name) or (SITE_HINT.search(href) and CATEGORY_HINT.search(href))):continue
  url=urljoin(base,href)
  if urlparse(url).netloc!=urlparse(base).netloc:continue
  candidates.append((url,name))
 result=[]
 for u,n in candidates:
  u=urldefrag(u)[0]
  if u in seen:continue
  seen.add(u);result.append((u,n))
  if len(result)>=max_items:break
 return result


def scan_store(shop,max_products):
 shop=dict(shop)
 name=shop['name'];url=shop['url'].strip() or KNOWN_URLS.get(name,'')
 result={'id':int(shop['id']),'store':name,'site':url,'state':'not_checked','reason':'','candidates':0,'products_checked':0,'offers':[]}
 if not url:
  result.update(state='missing_url',reason='V databázi není ověřená URL; nutno doplnit manuálně')
  return result
 if not url.startswith(('http://','https://')):
  result.update(state='invalid_url',reason='Neplatná URL');return result
 resp,error=get_url(url)
 if error:
  result.update(state='unavailable',reason=error);return result
 result['site']=resp.url
 soup=BeautifulSoup(resp.text,'html.parser')
 items=get_candidates(soup,resp.url,max_products)
 result['candidates']=len(items)
 # If homepage itself is a product, inspect it directly.
 direct=parse_jsonld(soup)
 if any(category(str(p.get('name',''))) for p in direct):items=[(resp.url,'')]+[(u,n) for u,n in items if u!=resp.url]
 errors=[]
 for target, label in items[:max_products]:
  p,err=product_detail(target,name,label)
  result['products_checked']+=1
  if p:result['offers'].append(p)
  elif err:errors.append(err)
 if not items:result.update(state='no_products_discovered',reason='Stránka načtena, ale žádný odpovídající odkaz/JSON-LD nebyl objeven (neznamená bez nabídky)')
 elif result['offers']:result.update(state='partial_products',reason=f'Prohlédnuto nejvýše {max_products} produktů, nikoli celý katalog')
 else:result.update(state='products_unverified',reason='Nalezené odkazy bez ověřitelné ceny/JSON-LD; '+(errors[0] if errors else ''))
 return result


def dashboard(report,history):
 # Embedded escaped JSON, no remote scripts/assets/third party access needed.
 payload=json.dumps({'report':report,'history':history},ensure_ascii=False).replace('<','\\u003c')
 template='''<!doctype html><html lang="cs"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>PokéSniper • TCG deal radar</title><style>
:root{color-scheme:dark;font-family:Inter,system-ui,Arial,sans-serif;background:#080e1a;color:#ecf3ff}*{box-sizing:border-box}body{max-width:1180px;margin:0 auto;padding:36px 22px}header{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:12px;margin-bottom:25px}h1{font-size:clamp(2rem,4vw,3rem);margin:0}h1 span{color:#fbcc59}.muted{color:#a7b3c9}a{color:#80c8ff}.chip{padding:7px 12px;border:1px solid #33425d;border-radius:20px;font-size:13px}.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:13px}.stat,.panel{background:#121c2c;border:1px solid #2b3b56;border-radius:18px;padding:20px}.number{font-size:32px;font-weight:800;margin:8px 0}.panel{margin-top:22px}h2{font-size:20px;margin-top:0}table{width:100%;border-collapse:collapse;font-size:14px}th{text-align:left;color:#a7b3c9}th,td{padding:12px 8px;border-bottom:1px solid #283951;vertical-align:top}tr:last-child td{border:0}.scroll{overflow-x:auto}.filter{width:100%;padding:12px 15px;border-radius:12px;background:#0c1625;color:white;border:1px solid #36465c}small{color:#a7b3c9}.yes{color:#86e2ae}.no{color:#ffb7a5}.warning{color:#ffce66}.footer{margin-top:26px;font-size:13px;color:#a7b3c9}a:hover{text-decoration:none}button{background:#1b324d;color:white;border:1px solid #365173;border-radius:10px;padding:9px 14px;cursor:pointer}
</style></head><body><header><div><h1>🎯 Poké<span>Sniper</span></h1><p class="muted">Pokémon TCG • veřejné nabídky • evidence skutečně prověřených obchodů</p></div><div class="chip" id="stamp">Čeká na první sken</div></header><section class="stats" id="stats"></section><section class="panel"><h2>🔥 Ověřené nabídky pod limitem</h2><p class="muted">Pouze zboží s potvrzenou cenou CZK, dostupností a anglickým jazykem. Nález není automatické doporučení k investici.</p><div class="scroll"><table><thead><tr><th>Produkt</th><th>Obchod</th><th>Cena</th><th>Kus / booster</th><th>Stav</th></tr></thead><tbody id="deals"></tbody></table></div></section><section class="panel"><h2>🧾 Audit všech obchodů</h2><input class="filter" id="filter" placeholder="Filtrovat obchod, stav nebo důvod…"><p class="muted">Načtená stránka není totéž jako kompletní prověření katalogu. Nevynucujeme falešné 100% pokrytí.</p><div class="scroll"><table><thead><tr><th>ID</th><th>Obchod</th><th>Stav</th><th>Produkty</th><th>Vysvětlení</th></tr></thead><tbody id="audit"></tbody></table></div></section><div class="footer">Zdroj: <a href="https://github.com/PawelON/PokeSniper">GitHub</a> • bez cookies a analytiky • údaje mohou zastarat.</div><script>
const DATA=__DATA__;const r=DATA.report||{};let shops=r.stores||[], offers=r.offers||[];const el=(s)=>document.getElementById(s);const safe=(s)=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
el('stamp').textContent=r.generated_at ? 'Poslední sken: '+new Date(r.generated_at).toLocaleString('cs-CZ',{timeZone:'Europe/Prague'}) : 'Čeká na první sken';
const counts=r.counts||{};let stat=[['Obchodů v databázi',shops.length],['Načtené stránky',counts.pages_loaded||0],['Kompletně prověřené katalogy',counts.fully_audited||0],['Potvrzené produkty',counts.verified_offers||0],['Nabídky pod limitem',counts.eligible||0],['Nezískaná / neověřená data',counts.unverified_stores||0]];el('stats').innerHTML=stat.map(([n,v])=>`<div class="stat"><div class="muted">${safe(n)}</div><div class="number">${safe(v)}</div></div>`).join('');
let deals=offers.filter(o=>o.eligible).sort((a,b)=>a.price-b.price);el('deals').innerHTML=deals.length?deals.map(o=>`<tr><td><a href="${safe(o.url)}" rel="noopener noreferrer" target="_blank">${safe(o.title)}</a><br><small>${safe(o.category)}</small></td><td>${safe(o.store)}</td><td><b>${safe(o.price)} Kč</b></td><td>${o.per_pack?safe(o.per_pack)+' Kč':'—'}</td><td class="yes">${safe(o.availability)}</td></tr>`).join(''):'<tr><td colspan="5" class="muted">Zatím žádné plně ověřené nabídky. To neznamená, že obchody žádné nemají.</td></tr>';
function audit(){let q=el('filter').value.toLocaleLowerCase('cs');el('audit').innerHTML=shops.filter(s=>JSON.stringify(s).toLocaleLowerCase('cs').includes(q)).map(s=>`<tr><td>${safe(s.id)}</td><td>${s.site?`<a href="${safe(s.site)}" target="_blank" rel="noopener noreferrer">${safe(s.store)}</a>`:safe(s.store)}</td><td class="${s.state==='partial_products'?'yes':s.state==='missing_url'?'no':'warning'}">${safe(s.state)}</td><td>${safe(s.products_checked)}</td><td><small>${safe(s.reason)}</small></td></tr>`).join('')}el('filter').addEventListener('input',audit);audit();
</script></body></html>'''
 # Tlačítka se vloží do HTML při každém generování dashboardu.
 controls = '''
 <div style="display:flex;gap:10px;flex-wrap:wrap;margin:15px 0">
   <a href="https://github.com/PawelON/PokeSniper/actions/workflows/scan.yml"
      target="_blank" rel="noopener noreferrer"
      style="background:#2563eb;color:white;padding:12px 18px;border-radius:12px;text-decoration:none;font-weight:bold">
      ⚡ Aktualizovat ceny
   </a>
   <button onclick="window.location.reload()"
           style="background:#1b324d;color:white;padding:12px 18px;border-radius:12px">
      🔄 Obnovit dashboard
   </button>
 </div>
 '''

 template = template.replace('</header>', controls + '</header>', 1)
 return template.replace('__DATA__', payload)


def notify_discord(new_items,report):
 hook=os.environ.get('DISCORD_WEBHOOK_URL','').strip()
 if not hook or not new_items:return
 lines=[f'🎯 **PokéSniper** • {len(new_items)} nových ověřených nabídek']
 for x in new_items[:12]:lines.append(f"• **{x['title']}** — {x['price']:.0f} Kč | {x['store']}\n{x['url']}")
 lines.append(f"Audit: {report['counts']['pages_loaded']}/{len(report['stores'])} stránek načteno; úplný audit katalogů 0 (omezení scraperu).")
 try:requests.post(hook,json={'content':'\n'.join(lines)[:1950]},timeout=10).raise_for_status()
 except requests.RequestException as e:print('Discord not delivered:',type(e).__name__)


def main():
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
 offers=[x for s in out for x in s['offers']]
 counts={'pages_loaded':sum(s['state'] in ('no_products_discovered','partial_products','products_unverified') for s in out),'fully_audited':0,'verified_offers':sum(bool(o['stock_verified'] and o['english_verified'] and o['price']) for o in offers),'eligible':sum(bool(o['eligible']) for o in offers),'unverified_stores':sum(s['state'] not in ('partial_products',) for s in out),'missing_url':sum(s['state']=='missing_url' for s in out),'states':dict(Counter(s['state'] for s in out))}
 report={'generated_at':dt.datetime.now(dt.timezone.utc).isoformat(),'stores':out,'offers':offers,'counts':counts,'sample_only':bool(args.limit_stores),'methodology':'Best-effort: omezené prohlížení vstupních stránek a max. N odkazů, ne úplný katalog; 0 plně auditovaných katalogů.'}
 data_dir=ROOT/'data';docs=ROOT/'docs';docs.mkdir(exist_ok=True)
 history_path=data_dir/'history.json'
 try:history=json.loads(history_path.read_text(encoding='utf-8'))
 except (OSError,ValueError):history=[]
 prev=history[-1].get('eligible_urls',[]) if history else []
 new=[o for o in offers if o['eligible'] and o['url'] not in prev]
 if not args.dry_run:
  history.append({'timestamp':report['generated_at'],'pages_loaded':counts['pages_loaded'],'eligible':counts['eligible'],'eligible_urls':[o['url'] for o in offers if o['eligible']]})
  history=history[-60:]
  history_path.write_text(json.dumps(history,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
  (docs/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
  (docs/'index.html').write_text(dashboard(report,history),encoding='utf-8')
  notify_discord(new,report)
 print('SUMMARY',json.dumps(counts,ensure_ascii=False))

if __name__=='__main__':main()
