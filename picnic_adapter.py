#!/usr/bin/env python3
"""
picnic_adapter.py — Ausgabe von picnic.py auf das gemeinsame Schema
bringen, das angebote.py / planer.py / kochlog.py erwarten.

Hintergrund: picnic.py (python-picnic-api2) liefert ein eigenes
Feldschema. Vor allem fehlt min_qty — und min_qty darf NICHT aus der
Packungsmenge abgeleitet werden: "2 x 70 g" ist eine Doppelpackung, keine
Mengenaktion. Die Mindestmenge steckt ausschliesslich im Aktionstext (label),
und genau den loest parse_deal() aus picnic_aktionen.py auf.

    # der Adapter braucht die Picnic-Bibliothek nicht, nur picnic.py:
    <python-mit-picnic-api2> picnic.py fetch --groups \
        | python3 picnic_adapter.py > picnic_normalisiert.json

    python3 picnic_adapter.py roh.json --pretty
    python3 picnic_adapter.py roh.json --einheit euro     # Autoerkennung ueberstimmen
    python3 picnic_adapter.py roh.json --bericht          # nur Diagnose, kein JSON

Exitcodes: 0 ok · 1 Eingabe unbrauchbar · 3 uneindeutige Preiseinheit
"""

import argparse
import json
import re
import statistics
import sys
from pathlib import Path

# parse_deal ist die einzige Stelle, die Mengenaktionen aufloest — importiert
# statt kopiert, damit beide Abrufwege identisch auswerten.
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from picnic_aktionen import parse_deal, unit_qty
except ImportError as e:  # pragma: no cover
    sys.exit(f"picnic_aktionen.py muss neben diesem Skript liegen ({e}).")


# ---------------------------------------------------------------------------
# Preiseinheit: Cent oder Euro?
# ---------------------------------------------------------------------------

def erkenne_einheit(werte: list[float]) -> tuple[str, str]:
    """-> (einheit, Begruendung). einheit ist 'cent', 'euro' oder 'unklar'.

    Die Picnic-API rechnet durchgaengig in Cent; ob picnic.py das
    weitergibt oder vorher teilt, ist nicht dokumentiert. Geraten wird daher
    nicht — es wird gemessen und im Zweifel abgebrochen.
    """
    echte = [w for w in werte if w is not None]
    if not echte:
        return "unklar", "keine Preise in der Eingabe"

    # Ein einziger Bruchwert entscheidet: Cent sind immer ganzzahlig.
    brueche = [w for w in echte if abs(w - round(w)) > 1e-9]
    if brueche:
        return "euro", f"{len(brueche)} nicht ganzzahlige Preise (z.B. {brueche[0]})"

    med = statistics.median(echte)
    if med >= 50:
        return "cent", f"Median {med:.0f}, ganzzahlig"
    if med <= 20:
        return "euro", f"Median {med:.0f}, ganzzahlig, aber zu klein fuer Cent"
    return "unklar", f"Median {med:.0f} liegt im Graubereich 20-50"


def nach_euro(wert, einheit: str):
    if wert is None:
        return None
    return round(float(wert) / 100, 2) if einheit == "cent" else round(float(wert), 2)


def nach_cent(wert, einheit: str):
    if wert is None:
        return None
    return int(round(float(wert))) if einheit == "cent" else int(round(float(wert) * 100))


# ---------------------------------------------------------------------------
# Normalisierung
# ---------------------------------------------------------------------------

BASIS_EINHEIT = {
    "kg": "kg", "g": "kg", "gram": "kg", "gramm": "kg",
    "l": "l", "liter": "l", "ml": "l", "cl": "l",
    "stk": "stk", "stueck": "stk", "st": "stk", "piece": "stk",
}


def basis_einheit(roh: str | None) -> str | None:
    if not roh:
        return None
    s = str(roh).strip().lower().lstrip("1").strip().lstrip("=").strip()
    s = re.sub(r"[^a-zäöüß]+", "", s)
    return BASIS_EINHEIT.get(s, s or None)


