# PokéSniper 3.14

Balíček pro verzi 3.13. V kořeni repozitáře nahraď soubory včetně obou workflow ve skryté složce .github/workflows. Po commitu spusť v Actions ručně PokeSniper scan na main. Dashboard se aktualizuje až po dokončení běhu. ZIP neobsahuje historii, report, klíče ani přednastavené ceny. Plánování a cenové limity zůstávají stejné.

## Kontrola výsledků
- Při srovnání s verzí 3.13 počítej se změnou metodiky. Z původních 18 nabídek v limitu vyřadila kontrola 11 korejských a 1 japonský box. Šest je výsledek vzorku, další běh může najít jiné ceny i zásoby.
- Skener rozlišuje hrací podložky, promo karty, ochranné obaly a samostatné boostery. Jazyk z názvu a kategorie může zpochybnit obecný anglický popis. Samotné označení Asian nestačí.
- EAN/UPC se ověřuje kontrolní číslicí a převádí na GTIN-14. U shody více obchodů se nepřenáší sklad ani jazyk. Rozpor kategorie či potvrzeného jazyka zablokuje upozornění.
- ManaVault a Toysshop mají samostatné položky mimo limity. Pikastore má novou českou adresu. Nové vstupy pokrývají také CardHaven, PokeMarket a TCGkarty.
- Metrika dokončené navigace počítá jen obchody s rozpoznanou nabídkou a kontrolovanou kategorií bez známých chyb či zbývající fronty. Neprokazuje úplnost katalogu.
- Přenos fronty do dalšího běhu zahrnuje až 1 000 navigačních adres a 60 detailů na obchod. U šesti zdrojů s HTTP 429 je interval 1,5 sekundy. Skener respektuje Retry-After. Starší verze neukládala adresy přeskočených detailů, přenos těchto adres proto nastane až mezi běhy 3.14.
- Akce checkout a setup-python používají v6, github-script ve watchdogu v8. Maximum osmi souběžných obchodů odpovídá původnímu limitu Pythonu.

## Otevřené body
HTTP 403 a ochrany proti automatizaci mohou přetrvávat. Mironet požadoval ověření návštěvníka. Luxor a Černý rytíř ve vzorku neposkytly detail bez JavaScriptu. Nová diagnostika neprovádí vykreslování JavaScriptu. U Dragon World Store nebylo možné znovu prověřit dvě položky kvůli HTTP 503. Lokální testy nenahrazují běh na GitHubu.
