"""Conservative public catalogue discovery for Shopify, WooCommerce and sitemaps.

Public, same-host endpoints. Optional robots.txt checks are off by default. This module
only discovers candidate URLs; offer verification remains in scan.product_detail.
"""
from __future__ import annotations
import re
import gzip
import io
import zlib
import threading
from contextlib import contextmanager
import xml.etree.ElementTree as ET
from urllib.parse import urlparse, urljoin, quote
from urllib.robotparser import RobotFileParser
import requests
import crawl_guard

UA = 'PokeSniper/0.3 (+https://github.com/PawelON/PokeSniper; public product-price monitor)'
HEADERS = {'User-Agent': UA, 'Accept': 'application/json,application/xml,text/xml,text/html;q=0.8', 'Accept-Language': 'cs-CZ,cs;q=0.9,en;q=0.8'}
TOKENS = re.compile(r'(pokemon|pok[eé]mon)', re.I)
PRODUCT = re.compile(r'(elite[\s\-_]*trainer|\betb\b|booster[\s\-_]*(box|bundle|display)|premium[\s\-_]*collection|figure[\s\-_]*collection|ultra[\s\-_]*premium|\bupc\b)', re.I)
PAGE_LIMIT = 20
SITEMAP_LIMIT = 20
MAX_SITEMAP_BYTES = 12_000_000  # bounded XML, including decompressed .gz files
CHECK_ROBOTS = False
ROBOTS_CACHE: dict[str, RobotFileParser | None] = {}
ROBOTS_LOCK = threading.Lock()
ROBOTS_RATE_LIMITED=set()
LOCAL = threading.local()

@contextmanager
def use_session(client):
    """Share the current store's connection pool with its feed/robots fetches."""
    previous=getattr(LOCAL,'client',None)
    LOCAL.client=client
    try:yield
    finally:
        if previous is None:del LOCAL.client
        else:LOCAL.client=previous


def client():
    return getattr(LOCAL,'client',requests)


def same_host(a: str, b: str) -> bool:
    return crawl_guard.same_host(a,b)


def detect_platform(html: str) -> str:
    h = html[:350_000].lower()
    if ('cdn.shopify.com' in h or 'shopify.theme' in h or 'shopify-section' in h
            or 'shopify-digital-wallet' in h):
        return 'shopify'
    if 'shoptet' in h and any(x in h for x in ('cdn.myshoptet.com', 'shoptet.cz', 'shoptet.js', 'data-shoptet')):
        return 'shoptet'
    if ('woocommerce' in h or 'wc-blocks' in h or 'wc-ajax' in h):
        return 'woocommerce'
    return 'unknown'


def robots_allowed(url: str) -> bool:
    """Require HTTPS even when optional robots.txt checks are off."""
    u = urlparse(url)
    if u.scheme != 'https' or not u.hostname:
        return False
    if not CHECK_ROBOTS:
        return True
    origin = f'{u.scheme}://{u.netloc}'
    with ROBOTS_LOCK:
        cached = ROBOTS_CACHE.get(origin, 'uncached')
    if cached == 'uncached':
        parser = RobotFileParser()
        parser.set_url(origin + '/robots.txt')
        try:
            r = crawl_guard.public_get(client(),origin + '/robots.txt', headers={**HEADERS, 'Accept':'text/plain, */*;q=0.1'}, timeout=(3, 5))
            if r.status_code == 404:
                parser.parse([])
            elif r.status_code == 200 and len(r.content) <= 1_000_000:
                parser.parse(r.text.splitlines())
            else:
                parser = None
                if r.status_code==429:
                    with ROBOTS_LOCK:ROBOTS_RATE_LIMITED.add(origin)
        except (requests.RequestException,crawl_guard.UnsafeURL):
            parser = None
        with ROBOTS_LOCK:
            ROBOTS_CACHE[origin] = parser
        cached = parser
    return bool(cached is not None and cached.can_fetch(UA, url))


def robots_rate_limited(url: str) -> bool:
    u=urlparse(url)
    with ROBOTS_LOCK:
        return f'{u.scheme}://{u.netloc}' in ROBOTS_RATE_LIMITED


