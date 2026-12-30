# Specs

Eine Spec beschreibt, was sich für den Nutzer ändert, bevor Code entsteht.
Höchstens eine Seite. Dateiname: `<Issue-Nummer>-<kurzname>.md`, Vorlage:
[`vorlage.md`](vorlage.md).

Jedes Beispiel bekommt ein Kürzel (`B1`, `B2` …), das im Namen oder im
Kommentar des Tests wieder auftaucht. So ist erkennbar, welches Verhalten
abgesichert ist.

Nach dem Merge bleibt die Spec stehen. Ändert sich das Verhalten später, bekommt
die Änderung eine neue Spec, und die alte verweist darauf.
