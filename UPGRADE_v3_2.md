# PokéSniper 3.2 – upgrade (15. 12. 2026)

## Co se změnilo

- **172 / 172 obchodů zůstává v checklistu**; 96 má zdokumentovanou nebo dříve známou adresu, 76 má `missing_url` (nikdy se nevymýšlí falešná doména).
- `data/stores.csv` obsahuje doplněné URL a poznámky o jejich původu.
- `data/entrypoints.csv` obsahuje 22 prioritních katalogových vstupů; lze snadno přidávat další.
- Skener neprochází jen úvodní stránku: navštíví vstupní URL + výchozí URL + max. 4 relevantní katalogové stránky a max. 8 (v workflow) produktových detailů na obchod.
- Přímý produkt se ověřuje přes JSON-LD `Product/Offer`, nebo přes odpovídající OpenGraph `og:type=product` + cenu + měnu + dostupnost. Neznámá skladovost / jazyk se **nepočítá** jako nabídka pod limitem.
- Audit obsahuje `pages_checked`, `category_pages_checked`, `checked_urls` a důvod, proč něco nešlo.
- Dashboard trvale generuje tlačítka **Aktualizovat ceny (GitHub Actions)** a **Obnovit dashboard**; další sken je tedy nesmaže.
- Celkové pokrytí **není 100% prohledání katalogů** a nedostupný web **neznamená** vyprodání.

## Instalace

V repozitáři `PawelON/PokeSniper` nahraď tyto soubory jejich verzí z ZIPu:

```
src/scan.py
data/stores.csv
```

A přidej nové soubory:

```
data/entrypoints.csv
tests/test_crawl.py
```

Nic nemaž z `.github/workflows/scan.yml` ani z `data/history.json`.
Po commitnutí spusť Actions → **PokeSniper scan** → **Run workflow**.
Skript sám přegeneruje `docs/report.json` a `docs/index.html`, takže tlačítka zůstanou.

Ověření lokálně: `pip install -r requirements.txt` a `python -m unittest discover -s tests -v`.

### Omezení

- Bohužel není zaručeno procházení všech 172 e-shopů: **76 záznamů nemá bezpečně identifikovanou URL** a některé další blokují požadavky 403/CAPTCHA nebo mají katalog JavaScript-only.
- API srovnávačů neobcházíme a nevymýšlíme adresy ani ceny.
- Nový scraper se zatím testoval **offline na vzorových HTML**, nikoli live proti všem obchodům z GitHub runneru. Výsledky teprve potvrdí první reálný běh.
- GitHub Actions dočasně zapisuje dashboard z vlastní šablony v `scan.py`; ruční úpravy `docs/index.html` budou vždy přepsány.
