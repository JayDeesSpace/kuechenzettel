#!/usr/bin/env python3
"""
planer.py — verbindet Angebote, Rezeptanker und Kochhistorie.

Beantwortet: was koche ich diese Woche, gemessen an dem, was gerade günstig
ist und wie lange es nicht mehr auf dem Tisch stand.

    ./planer.py                       # 8 Vorschläge mit Begründung
    ./planer.py --anzahl 15
    ./planer.py --klasse "sehr schnell"
    ./planer.py --json                # für den Agenten
    ./planer.py --pruefe butter       # Matching eines Ankers nachvollziehen

Datenquellen (alle im selben Ordner bzw. über REZEPTE_DIR):
    snapshot.json    Angebote, vom Cron erzeugt
    synonyme.json    Zuordnung Anker -> Produktnamen
    kochlog.py       Rezeptbestand und Historie
"""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PY = sys.executable or "python3"
SNAPSHOT = HERE / "snapshot.json"
SYNONYME = HERE / "synonyme.json"

# Non-Food-Muster aus angebote.py mitbenutzen statt kopieren — sonst kennt der
# Abruf eine Tierfuttermarke, die der Planer nicht kennt, oder umgekehrt.
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
try:
    from angebote import NONFOOD_RE as _NONFOOD_RE, NONFOOD_CATEGORIES as _NONFOOD_KATEGORIEN
except ImportError:
    _NONFOOD_RE, _NONFOOD_KATEGORIEN = None, set()
KOCHLOG = HERE / "kochlog.py"

# Gewichte. Bewusst grob gehalten — Feinschliff erst, wenn du siehst,
# welche Vorschläge dich nerven.
PUNKTE_TREFFER = 6           # je Anker, der im Angebot liegt
PUNKTE_RABATT_MAX = 8        # Zuschlag aus discount_pct
PUNKTE_ANGEBOT_MAX = 30      # Deckel, damit Zutatenlisten nicht gewinnen.
                             # Bei 10 Pkt/Treffer lagen 13 von 18 Rezepten am
                             # Deckel und waren nicht mehr unterscheidbar.
BEWERTUNG_GEWICHT = 3        # (Note - 3) * Gewicht


# norm() lebt in textnorm.py, damit Angebotsabgleich und Rezeptklassifizierung
# exakt dieselbe Vergleichsform benutzen. Hier nur wieder ausgeführt, weil
# andere Skripte planer.norm aufrufen.
from textnorm import norm  # noqa: E402,F401
import ernaehrung          # noqa: E402


# --------------------------------------------------------------------------

def lade_synonyme() -> dict:
    if not SYNONYME.exists():
        sys.exit(f"{SYNONYME} fehlt")
    roh = json.loads(SYNONYME.read_text(encoding="utf-8"))
    # "_nicht_global" gilt fuer jeden Schluessel. Der Block stand vorher in 18
    # von 90 Schluesseln und fehlte in den uebrigen 72 — genau deshalb traf
    # "Zucchini" Hundefutter mit Zucchini. Ein Schluessel, der eines dieser
    # Vetos ausnahmsweise nicht will, listet es unter "trotzdem".
    allgemein = [norm(n) for n in roh.get("_nicht_global", [])]
    syn = {}
    for k, v in roh.items():
        if k.startswith("_"):
            continue
        v = dict(v)
        ausnahme = {norm(n) for n in v.pop("trotzdem", [])}
        # Muster durch dieselbe Normalisierung wie die Produktnamen schicken.
        # Sonst ist ein Veto nur in genau seiner Schreibweise wirksam: "soße für"
        # konnte nie greifen, und "rahm-gemuese" nur solange, wie norm() den
        # Bindestrich stehen liess. Jetzt zaehlt die Schreibweise nicht mehr.
        v["treffer"] = [norm(t) for t in v.get("treffer", [])]
        v["alle"] = [[[norm(m) for m in slot] for slot in kombi]
                     for kombi in v.get("alle", [])]
        # Eigene und globale Vetos getrennt halten: zusammengeworfen sind 50
        # Zeilen in jedem Schluessel, und --pruefe wird unlesbar.
        v["nicht"] = sorted({norm(n) for n in v.get("nicht", [])})
        v["nicht_global"] = sorted(set(allgemein) - ausnahme
                                   - set(v["nicht"]))
        syn[norm(k)] = v
    return syn


