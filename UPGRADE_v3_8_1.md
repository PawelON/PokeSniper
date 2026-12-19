# PokéSniper v3.8.1 – Reliability Hotfix

Základ je přesně nasazený v3.8 (commit dc236fe6c21132d9cf98dff1cb395ffbb1d1e89e s reportem z 19. 12. 2026 20:51:03, Praha).

## Nasazení

Rozbal ZIP **do kořene repozitáře** a zachovej složky. Přepiš soubory:
- src/scan.py
- src/catalog_sources.py
- src/market_history.py
- tests/test_crawl.py

Přidej:
- src/crawl_guard.py
- src/reliability.py
- tests/test_hotfix381.py
- data/recovery_v381.json

Tento návod je volitelný. Neměň ani nemaž ostatní soubory. **Workflow není součástí ZIP a nemění se.** ZIP neobsahuje stávající report, historii ani seznam obchodů. Commitni a spusť Actions → **PokeSniper scan** → Run workflow (main), případně počkej na standardní denní sken. Nespouštěj několik běhů za sebou, pokud e-shopy přístup odmítají.

Parametr --max-products 0 stále znamená všechny objevené kandidáty bez pevného počtu produktů na obchod. Ochranné limity a stop při odmítnutí přístupu zůstávají. Workflow může stále předávat --max-workers 16; v3.8.1 interně omezuje souběh na osm a dále reaguje na množství chyb včetně blokací. Dochází ke změně tempa, ne počtu obchodů.

## Příčina předchozího propadu

Z reportu v3.8: 91 obchodů nepřístupných skeneru, z toho 85 HTTP 403, 3 HTTP 429 a 3 chyby připojení. 73 ze 75 dříve identifikovaných Shoptet obchodů vrátilo při vstupním požadavku HTTP 403. Přístup odmítá server nebo prostřední infrastruktura; přesný důvod není prokázaný. Není prokázáno, že jsou e-shopy nedostupné návštěvníkům. Tento hotfix respektuje odmítnutí, nepokouší se CAPTCHA, HTTP 403 nebo rate limit obejít a negarantuje návrat přístupu k Shoptet obchodům.

## Změny

- Společný read-only URL guard pro HTML, feed a sitemap. Odmítá odkazy na košík, nákup, účet, akční parametry i neplatné vnořené/duplicitní stránkování. Ověřuje URL každého přesměrování před odesláním následujícího požadavku; nechodí přes cizí domény nebo HTTPS → HTTP.
- Regrese konkrétních URL z OFS Cards, Wiky a Veselého Draka. Zjevně jiné TCG se odfiltrují. Jednotlivé graded karty, které obsahovaly název prémiové kolekce, už nejsou sealed produkty.
- Max. 8 současných obchodů, minimální odstup začátků požadavků na stejnou hostitelskou doménu 0,35 sekundy, adaptivní souběh zahrnuje i HTTP 403/blokace. Nejde o obcházení ochrany. Doba skenu může být delší.
- Pokud je pokrytí výrazně pod referenčním během nebo se mnoho obchodů zablokovalo, zobrazí se výrazné upozornění. Rozlišuje se nedostupnost pro skener od reálného uzavření obchodu.
- Samostatná tabulka posledních známých nabídek, max. 7 dní od skutečného ověření. Předchozí potvrzené ceny, historický stav a čas ověření se nemění v aktuální výsledky, metriky potvrzených nabídek ani Discord upozornění. Úspěšné znovuověření nahrazuje starý záznam, potvrzené vyprodání/cena nad limitem/jiný jazyk nebo HTTP 404 jej vyřazují. Neurčitý výsledek nechává záznam pouze historický.
- Nový jednorázový bootstrap data/recovery_v381.json obsahuje skutečné pozorované nabídky z reportů v3.7 a v3.8 (jejich commit SHA jsou v JSON). V replayi v3.8 obsahuje 6 chybějících nabídek v limitu a 3 prémiovky jako historické, nikoli aktuální. Od prvního úspěšného skenu žije archiv v docs/report.json, který již workflow ukládá. Inicializace se neopakuje ani po vyprázdnění archivu.
- Očekávané chybové stavy kurzů v offline testech už nevypisují zdánlivé errory; skutečný běh hlásí použitý kurz nebo výpadek. ČNB, ECB a poslední doložený kurz z v3.8 zůstávají.

## Ověření

- Všech 97 testů (73 existujících testů přesně z GitHubu, 24 nových) prošlo. Test crawl byl doplněn o mock feedu, takže je skutečně offline.
- Záznamy z reálného reportu 3.8 byly použity v replayi, ve kterém se zobrazila 1 aktuální nabídka a odděleně 6 historických nabídek + 3 prémiovky. Dva předchozí japonské boxy nejsou obnoveny.
- Simulovaný workflow běh se 172 obchody zapsal report a HTML, zachoval --max-products 0, respektoval interní limit 8 workerů a nepředal historické nabídky do Discordu. Node ověřil JavaScript s mock DOM.
- Archivy obsahují jen soubory upgrade, ne výstupy simulace. Živý síťový běh na GitHubu ještě neproběhl a blokace 403 mimo kontrolu projektu se mohou opakovat.
