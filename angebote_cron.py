#!/usr/bin/env python3
"""
angebote_cron.py — ruft angebote.py auf und benachrichtigt bei Problemen.

Läuft ohne TTY, schreibt einen Snapshot und meldet sich nur, wenn etwas
zu tun ist. Optional auch mit einer Zusammenfassung der besten Angebote.

    ./angebote_cron.py                  # nur bei Fehlern benachrichtigen
    ./angebote_cron.py --summary        # zusätzlich Wochen-Digest schicken
    ./angebote_cron.py --test-notify    # alle konfigurierten Kanäle testen

Konfiguration über Umgebungsvariablen (.env, chmod 600).
Es werden ALLE konfigurierten Kanäle bedient, nicht nur der erste.

  Pushover     PUSHOVER_TOKEN, PUSHOVER_USER
  ntfy         NTFY_URL (z.B. https://ntfy.sh/mein-topic), optional NTFY_TOKEN
  E-Mail       SMTP_HOST, SMTP_FROM, SMTP_TO
               optional SMTP_PORT (587), SMTP_USER, SMTP_PASS, SMTP_STARTTLS=1
  Home Assist. HA_URL, HA_TOKEN, HA_SERVICE (z.B. notify.mobile_app_iphone)

Cron (sonntags und mittwochs 20 Uhr):
  0 20 * * 0,3  cd /opt/angebote && ./angebote_cron.py --summary >> cron.log 2>&1
"""

import argparse
import hashlib
import json
import os
import smtplib
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from email.message import EmailMessage
from pathlib import Path

HERE = Path(__file__).resolve().parent
PY = sys.executable or "python3"
# .env selbst laden: Pushover & Co. funktionieren dann auch ohne vorheriges
# `set -a && . ./.env` — und die Kindprozesse erben die Werte.
sys.path.insert(0, str(HERE))
import konfig  # noqa: E402,F401
ANGEBOTE = HERE / "angebote.py"
SNAPSHOT = HERE / "snapshot.json"


def snapshot_je_haendler(retailer: str) -> Path:
    return HERE / f"snapshot_{retailer}.json"


# Ab welchem Rueckgang gegenueber dem letzten Lauf gemeldet wird. 25% ist weit
# genug, dass eine normale Angebotswoche nicht anschlaegt, und eng genug, dass
# ein abgeschnittener Abruf auffaellt. Wenn das in der Praxis nervt: hier
# aendern, das ist eine Zeile.
EINBRUCH_SCHWELLE = 0.25


def _anzahl_vorher(retailer: str) -> int | None:
    """Wie viele Angebote der letzte Lauf fuer diesen Haendler geliefert hat."""
    p = snapshot_je_haendler(retailer)
    if not p.exists():
        return None
    try:
        return len(json.loads(p.read_text(encoding="utf-8")))
    except (json.JSONDecodeError, OSError):
        return None


def _schreibe(pfad: Path, records: list[dict]) -> None:
    pfad.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
STATE = HERE / "cron_state.json"

# Nicht denselben Fehler mehrfach innerhalb dieser Zeit melden.
COOLDOWN_H = 20


# --------------------------------------------------------------------------
# Benachrichtigungskanäle
# --------------------------------------------------------------------------

def _post(url: str, data: bytes, headers: dict, timeout: int = 20) -> None:
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout):
        pass


def send_pushover(titel: str, text: str, dringend: bool) -> None:
    token, user = os.environ.get("PUSHOVER_TOKEN"), os.environ.get("PUSHOVER_USER")
    if not (token and user):
        return
    payload = urllib.parse.urlencode({
        "token": token, "user": user,
        "title": titel, "message": text,
        "priority": 1 if dringend else 0,
    }).encode()
    _post("https://api.pushover.net/1/messages.json", payload,
          {"Content-Type": "application/x-www-form-urlencoded"})