def ist_nonfood(a: dict) -> bool:
    """Drogerie, Haushalt, Tiernahrung — nie ein Essensvorschlag.

    Die Muster stehen in angebote.py, damit Filter und Abruf nicht auseinander-
    laufen. Fehlt die Datei, wird nicht gefiltert statt abzubrechen.
    """
    if _NONFOOD_RE is not None and _NONFOOD_RE.search(a.get("name") or ""):
        return True
    return (a.get("category") or "").lower() in _NONFOOD_KATEGORIEN


def lade_angebote(haendler: str | None = None) -> list[dict]:
    """Bei --haendler die Einzeldatei bevorzugen, sonst den Gesamtsnapshot."""
    quelle = SNAPSHOT
    if haendler:
        einzeln = HERE / f"snapshot_{haendler}.json"
        if einzeln.exists():
            quelle = einzeln
    if not quelle.exists():
        sys.exit(f"{quelle} fehlt — erst './angebote_cron.py' laufen lassen")
    angebote = json.loads(quelle.read_text(encoding="utf-8"))
    if haendler:
        angebote = [a for a in angebote if a["retailer"] == haendler]

    # Non-Food raus, BEVOR irgendein Synonym zugreift. Der Snapshot enthaelt
    # bewusst alles (der Agent soll auch nach Shampoo fragen koennen), aber der
    # Planer will nur Essbares. Ohne diesen Filter muss jede einzelne Zutat ein
    # Veto gegen jede Tierfuttermarke tragen — so traf "Zucchini" Hundefutter
    # und "Sellerie" ebenso. Ein Filter statt 90 Vetolisten.
    angebote = [a for a in angebote if not ist_nonfood(a)]

    for a in angebote:
        a["_norm"] = norm(a["name"])
    return angebote


def lade_kandidaten() -> list[dict]:
    # --alles: gefiltert wird hier, nicht in kochlog.py. Sonst sind die nur auf
    # Nachfrage erlaubten Gerichte schon weg, bevor --mit-gemiedenen greift.
    p = subprocess.run([PY, str(KOCHLOG), "kandidaten", "--json", "--alles"],
                       capture_output=True, text=True, timeout=120)
    if p.returncode != 0 or not p.stdout.strip():
        sys.exit(f"kochlog.py lieferte nichts:\n{p.stderr[:400]}")
    return json.loads(p.stdout)


# --------------------------------------------------------------------------

def anker_normiert(anker: str) -> str:
    a = norm(anker)
    a = re.sub(r"\b(frische[rs]?|geriebene[rs]?|type \d+|bio|mittel|gross|klein)\b", "", a)
    return re.sub(r"\s+", " ", a).strip()


def _kombi_muster(a: str, regel: dict) -> str | None:
    """Passt eine UND-Regel auf den Text? -> lesbare Beschreibung des Treffers."""
    for kombi in regel.get("alle", []):
        teile = []
        for slot in kombi:
            passend = [m for m in slot if m in a]
            if not passend:
                teile = None
                break
            teile.append(max(passend, key=len))
        if teile:
            return " + ".join(teile)
    return None


