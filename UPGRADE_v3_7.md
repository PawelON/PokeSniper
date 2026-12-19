# PokéSniper 3.7 – Quality & Market Watch

Aktualizace vychází z nasazené verze 3.6 a reportu z 19. 12. 2026 18:08. Původní grid zůstává, jeho karty jsou přeskupené a mají změny proti předchozímu běhu a vysvětlivky po najetí myší.

## Nasazení

Rozbal ZIP a nahraj obsah do kořene repozitáře se zachováním složek. Přepiš následující soubory:

- src/scan.py
- src/catalog_sources.py
- .github/workflows/scan.yml
- tests/test_coverage35.py (upravený offline test měny a inicializace kurzu)

Přidej nové soubory:

- src/market_history.py
- tests/test_market37.py

Dokumentace je volitelná. Databáze obchodů a existující historie se nepřepisují. Soubor data/product_history.json vytvoří první plný úspěšný běh a workflow jej uloží na GitHub. Spusť [PokeSniper scan](https://github.com/PawelON/PokeSniper/actions/workflows/scan.yml) přes Run workflow na main. Dashboard ukáže v3.7 po publikaci. Discord webhook zůstává stejný. Zkrácené testovací běhy s --limit-stores a --dry-run nepřepíšou ostrý report.

## Co se změnilo

- Rámečky, prázdné boxy, samostatné karty, typické kódy promo karet a jednoznačné odkazy do kategorií jsou filtrovány. Filtry jsou heuristické; nestandardní názvy mohou být stále nerozpoznané.
- Jazyk se hledá v produktových popisech, parametrech, inLanguage a některých jednoznačných variantách. Přítomnost anglického UI sama o sobě nestačí. Neověřený jazyk má samostatnou tabulku kandidátů, nejednoznačné varianty samostatný seznam odkazů. Nejde o potvrzené nabídky, nevytvářejí Discord upozornění.
- Cena a sklad musejí pocházet ze stejného zdroje, rozpory zůstávají neověřené. Varianta se automaticky přijme jen při jediném explicitním výběru a bez rozporných dat.
- EUR se přepočítá pouze doloženým kurzem ČNB jedním stažením za běh. Pokud zdroj neodpoví nebo kurz není platný (maximálně sedm kalendářních dnů starý), EUR nabídka se automaticky nepotvrdí. Uchovává se původní cena, datum kurzu a CZK ekvivalent. Přepočet je orientační, bez dopravy a směnných poplatků.
- HTTP 403 na feedu už sám o sobě nezastavuje zpracování dříve získaných veřejných HTML odkazů. Neúspěšný feed se neopakuje; HTTP 429 a CAPTCHA zastavují daný obchod. Souběh se při rate limitu může snížit. Blokace feedu a zastavení obchodu mají samostatné čítače.
- Historie drží posledních 60 skutečně pozorovaných záznamů na kombinaci obchodu, URL, názvu a kategorie. Po 120 dnech bez pozorování se záznam uklidí. Inicializace používá dostupný předchozí JSON report, nikoli odhad starých cen. Historie se dál rozšiřuje každým běžným skenem. Chybějící či neověřený detail nezpůsobí falešné vyprodání. Restock vyžaduje doložený přechod z vyprodáno na skladem; předprodej a přechod do skladu se rozlišují.
- Zlevnění se porovnává v původní měně, takže samotná změna kurzu není sleva prodejce. Změny kvalifikovaných nabídek mohou poslat Discord upozornění. Prémiovky se stále musejí ocenit podle garantovaného obsahu ručně.
- Grid ukazuje nové počty, rozdíl a procento proti předchozímu běhu. První běh nemusí mít srovnatelnou metriku pro všechny karty. Počet zastavených obchodů má novou metodiku.

## Ověření

51 offline testů prošlo. JavaScript dashboardu byl spuštěn v Node s náhradou DOM a daty reportu 3.6 včetně simulované nové ceny. Test vykreslil 172 obchodů. Nad původními názvy nový filtr vyřadil 18 z 2 478 rozpoznaných záznamů; jde o výsledek simulace filtru názvů, ne nový živý scan. Nová rychlost, aktuální nabídkové ceny a reálné chování e-shopů teprve prověří GitHub Actions. Detail limit zůstává 0 (všechny objevené kandidáty), ochranné limity a neúplnost katalogů se přiznávají dál.
