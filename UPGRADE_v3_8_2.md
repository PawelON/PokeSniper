# PokéSniper v3.8.2 — Speed Optimization

Určeno pro aktuální v3.8.1. Překopíruj přiložené soubory do kořene repozitáře PawelON/PokeSniper, potvrď přepsání existujících souborů, commitni a spusť Actions → PokeSniper scan → Run workflow (main). Workflow samotný se nemění. Nepřepisuj docs/report.json, docs/index.html, historii cen ani recovery soubor — další sken aktualizuje report a dashboard automaticky.

## Změny

- Katalogová navigace používá tři prioritní fronty (heap) místo opakovaného třídění a procházení všech zbývajících odkazů. Zachovány jsou limity 60 stránkování / 12 kategorií / 8 filtrů + 6 přenesených odkazů. Odkazy `/pg-N`, `/strana-N` a `/page/N` fungují i bez koncového lomítka.
- Product JSON-LD se při hledání odkazů čte jednou, navigace parsuje pouze potřebné HTML elementy. Detail produktu nadále parsuje celé HTML.
- Ve stejném skenu téhož obchodu se již načtené HTML může znovu použít při ověření detailu. Omezená paměť (16 MB / obchod), bezpečná URL, žádné přenášení cen ani HTML mezi běhy. U již ověřeného přesměrování lze použít stejnou odpověď i pro cílovou adresu.
- Veřejná API a robots.txt používají tutéž HTTP session jako konkrétní obchod. Pokud je platforma rozpoznána ze vstupních stránek, feed se zpracuje před zbývající navigací. Při HTTP 429/CAPTCHA se požadavky zastaví jako dříve, u nepřístupného feedu 403 zůstává veřejná HTML navigace možná.
- Produktové URL doložené veřejným produktovým API nebo strukturovanými daty se neprocházejí jako katalogové kategorie. Přidána podpora oficiálního Shoptet značení `data-micro="url"` a vnořeného `data-micro="name"` (viz https://developers.shoptet.com/home/shoptet-tools/editing-templates/structured-data/). Relevantní kandidáti jsou stále ověřeni jako detaily; nejasné kategorie a stránkování zůstávají ve frontě. Sitemap se obecně nepokládá za seznam výhradně produktových URL.
- Nejdelší obchody z předchozího běhu se startují podle skutečně naměřeného času. Ochranný strop 8 souběžných obchodů, adaptivní omezení, pauza mezi požadavky na hostitele a --max-products 0 zůstávají zachovány.
- Panel výkonu ukazuje skutečný počet shop HTTP požadavků (včetně feedů, robots.txt, redirectů a retry), počet detailů z dnešní paměti a produktové odkazy vyřazené z katalogové navigace. Metrika „Pokusy o detail“ zůstává počtem kontrol, nikoli počtem HTTP požadavků. Počet HTTP požadavků nezahrnuje pomocné kontroly zpráv a kurzu EUR.

## Doplněné URL

- ID 81 Moje Kartičky: https://www.hokejovekarticky.cz/ a vstup do kategorie boxů https://www.hokejovekarticky.cz/pokemon-elite-trainer-boxy. Doména potvrzena kontaktní adresou info@mojekarticky.cz na https://www.hokejovekarticky.cz/en/contact.
- ID 96 Onderhaus: https://onderhaus.cz/ (profil firmy: https://en.firmy.cz/company/14038280-onderhaus-cz-prerov-vi-ujezdec.html; dostupnost samotného webu pro GitHub Actions zatím neověřena).
- ID 121 PokeTCG: https://pokectcg.cz/ (od uživatele). Stejný obchod už je ID 107 PokecTCG s kategorií https://pokectcg.cz/pokemon-karty/. ID 121 zůstává v checklistu, ale je označeno „Duplicitní záznam“ a nespouští požadavky. 172 záznamů, 171 jedinečných z pohledu této potvrzené duplicity; další duplicity nejsou automaticky odhadovány. Chybějící URL podle checklistu: 0.

## Ověření a omezení

- Lokálně prošlo 108/108 offline testů (97 původních, jeden upravený o explicitní duplicitu, 11 nových), i při zakázaném skutečném síťovém přístupu. JavaScript dashboardu prošel syntaktickou kontrolou.
- Syntetický Shoptet katalog (80 odkazů na samostatné kartičky + 20 cílových produktů): 3.8.1 provedla 33 simulovaných HTML načtení, 3.8.2 22, obě verze našly všech stejných 20 potvrzených nabídek. To je 33 % méně HTML načtení v tomto konkrétním scénáři, nikoli garantované zrychlení produkčního skenu.
- Na reálný výsledek má vliv stav obchodů, blokace, odezvy a objem katalogů. Živý 172-položkový scan dosud neproběhl; na výsledek počkej v Actions. Pokud se počet potvrzených produktů výrazně propadne, pošli odkaz na run. Porovnej zejména délku skenu, pokrytí detailů, potvrzené produkty a nová výkonnostní čísla. Kompletní audit všech katalogů stále nelze tvrdit.
