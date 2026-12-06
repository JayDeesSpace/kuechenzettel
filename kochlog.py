#!/usr/bin/env python3
"""
kochlog.py — Kochhistorie führen und auswerten.

Liest den append-only Log `kochlog.md` sowie den Rezeptbestand aus `index.md`
und `ideen-und-noch-zu-erfassen.md`. Beantwortet damit: was war lange nicht
dran, was war gerade erst, was steht überhaupt zur Auswahl.

    ./kochlog.py add "Vegetarisches Kichererbsen-Curry" --bewertung 4 \
                 --portionen 2 --notiz "Champignons weggelassen"
    ./kochlog.py add "Chili con carne" --datum 2026-05-12   # Seed, grobe Schätzung

    ./kochlog.py faellig                 # lange nicht gekocht, mit Zeitklasse
    ./kochlog.py faellig --tage 180
    ./kochlog.py stats                   # Häufigkeiten je Gericht
    ./kochlog.py kandidaten --json       # kompletter Bestand für den Planer

Rezeptordner aus config.toml ([pfade] rezepte), überschreibbar mit REZEPTE_DIR.
Was ausgeschlossen wird, steht in config.toml unter [ernaehrung] — siehe
ernaehrung.py. `kochlog.py ausschluesse` zeigt, was warum nicht vorkommt.
"""

import argparse
import json
import os
import re
import sys
import unicodedata
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ernaehrung                                   # noqa: E402
from konfig import KATEGORIEN, lade as lade_konfig  # noqa: E402
from textnorm import norm, normiere_regel, regel_passt   # noqa: E402

BASIS = lade_konfig()["pfade"]["rezepte"]
LOG = BASIS / "kochlog.md"
INDEX = BASIS / "index.md"
IDEEN = BASIS / "ideen-und-noch-zu-erfassen.md"
EIGENE = BASIS / "eigene"
# Weitere Ordner mit Rezeptkarten. Externe Quellen und Buchrezepte werden als
# Zutatenkarte abgelegt: Metadaten, Zutaten, Quelle — ohne Zubereitungstext,
# der bleibt bei der Quelle.
KARTEN_ORDNER = [EIGENE, BASIS / "extern", BASIS / "buecher" / "rezepte"]
ANKER_EXTRA = BASIS / "anker.json"   # Anker für Gerichte ganz ohne Karte


def _buecher_ordner() -> Path:
    """Der Ordner heisst je nach Anlage 'buecher' oder 'kochbuecher'."""
    for name in ("buecher", "kochbuecher"):
        if (BASIS / name).is_dir():
            return BASIS / name
    return BASIS / "buecher"


BUECHER = _buecher_ordner()

KOPF = """# Kochlog

**Zweck:** Append-only Historie. Einzige Wahrheit dafür, wann was zuletzt auf
dem Tisch stand. Rezeptkarten enthalten bewusst kein "zuletzt gekocht".

**Format:** Eine Zeile pro Kochereignis, neueste unten. Die Spalte `Rezept`
enthält entweder `[Name](pfad.md)` für erfasste Karten oder schlicht den Namen
für Gerichte von der Ideenliste. Der Schlüssel wird daraus abgeleitet.

| Datum | Rezept | Portionen | Bewertung | Notiz |
|---|---|---:|---:|---|
"""

LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")


def pathlib_stem(pfad: str) -> str:
    return Path(pfad).stem


# --------------------------------------------------------------------------

def slug(text: str) -> str:
    """Stabiler Schlüssel aus einem Anzeigenamen."""
    # Umlaute vor NFKD ersetzen, sonst wird "ä" zu "a" statt "ae"
    t = text.lower()
    t = (t.replace("ä", "ae").replace("ö", "oe").replace("ü", "ue")
          .replace("ß", "ss"))
    t = unicodedata.normalize("NFKD", t)
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = re.sub(r"[^a-z0-9]+", "-", t).strip("-")
    return t


def key_und_name(zelle: str) -> tuple[str, str, str | None]:
    """-> (schlüssel, anzeigename, kartenpfad|None)"""
    m = LINK_RE.search(zelle)
    if m:
        name, ziel = m.group(1).strip(), m.group(2).strip()
        if ziel.endswith(".md") and "#" not in ziel:
            return Path(ziel).stem, name, ziel
        return slug(name), name, ziel
    name = zelle.strip()
    return slug(name), name, None


