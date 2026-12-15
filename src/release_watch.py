"""Watch public Pokémon TCG announcement links; do NOT equate articles with confirmed sets.

Official announcements and community rumours are displayed separately. No URL guessing,
no crawling private pages and no automatic 'preorder available' claims.
"""
from __future__ import annotations
import csv
import datetime as dt
import re
from pathlib import Path
from urllib.parse import urljoin, urlparse, urldefrag
import requests
from bs4 import BeautifulSoup
from catalog_sources import robots_allowed

HEADERS = {'User-Agent': 'PokeSniper/0.3 (+https://github.com/PawelON/PokeSniper)', 'Accept-Language': 'en-US,en;q=0.8'}
TCG = re.compile(r'(pokemon|pokémon).*?(tcg|trading card|expansion|booster|elite trainer|product release|collection)', re.I)
SET = re.compile(r'(expansion|new set|product release|available|reveal|announc|preorder|pre-order|coming|showcase)', re.I)


def watch(root: Path, previous: dict | None = None, fetch=None, now: str | None = None) -> dict:
    previous = previous or {}
    prior = {item['url']: item for item in previous.get('entries', []) if item.get('url')}
    first_run = not bool(previous.get('initialized'))
    found = {}
    sources = []
    errors = []
    fetch = fetch or requests.get
    now = now or dt.datetime.now(dt.timezone.utc).isoformat()
    with (root / 'data/news_sources.csv').open(encoding='utf-8-sig', newline='') as f:
        candidates = list(csv.DictReader(f))
    for source in candidates:
        name, url, reliability = source['name'], source['url'], source['reliability']
        try:
            if not robots_allowed(url):
                sources.append({'source': name, 'status': 'robots_disallowed_or_unavailable', 'articles': 0})
                errors.append(f'{name}: robots.txt nepovoluje přístup / nedostupný')
                continue
            r = fetch(url, headers=HEADERS, timeout=(3, 10), allow_redirects=True)
            if r.status_code != 200 or len(r.content) > 2_500_000:
                raise ValueError(f'HTTP {r.status_code} / příliš velká stránka')
            soup = BeautifulSoup(r.text, 'html.parser')
            checked = 0
            for a in soup.select('a[href]'):
                title = ' '.join(a.get_text(' ', strip=True).split())
                if len(title) < 15 or len(title) > 220 or not TCG.search(title):
                    continue
                if not SET.search(title) and 'tcg' not in title.lower():
                    continue
                link = urldefrag(urljoin(r.url, a['href']))[0].split('?')[0]
                h = (urlparse(link).hostname or '').removeprefix('www.')
                if h != (urlparse(url).hostname or '').removeprefix('www.') or link.rstrip('/') == url.rstrip('/'):
                    continue
                if link not in found:
                    found[link] = {'title': title, 'url': link, 'source': name,
                                   'reliability': reliability,
                                   'first_seen': prior.get(link, {}).get('first_seen', now)}
                checked += 1
                if checked >= 35:
                    break
            sources.append({'source': name, 'status': 'ok', 'articles': checked})
        except (requests.RequestException, ValueError) as e:
            sources.append({'source': name, 'status': 'unavailable', 'articles': 0})
            errors.append(f'{name}: {type(e).__name__}')
    newest = [v for k, v in found.items() if k not in prior] if not first_run else []
    merged = dict(prior)
    merged.update(found)
    entries = sorted(merged.values(), key=lambda x: x['first_seen'], reverse=True)[:160]
    return {'initialized': True, 'updated_at': now, 'entries': entries,
            'new': newest[:25], 'sources': sources, 'errors': errors,
            'baseline_created': first_run}
