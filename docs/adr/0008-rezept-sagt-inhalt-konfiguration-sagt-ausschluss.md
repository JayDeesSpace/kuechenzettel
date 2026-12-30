# 0008 — Das Rezept sagt, was drin ist, die Konfiguration, was wegfällt

**Status:** angenommen · **Datum:** nachgetragen am 2026-12-30

## Kontext

Das Projekt soll für andere nutzbar sein, nicht nur für den Haushalt, in dem es
entstanden ist. Vorlieben standen früher aber im Code und im Rezeptindex. Wer
anders isst, hätte beides umschreiben müssen.

## Entscheidung

Was ein Gericht **enthält**, ergibt sich aus Zutaten und Ankern
(`kategorien.json`). Name und Profil zählen nur, wenn es keine Zutatenliste
gibt. Die Karte kann das mit `**Enthält:**` festlegen und mit
`**Weglassbar:**` ergänzen.

Was jemand **nicht will**, steht in `config.toml` unter `[ernaehrung]`:
`ausschliessen`, `meiden` und `pruefen`. Das ist die einzige gültige Stelle.
Ältere Planungsregeln, die noch in einem Rezeptindex stehen, sind Historie.

## Folgen

- Jeder Haushalt stellt seine Vorlieben in einer Datei ein, ohne Code oder
  Rezepte anzufassen.
- Oberbegriffe wirken nach unten: `fleisch` schließt `schwein` ein. Umgekehrt
  gibt es nur einen Prüfhinweis.
- Die Ableitung ist eine Heuristik aus Namen und **kein Allergieschutz**.
