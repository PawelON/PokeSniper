# PokéSniper 3.6

Aktualizace z 3.5. V jednom commitu přepiš src/scan.py, src/catalog_sources.py a .github/workflows/scan.yml. Přidej tests/test_deep36.py. CSV, historii i ostatní soubory ponech. Potom spusť Actions → PokeSniper scan → Run workflow na main nebo počkej na automatický běh. Dashboard po publikaci ukáže v3.6 u času skenu.

## Jak číst výsledky

- --max-products 0 v ručním i automatickém běhu znamená všechny objevené unikátní URL kandidátů pro daný obchod. Kladné číslo umožňuje kratší test. Dřívější strop 30 i odvozené omezení počtu odkazů z feedu a HTML jsou pryč.
- counts.candidates_total = detail_checks + candidates_skipped. Dokončená fronta znamená, že skener zkusil všechny nalezené kandidáty v daném obchodě. Například chyba HTTP se počítá jako pokus. Jeden produkt může mít více URL. Výsledek každého pokusu najdeš v detail_log.
- discovery_limited počítá obchody s neprošlou navigací či limitem feedu. Na obchod se prochází až 8 dalších navigačních odkazů a 40 stránek stránkování, až 20 stránek API a 20 souborů sitemap. Platí také velikostní limity, kontroly robots.txt u feedů a zastavení při blokaci. Chyby zdrojů jsou v discovery_errors a page_errors. Dynamické weby a nerozpoznané produkty mohou uniknout. Ani prázdná fronta nedokládá celý katalog.
- Workflow obsluhuje až 16 obchodů souběžně. Detaily v jednom obchodě načítá postupně se sdíleným HTTP připojením. Při chybách může souběh klesnout. Obchody s dlouhou frontou a delším minulým během se spustí dříve. Pět minut je orientační cíl. Skener kvůli němu nezahodí zbytek fronty.
- Původní pravidla pro EN, CZK, dostupnost, limity, prémiové kolekce a Discord zůstávají. Workflow může jako dřív zveřejnit report a odeslat upozornění.

## Kontrola

python -m unittest discover -s tests -q

38 offline testů. Další simulace použila počty z reportu 3.5 a syntetické odkazy, bez síťových požadavků. Zpracovala 2 263 z 2 263 pokusů. Rychlost a dostupnost živých obchodů ověří až běh v Actions.