def normalisiere(eintrag: dict, einheit: str) -> dict:
    name = eintrag.get("name") or eintrag.get("title") or ""
    label = eintrag.get("label") or eintrag.get("promo_label")

    preis_c = nach_cent(eintrag.get("price"), einheit)
    if preis_c is None:
        eff_c, min_qty, deal_type = None, 1, "unbekannt"
    else:
        eff_c, min_qty, deal_type = parse_deal(label, preis_c)

    # Grundpreis in zwei Varianten:
    #   list_base_price_eur — zum ausgezeichneten Stueckpreis (was Picnic liefert)
    #   base_price_eur      — zum EFFEKTIVEN Preis, also inkl. Mengenaktion
    # Ohne diese Unterscheidung vergleicht der Planer bei "2 fuer 1,99EUR" den
    # Grundpreis des Einzelkaufs und haelt das Angebot fuer teurer als es ist.
    gp_liste = nach_euro(eintrag.get("base_price"), einheit)
    gp_einheit = basis_einheit(eintrag.get("base_unit"))
    if gp_liste is None and preis_c is not None:
        # unit_qty liefert (Menge, Basiseinheit) bzw. (None, None).
        menge, basis = unit_qty(eintrag.get("unit") or eintrag.get("unit_quantity"))
        if menge:
            gp_liste, gp_einheit = round(preis_c / 100 / menge, 2), basis

    # Skaliert statt neu gerechnet: so bleibt Picnics eigener Grundpreis die
    # Grundlage und es entstehen keine Rundungsabweichungen gegen dessen Wert.
    if gp_liste is not None and preis_c and eff_c is not None and eff_c != preis_c:
        gp = round(gp_liste * eff_c / preis_c, 2)
    else:
        gp = gp_liste

    rabatt = eintrag.get("discount_pct")
    if rabatt is None:
        orig_c = nach_cent(eintrag.get("original_price"), einheit)
        if orig_c and eff_c and orig_c > eff_c:
            rabatt = int(round((1 - eff_c / orig_c) * 100))

    return {
        "retailer": "picnic",
        "name": name,
        "price_eur": nach_euro(preis_c, "cent"),
        "effective_price_eur": nach_euro(eff_c, "cent"),
        "min_qty": min_qty,
        "deal_type": deal_type,
        "unit": eintrag.get("unit") or eintrag.get("unit_quantity"),
        "base_price_eur": gp,
        "list_base_price_eur": gp_liste,
        "base_unit": gp_einheit,
        "discount_pct": rabatt,
        "label": label,
        "original_price_eur": nach_euro(eintrag.get("original_price"), einheit),
        "product_id": eintrag.get("product_id") or eintrag.get("id"),
        "promotion_id": eintrag.get("promotion_id"),
    }


CONTAINER = ("promotions", "angebote", "offers", "items",
             "products", "promos", "data", "results")


def liste_aus(daten) -> list[dict]:
    """Angebotsliste aus bereits geparstem JSON ziehen.

    Wirft ValueError statt sys.exit, damit angebote.py die Funktion mitbenutzen
    kann, ohne dass ein Formatfehler den ganzen Abruf abbricht.
    """
    if isinstance(daten, dict):
        # picnic.py umhuellt die Liste mit {fetched_at, count, promotions}.
        for schluessel in CONTAINER:
            if isinstance(daten.get(schluessel), list):
                daten = daten[schluessel]
                break
        else:
            listen = [k for k, v in daten.items() if isinstance(v, list)]
            raise ValueError(
                "JSON-Objekt enthaelt keine erkennbare Angebotsliste. "
                f"Vorhandene Schluessel: {', '.join(sorted(daten)) or '—'}. "
                + (f"Listen darunter: {', '.join(listen)} — einen davon in "
                   f"CONTAINER aufnehmen." if listen else ""))
    if not isinstance(daten, list):
        raise ValueError("Erwartet wird eine Liste von Angeboten.")
    return [d for d in daten if isinstance(d, dict)]