def get_public(url: str, base: str, errors: list, metric: dict):
    if crawl_guard.reject_reason(url) or not same_host(url, base) or not robots_allowed(url):
        u=urlparse(url)
        origin=f'{u.scheme}://{u.netloc}'
        with ROBOTS_LOCK:rate_limited=origin in ROBOTS_RATE_LIMITED
        if rate_limited:
            metric.update(blocked=True,rate_limited=True)
            errors.append(f'{url}: robots.txt HTTP 429')
        else:errors.append(f'{url}: jiná doména / robots.txt / nedostupná pravidla')
        return None
    metric['requests'] += 1
    try:
        r = crawl_guard.public_get(client(),url, headers=HEADERS, timeout=(4, 10),base=base,allowed=robots_allowed)
        if r.status_code in (403,429):metric['blocked']=True
        if r.status_code==429:metric['rate_limited']=True
        if r.status_code != 200 or not same_host(r.url, base):
            errors.append(f'{url}: HTTP {r.status_code} / přesměrování')
            return None
        if len(r.content) > MAX_SITEMAP_BYTES:
            metric['oversized'] = True
            errors.append(f'{url}: příliš velká odpověď')
            return None
        if b'captcha' in r.content[:3000].lower() and not r.content.lstrip().startswith((b'<?xml', b'<urlset', b'<sitemapindex', b'{', b'[')):
            metric['blocked']=True
            metric['challenge']=True
            errors.append(f'{url}: CAPTCHA')
            return None
        return r
    except crawl_guard.UnsafeURL as e:
        errors.append(f'{url}: {e}')
        return None
    except requests.RequestException as e:
        errors.append(f'{url}: {type(e).__name__}')
        return None


def sitemap_xml(data):
    """Decode actual gzip files, but tolerate transparently decompressed HTTP responses.
    Limit both compressed and expanded bytes to protect concurrent scan workers.
    """
    if len(data) > MAX_SITEMAP_BYTES:
        raise ValueError('sitemap size limit')
    if data.startswith(b'\x1f\x8b'):
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as gz:
            data = gz.read(MAX_SITEMAP_BYTES + 1)
    if len(data) > MAX_SITEMAP_BYTES:
        raise ValueError('sitemap size limit')
    return ET.fromstring(data)


def looks_like_product(text: str) -> bool:
    s = re.sub(r'[-_/]+', ' ', text)
    return bool(TOKENS.search(s) and PRODUCT.search(s))


