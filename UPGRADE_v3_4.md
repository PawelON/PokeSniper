# PokéSniper 3.4 — přesnost, rychlost, diagnostika

## Co řeší

Poslední živý běh 3.3: 172 obchodů, 85 s načtenou stránkou, 405 stažených stránek, 440 katalogových kandidátů, 10 potvrzených produktů. Skener kontroloval maximálně 8 produktových detailů na obchod. To je **radar**, nikoli úplný audit katalogů.

## Změny

1. `src/scan.py`: funkce `prioritize_candidates` rozloží limit 8 detailů mezi ETB, booster bundles, booster boxy, Pokémon Center ETB a kolekce. Nemění limity, blokace webů ani nedoplňuje neověřené adresy.
2. `src/scan.py`: kolekce `premium` s cenou pod 2 500 Kč se **neoznačují za prokázaný deal**, pokud nebyla oceněna hodnota garantovaného obsahu. Objeví se v nové sekci "Prémiové kolekce k ocenění". Celkový počet nabídek pod limitem může proto klesnout — jde o zpřesnění, ne automaticky o horší sken.
3. `src/scan.py`: evidence času každého obchodu, celkové doby skenu, počtu kontrolovaných produktových detailů a kandidátů mimo limit výběru. Dashboard ukazuje nejpomalejší obchody. Návštěva webu nadále neznamená úplný audit.
4. `.github/workflows/scan.yml`: 8 paralelně kontrolovaných různých obchodů místo 5. Jeden obchod se stále prochází sériově. Zrychlení záleží na odezvě webů a GitHub Actions, není garantované.
5. `tests/test_quality.py`: testy pro cenu prémiovky bez jejího automatického zařazení do dealů, standardní ETB, promíchání tříd produktů a dashboard metriky.

## Nasazení

Nahraj **do správných cest** (ne do kořene):

- `src/scan.py` — nahradit
- `.github/workflows/scan.yml` — nahradit
- `tests/test_quality.py` — nový

Ostatní data a soubory (`docs/`, `data/stores.csv`, `data/history.json`, `data/release_watch.json`) **neměň**. GitHub Actions si dashboard sám přegeneruje po dalším skenu.

Spusť Actions > PokeSniper scan > Run workflow a ověř v reportu `scan_duration_seconds`, `detail_checks`, `candidates_skipped`, `premium_to_review` a sekci **Výkon skeneru**. Pokud doběhne v erroru, otevři log kroku **Run offline tests** nebo **Scan stores**.

Ověření zde: 20 offline unit testů, `python -m py_compile` a syntaxe JavaScriptu vygenerovaného dashboardu (`node --check`). Živý sken je třeba otestovat na GitHubu, protože lokální prostředí nemá přístup na internet.