def normalisiere_alle(roh: list[dict], einheit: str | None = None) -> tuple:
    """-> (records, einheit, grund). Wirft ValueError bei unklarer Einheit.

    Der gemeinsame Kern von main() und dem Import aus angebote.py.
    """
    if not roh:
        raise ValueError("keine Angebote in der Eingabe.")
    if einheit:
        grund = "vorgegeben"
    else:
        einheit, grund = erkenne_einheit([d.get("price") for d in roh])
        if einheit == "unklar":
            raise ValueError(
                f"Preiseinheit nicht sicher erkennbar: {grund}. Bitte mit "
                f"--einheit cent oder --einheit euro festlegen (ein Blick in die "
                f"Rohdaten genuegt: ein Artikel um 2,79€ steht dort als 279 "
                f"oder als 2.79).")
    return [normalisiere(d, einheit) for d in roh], einheit, grund


def lade(quelle: str | None) -> list[dict]:
    text = Path(quelle).read_text(encoding="utf-8") if quelle else sys.stdin.read()
    if not text.strip():
        sys.exit("Eingabe ist leer.")
    try:
        daten = json.loads(text)
    except json.JSONDecodeError as e:
        sys.exit(f"Eingabe ist kein JSON: {e}")
    try:
        return liste_aus(daten)
    except ValueError as e:
        sys.exit(str(e))


def warnungen(fertig: list[dict]) -> list[str]:
    """Die beiden Befunde, die nicht untergehen duerfen. Auch fuer angebote.py.

    Ein uebersehener Mengenrabatt verfaelscht den Preisvergleich still, und ein
    nicht skalierter Grundpreis ebenso — beides muss in die Benachrichtigung.
    """
    raus = []
    verdacht = [a for a in fertig if a["min_qty"] == 1 and a["label"]
                and re.match(r"\s*\d+(?!\d)\s*(?![%.,]|EUR|€)", a["label"], re.I)]
    if verdacht:
        raus.append(
            f"{len(verdacht)} Label sehen nach Mengenaktion aus, wurden aber als "
            f"Einzelkauf gewertet: "
            + "; ".join(f"{a['label']!r} ({a['name']})" for a in verdacht[:5])
            + " — parse_deal() in picnic_aktionen.py erweitern.")
    falsch = [a for a in fertig if a["min_qty"] > 1
              and a["base_price_eur"] is not None
              and a["list_base_price_eur"] is not None
              and a["base_price_eur"] >= a["list_base_price_eur"]]
    if falsch:
        raus.append(
            f"FEHLER: {len(falsch)} Mengenaktionen tragen einen Grundpreis, der "
            f"nicht auf den effektiven Preis skaliert ist (z.B. {falsch[0]['name']}).")
    return raus


