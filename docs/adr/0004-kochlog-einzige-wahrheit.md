# 0004 — Das Kochlog ist die einzige Wahrheit über Gekochtes

**Status:** angenommen · **Datum:** nachgetragen am 2026-12-30

## Kontext

Für die Rotation muss bekannt sein, wann es ein Gericht zuletzt gab. Stünde das
zusätzlich auf der Rezeptkarte, liefen beide Angaben früher oder später
auseinander.

## Entscheidung

`kochlog.md` ist eine fortlaufende Tabelle mit einer Zeile je Kochereignis. Es
wird nur angehängt, über `kochlog.py add`. Rezeptkarten enthalten kein „zuletzt
gekocht“.

## Folgen

- Letztes Datum, Häufigkeit und Durchschnittsnote werden berechnet.
- Die Datei bleibt ohne Werkzeug lesbar und von Hand korrigierbar.
- Ohne gepflegtes Log hat der Rotationsteil des Scores keine Grundlage.
- Eingekauft ist nicht gekocht. Was eingekauft wurde, gehört nicht ins Kochlog.
