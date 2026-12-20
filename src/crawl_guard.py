"""Public, read-only catalogue request guards shared by HTML and feed crawlers."""
from __future__ import annotations
import re
import threading
import time
from email.utils import parsedate_to_datetime
from contextlib import contextmanager
from urllib.parse import parse_qsl, unquote, urljoin, urlsplit

MIN_HOST_INTERVAL = 0.35
MAX_REDIRECTS = 5
MAX_URL_LENGTH = 2048
NUMERIC_PAGE_KEYS = {'page','paged','pagenumber','strana','offset'}
ACTION_KEYS = {
    'add-to-cart','addtocart','remove-item','remove-from-cart','empty-cart',
    'update-cart','updatecart','wc-ajax','add-to-wishlist','remove-from-wishlist',
    'add-to-compare','remove-from-compare','checkout','place-order','logout',
    'delete','remove','submit','purchase','buy-now','add-to-basket',
}
ACTION_PATH = re.compile(r'(?:^|/)(?:cart|basket|kos[ií]k|checkout|pokladna|objednavka|objednávka|wishlist|my-account|login|logout|prihlaseni|přihlášení|add-to-cart|addtocart|addcartitem|add-to-basket|remove-from-cart|removefromcart|order-confirmation)(?:/|$)',re.I)
GAME = re.compile(r'\b(?:magic the gathering|mtg|yu gi oh|yugioh|lorcana|one piece|digimon|flesh and blood|star wars|disney lorcana)\b',re.I)
POKEMON = re.compile(r'pok[eé]mon',re.I)
LOCK=threading.Lock()
NEXT_START={}
RETRY_UNTIL={}
SLOW_HOSTS={'cardsworld.cz','cheapgame.cz','logomaty.cz','tcgkarty.cz','kartyakostky.eu','pokekoutek.cz'}

def retry_deadline(value,now):
    try:
        text=str(value).strip()
        if text.isascii() and text.isdigit():return now+int(text)
        stamp=parsedate_to_datetime(text)
        if stamp.tzinfo is not None:return max(now,stamp.timestamp())
    except (ValueError,TypeError,OverflowError,OSError):
        pass
    return now+60

def origin_host(url):
    return (urlsplit(url).hostname or '').lower().removeprefix('www.')

def pause_until(url,deadline):
    host=origin_host(url)
    with LOCK:RETRY_UNTIL[host]=max(RETRY_UNTIL.get(host,0),deadline)

def retry_until(url):
    with LOCK:return RETRY_UNTIL.get(origin_host(url),0)

LOCAL=threading.local()

@contextmanager
def count_requests():
    previous=getattr(LOCAL,'requests',None)
    counter=[0];LOCAL.requests=counter
    try:yield counter
    finally:
        if previous is None:del LOCAL.requests
        else:LOCAL.requests=previous


class UnsafeURL(ValueError):
    pass


def normalized_key(key):
    return re.sub(r'[_\s]+','-',unquote(key).strip().lower())


def off_topic(text):
    """Explicit unrelated game, unless the same text also identifies Pokémon."""
    text=re.sub(r'[-_/]+',' ',unquote(str(text)))
    return bool(GAME.search(text) and not POKEMON.search(text))


