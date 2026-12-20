# PokéSniper 3.10 — Audit & Coverage Update

## Instalace na v3.9 / v3.9.1

1. Rozbal ZIP do kořene repozitáře; zachovej složky a přepiš soubory.
2. Commit/push do výchozí větve.
3. GitHub Actions → **PokeSniper scan** → **Run workflow**.
4. Po úspěchu obnov GitHub Pages; štítek dashboardu bude **v3.10**.

ZIP nepřepisuje `.github/workflows/`, `docs/`, historii cen ani reporty.
Ani plán 09:07 Europe/Prague s náhradními běhy (v3.9.1), ani limity cen,
strop souběžných obchodů, ochranné intervaly či max-products 0 se nemění.
Databáze zůstává checklistem ID 1–172: 170 automatických zdrojů, 1 ruční
Instagram zdroj (Poke Boss), 1 již známá duplicita PokeTCG ID 121 → 107.

## Opravy z auditu 20.12.2026

- **Dazzle**: cena ze starého produktového Offer, počet kusů/vypredané;
  nebere cenu bez DPH ani věrnostní body. **Bambule/Sparkys CZ/SK**:
  viditelná aktuální cena a online sklad, stav „pouze na prodejnách“ není
  online nabídka. **Zapdyo**: aktuální cena, přesný sklad a Jazyk z detailu.
- **Král karet**: pouze explicitní shoda kanonického Shopify handle;
  zachovává identifikátor varianty, nesouhlas URL jiného produktu se odmítá.
- **Shoptet varianty**: Chaotit, Poring Cards, Pokemall a Poké-Garage.
  Přesný výběr jednoznačné standardní/nepoškozené/TOP varianty, cena a sklad
  stejného SKU; nebere cenu „od“ ani nejlevnější poškozené balení.
  U Poké-Garage běžný stav s možnými kosmetickými vadami vyžaduje ruční
  kontrolu a nevyvolá alert. Odkaz vede na produktovou stránku, název
  výsledku uvádí vybranou variantu; uživatel ji v obchodě zvolí ručně.
  Nejednoznačné, vícerozměrné či konfliktní varianty zůstávají odmítnuté.
- **Discovery**: více doložených kategoriových vstupů (Dragon World Store,
  NakamaCards, Toredo, FYFT, Konzoliště, Nejbaby); podporuje názvy bez
  „Pokémon“ pouze při doložené identitě produktu. Na Konzolišti ignoruje
  konkrétní obchodní review schema, u NakamaCards nepotvrzuje backorder
  jako okamžitý sklad. Chybějící cena zůstává chybějící.
- **Obrana proti falešným nabídkám**: kostky, mince, deck boxy a další
  příslušenství; explicitně nesprávná velikost boxu/bundle; kategorie
  Nerdius/Zardo a stránky seznamů nejsou detaily. Anglický průvodce sám
  o sobě nedokazuje jazyk karet.
- **Průběžná kontrola detailů**: bez limitu produktů kontroluje po každé
  objevitelské dávce až 8 dosud nezkontrolovaných kandidátů, zbylé po
  navigaci. Nezvyšuje počet povolených požadavků za sekundu. Po skutečném
  HTML 403/429 nebo výzvě, případně 429 feedu/robots.txt, končí požadavky
  pro obchod. Dříve získané nabídky zůstanou v reportu. Vynechává výslovně
  nesouvisející alba, příslušenství, recenze a ověřovací URL.
- **Statistiky**: samostatné ruční a automatické zdroje, počty obchodů s cenou
  a s ověřeným EN; změny definic metrik oproti předchozí verzi označuje
  jako novou metodiku. Zůstává transparentní pokrytí objevených detailů,
  nikoli tvrzení, že byly kompletně prozkoumány všechny katalogy.

## Ověření před vydáním

- 178/178 offline unittest testů prošlo se zakázanými skutečnými HTTP
  požadavky, včetně simulace celé databáze. 33 nových regresních testů.
- Python compileall a Node syntax check generovaného dashboardu.
- Stejných 62 uložených HTTP 200 stránek z auditu znovu zpracováno starým
  a novým parserem (zahrnují záměrně problémové detaily, kategorie
  i nerelevantní stránky): 11 → 30 záznamů s kladnou cenou CZK;
  19 nově oceněných záznamů, 0 původně kladně oceněných ztraceno.
  Vzorek, nikoli odhad výsledku celého skenu. EUR v replayi používá pouze
  testovací kurz 25; v produkci stále oficiální mechanismus ČNB/ECB.
- Konkrétní původně chybějící ceny získány ve všech pěti cílených
  obchodech (9 vzorových detailů). Čtyři dřívější záznamy kostek/mincí
  jsou nyní vyloučeny, přesně rozpoznána nepoškozená varianta a její sklad.

## Co ověřit ostrým skenem

Celý živý scan 170 automatizovaných zdrojů z GitHub runneru nebyl proveden.
Dostupnost, počet nabídek a délku skenu nelze předem slíbit. Cílem je více
správných nabídek, nikoli uměle zvyšovat počty. Blokace se neobchází,
Luxor/JS bez čitelných nabídek a tržiště Colectio vyžadují zvláštní podporu;
u prázdných kategorií nelze tvrdit, že obchod nikdy nic nenabízí.
Porovnej počet obchodů s cenou, počet potvrzených produktů, pokusy o detail,
nezkontrolované odkazy, počet blokací a skutečně použitelných nabídek.
