# PokéSniper 3.9.1 – Scheduler Fix (workflow-only)

Rozbal ZIP **do kořene** existujícího repozitáře a zachovej složky včetně skryté
`.github/workflows/`. Přepiš oba workflow soubory, přidej pomocný Python modul
a regresní test, commitni do hlavní větve `main`.

- Primární spuštění 09:07, záložní 10:17 a 12:37 (Europe/Prague včetně DST).
- Pokud se GitHub opozdí, scan se nadále provede, jestli dnes ještě nebyl
  publikován plný report. Datum se posuzuje v pražské časové zóně.
- Ruční spuštění přes workflow_dispatch zůstává bez denního limitu.
- Automatické běhy kontrolují čerstvý report z aktuální větve po získání
  concurrency; úspěšný, ale přeskočený workflow není důkaz nového scanu.
- Watchdog ověřuje publikovaný report, nikoliv pouze výsledek workflow.
  Před 13:15 čeká na záložní spuštění, běžícímu scanu dá čas na dokončení.
  Samostatná denní kontrola se spouští v 18:37.
- Scanner v3.9, seznam obchodů, limity, historie a data jsou beze změny;
  dashboard i po této opravě ukazuje v3.9. Pokrytí obchodů není součástí opravy.
- GitHub ani se zálohami nezaručuje přesné spuštění. Tato změna umožňuje
  využít opožděné příchody a neduplikuje dokončený automatický denní scan.

## Testy
145 offline testů / 145 úspěšných (10 nových), zákaz síťových requestů v suite.
6/6 samostatných mock testů watchdogu: stale po deadline, deduplikace issue,
čekání na zálohu, aktivní run, fresh a zavření známého issue.
YAML načteny, JS syntax watchdogu ověřena Node.js.
Ostrý GitHub scheduler zatím po nasazení tohoto balíčku neověřen.

## Po nasazení
Dnešní scan lze spustit ručně v Actions > PokeSniper scan > Run workflow.
Záložní trigger později ve stejný den uvidí jeho publikovaný report a přeskočí scan.
Aktuální soubory jsou pouze změny od v3.9, nikoliv úplná kopie repozitáře.
