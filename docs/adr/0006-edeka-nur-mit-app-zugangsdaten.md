# 0006 — Edeka nur mit App-Zugangsdaten

**Status:** angenommen · **Datum:** nachgetragen am 2026-12-30

## Kontext

Die Angebote eines Marktes liefert die Schnittstelle der Edeka-App. Sie
verlangt, dass sich die App ausweist, nicht der Nutzer. Ein Edeka-Konto wäre
ebenfalls denkbar, könnte aber Zahlungen im Markt freigeben.

## Entscheidung

`edeka.py` nutzt nur den Ablauf `client_credentials` mit den Zugangsdaten der
App. Kontodaten kommen nicht zum Einsatz, auch nicht optional. Die
App-Zugangsdaten stehen in `.env`, nicht im Code und nicht in der Doku.

## Folgen

- Gelangen die Zugangsdaten in falsche Hände, sind weder Konto noch Geld in
  Gefahr.
- Persönliche Coupons sind nicht abrufbar.
- Angebote mit `App-Preis` oder `PAYBACK` in `tags` sind enthalten, gelten an der
  Kasse aber nur mit App oder Karte. Für die Planung sollen sie nicht zählen.
  Der Planer beachtet das noch nicht.
- Wer das Projekt nutzt, muss die Zugangsdaten selbst beschaffen.