def send_ntfy(titel: str, text: str, dringend: bool) -> None:
    url = os.environ.get("NTFY_URL")
    if not url:
        return
    headers = {
        "Title": titel.encode("utf-8").decode("latin-1", "replace"),
        "Priority": "high" if dringend else "default",
        "Tags": "warning" if dringend else "shopping_cart",
    }
    if os.environ.get("NTFY_TOKEN"):
        headers["Authorization"] = f"Bearer {os.environ['NTFY_TOKEN']}"
    _post(url, text.encode("utf-8"), headers)


def send_mail(titel: str, text: str, dringend: bool) -> None:
    host, absender, empfaenger = (os.environ.get("SMTP_HOST"),
                                  os.environ.get("SMTP_FROM"),
                                  os.environ.get("SMTP_TO"))
    if not (host and absender and empfaenger):
        return
    msg = EmailMessage()
    msg["Subject"] = titel
    msg["From"] = absender
    msg["To"] = empfaenger
    msg.set_content(text)

    port = int(os.environ.get("SMTP_PORT", "587"))
    with smtplib.SMTP(host, port, timeout=30) as s:
        if os.environ.get("SMTP_STARTTLS", "1") == "1":
            s.starttls(context=ssl.create_default_context())
        if os.environ.get("SMTP_USER"):
            s.login(os.environ["SMTP_USER"], os.environ.get("SMTP_PASS", ""))
        s.send_message(msg)


def send_ha(titel: str, text: str, dringend: bool) -> None:
    url, token = os.environ.get("HA_URL"), os.environ.get("HA_TOKEN")
    service = os.environ.get("HA_SERVICE", "notify.persistent_notification")
    if not (url and token):
        return
    domain, _, dienst = service.partition(".")
    payload = json.dumps({"title": titel, "message": text}).encode()
    _post(f"{url.rstrip('/')}/api/services/{domain}/{dienst}", payload,
          {"Authorization": f"Bearer {token}", "Content-Type": "application/json"})


#           Schluessel  Anzeige           Versand        konfiguriert wenn
KANAELE = [
    ("pushover", "Pushover", send_pushover,
     lambda: bool(os.environ.get("PUSHOVER_TOKEN")
                  and os.environ.get("PUSHOVER_USER"))),
    ("ntfy", "ntfy", send_ntfy,
     lambda: bool(os.environ.get("NTFY_URL"))),
    ("mail", "E-Mail", send_mail,
     lambda: all(os.environ.get(k) for k in ("SMTP_HOST", "SMTP_FROM", "SMTP_TO"))),
    ("ha", "Home Assistant", send_ha,
     lambda: bool(os.environ.get("HA_URL") and os.environ.get("HA_TOKEN"))),
]

# Ein konfigurierter Kanal ist nicht automatisch ein gewuenschter Kanal: Mail
# kann fuer die Wochenuebersicht passen und fuer Stoerungsmeldungen nicht.
# Deshalb waehlbar, statt die Zugangsdaten aus der .env loeschen zu muessen.
#   NOTIFY_KANAELE=pushover     alles nur per Pushover
#   NOTIFY_SUMMARY=mail         die Wochenuebersicht abweichend davon per Mail
#   --kanal pushover            einmalige Vorgabe, schlaegt beide
# Nicht gesetzt oder leer = alle konfigurierten Kanaele, wie bisher.
KANAL_OVERRIDE: list[str] | None = None


def _liste(wert: str | None) -> list[str] | None:
    if not wert or not wert.strip():
        return None
    return [t.strip().lower() for t in wert.replace(";", ",").split(",") if t.strip()]


def gewaehlte_kanaele(zweck: str = "meldung") -> list[tuple]:
    """-> die Kanaele, die fuer diesen Zweck tatsaechlich senden sollen."""
    auswahl = KANAL_OVERRIDE
    if auswahl is None and zweck == "summary":
        auswahl = _liste(os.environ.get("NOTIFY_SUMMARY"))
    if auswahl is None:
        auswahl = _liste(os.environ.get("NOTIFY_KANAELE"))
    return [k for k in KANAELE
            if k[3]() and (auswahl is None or k[0] in auswahl)]


