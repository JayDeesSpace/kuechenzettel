"""
ernaehrung.py — entscheidet, ob ein Gericht in den Wochenplan darf.

Zwei Seiten, sauber getrennt:

  Das Rezept sagt, was drin ist.      kochlog.py leitet die Kategorien aus
                                      Name, Zutaten und Ankern ab
                                      (kategorien.json); eine Karte kann sie
                                      mit **Enthält:** festlegen und mit
                                      **Weglassbar:** ergänzen.
  Die Konfiguration sagt, was man     config.toml, Abschnitt [ernaehrung]:
  nicht will.
      ausschliessen  nie vorschlagen
      meiden         nur, wenn die Zutat weglassbar ist, und dann nur auf
                     ausdrückliche Nachfrage, mit dem Hinweis "X weglassen"
      pruefen        nicht ausschliessen, nur einen Hinweis mitgeben

Oberbegriffe wirken nach unten: "fleisch" schliesst Schwein, Rind, Geflügel,
Lamm und Wild ein. Umgekehrt schliesst "schwein" ein Gericht mit bloss
"Hackfleisch" nicht aus — welche Sorte, steht dort nicht. Es bekommt einen
Prüfhinweis statt eines stillen Ausschlusses.

Das ist eine Heuristik aus Zutatennamen und KEIN Allergieschutz.
"""

import json

from konfig import KATEGORIEN, lade as lade_konfig

_STAMM: dict | None = None


def _stamm() -> dict:
    global _STAMM
    if _STAMM is None:
        try:
            _STAMM = json.loads(KATEGORIEN.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            _STAMM = {}
    return _STAMM


def oberbegriffe() -> dict[str, list[str]]:
    return _stamm().get("_oberbegriffe", {})


def anzeige(kategorie: str) -> str:
    return _stamm().get("_anzeige", {}).get(kategorie, kategorie)


def expandiere(namen) -> set[str]:
    """Oberbegriffe in ihre Unterkategorien auffächern."""
    ober = oberbegriffe()
    raus = set()
    for n in namen:
        raus.add(n)
        raus.update(ober.get(n, []))
    return raus


def _liste(namen) -> str:
    return ", ".join(anzeige(n) for n in sorted(namen))


def einstufung(d: dict, cfg: dict | None = None) -> dict:
    """-> {"stufe", "grund", "weglassen", "hinweise"}

    stufe ist eine von:
      planbar         darf in den normalen Plan
      optional        nur auf Nachfrage, mit "weglassen"-Hinweis
      ausgeschlossen  nie
      kein_gericht    Getränk oder Grundrezept (Sauce, Teig, Gewürz)
    """
    cfg = cfg or lade_konfig()
    ern = cfg["ernaehrung"]
    enthaelt = set(d.get("enthaelt") or [])
    weglassbar = expandiere(d.get("weglassbar") or [])
    hinweise: list[str] = []

    if d.get("getraenk") or d.get("grundrezept"):
        return {"stufe": "kein_gericht",
                "grund": "Getränk" if d.get("getraenk") else "Grundrezept",
                "weglassen": [], "hinweise": []}

    # Von Hand gesetzter Ausschluss im Rezeptindex ("**Ausgeschlossen:** ...").
    # Gilt unabhängig von der Konfiguration — wer ihn gesetzt hat, wollte das.
    if d.get("ausgeschlossen"):
        return {"stufe": "ausgeschlossen", "grund": "im Rezeptindex ausgeschlossen",
                "weglassen": [], "hinweise": []}

    hart = expandiere(ern.get("ausschliessen", []))
    if treffer := enthaelt & hart:
        return {"stufe": "ausgeschlossen", "grund": f"enthält {_liste(treffer)}",
                "weglassen": [], "hinweise": []}

    # Oberbegriff ohne Unterart: "Hackfleisch" bei ausgeschlossenem Schwein.
    for ober, unter in oberbegriffe().items():
        gesperrt = set(unter) & hart
        if ober in enthaelt and gesperrt and not (enthaelt & set(unter)):
            hinweise.append(f"{anzeige(ober)}sorte prüfen ({_liste(gesperrt)} "
                            f"ausgeschlossen)")

    weich = enthaelt & expandiere(ern.get("meiden", []))
    stufe, grund, weglassen = "planbar", "", []
    if weich:
        if weich <= weglassbar:
            stufe, grund, weglassen = "optional", f"enthält {_liste(weich)}", sorted(weich)
        else:
            return {"stufe": "ausgeschlossen",
                    "grund": f"enthält {_liste(weich - weglassbar)}, nicht weglassbar",
                    "weglassen": [], "hinweise": []}

    if pruef := enthaelt & expandiere(ern.get("pruefen", [])):
        hinweise.append(f"{_liste(pruef)} prüfen")
    elif d.get("pruefen"):
        # Alter Freitext-Marker aus dem Buchregister ("Nüsse prüfen: ...").
        hinweise.append(f"{d['pruefen']} prüfen")

    return {"stufe": stufe, "grund": grund, "weglassen": weglassen,
            "hinweise": hinweise}


def planbar(d: dict, cfg: dict | None = None, mit_gemiedenen: bool = False) -> bool:
    stufe = einstufung(d, cfg)["stufe"]
    return stufe == "planbar" or (stufe == "optional" and mit_gemiedenen)


def kurzhinweis(d: dict, cfg: dict | None = None) -> str:
    """Eine Zeile für die Ausgabe: "PILZE WEGLASSEN · Nüsse prüfen"."""
    e = einstufung(d, cfg)
    teile = []
    if e["weglassen"]:
        teile.append(f"{_liste(e['weglassen']).upper()} WEGLASSEN")
    teile += e["hinweise"]
    return " · ".join(teile)
