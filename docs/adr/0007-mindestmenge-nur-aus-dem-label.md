# 0007 — Die Mindestmenge kommt nur aus dem Aktionslabel

**Status:** angenommen · **Datum:** nachgetragen am 2026-12-30

## Kontext

„2 × 70 g“ ist eine Doppelpackung, „2 für 3,33 €“ eine Mengenaktion. Beides
enthält eine Zwei, aber nur bei der Aktion muss man zwei Packungen kaufen. Wird
das verwechselt, sind Stückpreis und Grundpreis falsch, ohne dass es auffällt.

## Entscheidung

`min_qty` leitet allein `parse_deal()` in `picnic_aktionen.py` ab, und zwar
aus dem Aktionstext. Packungsangaben fließen nur in den Grundpreis ein. Jeder
Picnic-Abrufweg benutzt diese eine Funktion.

## Folgen

- Ein neues Aktionsformat wird an genau einer Stelle ergänzt.
- Unbekannte Texte gelten als Einzelkauf. Sieht einer nach Mengenaktion aus,
  meldet der Adapter ihn, statt zu raten.
- `min_qty > 1` ist eine Kaufentscheidung und gehört in jede Empfehlung.