def tabellenzeilen(text: str):
    """Alle Datenzeilen aus allen Markdown-Tabellen eines Dokuments."""
    for zeile in text.splitlines():
        z = zeile.strip()
        if not z.startswith("|") or set(z) <= set("|-: "):
            continue
        spalten = [s.strip() for s in z.strip("|").split("|")]
        if spalten and spalten[0].lower() in ("datum", "rezept"):
            continue          # Kopfzeile
        yield spalten


# --------------------------------------------------------------------------

def lies_log() -> list[dict]:
    if not LOG.exists():
        return []
    eintraege = []
    for sp in tabellenzeilen(LOG.read_text(encoding="utf-8")):
        if len(sp) < 2:
            continue
        try:
            wann = datetime.strptime(sp[0], "%Y-%m-%d").date()
        except ValueError:
            print(f"# Zeile mit unlesbarem Datum übersprungen: {sp[0]!r}",
                  file=sys.stderr)
            continue
        k, name, pfad = key_und_name(sp[1])
        eintraege.append({
            "datum": wann.isoformat(),
            "key": k,
            "name": name,
            "karte": pfad,
            "portionen": sp[2] if len(sp) > 2 else "",
            "bewertung": sp[3] if len(sp) > 3 else "",
            "notiz": sp[4] if len(sp) > 4 else "",
        })
    eintraege.sort(key=lambda e: e["datum"])
    return eintraege


# "Kartoffelsuppe (12)" / "Apfelstrudel (52; Mandeln)"
REGISTER_RE = re.compile(r"([^,;()]+?)\s*\((\d{1,3})(?:\s*;\s*([^)]+))?\)")
GETRAENKE = ("drinks", "getränke", "getraenke")
# Saucen, Teige, Gewuerzmischungen — keine Mahlzeiten, gehoeren nicht in die
# Wochenrotation. Beide Buecher fuehren sie im Kapitel "Basics".
GRUNDREZEPT_KAPITEL = ("basics", "spices, seasonings", "grundrezept", "basis")
# Leere Markerlisten werden unterschiedlich geschrieben — nie als Rezept lesen.
PLATZHALTER = {"keine", "keiner", "keines", "keine aktuell", "keine derzeit",
               "entfällt", "entfaellt", "n/a", "na", "-", "—", "–", ""}


