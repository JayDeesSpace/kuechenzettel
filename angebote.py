#!/usr/bin/env python3
"""
angebote.py — eine Schnittstelle für Picnic- und Edeka-Wochenangebote.

Ruft picnic.py (über picnic_adapter.py) und edeka.py auf, cached das
Ergebnis und liefert eine zusammengeführte Liste.

    ./angebote.py                       # aus Cache, sonst frisch holen
    ./angebote.py --json                # JSON auf stdout (für den Agenten)
    ./angebote.py --refresh             # Cache ignorieren, neu holen
    ./angebote.py --essen --sort grundpreis
    ./angebote.py --haendler edeka --kategorie Fleisch

Exit-Codes:
    0  alles gut
    2  Picnic verlangt 2FA -> Mensch nötig, kein Retry
    3  ein Händler nicht erreichbar (der andere kann trotzdem geliefert haben)

Für Cron:
    0 20 * * 0,3  cd /opt/angebote && ./angebote.py --refresh --json > snapshot.json
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PY = sys.executable or "python3"
# picnic_adapter liegt daneben und wird importiert, nicht als Prozess gestartet.
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

EDEKA = HERE / "edeka.py"
# Markt-ID (GLN) aus config.toml, [edeka] gln. EDEKA_GLN in der Umgebung
# überschreibt sie. Finden: python3 edeka.py --markt <PLZ>
from konfig import lade as _lade_konfig   # noqa: E402
EDEKA_GLN = _lade_konfig()["edeka"]["gln"]

# Picnic-Abruf: picnic.py (python-picnic-api2) liefert die Rohdaten,
# picnic_adapter.py bringt sie auf das gemeinsame Schema. Die Bibliothek liegt
# oft in einem eigenen venv; dessen Interpreter steht in config.toml unter
# [picnic] python. Ohne Eintrag läuft der Abruf im aktuellen Interpreter.
PICNIC_OFFERS = HERE / "picnic.py"
PICNIC_PY = _lade_konfig()["picnic"]["python"] or PY
# Optionaler Rückfallweg mit eigener Session. Nicht Teil des Repos: wer ihn hat,
# legt ihn neben die Skripte, und angebote.py nutzt ihn, wenn der Hauptweg
# ausfällt. Fehlt die Datei, gibt es schlicht keinen Rückfall.
PICNIC = HERE / "picnic_promos_v2.py"
# "fetch" allein liefert nur die Aktionen der Startseite (rund 420). "--groups"
# laeuft zusaetzlich die Aktionsgruppen ab und kommt auf rund 640; ohne das Flag
# fehlt ein Drittel des Bestands, ohne dass irgendwo ein Fehler auftritt. Es
# gibt keinen Fall, in dem der Teilabruf gewollt waere — deshalb fest.
PICNIC_ARGS = ["fetch", "--groups"]

# "auto" nimmt picnic.py und fällt bei Fehler auf picnic_promos_v2.py
# zurück, sofern vorhanden; "neu" und "alt" erzwingen einen der beiden.
# --picnic-weg schlägt die Variable.
PICNIC_WEG = os.environ.get("PICNIC_WEG", "auto").lower()

CACHE = HERE / "angebote_cache.json"
DEFAULT_MAX_AGE_H = 24

# Heuristik: Picnic liefert keine Warengruppe, daher Namensfilter.
# Edeka wird stattdessen über category gefiltert (zuverlässiger).
NONFOOD_RE = re.compile(
    r"shampoo|spülung|duschgel|duschcreme|dusche\b|seife|zahn|deo\b|rasier|"
    r"haarentfern|kaltwachs|slipeinlage|windel|feuchttücher|toilettenpapier|"
    r"küchentücher|waschmittel|weichspüler|reiniger|entkalker|politur|"
    r"pflegetuch|spülmaschin|\btabs\b|\bcaps\b|schwamm|alufolie|grillschale|"
    r"spiralen|wc stein|insektensch|insektenstich|"
    r"kontaktlinse|kombi lösung|haarlack|haarspray|schaumfestiger|peeling|"
    r"mundspülung|zahnbürste|babysanft|bübchen|"
    # Tiernahrung. Edeka liefert dafuer category=Tiernahrung, Picnic aber nicht
    # — dort ist der Markenname das einzige Signal. Erst die generischen
    # Begriffe, dann die Marken, die in der Praxis aufgefallen sind.
    r"katzen|hunde|alleinfuttermittel|nassfutter|trockenfutter|tiernahrung|"
    r"tierfutter|katzenstreu|nagerfutter|vogelfutter|kauknochen|kaustange|"
    r"perfect fit|whiskas|purina|felix |adventuros|pedigree|sheba|kitekat|"
    r"rinti|dreamies|catsan|hardys|wolfsblut|lukullus|terra canis|animonda|"
    r"josera|royal canin|select gold|real nature|christopherus|bozita|"
    r"belcando|vitakraft|miamor|granatapet|applaws|gourmet gold|dogs love|"
    r"wildes land|happy dog|\bmera\b|\brocco\b",
    re.I,
)
NONFOOD_CATEGORIES = {"drogerie", "tiernahrung", "haushalt", "non-food",
                      "haus & garten", "baby", "tier"}


# --------------------------------------------------------------------------

# Alles, was darauf hindeutet, dass ein Mensch sich einloggen muss.
# Ohne TTY scheitert das interaktive input() mit EOFError statt zu blockieren,
# deshalb reicht die Suche nach "2FA" allein nicht aus.
LOGIN_MARKER = (
    "2fa", "sms-code", "sms code", "smscode",
    "eoferror", "input(", "getpass", "e-mail:",
    "login fehlgeschlagen", "picnicautherror",
    "keinen x-picnic-auth", "no auth key", "picnic e-mail",
    # Meldungen von picnic.py
    "kein token gefunden", "token ggf. abgelaufen",
)


def braucht_login(stderr: str) -> bool:
    low = stderr.lower()
    return any(m in low for m in LOGIN_MARKER)


def run(cmd: list[str], label: str) -> tuple[list[dict], str | None]:
    """-> (records, fehler). Fehler ist None bei Erfolg."""
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    except subprocess.TimeoutExpired:
        return [], f"{label}: Timeout nach 300s"

    err = (p.stderr or "").strip()
    if p.returncode != 0:
        if braucht_login(err):
            return [], (f"{label}: LOGIN — Session fehlt oder ist abgelaufen, "
                        f"manueller Login mit SMS-Code nötig\n{err[-400:]}")
        return [], f"{label}: Exit {p.returncode}\n{err[:500]}"

    # Das Picnic-Skript fragt bei abgelaufener Session interaktiv nach dem
    # SMS-Code. Ohne TTY liefert input() dann leeren Output statt zu blocken.
    if not p.stdout.strip():
        if braucht_login(err):
            return [], (f"{label}: LOGIN — Session fehlt oder ist abgelaufen, "
                        f"manueller Login mit SMS-Code nötig\n{err[-400:]}")
        return [], f"{label}: keine Ausgabe\n{err[:300]}"

    try:
        return json.loads(p.stdout), None
    except json.JSONDecodeError as e:
        return [], f"{label}: Ausgabe nicht parsebar ({e})"


def picnic_neu() -> tuple[list[dict], str | None]:
    """Abruf über picnic.py + picnic_adapter.py.

    Der Adapter wird importiert, nicht als zweiter Prozess gestartet: er braucht
    die Picnic-Bibliothek nicht und läuft damit im selben Interpreter wie
    dieses Skript. Nur der Abruf selbst braucht python-picnic-api2.
    """
    if not Path(PICNIC_PY).exists() and PICNIC_PY != PY:
        return [], (f"picnic-neu: Interpreter {PICNIC_PY} aus config.toml "
                    f"[picnic] python fehlt")
    basis = [PICNIC_PY, str(PICNIC_OFFERS)]
    try:
        import picnic_adapter
    except ImportError as e:
        return [], f"picnic-neu: picnic_adapter.py nicht importierbar ({e})"

    try:
        p = subprocess.run([*basis, *PICNIC_ARGS],
                           capture_output=True, text=True, timeout=300,
                           stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return [], "picnic-neu: Timeout nach 300s"

    err = (p.stderr or "").strip()
    if p.returncode != 0 or not p.stdout.strip():
        if braucht_login(err):
            # Wichtig: der neue Weg hat ein EIGENES Token unter
            # ~/.config/picnic/token.json und einen eigenen Login. Ein Login
            # mit picnic_promos_v2.py repariert nur den Rueckfall, nicht diesen
            # Weg — die Anleitung muss deshalb den richtigen Befehl nennen.
            return [], ("picnic-neu: LOGIN — Token fehlt oder ist abgelaufen. "
                        "Einmalig von Hand:\n"
                        f"  {PICNIC_PY} {PICNIC_OFFERS} login\n"
                        f"{err[-400:]}")
        return [], f"picnic-neu: Exit {p.returncode}\n{err[:500]}"

    try:
        daten = json.loads(p.stdout)
        roh = picnic_adapter.liste_aus(daten)
        recs, einheit, grund = picnic_adapter.normalisiere_alle(roh)
    except (json.JSONDecodeError, ValueError) as e:
        return [], f"picnic-neu: {e}"

    print(f"picnic-neu: {len(recs)} Angebote via '{Path(basis[-1]).name} {' '.join(PICNIC_ARGS)}', "
          f"Preiseinheit {einheit} ({grund})", file=sys.stderr)

    # picnic.py ueberspringt eine Aktionsgruppe, die nicht antwortet,
    # still (except Exception: continue) — protokolliert das aber in
    # source.groups als {found, fetched}. Die Zahl ist der einzige Hinweis
    # darauf, dass der Abruf unvollstaendig ist, obwohl er Exit 0 liefert.
    if isinstance(daten, dict):
        g = (daten.get("source") or {}).get("groups") or {}
        gefunden, geholt = g.get("found"), g.get("fetched")
        if isinstance(gefunden, int) and isinstance(geholt, int) and gefunden:
            print(f"picnic-neu: Aktionsgruppen {geholt}/{gefunden}", file=sys.stderr)
            if geholt < gefunden:
                print(f"HINWEIS picnic: {gefunden - geholt} von {gefunden} "
                      f"Aktionsgruppen haben nicht geantwortet — der Abruf ist "
                      f"unvollstaendig, die fehlenden Angebote tauchen ohne "
                      f"Fehlermeldung einfach nicht auf.", file=sys.stderr)
        elif "--groups" in PICNIC_ARGS:
            print("HINWEIS picnic: keine Gruppenstatistik in der Ausgabe — "
                  "wurde '--groups' wirklich ausgefuehrt?", file=sys.stderr)

    # Diese beiden Befunde muessen in die Benachrichtigung, nicht nur ins Log:
    # sie verfaelschen Preise still.
    for w in picnic_adapter.warnungen(recs):
        print(f"HINWEIS picnic: {w}", file=sys.stderr)
    return recs, None


def picnic_alt() -> tuple[list[dict], str | None]:
    if not PICNIC.exists():
        return [], f"picnic: kein Rückfallweg ({PICNIC.name} nicht vorhanden)"
    return run([PY, str(PICNIC), "--json"], "picnic")


def fetch_picnic() -> tuple[list[dict], str | None]:
    if PICNIC_WEG == "alt":
        return picnic_alt()
    recs, err = picnic_neu()
    if not err or PICNIC_WEG == "neu" or not PICNIC.exists():
        return recs, err
    # auto: der Hauptweg ist ausgefallen, das Rückfallskript hat eine eigene
    # Session (picnic_session.json statt ~/.config/picnic/token.json) und kommt
    # deshalb oft trotzdem durch.
    recs, err2 = picnic_alt()
    if err2:
        return [], f"picnic: beide Wege fehlgeschlagen\n  neu: {err}\n  alt: {err2}"
    # Als HINWEIS, nicht nur als Logzeile: ein Rueckfall, der jede Woche
    # unbemerkt greift, ist eine stille Verschlechterung — der Lauf gelingt,
    # aber der primaere Weg bleibt auf Dauer kaputt.
    print(f"HINWEIS picnic: neuer Weg fehlgeschlagen, es lief der Rückfall auf "
          f"{PICNIC.name}. Ursache: {err.splitlines()[0] if err else '—'}",
          file=sys.stderr)
    print(f"picnic-alt: {len(recs)} Angebote\n  {err}", file=sys.stderr)
    return recs, None


def fetch_all() -> tuple[list[dict], list[str]]:
    records, fehler = [], []

    recs, err = fetch_picnic()
    records.extend(recs)
    if err:
        fehler.append(err)

    if EDEKA_GLN:
        recs, err = run(
            [PY, str(EDEKA), "--ipv4", "--gln", EDEKA_GLN, "--json"], "edeka"
        )
    else:
        recs, err = [], ("edeka: keine Markt-ID — in config.toml unter [edeka] "
                         "gln eintragen, finden mit "
                         "'python3 edeka.py --markt <PLZ>'")
    records.extend(recs)
    if err:
        fehler.append(err)

    return records, fehler


def load_cache(max_age_h: float):
    if not CACHE.exists():
        return None
    try:
        d = json.loads(CACHE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None
    age_h = (time.time() - d.get("fetched_at", 0)) / 3600
    if age_h > max_age_h:
        return None
    return d


def save_cache(records: list[dict], fehler: list[str]) -> None:
    CACHE.write_text(json.dumps({
        "fetched_at": time.time(),
        "fetched_at_iso": time.strftime("%Y-%m-%d %H:%M:%S"),
        "fehler": fehler,
        "records": records,
    }, ensure_ascii=False), encoding="utf-8")


# --------------------------------------------------------------------------

def ist_essen(r: dict) -> bool:
    cat = (r.get("category") or "").lower()
    if cat:                                    # Edeka: Kategorie ist verlässlich
        return cat not in NONFOOD_CATEGORIES
    return not NONFOOD_RE.search(r["name"])    # Picnic: nur Namensheuristik


def main() -> None:
    global PICNIC_WEG
    ap = argparse.ArgumentParser(description="Wochenangebote Picnic + Edeka")
    ap.add_argument("--json", action="store_true", help="JSON auf stdout")
    ap.add_argument("--refresh", action="store_true", help="Cache ignorieren")
    ap.add_argument("--picnic-weg", choices=["auto", "neu", "alt"], default=PICNIC_WEG,
                    help="nur zum Debuggen: welcher Picnic-Abruf benutzt wird "
                         "(auto = picnic.py, bei Fehler ein vorhandenes picnic_promos_v2.py)")
    ap.add_argument("--max-age", type=float, default=DEFAULT_MAX_AGE_H,
                    metavar="STD", help=f"Cache-Alter in Stunden (Default {DEFAULT_MAX_AGE_H})")
    ap.add_argument("--haendler", choices=["picnic", "edeka"], help="nur ein Händler")
    ap.add_argument("--essen", action="store_true", help="Non-Food ausblenden")
    ap.add_argument("--kategorie", metavar="TEXT", help="Warengruppe (nur Edeka)")
    ap.add_argument("--min-rabatt", type=int, default=0, metavar="PCT")
    ap.add_argument("--nur-einzelkauf", action="store_true",
                    help="Aktionen mit Mindestabnahme ausblenden")
    ap.add_argument("--limit", type=int, metavar="N")
    ap.add_argument("--sort", choices=["grundpreis", "rabatt", "preis", "name"],
                    default="grundpreis")
    args = ap.parse_args()
    PICNIC_WEG = args.picnic_weg

    fehler: list[str] = []
    cached = None if args.refresh else load_cache(args.max_age)

    if cached:
        records = cached["records"]
        fehler = cached.get("fehler", [])
        quelle = f"Cache von {cached.get('fetched_at_iso','?')}"
    else:
        records, fehler = fetch_all()
        if records:
            save_cache(records, fehler)
        quelle = "frisch abgerufen"

    for f in fehler:
        print(f"# {f}", file=sys.stderr)

    if args.haendler:
        records = [r for r in records if r["retailer"] == args.haendler]
    if args.essen:
        records = [r for r in records if ist_essen(r)]
    if args.kategorie:
        k = args.kategorie.lower()
        records = [r for r in records if k in (r.get("category") or "").lower()]
    if args.nur_einzelkauf:
        records = [r for r in records if r.get("min_qty", 1) == 1]
    if args.min_rabatt:
        records = [r for r in records if (r.get("discount_pct") or 0) >= args.min_rabatt]

    keys = {
        "grundpreis": lambda r: (r.get("base_price_eur") is None, r.get("base_price_eur") or 0),
        "rabatt": lambda r: -(r.get("discount_pct") or 0),
        "preis": lambda r: r.get("effective_price_eur", 0),
        "name": lambda r: r["name"].lower(),
    }
    records.sort(key=keys[args.sort])
    if args.limit:
        records = records[:args.limit]

    if args.json:
        json.dump(records, sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")
    else:
        print(f"# {quelle}, {len(records)} Angebote\n")
        print(f"{'Händler':<8}  {'Preis':>7}  {'ab':>3}  {'Grundpreis':>13}  Produkt")
        print("-" * 100)
        for r in records:
            gp = (f"{r['base_price_eur']:.2f}/{r['base_unit']}"
                  if r.get("base_price_eur") else "")
            ab = f"{r['min_qty']}x" if r.get("min_qty", 1) > 1 else ""
            rab = f" ({r['discount_pct']}%)" if r.get("discount_pct") else ""
            print(f"{r['retailer']:<8}  {r.get('effective_price_eur', 0):>6.2f}\u20ac  "
                  f"{ab:>3}  {gp:>13}  {r['name']}{rab}")

    if any("LOGIN" in f for f in fehler):
        sys.exit(2)
    if fehler:
        sys.exit(3)


if __name__ == "__main__":
    main()
