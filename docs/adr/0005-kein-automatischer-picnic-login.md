# 0005 — Kein automatischer Picnic-Login

**Status:** angenommen · **Datum:** nachgetragen am 2026-12-30

## Kontext

Ein Picnic-Login verlangt einen Code, der per SMS kommt. Den kann nur ein Mensch
eingeben. Ein automatischer Versuch kann also nicht gelingen, er löst nur eine
weitere SMS aus.

## Entscheidung

Angemeldet wird ausschließlich von Hand mit `picnic.py login`. Gespeichert wird
nur das Token, außerhalb des Projektordners. Fehlt es oder ist es abgelaufen,
endet der Abruf mit Exit-Code 2. Der Cron schickt dann eine dringende
Benachrichtigung mit dem Login-Befehl und meldet sich nie selbst an.

Ein Rückfallskript mit eigener Session darf einspringen, aber nur mit einer noch
gültigen Session. Auch dort gilt: keine Anmeldung ohne Menschen.

## Folgen

- Bis zum nächsten Login fehlen neue Picnic-Angebote, die letzten guten bleiben
  im Snapshot.
- `picnic.py` speichert weder E-Mail noch Passwort.
- Tests dürfen nicht ins Netz.
- Bekannte Lücke: Stehen `PICNIC_EMAIL` und `PICNIC_PASSWORD` in `.env`, kann
  sich ein Rückfallskript bei abgelaufener Session selbst anmelden.
- Bekannte Lücke: Springt der Rückfall erfolgreich ein, kommt nur ein normaler
  Hinweis, und der Login-Befehl fehlt darin.
- Bekannte Lücke: `picnic.py` hängt an jeden Abruffehler „Token ggf.
  abgelaufen“. Auch ein Netzausfall wird deshalb als „Login nötig“ gemeldet und
  verleitet zu einer unnötigen Anmeldung.