def discover(base: str, platform: str, max_candidates: int = 20) -> dict:
    """Return unique (url,title) public candidate links and provenance metadata."""
    if not base.startswith('https://'):
        return {'platform': platform, 'candidates': [], 'sources': [], 'errors': ['Nepodporované ne-HTTPS URL'], 'requests': 0}
    origin = f'{urlparse(base).scheme}://{urlparse(base).netloc}'
    errors: list[str] = []
    sources: list[str] = []
    found: dict[str, str] = {}
    limits = []
    product_urls = set()
    metric = {'requests': 0}

    def add(link: str, title: str, proven_product=False):
        if max_candidates and len(found) >= max_candidates:
            return
        if not crawl_guard.reject_reason(link) and link.startswith('https://') and same_host(link, origin):
            normalized=link.split('#')[0]
            # Product APIs explicitly identify SKU URLs even when the item is out of our scope.
            # General XML sitemaps may include categories, so don't assume they're all products.
            if proven_product:product_urls.add(normalized)
            # On these observed stores, the actual product titles may omit Pokémon.
            # Candidate only: detail parser still requires independent Pokémon identity.
            text=title+' '+urlparse(link).path
            named_type=PRODUCT.search(re.sub(r'[-_/]+',' ',text))
            host=(urlparse(origin).hostname or '').removeprefix('www.')
            audited=host in ('dragon-world.store','nakamacards.cz','toredo.cz')
            if not crawl_guard.off_topic(title) and (looks_like_product(text) or (audited and named_type and (proven_product or host=='toredo.cz'))):
                found.setdefault(normalized, title)

    if platform == 'shopify':
        for page in range(1, PAGE_LIMIT + 1):
            endpoint = origin + f'/products.json?limit=250&page={page}'
            r = get_public(endpoint, origin, errors, metric)
            if r is None:
                break
            try:
                products = r.json().get('products', [])
                if not isinstance(products, list):
                    raise ValueError('not products array')
            except (ValueError, AttributeError):
                errors.append(f'{endpoint}: neplatný produktový JSON')
                break
            sources.append(endpoint)
            for p in products:
                if isinstance(p, dict) and isinstance(p.get('handle'), str):
                    handle = quote(p['handle'].strip('/'), safe='-')
                    add(origin + '/products/' + handle, str(p.get('title', '')), True)
            if len(products) < 250:
                break
        else:
            limits.append(platform)

    if platform == 'woocommerce':
        for page in range(1, PAGE_LIMIT + 1):
            endpoint = origin + f'/wp-json/wc/store/v1/products?per_page=60&page={page}'
            r = get_public(endpoint, origin, errors, metric)
            if r is None:
                break
            try:
                products = r.json()
                if not isinstance(products, list):
                    raise ValueError('not products array')
            except (ValueError, AttributeError):
                errors.append(f'{endpoint}: neplatný produktový JSON')
                break
            sources.append(endpoint)
            for p in products:
                if isinstance(p, dict):
                    link = p.get('permalink') or p.get('url')
                    if isinstance(link, str):
                        add(link, re.sub(r'<[^>]+>', ' ', str(p.get('name', ''))), True)
            if len(products) < 60:
                break
        else:
            limits.append(platform)

    # Sitemaps exist on multiple platforms; even Shoptet stores without a public
    # feed often expose search-indexable product URLs here.
    todo = [origin + '/sitemap.xml']
    # When optional checks are enabled, include declared
    # sitemap locations, which may be different from the conventional URL.
    with ROBOTS_LOCK:
        parser = ROBOTS_CACHE.get(origin) if CHECK_ROBOTS else None
    if parser:
        todo = list(dict.fromkeys([u for u in parser.site_maps() or [] if u.startswith('https://') and same_host(u, origin)] + todo))
    seen_sitemaps = set()
    while todo and len(seen_sitemaps) < SITEMAP_LIMIT and (not max_candidates or len(found) < max_candidates) and not metric.get('blocked'):
        sitemap = todo.pop(0)
        if sitemap in seen_sitemaps:
            continue
        seen_sitemaps.add(sitemap)
        r = get_public(sitemap, origin, errors, metric)
        # The first fetch may have initialized the robots cache.
        if len(seen_sitemaps) == 1 and not metric.get('blocked'):
            with ROBOTS_LOCK:
                parser = ROBOTS_CACHE.get(origin) if CHECK_ROBOTS else None
            if parser:
                todo = list(dict.fromkeys([u for u in parser.site_maps() or [] if u.startswith('https://') and same_host(u, origin) and u not in seen_sitemaps] + todo))
        if r is None:
            continue
        try:
            root = sitemap_xml(r.content)
        except ValueError:
            metric['oversized'] = True
            errors.append(f'{sitemap}: příliš velký rozbalený sitemap')
            continue
        except (ET.ParseError, OSError, EOFError, zlib.error):
            errors.append(f'{sitemap}: neplatné XML/gzip')
            continue
        sources.append(sitemap)
        # Only direct sitemap/url entries, not image/news extension <loc> tags.
        urls = [e.text.strip() for entry in root for e in entry if e.tag.rsplit('}', 1)[-1].lower() == 'loc' and e.text]
        if root.tag.rsplit('}', 1)[-1].lower() == 'sitemapindex':
            # Prefer product sitemaps before category/content indexes.
            urls.sort(key=lambda x: ('product' not in x.lower() and 'produkt' not in x.lower(), x))
            for link in urls:
                if not crawl_guard.reject_reason(link) and link.startswith('https://') and same_host(link, origin) and link not in seen_sitemaps:
                    todo.append(link)
        else:
            for link in urls:
                add(link, urlparse(link).path)
    if todo and len(seen_sitemaps)>=SITEMAP_LIMIT:limits.append('sitemap')
    if metric.get('oversized'):limits.append('velikost feedu')
    return {'limits':limits,'blocked':metric.get('blocked',False),'rate_limited':metric.get('rate_limited',False),'challenge':metric.get('challenge',False),'platform': platform, 'candidates': list(found.items()), 'product_urls':sorted(product_urls), 'sources': sources, 'errors': errors[:6], 'requests': metric['requests']}
