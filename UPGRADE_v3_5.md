# PokéSniper 3.5

Aktualizace pro PawelON/PokeSniper 3.4. Vychází ze souborů z výchozí větve 18. 12. 2026. Pokud jsi mezitím měnil CSV, před přepsáním porovnej změny.

## Nasazení

Rozbal archiv. Do kořene repozitáře zkopíruj složky src, data, tests a .github se zachováním cest. Složky sluč, nemaž ostatní soubory. Při nahrávání přes web zkontroluj zvlášť soubor .github/workflows/scan.yml. Soubor tests/test_coverage35.py je nový. UPGRADE_v3_5.md a sources_3_5.csv jsou volitelná dokumentace.

Po commitu otevři [PokeSniper scan](https://github.com/PawelON/PokeSniper/actions/workflows/scan.yml), zvol Run workflow a větev main. Ruční běh nemá parametr force. Workflow spouští offline testy, může poslat stávající Discord upozornění a po skenu aktualizuje report, historii a dashboard. Zkontroluj v docs/report.json pole version s hodnotou 3.5. V dashboardu rozbal Detaily u obchodu nebo vyhledej důvod odmítnutí.

## Co měřit

- Výchozí report z 18. 12. ve 13.34 UTC měl 66 obchodů s načtenou stránkou, 335 pokusů, 113 získaných záznamů, 10 potvrzených nabídek a jednu v limitu. Sken trval 110,7 s bez režie workflow. Počet pokusů zahrnuje i chyby.
- Nově counts.outcomes obsahuje jeden výsledek na pokus. Součet má odpovídat counts.detail_checks. Při více překážkách se ukáže hlavní důvod. Pole stores[].detail_log uvádí URL i výsledek. Počítadlo pages_total zahrnuje vstupní a katalogové stránky, detaily se počítají zvlášť.
- 73 nových domén je doloženo v sources_3_5.csv. U Boosterbox.cz je zdrojem srovnávač. Adresy jsou kandidáti ke skenování, dostupnost ani sortiment nejsou zaručené. 39 nových vstupních stránek míří do kategorií. U ID 81 Moje Kartičky, 96 Onderhaus a 121 PokeTCG chybí spolehlivě přiřazená URL.
- Limit 12 detailů a až 5 dalších katalogových stránek na obchod. Po každých 10 výsledcích s URL se upravuje souběh podle počtu přechodných chyb a limitů. Výchozí rozsah je 3 až 8. HTML požadavky při timeoutu a HTTP 502–504 mají nejvýš jeden další pokus, celkem nejvýš dva navíc na obchod. Při 403, 429 nebo zjištěné výzvě na HTML stránce se kontrola obchodu zastaví. Veřejné feedy používají původní modul a jeho vlastní pravidla.
- JSON-LD, OpenGraph, Microdata a vybrané šablony Shoptetu, WooCommerce a Shopify. Cena a dostupnost musí pocházet ze stejného zdroje. Rozpory či nejednoznačné varianty mohou vést k vynechání nabídky. Jazyk se hledá také v parametrech. Detekce je heuristická. EUR se nepřepočítá na Kč. U prémiových kolekcí zůstává ruční ocenění. Cena za booster používá orientační počty podle typu balení. Před nákupem ověř variantu, počet balíčků, dopravu a limity.
- Destined Rivals se řadí mezi standardní ETB, 30th Celebration, Black Bolt a White Flare mezi speciální. Ceny a dostupnost se neověřují v košíku. Počet kompletně prověřených katalogů zůstává nulový.

## Ověření před vydáním

31 offline testů včetně simulace blokace na všech adresách a samostatného úspěšného průchodu testovacím obchodem. Dashboard prošel kontrolou JavaScriptu v Node s náhradou DOM a reportem 3.4. Živý běh 3.5 ani rychlost na GitHub Actions nebyly ověřeny.