def benachrichtige(titel: str, text: str, dringend: bool = False,
                   zweck: str = "meldung") -> list[str]:
    """Bedient die gewählten Kanäle. -> Liste der Fehlermeldungen."""
    probleme = []
    for _key, name, fn, _ok in gewaehlte_kanaele(zweck):
        try:
            fn(titel, text, dringend)
        except (urllib.error.URLError, OSError, smtplib.SMTPException) as e:
            probleme.append(f"{name}: {type(e).__name__}: {e}")
    return probleme


def kanaele_konfiguriert() -> list[str]:
    return [name for _k, name, _fn, ok in KANAELE if ok()]


def kanal_uebersicht() -> str:
    """Was ist konfiguriert, was sendet wirklich — fuers Log."""
    teile = []
    for zweck in ("meldung", "summary"):
        aktiv = [name for _k, name, _fn, _ok in gewaehlte_kanaele(zweck)]
        teile.append(f"{zweck}: {', '.join(aktiv) or 'keiner'}")
    sendet = {name for zweck in ("meldung", "summary")
              for _k, name, _fn, _ok in gewaehlte_kanaele(zweck)}
    if stumm := set(kanaele_konfiguriert()) - sendet:
        teile.append(f"abgewählt: {', '.join(sorted(stumm))}")
    return " | ".join(teile)


# --------------------------------------------------------------------------
# Wiederholungssperre
# --------------------------------------------------------------------------