def anker_treffer_muster(anker: str, syn: dict) -> tuple[str | None, str | None]:
    """-> (schluessel, das Muster, ueber das er gefunden wurde)."""
    a = anker_normiert(anker)
    if a in syn:
        return a, a
    # Erst die konkreten Muster pruefen, dann erst die lose Schluessel-Teilstring-
    # Suche. Sonst gewinnt "schwein" gegen "hackfleisch", weil es zufaellig in
    # "schweinehack" steckt — und Schweinehack landet bei Koteletts.
    #
    # Trefferlisten und UND-Regeln stehen dabei auf derselben Stufe und werden
    # nach Laenge des tatsaechlich gefundenen Textes verglichen. So gewinnt bei
    # "vegane Bratwurst" die UND-Regel (vegan + bratwurst) gegen das einzelne
    # Muster "bratwurst" — der Anker meint den Ersatz, nicht das Original.
    treffer = [(k, _roh(t)) for k, v in syn.items()
                for t in v.get("treffer", []) if _roh(t) in a]
    treffer += [(k, m) for k, v in syn.items() if (m := _kombi_muster(a, v))]
    if treffer:
        k, t = max(treffer, key=lambda kt: len(kt[1].replace(" + ", "")))
        return k, t
    lose = [k for k in syn if k in a or a in k]
    if lose:
        k = max(lose, key=len)
        # Als lose markieren: "Rind" landet sonst still auf "rinderrouladen",
        # weil der Schluessel den Anker enthaelt. Solche Treffer sind unzuverlaessig.
        return k, "~" + k
    return None, None


def anker_schluessel(anker: str, syn: dict) -> str | None:
    """Freitext-Anker auf einen Eintrag der Synonymtabelle abbilden."""
    return anker_treffer_muster(anker, syn)[0]


_MUSTER_CACHE: dict[str, "re.Pattern"] = {}


def _roh(muster: str) -> str:
    """Das Muster ohne den Stern-Vorsatz — fuer reine Teilstringvergleiche."""
    return muster[1:] if muster.startswith("*") else muster


def _muster(schluessel: str, treffer: list[str]) -> "re.Pattern":
    """Treffer beginnen an einer Wortgrenze, ausser das Muster fuehrt einen "*".

    Ohne Grenze findet "mett" das Wort "Limette", "essig" steckt in "fluessig"
    und "wiener" in "Schlawiener". Deutsche Komposita mit dem Muster am
    Wortanfang ("Hackfleischsosse") bleiben trotzdem erreichbar.

    Steht das Muster im Kompositum aber HINTEN — "Rostbratwurst",
    "Rinderhackfleisch", "Fruchtjoghurt", "Huettenkaese" —, scheitert die
    Grenze. Solche Muster bekommen in synonyme.json einen "*" davor und werden
    dann als reiner Teilstring gesucht. Das ist nur fuer lange, eindeutige
    Woerter vertretbar; bei "lauch" waere "Baerlauch" die Folge.
    """
    if schluessel not in _MUSTER_CACHE:
        _MUSTER_CACHE[schluessel] = re.compile("|".join(
            re.escape(t[1:]) if t.startswith("*") else r"\b" + re.escape(t)
            for t in treffer))
    return _MUSTER_CACHE[schluessel]


def _hat_muster(regel: dict) -> bool:
    return bool(regel.get("treffer")) or bool(regel.get("alle"))


def treffer_fuer(schluessel: str, syn: dict, angebote: list[dict]) -> list[dict]:
    regel = syn[schluessel]
    lose = regel.get("treffer") or []
    muster = _muster(schluessel, lose) if lose else None
    kombis = regel.get("alle", [])
    gefunden = []
    for a in angebote:
        n = a["_norm"]
        treffer = bool(muster and muster.search(n))
        if not treffer and kombis:
            # UND-Regel: aus jedem Slot muss eines der Muster vorkommen.
            # Fuer Faelle wie "vegan" + "bratwurst", wo weder das Attribut noch
            # das Produktwort allein taugt — "vegan" findet sonst Joghurt und
            # Schokolade, "bratwurst" das Original.
            treffer = any(
                all(any(m in n for m in slot) for slot in kombi)
                for kombi in kombis
            )
        if not treffer:
            continue
        if any(v in n for v in regel.get("nicht", [])) \
                or any(v in n for v in regel.get("nicht_global", [])):
            continue
        gefunden.append(a)
    gefunden.sort(key=lambda a: -(a.get("discount_pct") or 0))
    return gefunden