def bericht(roh: list[dict], fertig: list[dict], einheit: str, grund: str,
            nur_warnungen: bool = False) -> None:
    p = (lambda *a: None) if nur_warnungen else (lambda *a: print(*a, file=sys.stderr))
    warn = lambda *a: print(*a, file=sys.stderr)
    p(f"{len(roh)} Angebote gelesen, {len(fertig)} normalisiert")
    p(f"Preiseinheit: {einheit}  ({grund})")

    felder = {k for d in roh for k in d}
    erwartet = {"name", "price", "unit", "base_price", "base_unit",
                "discount_pct", "original_price", "label",
                "product_id", "promotion_id"}
    if fehlt := erwartet - felder:
        p(f"nicht geliefert: {', '.join(sorted(fehlt))}")
    if neu := felder - erwartet:
        p(f"zusaetzlich geliefert: {', '.join(sorted(neu))}")

    typen: dict[str, int] = {}
    for a in fertig:
        typen[a["deal_type"]] = typen.get(a["deal_type"], 0) + 1
    p("Aktionstypen: " + ", ".join(f"{k}={v}" for k, v in sorted(typen.items())))

    mengen = [a for a in fertig if a["min_qty"] > 1]
    p(f"Mengenaktionen (min_qty > 1): {len(mengen)}")
    for a in mengen[:8]:
        p(f"  {a['min_qty']}x  {a['label']!r:28} "
          f"{a['price_eur']}€ -> {a['effective_price_eur']}€  {a['name']}")

    # Labels, die parse_deal nicht zuordnen konnte, aber nach Menge aussehen:
    # sie beginnen mit einer Zahl, die keine Prozent- und keine Preisangabe ist
    # ("3x kaufen", "2 Stueck 5EUR" — aber nicht "20% Rabatt", "5EUR Rabatt").
    verdacht = [a for a in fertig if a["min_qty"] == 1 and a["label"]
                and re.match(r"\s*\d+(?!\d)\s*(?![%.,]|EUR|€)", a["label"], re.I)]
    if verdacht:
        # Diese Warnung laeuft auch unter --still: ein uebersehener Mengenrabatt
        # verfaelscht den Preisvergleich still, und genau das soll auffallen.
        warn(f"\nACHTUNG: {len(verdacht)} Label sehen nach Mengenaktion aus, "
             f"wurden aber als Einzelkauf gewertet:")
        for a in verdacht:
            warn(f"  {a['label']!r}  {a['name']}")
        warn("parse_deal() in picnic_aktionen.py muss dafuer erweitert werden.")

    # Selbstkontrolle: bei einer Mengenaktion MUSS der Aktionsgrundpreis unter
    # dem Listengrundpreis liegen. Steht hier etwas, ist die Skalierung kaputt.
    falsch = [a for a in fertig if a["min_qty"] > 1
              and a["base_price_eur"] is not None
              and a["list_base_price_eur"] is not None
              and a["base_price_eur"] >= a["list_base_price_eur"]]
    if falsch:
        warn(f"\nFEHLER: {len(falsch)} Mengenaktionen tragen einen Grundpreis, der "
             f"nicht auf den effektiven Preis skaliert ist:")
        for a in falsch[:5]:
            warn(f"  {a['label']!r}  {a['base_price_eur']} >= "
                 f"{a['list_base_price_eur']}  {a['name']}")
    elif mengen:
        p(f"Grundpreise der Mengenaktionen auf effektiven Preis skaliert: "
          f"{len([a for a in mengen if a['base_price_eur'] is not None])} von {len(mengen)}")

    ohne_gp = [a for a in fertig if a["base_price_eur"] is None]
    if ohne_gp:
        p(f"\nohne Grundpreis: {len(ohne_gp)} "
          f"(kein Haendlervergleich moeglich, z.B. {ohne_gp[0]['name']!r})")


def main() -> int:
    ap = argparse.ArgumentParser(
        description="picnic.py-Ausgabe auf das gemeinsame Schema bringen.")
    ap.add_argument("quelle", nargs="?", help="JSON-Datei; ohne Angabe stdin")
    ap.add_argument("--einheit", choices=["cent", "euro"],
                    help="Preiseinheit der Eingabe festlegen statt erkennen")
    ap.add_argument("--pretty", action="store_true", help="JSON eingerueckt")
    ap.add_argument("--bericht", action="store_true",
                    help="nur Diagnose auf stderr, kein JSON auf stdout")
    ap.add_argument("--still", action="store_true",
                    help="Diagnose unterdruecken (Warnungen bleiben)")
    args = ap.parse_args()

    roh = lade(args.quelle)
    try:
        fertig, einheit, grund = normalisiere_alle(roh, args.einheit)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 3 if "Preiseinheit" in str(e) else 1

    bericht(roh, fertig, einheit, grund, nur_warnungen=args.still)
    if not args.bericht:
        json.dump(fertig, sys.stdout, ensure_ascii=False,
                  indent=2 if args.pretty else None)
        sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
