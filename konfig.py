"""
konfig.py — liest config.toml, die Einstellungen der eigenen Installation.

Aufteilung, an die sich alle Skripte halten:

  config.toml   Werte des eigenen Setups: Markt, Rezeptordner, Ernährung,
                Python für den Picnic-Abruf.
                Liegt neben den Skripten, steht nicht im Repo (Vorlage:
                config.example.toml).
  .env          Nur Geheimnisse: Pushover, SMTP, Edeka-Client. Wird vom Cron
                per `set -a && . ./.env && set +a` geladen (Vorlage:
                env.example.txt).

Fehlt config.toml, laufen die Skripte mit leeren Vorgaben weiter — es wird
dann nichts ausgeschlossen, und der Edeka-Abruf meldet die fehlende Marktnummer.
Beides wird auf stderr angekündigt, damit es nicht still passiert.
"""

import json
import os
import sys
from pathlib import Path

try:
    import tomllib                      # Python >= 3.11
except ModuleNotFoundError:             # pragma: no cover
    tomllib = None

HERE = Path(__file__).resolve().parent
DATEI = HERE / "config.toml"
KATEGORIEN = HERE / "kategorien.json"

_CACHE: dict | None = None


def lade_env() -> str | None:
    """Geheimnisse aus .env (oder env.txt) neben den Skripten in die Umgebung.

    Damit funktionieren Aufrufe von Hand und durch den Agenten genauso wie der
    Cron, der die Datei per `set -a && . ./.env` lädt. Bereits gesetzte
    Variablen gewinnen — ein Wert aus der Shell wird nie überschrieben.
    env.txt ist dieselbe Datei ohne Punkt am Anfang — für alle, deren
    SFTP-Browser oder Sync-Client versteckte Dateien ausblendet.
    """
    for name in (".env", "env.txt"):
        datei = HERE / name
        if not datei.is_file():
            continue
        for zeile in datei.read_text(encoding="utf-8").splitlines():
            z = zeile.strip()
            if not z or z.startswith("#") or "=" not in z:
                continue
            if z.startswith("export "):
                z = z[7:].lstrip()
            schluessel, _, wert = z.partition("=")
            wert = wert.strip()
            if len(wert) >= 2 and wert[0] == wert[-1] and wert[0] in "\"'":
                wert = wert[1:-1]
            os.environ.setdefault(schluessel.strip(), wert)
        return name
    return None


lade_env()


def _leer() -> dict:
    return {
        "edeka": {"gln": None},
        "picnic": {"python": None},
        "pfade": {"rezepte": None},
        "ernaehrung": {"ausschliessen": [], "meiden": [], "pruefen": []},
        "_datei": None,
    }


def bekannte_kategorien() -> set[str]:
    try:
        daten = json.loads(KATEGORIEN.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return set()
    namen = {k for k in daten if not k.startswith("_")}
    for ober in daten.get("_oberbegriffe", {}):
        namen.add(ober)
    return namen


def lade(neu: bool = False) -> dict:
    """Konfiguration als dict. Einmal gelesen, danach aus dem Zwischenspeicher."""
    global _CACHE
    if _CACHE is not None and not neu:
        return _CACHE
    cfg = _leer()

    if DATEI.exists():
        if tomllib is None:
            sys.exit("config.toml braucht Python 3.11 oder neuer (tomllib).")
        try:
            roh = tomllib.loads(DATEI.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as e:
            sys.exit(f"config.toml ist fehlerhaft: {e}")
        for abschnitt, werte in roh.items():
            if isinstance(werte, dict):
                cfg.setdefault(abschnitt, {}).update(werte)
        cfg["_datei"] = str(DATEI)
    else:
        print(f"# Hinweis: {DATEI.name} fehlt — es gilt keine Ernährungs"
              f"einstellung, Vorlage: config.example.toml", file=sys.stderr)

    # Kategorienamen gegen kategorien.json prüfen: ein Tippfehler ("fish",
    # "Pilze") würde sonst still nichts ausschliessen.
    bekannt = bekannte_kategorien()
    ern = cfg["ernaehrung"]
    for feld in ("ausschliessen", "meiden", "pruefen"):
        werte = [str(w).strip().lower() for w in ern.get(feld, []) or []]
        ern[feld] = werte
        if bekannt:
            falsch = [w for w in werte if w not in bekannt]
            if falsch:
                print(f"# config.toml [ernaehrung] {feld}: unbekannt "
                      f"{', '.join(falsch)} — möglich sind "
                      f"{', '.join(sorted(bekannt))}", file=sys.stderr)

    # Rezeptordner: Umgebungsvariable schlägt Konfiguration (Kompatibilität mit
    # bestehenden Aufrufen), sonst config.toml, sonst ./rezepte neben den Skripten.
    pfad = os.environ.get("REZEPTE_DIR") or cfg["pfade"].get("rezepte")
    # Relative Pfade gelten ab dem Skriptordner, nicht ab dem Arbeitsverzeichnis
    # — sonst hängt das Ergebnis davon ab, von wo aus der Cron startet.
    rez = Path(pfad).expanduser() if pfad else Path("rezepte")
    cfg["pfade"]["rezepte"] = rez if rez.is_absolute() else HERE / rez

    # Interpreter mit python-picnic-api2 für picnic.py. Leer heisst: der
    # Interpreter, der gerade läuft — reicht, wenn die Bibliothek dort liegt.
    py = cfg["picnic"].get("python")
    cfg["picnic"]["python"] = str(Path(py).expanduser()) if py else None

    gln = os.environ.get("EDEKA_GLN") or cfg["edeka"].get("gln")
    cfg["edeka"]["gln"] = str(gln).strip() if gln else None

    _CACHE = cfg
    return cfg
