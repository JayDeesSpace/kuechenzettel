# 0003 — Der Cron holt, der Agent interpretiert

**Status:** angenommen · **Datum:** nachgetragen am 2026-12-30

## Kontext

Beide Schnittstellen sind inoffiziell und sollen nicht unnötig belastet werden.
Ein Agent, der bei jeder Frage selbst abruft, täte genau das. Außerdem soll eine
Frage auch dann beantwortbar sein, wenn ein Händler gerade nicht erreichbar ist.

## Entscheidung

Nur `angebote_cron.py` ruft regelmäßig ab, zweimal pro Woche, und schreibt
`snapshot.json`. Planer und Agent lesen diese Datei. Der Agent ruft nicht selbst
ab. `--refresh` ist dem Cron und der Fehlersuche von Hand vorbehalten.

## Folgen

- Wenige, planbare Abrufe und schnelle Antworten.
- Die Daten können mehrere Tage alt sein. Fällt ein Händler aus, stehen dessen
  letzte gute Daten weiter im Snapshot, auch wenn die Datei neu geschrieben ist.
- Stille Verschlechterungen meldet der Cron selbst: Mengeneinbruch,
  unvollständige Aktionsgruppen, unbekannte Aktionstexte.
- Bekannte Lücke: `ANGEBOTE.md` nennt `angebote.py --json` als Ausweg. Der
  Befehl ruft live ab, sobald sein Cache älter als 24 Stunden ist, bei zwei
  Cronläufen pro Woche also fast immer.