def schon_gemeldet(kennung: str) -> bool:
    if not STATE.exists():
        return False
    try:
        d = json.loads(STATE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return False
    letzte = d.get(kennung, 0)
    return (time.time() - letzte) < COOLDOWN_H * 3600


def merke_meldung(kennung: str) -> None:
    d = {}
    if STATE.exists():
        try:
            d = json.loads(STATE.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            pass
    d[kennung] = time.time()
    grenze = time.time() - 30 * 24 * 3600
    d = {k: v for k, v in d.items() if v > grenze}
    STATE.write_text(json.dumps(d), encoding="utf-8")


# --------------------------------------------------------------------------

def zeitraum_hinweis(records: list[dict]) -> str:
    """Prueft, ob die Edeka-Angebote schon die kommende Woche abdecken.

    Edeka-Aktionen laufen Montag bis Samstag. Die API schaltet irgendwann am
    Wochenende um; wann genau, ist nicht dokumentiert. Diese Zeile macht es
    sichtbar, statt es zu raten.
    """
    from datetime import date
    tage = {r.get("valid_till") for r in records
            if r["retailer"] == "edeka" and r.get("valid_till")}
    if not tage:
        return ""
    bis = max(tage)
    von = min((r.get("valid_from") for r in records
               if r["retailer"] == "edeka" and r.get("valid_from")), default="")
    try:
        rest = (date.fromisoformat(bis) - date.today()).days
    except ValueError:
        return f"Edeka: {von} bis {bis}"
    if rest < 0:
        return f"Edeka: {von} bis {bis} — ABGELAUFEN, API hat noch nicht umgeschaltet"
    if rest == 0:
        return f"Edeka: {von} bis {bis} — laeuft heute aus"
    return f"Edeka: {von} bis {bis} ({rest} Tage gueltig)"


def digest(records: list[dict], anzahl: int = 12) -> str:
    """Kurzer Text mit den besten Angeboten nach Grundpreis."""
    mit_gp = [r for r in records if r.get("base_price_eur")]
    mit_gp.sort(key=lambda r: r["base_price_eur"])

    zeilen = []
    for r in mit_gp[:anzahl]:
        ab = f" (ab {r['min_qty']}x)" if r.get("min_qty", 1) > 1 else ""
        rab = f" -{r['discount_pct']}%" if r.get("discount_pct") else ""
        zeilen.append(f"{r['base_price_eur']:.2f}/{r['base_unit']}  "
                      f"{r['name']}{ab}{rab}  [{r['retailer']}]")

    p = sum(1 for r in records if r["retailer"] == "picnic")
    e = sum(1 for r in records if r["retailer"] == "edeka")
    hinweis = zeitraum_hinweis(records)
    kopf = f"{len(records)} Angebote ({p} Picnic, {e} Edeka)\n"
    if hinweis:
        kopf += hinweis + "\n"
    kopf += "\nBeste Grundpreise:\n"
    return kopf + "\n".join(zeilen)


def main() -> None:
    ap = argparse.ArgumentParser(description="Angebote abrufen und benachrichtigen")
    ap.add_argument("--summary", action="store_true",
                    help="auch bei Erfolg eine Zusammenfassung schicken")
    ap.add_argument("--test-notify", action="store_true",
                    help="Testnachricht an die gewählten Kanäle, kein Abruf")
    ap.add_argument("--kanal", metavar="LISTE",
                    help="Kanäle für diesen Lauf: pushover,ntfy,mail,ha "
                         "(schlägt NOTIFY_KANAELE und NOTIFY_SUMMARY)")
    ap.add_argument("--kanaele-zeigen", action="store_true",
                    help="nur anzeigen, welcher Kanal wofür sendet — sendet nichts")
    ap.add_argument("--no-cooldown", action="store_true",
                    help="Wiederholungssperre ignorieren")
    args = ap.parse_args()

    if args.kanal:
        global KANAL_OVERRIDE
        KANAL_OVERRIDE = _liste(args.kanal)
        bekannt = {k[0] for k in KANAELE}
        if unbekannt := set(KANAL_OVERRIDE or []) - bekannt:
            sys.exit(f"unbekannter Kanal: {', '.join(sorted(unbekannt))} — "
                     f"möglich sind {', '.join(sorted(bekannt))}")

    if not kanaele_konfiguriert():
        print("WARNUNG: kein Benachrichtigungskanal konfiguriert", file=sys.stderr)
    else:
        print(f"Kanäle — {kanal_uebersicht()}", file=sys.stderr)

    # Trockenlauf: zeigt die Zuordnung, ohne etwas zu senden. Gedacht fuer den
    # Fall, dass mehrere Kanaele in der .env stehen und unklar ist, welcher
    # davon beim naechsten Cronlauf tatsaechlich losgeht.
    if args.kanaele_zeigen:
        for zweck, was in (("meldung", "Störungen und Login-Hinweise"),
                           ("summary", "Wochenübersicht mit --summary")):
            aktiv = [n for _k, n, _f, _o in gewaehlte_kanaele(zweck)]
            print(f"  {was}: {', '.join(aktiv) or 'keiner'}")
        sys.exit(0)

    if args.test_notify:
        ziele = [n for _k, n, _f, _o in gewaehlte_kanaele("meldung")]
        print(f"sende Testnachricht an: {', '.join(ziele) or 'keinen Kanal'}",
              file=sys.stderr)
        probleme = benachrichtige("Angebote: Test",
                                  "Wenn du das liest, funktioniert der Kanal.")
        for p in probleme:
            print(f"FEHLER {p}", file=sys.stderr)
        sys.exit(1 if probleme else 0)

    # Abruf. stdin schließen, damit ein interaktives input() sofort scheitert
    # statt den Cronjob zu blockieren.
    p = subprocess.run(
        [PY, str(ANGEBOTE), "--refresh", "--json"],
        capture_output=True, text=True, timeout=600,
        stdin=subprocess.DEVNULL,
    )
    code = p.returncode
    stderr = (p.stderr or "").strip()

    records = []
    if p.stdout.strip():
        try:
            records = json.loads(p.stdout)
        except json.JSONDecodeError:
            code = code or 4
            stderr += "\nAusgabe war kein gültiges JSON"

    # Pro Haendler eine eigene Datei — erlaubt gezieltes Einkaufen bei einem
    # Anbieter und macht Teilausfaelle unschaedlich: faellt Picnic aus, bleibt
    # snapshot_picnic.json auf dem letzten guten Stand, Edeka wird trotzdem neu.
    haendler_neu = {r["retailer"] for r in records}
    einbruch = []
    for retailer in sorted(haendler_neu):
        teil = [r for r in records if r["retailer"] == retailer]
        # Mengenvergleich VOR dem Ueberschreiben: ein Abruf, der ploetzlich ein
        # Drittel weniger liefert, ist kein Fehler, den irgendein Exitcode
        # anzeigt — er sieht wie ein normaler Erfolg aus. Genau so fehlten
        # einmal 222 Picnic-Angebote, weil dem Abruf "--groups" fehlte.
        vorher = _anzahl_vorher(retailer)
        if vorher and len(teil) < vorher * (1 - EINBRUCH_SCHWELLE):
            einbruch.append(f"{retailer}: {len(teil)} statt {vorher} "
                            f"({round((1 - len(teil) / vorher) * 100)}% weniger)")
        _schreibe(snapshot_je_haendler(retailer), teil)
        hinweis = f"  (vorher {vorher})" if vorher else ""
        print(f"   {retailer}: {len(teil)} -> "
              f"{snapshot_je_haendler(retailer).name}{hinweis}", file=sys.stderr)

    if einbruch:
        text = ("Der Abruf war technisch erfolgreich, liefert aber deutlich "
                "weniger Angebote als beim letzten Lauf:\n\n  "
                + "\n  ".join(einbruch)
                + "\n\nMoegliche Ursachen: ein fehlendes Flag am Abrufskript "
                  "(bei Picnic liefert 'fetch' ohne '--groups' nur die "
                  "Startseitenaktionen), eine geaenderte API-Antwort oder "
                  "tatsaechlich eine duenne Angebotswoche.\n\n"
                  "Der Snapshot wurde trotzdem geschrieben — die Planung laeuft "
                  "also weiter, nur auf schmalerer Grundlage.")
        kennung = hashlib.md5(("einbruch:" + ";".join(einbruch)).encode()).hexdigest()[:12]
        if args.no_cooldown or not schon_gemeldet(kennung):
            benachrichtige("Angebote: auffaellig wenige Treffer", text)
            merke_meldung(kennung)
        print("WARNUNG Mengeneinbruch — " + "; ".join(einbruch), file=sys.stderr)

    # Bei Teilausfall den vollstaendigen Snapshot NICHT ueberschreiben, sonst
    # plant der Agent stillschweigend ohne den fehlenden Haendler.
    haendler_alt = set()
    if SNAPSHOT.exists():
        try:
            haendler_alt = {r["retailer"] for r in json.loads(
                SNAPSHOT.read_text(encoding="utf-8"))}
        except (json.JSONDecodeError, OSError):
            pass

    fehlend = haendler_alt - haendler_neu
    if records and not fehlend:
        _schreibe(SNAPSHOT, records)
    elif records:
        # Gesamtsnapshot aus den Einzeldateien zusammensetzen: neue Daten fuer
        # die gelieferten Haendler, letzter guter Stand fuer den fehlenden.
        zusammen = list(records)
        for retailer in sorted(fehlend):
            p = snapshot_je_haendler(retailer)
            if p.exists():
                try:
                    alt_teil = json.loads(p.read_text(encoding="utf-8"))
                    zusammen.extend(alt_teil)
                    print(f"   {retailer}: {len(alt_teil)} aus letztem Lauf uebernommen",
                          file=sys.stderr)
                except (json.JSONDecodeError, OSError):
                    pass
        if len(zusammen) > len(records):
            _schreibe(SNAPSHOT, zusammen)
            print(f"Teilausfall ({', '.join(sorted(fehlend))}) — snapshot.json aus "
                  f"neuen und letzten guten Daten zusammengesetzt", file=sys.stderr)
        else:
            _schreibe(HERE / "snapshot_partial.json", records)
            print(f"Teilausfall ({', '.join(sorted(fehlend))} fehlt) — "
                  f"snapshot.json bleibt unveraendert", file=sys.stderr)

    # --- Fehlerfall ---
    if code != 0:
        if code == 2:
            titel = "Angebote: Picnic-Login nötig"
            # Der genaue Login-Befehl steht in der Fehlermeldung von angebote.py
            # (mit dem Interpreter aus config.toml) — hier nur der Rahmen.
            text = ("Das Picnic-Token fehlt oder ist abgelaufen. Einmal von Hand "
                    "einloggen, der SMS-Code kommt aufs Handy:\n\n"
                    f"  cd {HERE}\n"
                    "  <python aus config.toml [picnic]> picnic.py login\n\n"
                    "Falls ein Rückfallskript picnic_promos_v2.py daneben liegt, hat es "
                    "eine eigene Session (picnic_session.json) — welcher Weg gemeint "
                    "ist, steht unten: 'picnic-neu' ist der Hauptweg, 'picnic' der "
                    "Rückfall.\n"
                    "Danach läuft der Cron wieder von allein.")
            # Die LOGIN-Zeilen aus dem Abruf mitschicken: dort steht der genaue
            # Befehl und welcher der beiden Wege betroffen ist.
            login = [z for z in stderr.splitlines()
                     if "login" in z.lower() or z.startswith("  ")]
            if login:
                text += "\n\n" + "\n".join(login[:8])
            if fehlend:
                text += f"\n\nsnapshot.json unverändert gelassen ({', '.join(sorted(fehlend))} fehlte)."
            dringend = True
        elif code == 3:
            titel = "Angebote: ein Händler nicht erreichbar"
            text = f"Teilweiser Abruf, {len(records)} Angebote erhalten.\n\n{stderr}"
            if fehlend:
                text += f"\n\nsnapshot.json unverändert gelassen ({', '.join(sorted(fehlend))} fehlte)."
            dringend = bool(fehlend)
        else:
            titel = f"Angebote: Abruf fehlgeschlagen (Exit {code})"
            text = stderr or "Keine Fehlermeldung."
            dringend = True

        kennung = hashlib.md5(f"{code}:{stderr[:200]}".encode()).hexdigest()[:12]
        if args.no_cooldown or not schon_gemeldet(kennung):
            probleme = benachrichtige(titel, text, dringend)
            merke_meldung(kennung)
            for pr in probleme:
                print(f"Benachrichtigung fehlgeschlagen — {pr}", file=sys.stderr)
        else:
            print(f"Fehler bereits gemeldet, Sperre aktiv ({COOLDOWN_H}h)", file=sys.stderr)

        print(f"{titel}\n{text}", file=sys.stderr)
        sys.exit(code)

    # --- Erfolg ---
    print(f"OK, {len(records)} Angebote -> {SNAPSHOT.name}", file=sys.stderr)

    # "HINWEIS "-Zeilen aus dem Abruf weitermelden. Sie stehen fuer Befunde, die
    # den Lauf NICHT scheitern lassen, aber die Daten entwerten oder eine stille
    # Verschlechterung anzeigen: ein nicht erkannter Mengenrabatt, eine
    # Aktionsgruppe ohne Antwort, ein dauerhafter Rueckfall auf das alte Skript.
    # Ohne diesen Block landen sie nur im Cronlog, das niemand liest.
    notizen = [z.strip() for z in stderr.splitlines() if z.startswith("HINWEIS ")]
    if notizen:
        kennung = hashlib.md5(("hinweis:" + ";".join(notizen)).encode()).hexdigest()[:12]
        if args.no_cooldown or not schon_gemeldet(kennung):
            benachrichtige("Angebote: Abruf mit Einschränkungen",
                           "Der Abruf lief durch, aber mit Befunden:\n\n  "
                           + "\n  ".join(notizen)
                           + "\n\nDie Daten sind nutzbar, nur nicht vollständig "
                             "bzw. nicht in allen Preisen belastbar.")
            merke_meldung(kennung)

    hinweis = zeitraum_hinweis(records)
    if hinweis:
        print(f"   {hinweis}", file=sys.stderr)
        if "ABGELAUFEN" in hinweis:
            benachrichtige("Angebote: Edeka-Daten veraltet", hinweis, dringend=False)
    if args.summary and records:
        probleme = benachrichtige("Angebote der Woche", digest(records),
                                  zweck="summary")
        for pr in probleme:
            print(f"Benachrichtigung fehlgeschlagen — {pr}", file=sys.stderr)


if __name__ == "__main__":
    main()