def planbar(d: dict, mit_gemiedenen: bool = False) -> bool:
    """Was für einen Wochenplan in Frage kommt — Regeln in ernaehrung.py.

    Gemiedene Zutaten (config.toml, [ernaehrung] meiden) halten ein Gericht aus
    der normalen Rotation. Ist die Zutat weglassbar, kommt es mit
    --mit-gemiedenen wieder in Frage, dann mit dem Hinweis "X WEGLASSEN".
    """
    return ernaehrung.planbar(d, mit_gemiedenen=mit_gemiedenen)


def rotationspunkte(tage: int | None) -> tuple[int, str]:
    if tage is None:
        return 6, "noch nie geloggt"
    if tage < 21:
        return -15, f"erst vor {tage} Tagen"
    if tage < 60:
        return 0, f"vor {tage} Tagen"
    if tage < 120:
        return 5, f"vor {tage} Tagen"
    if tage < 240:
        return 10, f"seit {tage} Tagen nicht"
    return 14, f"seit {tage} Tagen nicht"


def bewerte(kand: list[dict], syn: dict, angebote: list[dict]) -> list[dict]:
    ergebnis = []
    for k in kand:
        anker = k.get("anker") or []
        treffer, punkte_angebot = [], 0

        for a in anker:
            s = anker_schluessel(a, syn)
            if not s:
                continue
            gefunden = treffer_fuer(s, syn, angebote)
            if not gefunden:
                continue
            bestes = gefunden[0]
            rabatt = bestes.get("discount_pct") or 0
            punkte = PUNKTE_TREFFER + min(rabatt / 5, PUNKTE_RABATT_MAX)
            punkte_angebot += punkte
            treffer.append({
                "anker": a, "schluessel": s,
                "produkt": bestes["name"],
                "preis_eur": bestes.get("effective_price_eur"),
                "grundpreis": (f"{bestes['base_price_eur']:.2f}/{bestes['base_unit']}"
                               if bestes.get("base_price_eur") else None),
                "rabatt_pct": bestes.get("discount_pct"),
                "haendler": bestes["retailer"],
                "weitere": len(gefunden) - 1,
            })

        punkte_angebot = min(punkte_angebot, PUNKTE_ANGEBOT_MAX)
        rot, rot_text = rotationspunkte(k.get("tage_her"))
        note = k.get("bewertung_schnitt")
        punkte_note = (note - 3) * BEWERTUNG_GEWICHT if note else 0

        ergebnis.append({
            **{f: k.get(f) for f in ("key", "name", "klasse", "profil", "quelle",
                                     "karte", "buch", "seite", "tage_her",
                                     "bewertung_schnitt", "anker",
                                     # Für den Ernährungsfilter. Fehlten sie, liesse
                                     # planbar() alles durch — der Planer hing dann
                                     # still am Vorfilter von kochlog.py.
                                     "ausgeschlossen", "getraenk", "grundrezept",
                                     "pruefen", "pilze_optional", "enthaelt",
                                     "weglassbar", "einstufung")},
            "score": round(punkte_angebot + rot + punkte_note, 1),
            "punkte_angebot": round(punkte_angebot, 1),
            "punkte_rotation": rot,
            "punkte_bewertung": round(punkte_note, 1),
            "rotation_text": rot_text,
            "treffer": treffer,
        })

    ergebnis.sort(key=lambda e: -e["score"])
    return ergebnis


# --------------------------------------------------------------------------