def lies_buecher() -> dict[str, dict]:
    """Rezeptregister aus kochbuecher/*.md, inklusive Ausschlussmarkern."""
    kand: dict[str, dict] = {}
    if not BUECHER.is_dir():
        return kand

    for datei in sorted(BUECHER.glob("*.md")):
        if datei.name == "index.md":
            continue
        text = datei.read_text(encoding="utf-8")
        buch = text.splitlines()[0].lstrip("# ").strip() if text else datei.stem

        # Prosa-Ausschluesse einsammeln: "- **Ausgeschlossen:** A, B, C"
        gesperrt: set[str] = set()
        pruefen: set[str] = set()
        pilze: set[str] = set()
        markiert: dict[str, list[str]] = {}   # slug -> Originalschreibweise
        for zeile in text.splitlines():
            z = zeile.strip()
            for marker, ziel in (("**Ausgeschlossen:**", gesperrt),
                                 ("**Pilze weglassbar:**", pilze),
                                 ("**Nüsse prüfen", pruefen),
                                 ("**Nüsse/Sesam", pruefen)):
                if marker in z:
                    rest = z.split(":**", 1)[-1]
                    rest = re.sub(r"\(.*?\)", "", rest)
                    # Erklaerender Nachsatz auf derselben Zeile wuerde sonst am
                    # letzten Rezeptnamen kleben und den Eintrag still verlieren.
                    # Einleitung wie "Rezepte mit Fisch oder Pilzen, darunter ..."
                    if re.search(r"\bdarunter\b", rest, re.I):
                        rest = re.split(r"\bdarunter\b", rest, flags=re.I)[-1]
                    # Erklaerender Nachsatz auf derselben Zeile wuerde sonst am
                    # letzten Rezeptnamen kleben und den Eintrag still verlieren.
                    rest = re.split(r"\.\s+(?=[A-ZÄÖÜ])|;|\s+—\s+|\s+–\s+", rest)[0]
                    for stueck in re.split(r",| und | sowie ", rest):
                        stueck = stueck.strip(" .;–-")
                        stueck = re.sub(r"^(darunter|Rezepte mit .*?,?)\s*", "", stueck, flags=re.I)
                        if stueck.lower() in PLATZHALTER:
                            continue
                        if len(stueck) > 3:
                            s = slug(stueck)
                            ziel.add(s)
                            markiert.setdefault(s, []).append(stueck)

        abschnitt = ""
        for zeile in text.splitlines():
            z = zeile.strip()
            if z.startswith("## "):
                abschnitt = z[3:].strip()
                continue
            if not z.startswith("- **") or "Rezeptregister" in abschnitt:
                pass
            if not z.startswith("- **"):
                continue
            m = re.match(r"- \*\*(.+?):\*\*\s*(.*)", z)
            if not m:
                continue
            kategorie, rest = m.group(1).strip(), m.group(2)
            if kategorie.lower().startswith(("ausgeschlossen", "nüsse", "tm7", "pilze")):
                continue
            for name, seite, flag in REGISTER_RE.findall(rest):
                name = name.strip(" -–—")
                if len(name) < 3:
                    continue
                k = slug(f"{datei.stem}-{name}")
                nk = slug(name)
                flag_l = (flag or "").lower()
                kand[k] = {
                    "key": k, "name": name, "karte": None,
                    "klasse": "", "profil": kategorie, "quelle": "buch",
                    "buch": buch, "buchdatei": f"{BUECHER.name}/{datei.name}",
                    "seite": int(seite),
                    "ausgeschlossen": ("ausgeschlossen" in flag_l) or (nk in gesperrt),
                    "pruefen": flag.strip() if flag and "ausgeschlossen" not in flag_l
                               else ("Nüsse" if nk in pruefen else ""),
                    "pilze_optional": (nk in pilze) or ("pilze" in flag_l),
                    "getraenk": any(g in kategorie.lower() for g in GETRAENKE),
                    "grundrezept": any(g in kategorie.lower() for g in GRUNDREZEPT_KAPITEL),
                }

        # Ein Markername, der auf kein Registerrezept passt, wirkt still nicht.
        bekannt = {slug(v["name"]) for v in kand.values()
                   if v.get("buchdatei", "").endswith(datei.name)}
        verwaist = [orig[0] for s, orig in markiert.items() if s not in bekannt]
        if verwaist:
            print(f"# {datei.name}: {len(verwaist)} Marker ohne passendes Rezept "
                  f"— {'; '.join(verwaist[:5])}", file=sys.stderr)
    return kand


KARTEN_FELD_RE = re.compile(
    r"\*\*(Klasse|Portionen|Zeit|Profil|Angebotsanker|Pilze|Enthält|Enthaelt|Weglassbar):\*\*\s*([^·\n]+)")


ZUTATEN_RE = re.compile(r"^##+\s*Zutaten\s*$(.*?)(?=^##|\Z)", re.M | re.S)


def _zutaten(text: str) -> list[str]:
    """Bullet-Liste unter '## Zutaten' als flache Liste."""
    m = ZUTATEN_RE.search(text)
    if not m:
        return []
    zeilen = []
    for z in m.group(1).splitlines():
        z = z.strip()
        if z.startswith(("- ", "* ")):
            zeilen.append(z[2:].strip())
    return zeilen


def lies_karten() -> dict[str, dict]:
    """Metadaten aus allen Kartenordnern, vor allem die Angebotsanker."""
    meta: dict[str, dict] = {}
    for ordner in KARTEN_ORDNER:
        if not ordner.is_dir():
            continue
        rel = ordner.relative_to(BASIS).as_posix()
        for datei in sorted(ordner.glob("*.md")):
            if datei.name == "index.md":
                continue
            text = datei.read_text(encoding="utf-8")
            felder = {k.lower(): v.strip() for k, v in KARTEN_FELD_RE.findall(text)}
            roh = felder.get("angebotsanker", "").rstrip(". ")
            anker = [a.strip().rstrip(".") for a in re.split(r",|/", roh) if a.strip()]
            meta[datei.stem] = {
                "klasse_karte": felder.get("klasse", ""),
                "portionen": felder.get("portionen", ""),
                "zeit": felder.get("zeit", ""),
                "anker": anker,
                "zutaten": _zutaten(text),
                "pilze_optional": "weglassbar" in felder.get("pilze", "").lower(),
                "profil_karte": felder.get("profil", ""),
                # None = Feld fehlt (dann wird abgeleitet), "" = ausdrücklich leer
                "enthaelt_karte": (felder.get("enthält") if "enthält" in felder
                                   else felder.get("enthaelt")),
                "weglassbar_karte": felder.get("weglassbar", ""),
                "kartenordner": rel,
            }
    return meta