def reject_reason(url):
    if not isinstance(url,str) or len(url)>MAX_URL_LENGTH:
        return 'neplatná nebo příliš dlouhá URL'
    try:
        p=urlsplit(url)
        if p.scheme not in ('http','https') or not p.hostname or p.username or p.password:
            return 'neplatná veřejná URL'
        # Accessing port also validates it, preventing malformed URLs in the queue.
        if p.port not in (None,80,443):
            return 'nestandardní port'
        path=unquote(p.path)
        if re.search(r'\.(?:jpg|jpeg|png|webp|gif|svg|ico|pdf|mp4)(?:$|/)',path,re.I):
            return 'statický soubor / obrázek'
        if re.search(r':(?:dotaz|hlidat-cenu|hlídat-cenu|moznosti-dopravy|možnosti-dopravy|diskuze)(?:/|$)',path,re.I):
            return 'akční URL (dotaz / hlídání / doprava)'
        if re.search(r'(?:^|/)(?:altcha|captcha|challenge|verify)(?:/|$)',path,re.I):
            return 'ověřovací URL / CAPTCHA'
        if ACTION_PATH.search(path):
            return 'akční URL (košík/účet/objednávka)'
        # Split semicolon-delimited parameters too (some servers still parse these).
        query=unquote(p.query)
        if '?' in query:
            return 'neplatné vnořené stránkování / query'
        keys=[]
        for key,value in parse_qsl(p.query.replace(';','&'),keep_blank_values=True):
            k=normalized_key(key)
            if k in ACTION_KEYS or any(k.startswith(x+'[') for x in ACTION_KEYS):
                return 'akční URL (košík/účet/objednávka)'
            if k.split('[',1)[0] in {'action','do','operation','task'}:
                # A catalogue crawler never needs mutation/control commands.
                return 'akční URL (parametr příkazu)'
            if k in NUMERIC_PAGE_KEYS:
                if not re.fullmatch(r'\d{1,7}',value) or k in keys:
                    return 'neplatné nebo duplicitní stránkování'
                keys.append(k)
        # Catch encoded delimiters/keys without changing the actual request URL.
        if re.search(r'(?:^|[&;])(?:add[-_]to[-_]cart|remove[-_]item|wc[-_]ajax|add[-_]to[-_]wishlist|action)\s*=',query,re.I):
            return 'akční URL (košík/účet/objednávka)'
        if off_topic(path):
            return 'mimo Pokémon TCG'
    except (TypeError,ValueError):
        return 'neplatná URL'
    return None


def resolve_link(base,href):
    """Treat malformed scraped URLs as rejected data, not a failed store scan."""
    try:
        result=urljoin(base,href).split('#',1)[0]
        return result if not reject_reason(result) else ''
    except (TypeError,ValueError):
        return ''


def same_host(a,b):
    try:
        x=(urlsplit(a).hostname or '').lower().removeprefix('www.')
        y=(urlsplit(b).hostname or '').lower().removeprefix('www.')
        return bool(x and x==y)
    except (TypeError,ValueError):
        return False


def pace(url):
    """Conservative spacing across workers sharing the same shop hostname."""
    host=(urlsplit(url).hostname or '').lower().removeprefix('www.')
    with LOCK:
        now=time.monotonic()
        due=max(now,NEXT_START.get(host,now))
        NEXT_START[host]=due+(1.5 if host in SLOW_HOSTS else MIN_HOST_INTERVAL)
    if due>now:time.sleep(due-now)


def public_get(client,url,*,headers,timeout,base=None,allowed=None):
    """Validate every hop *before* issuing any GET. Never follow an unsafe redirect."""
    base=base or url
    seen=set()
    for _ in range(MAX_REDIRECTS+1):
        reason=reject_reason(url)
        if reason or not same_host(url,base):
            raise UnsafeURL(reason or 'přesměrování na jinou doménu')
        if urlsplit(base).scheme=='https' and urlsplit(url).scheme!='https':
            raise UnsafeURL('přesměrování na nezabezpečené HTTP')
        if url in seen:
            raise UnsafeURL('cyklus přesměrování')
        if allowed is not None and not allowed(url):
            raise UnsafeURL('nedovoleno robots.txt / nedostupná pravidla')
        seen.add(url)
        if retry_until(url)>time.time():raise UnsafeURL('HTTP 429 (Retry-After)')
        pace(url)
        counter=getattr(LOCAL,'requests',None)
        if counter is not None:counter[0]+=1
        r=client.get(url,headers=headers,timeout=timeout,allow_redirects=False)
        if r.status_code in (429,503):
            value=getattr(r,'headers',{}).get('Retry-After')
            if value or r.status_code==429:
                pause_until(url,retry_deadline(value,time.time()))
        if r.status_code not in (301,302,303,307,308):
            return r
        dest=r.headers.get('Location')
        if not dest:
            return r
        target=resolve_link(url,dest)
        if hasattr(r,'close'):r.close()
        if not target and '/altcha/verify' in dest.lower():raise UnsafeURL('antibot/ověření návštěvníka')
        if not target:raise UnsafeURL('nebezpečné nebo neplatné přesměrování')
        url=target
    raise UnsafeURL('limit přesměrování')
