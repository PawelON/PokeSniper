# PokéSniper 3.8 – Coverage & Reliability

Upgrade vychází z nasazené verze 3.7 a skutečného reportu z 19. 12. 2026 20:06 (Praha).

## Nasazení

Rozbal archiv do kořene repozitáře PawelON/PokeSniper, zachovej složky a nahraj změněné soubory:

Přepsat:
- `src/scan.py`
- `src/catalog_sources.py`
- `src/market_history.py`
- `tests/test_deep36.py`

Přidat:
- `tests/test_quality38.py`

Tato dokumentace je volitelná. **Workflow neměň.** Funkční workflow z v3.7 už ukládá `docs/`, `data/history.json` a `data/product_history.json`. ZIP neobsahuje stávající reporty, seznam obchodů ani historii a nic z těchto dat nepřepisuje. Neodstraňuj ostatní soubory projektu. Po commitu spusť Actions → **PokeSniper scan** → **Run workflow** na main. Dashboard v3.8 vznikne po dokončení skenu.

## Co je nové

### Doložený přepočet EUR

- Primární zdroj je oficiální denní TXT kurz ČNB. Při chybě následuje oficiální ECB XML. Oba zdroje poskytují CZK za EUR.
- Pokud neodpoví ani jeden, lze použít poslední platný doložený kurz z předchozího ostrého reportu, maximálně 7 kalendářních dní starý. Datum publikace se neposouvá. Záložní zdroj, použití uloženého kurzu a dostupné důvody chyby jsou zobrazeny.
- Bez platného kurzu se nabídka v EUR automaticky nepotvrdí. Žádné odhadované nebo pevně zadané kurzy. Výsledný přepočet je orientační, nezahrnuje dopravu ani výměnné poplatky.
- Pouhá změna CZK ekvivalentu při stejné původní ceně v EUR není sleva prodejce. Pokud způsobí překročení hranice limitu směrem dolů, je označena jako změna kurzu.

### Jazyk

- Explicitní JAPAN, JAPANESE, JP, JPN, KOREA, CHINA a další cizojazyčné značky v názvu mají přednost před anglickým popisem. Podobně jednoznačné markery v URL a parametrech.
- Replay filtrů nad potvrzenými názvy z reportu v3.7 zachytil oba chybně přijaté japonské boxy (Cyber Judge a Wild Force). Nejde o nový živý scan.
- Historie předchozího reportu neosévá tyto explicitně cizojazyčné produkty a jejich identifikované záznamy jsou odstraněny při dalším ostrém běhu.

### Pokrytí katalogu

- Podpora skutečných gzip sitemap (.xml.gz), i pokud HTTP klient soubor rozbalil automaticky. Limit pro zpracování sitemap je 12 MB v komprimované i rozbalené podobě. Příliš velké soubory jsou vykázány jako limit.
- Sitemap deklarované v robots.txt se zahrnují, pokud jsou na stejné doméně a veřejně přístupné podle původní kontroly pravidel.
- Samostatné navigační rozpočty: 60 stránkovacích odkazů, 12 běžných kategorií a 8 odkazů s filtry na obchod. Kategorie už nemohou být předčasně ukončeny jen dosažením rozpočtu stránkování. Zjevné odkazy na jiné TCG nebo prezentační řazení/filtry výpisu se ignorují. Dedup ignoruje známé trackovací query parametry, ale zachovává identifikátory variant.
- Do reportu se zapisuje až 250 neprošlých navigačních URL na obchod. Z posledního plného běhu se může převzít maximálně šest ne-facetových navigačních odkazů na obchod nad rámec běžných rozpočtů; ostatní zůstávají v běžné prioritní frontě. Aktuální vstupní stránky se přitom znovu načítají. Počet přenesených a zbývajících odkazů je viditelný.
- Skutečné blokace a HTTP 429 nejsou obcházeny. Produktový limit ve workflow zůstává 0; všechny nalezené kandidáty se scanner pokusí prověřit, pokud není daný obchod zastaven.
- Neúplný katalog je stále neúplný. Počet pending může klesnout i odstraněním redundantních a zjevně nerelevantních odkazů. Neprokazuje to 100% pokrytí všech stránek e-shopů.

### Dashboard a historie

- Karty nově ukazují pokrytí nalezených URL a počet odmítnutých detailů kvůli nedostupnému kurzu.
- Pět grafů posledních 14 skenů: potvrzené produkty, nabídky v limitu, pokrytí detailů, trvání a počet načtených obchodů. Rozbalovací tabulka uchovává nejvýše 60 běhů. Starší hodnoty, které nebyly zaznamenány, nejsou nahrazeny nulami. Předchozí report v3.7 doplní historický bod.
- Nové nálezy, restock, příchody z předprodeje a zlevnění mají samostatné ukazatele. Doložené zlevnění je vyjádřeno v původní měně. Změny mají barevný štítek také u kvalifikovaných nabídek.
- Pokles počtu rozpoznaných záznamů, požadavků nebo katalogových stránek není automaticky špatná zpráva; neutrální změny mají neutrální barvu.

## Ověření

- 69 offline testů prošlo (51 předchozích + 18 nových; test ochranného limitu stránkování přizpůsoben nové konstantě).
- JavaScript byl zkontrolován v Node a spuštěn s náhradou DOM a zkráceným exportem skutečného reportu v3.7, včetně všech 172 obchodů, historie a simulovaného zlevnění. Vykreslilo se pět grafů, změnové štítky a údaje FX. Nešlo o reálné prohlížečové vizuální testování.
- Živý scan všech e-shopů ani dosažení kurzových endpointů z GitHub runneru nebyly spuštěny. Teprve nový běh GitHub Actions ukáže, kolik dalších produktů se podaří potvrdit a jak se změní doba skenu. Rozšíření navigačních rozpočtů může znamenat delší běh.