def lies_kandidaten() -> dict[str, dict]:
    """Rezeptbestand aus index.md (Tabellen) und der Ideenliste (Bullets)."""
    kand: dict[str, dict] = {}

    if INDEX.exists():
        for sp in tabellenzeilen(INDEX.read_text(encoding="utf-8")):
            if len(sp) < 2:
                continue
            k, name, pfad = key_und_name(sp[0])
            if not name or name.lower().startswith("getr"):
                continue
            # Der Kartenlink steht bei eigenen Rezepten in der letzten Spalte,
            # nicht im Namen. Daher die ganze Zeile nach eigene/*.md absuchen.
            eigene = None
            for zelle in sp:
                m = re.search(r"\((eigene/[^)]+\.md)\)", zelle)
                if m:
                    eigene = m.group(1)
                    break
            if eigene:
                k = pathlib_stem(eigene)
            kand[k] = {
                "key": k, "name": name, "karte": eigene or pfad,
                "klasse": sp[1] if len(sp) > 1 else "",
                "profil": sp[2] if len(sp) > 2 else "",
                "quelle": "karte" if eigene else "extern",
                "quelle_link": sp[3] if len(sp) > 3 and not eigene else "",
            }

    if IDEEN.exists():
        abschnitt = ""
        for zeile in IDEEN.read_text(encoding="utf-8").splitlines():
            if zeile.startswith("## "):
                abschnitt = zeile[3:].strip()
                continue
            if not zeile.strip().startswith("- "):
                continue
            if abschnitt.lower().startswith("bereits separat"):
                continue          # dort stehen nur Querverweise
            roh = zeile.strip()[2:]
            roh = re.sub(r"\*\(.*?\)\*", "", roh)        # Klammerkommentare
            roh = roh.split(":")[0].split(" — ")[0].strip()
            if not roh:
                continue
            k, name, pfad = key_und_name(roh)
            if k in kand:
                continue
            kand[k] = {
                "key": k, "name": name, "karte": pfad, "klasse": "",
                "profil": abschnitt, "quelle": "idee",
            }

    kand.update(lies_buecher())

    for k, m in lies_karten().items():
        if k in kand:
            kand[k].update(m)
        elif m["kartenordner"] != "eigene":
            # Zutatenkarte ohne Eintrag in index.md oder Buchregister
            kand[k] = {"key": k, "name": k.replace("-", " ").title(),
                       "karte": f"{m['kartenordner']}/{k}.md", "klasse": "",
                       "profil": "", "quelle": "extern",
                       "ausgeschlossen": False, "getraenk": False, **m}

    # Anker für externe Rezepte und Ideen, die keine eigene Karte haben.
    # Format: {"linsencurry": ["Linsen", "Kokosmilch", "Zwiebel"], ...}
    if ANKER_EXTRA.exists():
        try:
            extra = json.loads(ANKER_EXTRA.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as e:
            print(f"# {ANKER_EXTRA.name} unlesbar: {e}", file=sys.stderr)
            extra = {}
        unbekannt = []
        for key, anker in extra.items():
            if key.startswith("_"):
                continue
            if key in kand:
                kand[key].setdefault("anker", [])
                if not kand[key]["anker"]:
                    kand[key]["anker"] = anker
            else:
                unbekannt.append(key)
        if unbekannt:
            print(f"# anker.json: {len(unbekannt)} unbekannte Schlüssel "
                  f"({', '.join(unbekannt[:5])}...)", file=sys.stderr)

    for d in kand.values():
        klassifiziere(d)
    return kand


def planbar(d: dict, mit_gemiedenen: bool = False) -> bool:
    """Was für einen Wochenplan in Frage kommt — Regeln in ernaehrung.py."""
    return ernaehrung.planbar(d, mit_gemiedenen=mit_gemiedenen)


# --------------------------------------------------------------------------
# Was steckt drin? Kategorien aus Name, Zutaten und Ankern ableiten.

_REGELN: dict | None = None
# Verneinte Satzteile zählen nicht: "vegetarisch, ohne Champignons" oder
# "Champignons werden weggelassen" heisst, das Gericht wird OHNE gekocht.
VERNEINUNG = re.compile(r"\bohne\b|weggelassen|weglassen|entfaellt|\bstatt\b|"
                        r"ersetzt durch|\bwithout\b")
# "Champignons (optional)" heisst: enthalten, aber weglassbar.
OPTIONAL = re.compile(r"optional|nach belieben|kann entfallen|wahlweise")


def _regeln() -> dict:
    global _REGELN
    if _REGELN is None:
        try:
            roh = json.loads(KATEGORIEN.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            print(f"# {KATEGORIEN.name} unlesbar: {e}", file=sys.stderr)
            roh = {}
        _REGELN = {k: normiere_regel(v) for k, v in roh.items()
                   if not k.startswith("_")}
    return _REGELN


def kategorien_in(text: str) -> set[str]:
    """Alle Kategorien, die in einem Text vorkommen — verneinte Teile zählen nicht."""
    if not text:
        return set()
    gefunden = set()
    for teil in re.split(r"[,;()]|\s[—–-]\s|\.\s", text):
        n = norm(teil)
        if not n or VERNEINUNG.search(n):
            continue
        for kat, regel in _regeln().items():
            if regel_passt(n, regel):
                gefunden.add(kat)
    return gefunden


def _kategorien_aus_liste(feld: str) -> set[str]:
    """**Enthält:** / **Weglassbar:** — Kategorienamen oder natürliche Wörter."""
    namen = {norm(ernaehrung.anzeige(k)): k for k in _regeln()}
    namen.update({k: k for k in _regeln()})
    namen.update({k: k for k in ernaehrung.oberbegriffe()})
    raus = set()
    for stueck in re.split(r",|/| und ", feld or ""):
        n = norm(stueck).strip(" .")
        if not n or n in PLATZHALTER:
            continue
        if n in namen:
            raus.add(namen[n])
        else:
            raus |= kategorien_in(stueck)
    return raus


def klassifiziere(d: dict) -> None:
    """Setzt d["enthaelt"], d["weglassbar"], d["enthaelt_quelle"] und d["einstufung"]."""
    weglassbar = _kategorien_aus_liste(d.get("weglassbar_karte", ""))

    if d.get("enthaelt_karte") is not None:
        # Die Karte legt fest. Ein abgeleiteter Fehlgriff lässt sich nur so
        # korrigieren — deshalb ersetzt das Feld die Ableitung, statt sie zu
        # ergänzen. "**Enthält:** keine" heisst: nichts davon.
        enthaelt = _kategorien_aus_liste(d["enthaelt_karte"])
        quelle = "karte"
    else:
        enthaelt = set()
        # Name und Profil sind schwache Belege: "Bolo" heisst nicht Fleisch, wenn
        # in der Zutatenliste Veggie-Hack steht. Sie zählen deshalb nur, wo es
        # keine Zutatenliste gibt — bei Ideen, externen Links, Buchregistern.
        if not d.get("zutaten"):
            for text in (d.get("name"), d.get("profil"), d.get("profil_karte")):
                enthaelt |= kategorien_in(text or "")
            profil = norm(" ".join(filter(None, (d.get("profil"), d.get("profil_karte")))))
            if re.search(r"\bvegetar|\bvegan", profil):
                enthaelt -= ernaehrung.expandiere(["fleisch", "fisch", "meeresfruechte"])
        for zutat in d.get("zutaten") or []:
            gefunden = kategorien_in(zutat)
            enthaelt |= gefunden
            if OPTIONAL.search(norm(zutat)):
                weglassbar |= gefunden
        for anker in d.get("anker") or []:
            enthaelt |= kategorien_in(anker)
        # Freitext-Flag aus dem Buchregister, etwa "(29; Mandelaroma)".
        if d.get("pruefen"):
            enthaelt |= kategorien_in(d["pruefen"])
            if d["pruefen"].lower().startswith("nüsse"):
                enthaelt.add("nuesse")
        quelle = "abgeleitet"

    # Alte Marker: "**Pilze weglassbar:**" im Register, "**Pilze:** weglassbar"
    # auf der Karte. Beides heisst: enthält Pilze, die man weglassen kann.
    if d.get("pilze_optional"):
        enthaelt.add("pilze")
        weglassbar.add("pilze")

    d["enthaelt"] = sorted(enthaelt)
    d["weglassbar"] = sorted(weglassbar & ernaehrung.expandiere(enthaelt))
    d["enthaelt_quelle"] = quelle
    d["einstufung"] = ernaehrung.einstufung(d)


def auswerten(eintraege: list[dict], kandidaten: dict[str, dict]) -> list[dict]:
    heute = date.today()
    nach_key: dict[str, list[dict]] = {}
    for e in eintraege:
        nach_key.setdefault(e["key"], []).append(e)

    alle = dict(kandidaten)
    for k, evs in nach_key.items():
        if k not in alle:                     # geloggt, aber nicht im Bestand
            alle[k] = {"key": k, "name": evs[-1]["name"], "karte": evs[-1]["karte"],
                       "klasse": "", "profil": "", "quelle": "nur-log"}
            klassifiziere(alle[k])

    ergebnis = []
    for k, info in alle.items():
        evs = nach_key.get(k, [])
        letzte = evs[-1]["datum"] if evs else None
        tage = (heute - date.fromisoformat(letzte)).days if letzte else None

        def zaehle(fenster: int) -> int:
            return sum(1 for e in evs
                       if (heute - date.fromisoformat(e["datum"])).days <= fenster)

        noten = [int(e["bewertung"].split("/")[0]) for e in evs
                 if re.match(r"^\s*\d", e.get("bewertung", ""))]

        ergebnis.append({**info,
                         "zuletzt": letzte,
                         "tage_her": tage,
                         "anzahl_gesamt": len(evs),
                         "anzahl_90": zaehle(90),
                         "anzahl_365": zaehle(365),
                         "bewertung_schnitt": round(sum(noten) / len(noten), 1) if noten else None})
    return ergebnis


# --------------------------------------------------------------------------

def cmd_add(args) -> None:
    BASIS.mkdir(parents=True, exist_ok=True)
    if not LOG.exists():
        LOG.write_text(KOPF, encoding="utf-8")

    kandidaten = lies_kandidaten()
    k = slug(args.rezept)
    treffer = kandidaten.get(k)
    if not treffer:                             # unscharf nachsuchen
        kandidat = [v for v in kandidaten.values()
                    if k in v["key"] or v["key"] in k
                    or args.rezept.lower() in v["name"].lower()]
        if len(kandidat) == 1:
            treffer = kandidat[0]
        elif len(kandidat) > 1:
            print("Mehrdeutig, bitte genauer:", file=sys.stderr)
            for v in kandidat:
                print(f"  {v['name']}", file=sys.stderr)
            sys.exit(1)

    if treffer and (treffer.get("karte") or "").endswith(".md"):
        zelle = f"[{treffer['name']}]({treffer['karte']})"
    elif treffer:
        zelle = treffer["name"]
    else:
        zelle = args.rezept
        print(f"# Hinweis: '{args.rezept}' ist weder Karte noch Idee — "
              f"wird als freier Eintrag geloggt", file=sys.stderr)

    wann = args.datum or date.today().isoformat()
    try:
        datetime.strptime(wann, "%Y-%m-%d")
    except ValueError:
        sys.exit(f"Datum muss YYYY-MM-DD sein, war: {wann}")

    bew = f"{args.bewertung}/5" if args.bewertung else ""
    zeile = (f"| {wann} | {zelle} | {args.portionen or ''} | {bew} | "
             f"{(args.notiz or '').replace('|', '/')} |\n")

    with LOG.open("a", encoding="utf-8") as f:
        f.write(zeile)
    print(f"Notiert: {wann}  {zelle}")


def cmd_faellig(args) -> None:
    daten = auswerten(lies_log(), lies_kandidaten())
    if not args.alles:
        daten = [d for d in daten if planbar(d, args.mit_gemiedenen)]
    if not args.mit_buch:
        daten = [d for d in daten if d["quelle"] != "buch"]

    nie = [d for d in daten if d["tage_her"] is None]
    lange = [d for d in daten if d["tage_her"] is not None and d["tage_her"] >= args.tage]
    lange.sort(key=lambda d: -d["tage_her"])
    nie.sort(key=lambda d: d["name"])

    if args.json:
        json.dump({"lange_nicht": lange, "nie_geloggt": nie},
                  sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")
        return

    print(f"Seit mindestens {args.tage} Tagen nicht gekocht:\n")
    if not lange:
        print("  (nichts — der Log ist wohl noch jung)")
    for d in lange:
        kl = f"[{d['klasse']}]" if d["klasse"] else ""
        note = f"  ⌀{d['bewertung_schnitt']}" if d["bewertung_schnitt"] else ""
        print(f"  {d['tage_her']:>4} Tage  {d['name']}  {kl}{note}")

    print(f"\nNoch nie geloggt ({len(nie)}):\n")
    for d in nie:
        kl = f"[{d['klasse']}]" if d["klasse"] else f"({d['quelle']})"
        print(f"        {d['name']}  {kl}")


def cmd_stats(args) -> None:
    daten = auswerten(lies_log(), lies_kandidaten())
    gekocht = [d for d in daten if d["anzahl_gesamt"]]
    gekocht.sort(key=lambda d: (-d["anzahl_365"], d["tage_her"] or 9999))

    if args.json:
        json.dump(daten, sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")
        return

    print(f"{'365d':>4} {'90d':>4} {'her':>5}  {'⌀':>3}  Rezept")
    print("-" * 70)
    for d in gekocht:
        note = f"{d['bewertung_schnitt']}" if d["bewertung_schnitt"] else ""
        print(f"{d['anzahl_365']:>4} {d['anzahl_90']:>4} {d['tage_her']:>5}  "
              f"{note:>3}  {d['name']}")
    print(f"\n{len(gekocht)} von {len(daten)} Gerichten je geloggt")


def cmd_kandidaten(args) -> None:
    daten = auswerten(lies_log(), lies_kandidaten())
    if not args.alles:
        daten = [d for d in daten if planbar(d, args.mit_gemiedenen)]
    if args.json:
        json.dump(daten, sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")
        return
    nach_quelle: dict[str, list] = {}
    for d in daten:
        nach_quelle.setdefault(d["quelle"], []).append(d)
    for quelle, liste in sorted(nach_quelle.items()):
        print(f"\n--- {quelle} ({len(liste)}) ---")
        for d in sorted(liste, key=lambda x: x["name"]):
            print(f"  {d['name']}")


def cmd_luecken(args) -> None:
    kand = lies_kandidaten()
    karten = [v for v in kand.values() if v["quelle"] == "karte"]
    ohne_anker = [v for v in karten if not v.get("anker")]
    ohne_klasse = [v for v in kand.values()
                   if v["quelle"] in ("karte", "extern") and not v.get("klasse")]
    dateien = {p.stem for p in EIGENE.glob("*.md")} if EIGENE.is_dir() else set()
    verwaist = sorted(dateien - {v["key"] for v in karten})
    fehlend = sorted(v["name"] for v in karten
                     if v.get("karte") and not (BASIS / v["karte"]).exists())

    if args.json:
        json.dump({"ohne_angebotsanker": [v["name"] for v in ohne_anker],
                   "ohne_klasse": [v["name"] for v in ohne_klasse],
                   "karte_nicht_im_index": verwaist,
                   "datei_fehlt": fehlend}, sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")
        return

    print(f"Karten ohne Angebotsanker ({len(ohne_anker)} von {len(karten)}):")
    for v in ohne_anker:
        print(f"  {v['name']}")

    ohne_anker_extern = [v for v in kand.values()
                         if v["quelle"] in ("extern", "idee") and not v.get("anker")]
    if ohne_anker_extern:
        print(f"\nExterne/Ideen ohne Anker ({len(ohne_anker_extern)}) — "
              f"gehören nach anker.json, sonst tauchen sie im Planer nie auf:")
        for v in sorted(ohne_anker_extern, key=lambda x: (x["quelle"], x["name"])):
            print(f"  [{v['quelle']:6}] {v['name']}")
    if verwaist:
        print(f"\nDatei in eigene/, aber nicht im Index ({len(verwaist)}):")
        for v in verwaist:
            print(f"  {v}")
    if fehlend:
        print(f"\nIm Index verlinkt, Datei fehlt ({len(fehlend)}):")
        for v in fehlend:
            print(f"  {v}")
    if ohne_klasse:
        print(f"\nOhne Zeitklasse ({len(ohne_klasse)}):")
        for v in ohne_klasse:
            print(f"  {v['name']}")


def cmd_ausschluesse(args) -> None:
    """Was kommt warum nicht vor — die Antwort auf "warum schlägt er X nie vor?"."""
    kand = lies_kandidaten()
    cfg = lade_konfig()
    ern = cfg["ernaehrung"]
    gruppen: dict[str, list[dict]] = {}
    for d in kand.values():
        gruppen.setdefault(d["einstufung"]["stufe"], []).append(d)

    if args.json:
        json.dump({st: [{"name": d["name"], "quelle": d["quelle"],
                         "enthaelt": d["enthaelt"], "weglassbar": d["weglassbar"],
                         **d["einstufung"]} for d in sorted(ls, key=lambda x: x["name"])]
                   for st, ls in gruppen.items()},
                  sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")
        return

    print(f"Konfiguration: {cfg['_datei'] or 'keine config.toml'}")
    for feld in ("ausschliessen", "meiden", "pruefen"):
        print(f"  {feld:14} {', '.join(ern.get(feld, [])) or '—'}")
    print(f"\n{len(gruppen.get('planbar', []))} von {len(kand)} Gerichten planbar\n")

    for stufe, titel in (("optional", "Nur auf Nachfrage (--mit-gemiedenen)"),
                         ("ausgeschlossen", "Ausgeschlossen"),
                         ("kein_gericht", "Kein Gericht (Getränk, Grundrezept)")):
        liste = sorted(gruppen.get(stufe, []), key=lambda d: d["name"])
        if not liste or (stufe == "kein_gericht" and not args.alles):
            continue
        print(f"{titel} ({len(liste)}):")
        for d in liste:
            q = "" if d["enthaelt_quelle"] == "abgeleitet" else " [Karte]"
            print(f"  {d['name']}  — {d['einstufung']['grund']}{q}")
        print()

    hinweise = sorted((d for d in gruppen.get("planbar", [])
                       if d["einstufung"]["hinweise"]), key=lambda d: d["name"])
    if hinweise:
        print(f"Planbar, mit Hinweis ({len(hinweise)}):")
        for d in hinweise:
            print(f"  {d['name']}  — {' · '.join(d['einstufung']['hinweise'])}")


def main() -> None:
    ap = argparse.ArgumentParser(description="Kochlog führen und auswerten")
    sub = ap.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("add", help="Kochereignis eintragen")
    a.add_argument("rezept")
    a.add_argument("--datum", help="YYYY-MM-DD, Vorgabe heute")
    a.add_argument("--portionen")
    a.add_argument("--bewertung", type=int, choices=range(1, 6))
    a.add_argument("--notiz")
    a.set_defaults(fn=cmd_add)

    f = sub.add_parser("faellig", help="lange nicht gekocht")
    f.add_argument("--tage", type=int, default=120)
    f.add_argument("--mit-buch", action="store_true", help="Kochbuchrezepte einbeziehen")
    f.add_argument("--mit-gemiedenen", "--mit-pilzen", dest="mit_gemiedenen",
                   action="store_true",
                   help="auch Gerichte mit gemiedenen, aber weglassbaren Zutaten")
    f.add_argument("--alles", action="store_true", help="auch Ausgeschlossenes/Getränke")
    f.add_argument("--json", action="store_true")
    f.set_defaults(fn=cmd_faellig)

    s = sub.add_parser("stats", help="Häufigkeiten")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_stats)

    k = sub.add_parser("kandidaten", help="kompletter Bestand")
    k.add_argument("--alles", action="store_true", help="auch Ausgeschlossenes/Getränke")
    k.add_argument("--mit-gemiedenen", "--mit-pilzen", dest="mit_gemiedenen",
                   action="store_true",
                   help="auch Gerichte mit gemiedenen, aber weglassbaren Zutaten")
    k.add_argument("--json", action="store_true")
    k.set_defaults(fn=cmd_kandidaten)

    x = sub.add_parser("ausschluesse", help="was warum nicht vorgeschlagen wird")
    x.add_argument("--alles", action="store_true", help="auch Getränke/Grundrezepte")
    x.add_argument("--json", action="store_true")
    x.set_defaults(fn=cmd_ausschluesse)

    l = sub.add_parser("luecken", help="fehlende Metadaten finden")
    l.add_argument("--json", action="store_true")
    l.set_defaults(fn=cmd_luecken)

    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