def cmd_pruefe(begriff: str, haendler: str | None = None) -> None:
    # Anders als beim Ankercheck geht es hier um Angebotsdaten, nicht um
    # Ankerqualitaet — die Einschraenkung auf einen Haendler ist sinnvoll.
    syn, angebote = lade_synonyme(), lade_angebote(haendler)
    s = anker_schluessel(begriff, syn)
    if not s:
        print(f"'{begriff}' ist in synonyme.json nicht abgebildet.")
        print("Passende Schlüssel wären zum Beispiel:")
        for k in sorted(syn)[:20]:
            print(f"  {k}")
        return
    regel = syn[s]
    print(f"'{begriff}' -> Schlüssel '{s}'")
    print(f"  treffer: {', '.join(regel.get('treffer', [])) or '—'}")
    for kombi in regel.get("alle", []):
        print("  und:     " + " + ".join("(" + "|".join(slot) + ")" for slot in kombi))
    print(f"  nicht:   {', '.join(regel.get('nicht', [])) or '—'}")
    gl = regel.get("nicht_global", [])
    print(f"  global:  {len(gl)} weitere Vetos aus _nicht_global\n")

    gefunden = treffer_fuer(s, syn, angebote)
    umfang = f" bei {haendler}" if haendler else ""
    print(f"{len(gefunden)} Angebote passen{umfang}:")
    for a in gefunden:
        gp = f"{a['base_price_eur']:.2f}/{a['base_unit']}" if a.get("base_price_eur") else ""
        rab = f"-{a['discount_pct']}%" if a.get("discount_pct") else ""
        print(f"  {a['retailer']:<7} {a.get('effective_price_eur', 0):>6.2f}\u20ac "
              f"{gp:>12} {rab:>5}  {a['name']}")

    # Was die Vetos verworfen haben — hilft beim Nachschärfen
    verworfen = [a for a in angebote
                 if (any(_roh(t) in a["_norm"] for t in regel.get("treffer", []))
                     or _kombi_muster(a["_norm"], regel))
                 and any(v in a["_norm"] for v in
                         regel.get("nicht", []) + regel.get("nicht_global", []))]
    if verworfen:
        print(f"\ndurch Vetos verworfen ({len(verworfen)}):")
        for a in verworfen:
            print(f"  {a['name']}")


def cmd_ankercheck() -> None:
    """Prueft alle Anker aller Kandidaten gegen die Synonymtabelle.

    Nach einem Massenimport in anker.json der wichtigste Lauf: Anker, die auf
    keinen Schluessel abbilden, sind wirkungslos und fallen sonst nicht auf.
    """
    # Bewusst OHNE snapshot.json: geprueft wird die Zuordnung Anker -> Synonym,
    # nicht die Angebotslage. So laeuft der Check auch nach einem Ankerimport,
    # wenn noch kein frischer Snapshot vorliegt.
    syn = lade_synonyme()
    kand = lade_kandidaten()
    ohne_schluessel: dict[str, list[str]] = {}
    verdaechtig: dict[tuple, list[str]] = {}
    ohne_anker = []
    treffer_je_quelle: dict[str, int] = {}

    for k in kand:
        anker = k.get("anker") or []
        if not anker:
            ohne_anker.append(k)
            continue
        treffer_je_quelle[k["quelle"]] = treffer_je_quelle.get(k["quelle"], 0) + 1
        for a in anker:
            schluessel, muster = anker_treffer_muster(a, syn)
            if not schluessel:
                ohne_schluessel.setdefault(a, []).append(k["name"])
                continue
            # "Leberkaese" -> "kaese": der Anker loest technisch auf, aber ueber
            # ein viel kuerzeres Muster. Fast immer semantisch daneben.
            norm_a = anker_normiert(a)
            lose = bool(muster and muster.startswith("~"))
            zu_kurz = bool(muster and not lose and len(muster) < 0.65 * len(norm_a))
            if lose or zu_kurz:
                grund = "nur ueber Teilstring" if lose else f"ueber '{muster}'"
                verdaechtig.setdefault((a, schluessel, grund), []).append(k["name"])

    print("Kandidaten mit Ankern je Quelle:")
    for q, n in sorted(treffer_je_quelle.items()):
        print(f"  {q:8} {n}")
    print(f"  ohne Anker: {len(ohne_anker)}")

    if ohne_schluessel:
        print(f"\nAnker ohne Synonym-Schluessel ({len(ohne_schluessel)}) — "
              f"wirkungslos, bis sie in synonyme.json stehen:")
        for a, wo in sorted(ohne_schluessel.items(), key=lambda x: -len(x[1])):
            beispiel = ", ".join(wo[:3]) + ("..." if len(wo) > 3 else "")
            print(f"  {a:28} {len(wo):>3}x  ({beispiel})")
    else:
        print("\nAlle Anker bilden auf einen Schluessel ab.")

    if verdaechtig:
        print(f"\nVerdaechtig breite Zuordnung ({len(verdaechtig)}) — der Anker loest auf,")
        print("aber ueber ein viel kuerzeres Muster. Meist braucht es einen eigenen Schluessel:")
        for (a, schluessel, grund), wo in sorted(verdaechtig.items()):
            beispiel = ", ".join(wo[:2]) + ("..." if len(wo) > 2 else "")
            print(f"  {a:24} -> {schluessel:16} {grund:24} {beispiel}")

    ohne_je_quelle: dict[str, int] = {}
    for k in ohne_anker:
        ohne_je_quelle[k["quelle"]] = ohne_je_quelle.get(k["quelle"], 0) + 1
    if ohne_je_quelle:
        print("\nNoch ganz ohne Anker:")
        for q, n in sorted(ohne_je_quelle.items()):
            print(f"  {q:8} {n}")


