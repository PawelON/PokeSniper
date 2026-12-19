# PokéSniper 3.9 – Store Coverage Update

## Instalace (na 3.8.2)

Rozbal obsah ZIP do kořene repozitáře, zachovej složky a přepiš existující soubory.
Commitni změny. GitHub Actions → **PokeSniper scan** → **Run workflow**.
Workflow, report, historie, dashboard, ceny/limity a seznam 172 obchodů se nepřepisují.
Dashboard se přegeneruje při úspěšném běhu, štítek verze bude v3.9.
Zůstává neomezený počet objevených detailů (--max-products 0), stejné ochranné limity
navigace, stejný strop 8 souběžných obchodů a denní čas spuštění.

## Obsah

- `src/store_adapters.py`: nové úzce zaměřené adaptéry Veselý Drak, GeekHall, PikaBoom,
  Dráčik CZ/SK, Blindbox, Kuma, Nemtoys. Cena a sklad pouze z konkrétního produktu.
- `src/scan.py`: kontext produktu (Shoptet, značka v JSON-LD, Najáda breadcrumb),
  podpora názvů bez Pokémon při doložené příslušnosti, Ultra-Premium, opatrná
  podpora jednoznačné priceSpecification, nové formulace dostupnosti,
  ochrana před poškozeným a rozbaleným zbožím, `parser_counts` v reportu.
- `src/crawl_guard.py`: vynechá obrazové/static soubory a akční stránky dotazů,
  hlídání cen a dopravy. Sitemapy včetně gzip zůstávají povolené.
- `data/entrypoints.csv`: ověřená katalogová stránka Najády; root se nadále skenuje.
- `tests/test_store_coverage39.py`: 27 nových offline regresních testů.
- `UPGRADE_v3_9.md`: tento dokument.

## Ověření před vydáním

135/135 offline testů prošlo, síťové volání ve suite bylo zakázáno.
Python moduly prošly compileall.
Replay na 35 uložených skutečných HTTP 200 stránkách ze vzorku problémových obchodů
(33 původních stránek a 2 doplňující detaily Najády):
- 25 dříve nerozpoznaných produktových záznamů nyní rozpoznáno; z toho 24
  s kladnou cenou v původní měně. Jeden 0 Kč / na dotaz zůstává bez použitelné ceny.
- 12 záznamů obchodů (CZ/SK Dráčik zvlášť) s alespoň jedním opraveným příkladem.
- Najáda: dvě kategoriové stránky daly 10 a 12 produktových odkazů,
  ale kategoriové ceny se nepoužívají jako ověřená nabídka.
- Veselý Drak: normální Delta Reign ETB 1767 Kč, skladem, EN. Druhá jakost odmítnuta.
- GeekHall: Mewtwo Figure Collection 1169 Kč se skladem a explicitním EN.
- PikaBoom: anglický vyprodaný produkt a japonský skladový produkt zůstávají
  mimo potvrzené skladové EN nabídky.
- Dráčik: CZK a EUR ceny odlišené od věrnostních cen; příklady vyprodané.
- Bubuobchod, MysteryPack, Pokélandia: korekce názvů se samostatným doložením Pokémon.
- U produktů bez výslovného důkazu EN není EN odhadováno ze stránky, ceny ani názvu edice.
Ceny jsou hodnoty z testovaných snapshotů, nikoliv garance aktuálního stavu.
Převod EUR v replayi je testovací, při ostrém scanu zůstává původní mechanismus ČNB/ECB.

## Co zatím zůstává

Celý ostrý scan 172 záznamů nebyl po instalaci této verze spuštěn. Nelze slíbit,
že všech 12 obchodů bude mít zrovna dostupné zboží nebo že všechny URL budou dosažitelné
z GitHub runneru. Údržbové stránky (BHAKTI), JavaScriptové stránky bez čitelného
detailu (např. testované Luxor, ManaVault) a HTTP 403/429 vyžadují další diagnostiku.
Blokace se neobchází. Úplnost katalogu nelze prohlásit na základě pokrytí nalezených URL.

Po ostrém běhu porovnej hlavně počet obchodů bez záznamů, rozpoznané nabídky,
potvrzené produkty, pokrytí detailů a počet chyb „bez dat nabídky“.
Počet platných obchodů a limity cen se nemění. Čas neoptimalizujeme umělým zkrácením scanu.