def cmd_vetokontrolle(haendler: str | None = None) -> None:
    """Alles auflisten, was Vetos verwerfen — zum Aufspueren zu breiter Regeln."""
    syn, angebote = lade_synonyme(), lade_angebote(haendler)
    if haendler:
        print(f"# nur {haendler} ({len(angebote)} Angebote)\n", file=sys.stderr)
    gesamt = 0
    for schluessel in sorted(syn):
        regel = syn[schluessel]
        muster = _muster(schluessel, regel["treffer"])
        vetos = regel.get("nicht", [])
        verworfen = []
        for a in angebote:
            n = a["_norm"]
            if not muster.search(n):
                continue
            grund = next((v for v in vetos if v in n), None)
            if grund:
                verworfen.append((a["name"], grund))
        if verworfen:
            print(f"\n--- {schluessel} ({len(verworfen)})")
            for name, grund in verworfen:
                print(f"    {name}   [wegen '{grund}']")
            gesamt += len(verworfen)
    print(f"\n{gesamt} Angebote insgesamt verworfen. "
          f"Alles, was du tatsaechlich kaufen wuerdest, ist ein zu breites Veto.")


def main() -> None:
    ap = argparse.ArgumentParser(description="Wochenvorschläge aus Angeboten und Historie")
    ap.add_argument("--anzahl", type=int, default=8)
    ap.add_argument("--klasse", help="nur diese Zeitklasse, z.B. 'sehr schnell'")
    ap.add_argument("--quelle", choices=["karte", "extern", "idee", "buch"])
    ap.add_argument("--haendler", choices=["picnic", "edeka"],
                    help="nur Angebote dieses Anbieters beruecksichtigen")
    ap.add_argument("--min-treffer", type=int, default=1,
                    help="mindestens so viele Anker müssen im Angebot sein")
    ap.add_argument("--mit-gemiedenen", "--mit-pilzen", dest="mit_gemiedenen",
                    action="store_true",
                    help="auch Gerichte mit gemiedenen, aber weglassbaren Zutaten "
                         "(config.toml [ernaehrung] meiden) — mit Weglass-Hinweis")
    ap.add_argument("--inspiration", type=int, default=3, metavar="N",
                    help="zusätzlich N Gerichte ohne Angebotsbezug, die lange "
                         "nicht dran waren (0 schaltet ab)")
    ap.add_argument("--inspiration-quelle", default="",
                    help="Quelle für den Inspirationsteil, z.B. buch oder idee")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--pruefe", metavar="ANKER", help="Matching eines Ankers nachvollziehen")
    ap.add_argument("--vetokontrolle", action="store_true",
                    help="alle durch Vetos verworfenen Angebote auflisten")
    ap.add_argument("--ankercheck", action="store_true",
                    help="Anker gegen synonyme.json pruefen (nach Massenimport)")
    args = ap.parse_args()

    if args.pruefe:
        cmd_pruefe(args.pruefe, args.haendler)
        return
    if args.vetokontrolle:
        cmd_vetokontrolle(args.haendler)
        return
    if args.ankercheck:
        cmd_ankercheck()
        return

    syn = lade_synonyme()
    angebote = lade_angebote(args.haendler)
    kand = lade_kandidaten()
    daten = bewerte(kand, syn, angebote)

    daten = [d for d in daten if planbar(d, args.mit_gemiedenen)]
    if args.klasse:
        daten = [d for d in daten if args.klasse.lower() in (d.get("klasse") or "").lower()]
    if args.quelle:
        daten = [d for d in daten if d["quelle"] == args.quelle]
    if args.min_treffer:
        daten = [d for d in daten if len(d["treffer"]) >= args.min_treffer]

    daten = daten[:args.anzahl]

    # Gerichte ohne Anker können per Definition keinen Angebotstreffer haben und
    # würden sonst nie auftauchen — Kochbuchrezepte, Ideen, externe Referenzen.
    inspiration = []
    if args.inspiration:
        gezeigt = {d["key"] for d in daten}
        roh = [d for d in bewerte(kand, syn, angebote)
               if d["key"] not in gezeigt and not d["treffer"]
               and planbar(d, args.mit_gemiedenen)]
        if args.inspiration_quelle:
            roh = [d for d in roh if d["quelle"] == args.inspiration_quelle]
        roh.sort(key=lambda d: (-(d["tage_her"] or 0), d["quelle"] != "idee"))
        inspiration = roh[:args.inspiration]

    if args.json:
        json.dump({"vorschlaege": daten, "inspiration": inspiration},
                  sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")
        return

    if not daten:
        print("Keine Vorschläge — vielleicht --min-treffer 0 versuchen.")
        return

    print(f"{len(angebote)} Angebote, {len(kand)} Gerichte im Bestand\n")
    for i, d in enumerate(daten, 1):
        kl = f" [{d['klasse']}]" if d.get("klasse") else ""
        print(f"{i}. {d['name']}{kl}   Score {d['score']}")
        print(f"   {d['rotation_text']}", end="")
        if d.get("bewertung_schnitt"):
            print(f", Bewertung {d['bewertung_schnitt']}", end="")
        if d["quelle"] == "buch":
            print(f", {d['buch']} S. {d['seite']}", end="")
        if hinweis := ernaehrung.kurzhinweis(d):
            print(f", {hinweis}", end="")
        print()
        for t in d["treffer"]:
            extra = f" (+{t['weitere']} weitere)" if t["weitere"] else ""
            rab = f" -{t['rabatt_pct']}%" if t["rabatt_pct"] else ""
            gp = f", {t['grundpreis']}" if t["grundpreis"] else ""
            print(f"   · {t['anker']}: {t['produkt']} {t['preis_eur']:.2f}\u20ac"
                  f"{gp}{rab} [{t['haendler']}]{extra}")
        print()

    if inspiration:
        print("Ohne Angebotsbezug, aber lange nicht dran:\n")
        for d in inspiration:
            herkunft = (f"{d['buch']} S. {d['seite']}" if d["quelle"] == "buch"
                        else d["quelle"])
            print(f"   · {d['name']}  ({d['rotation_text']}, {herkunft})")
        print()


if __name__ == "__main__":
    main()
