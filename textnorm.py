"""
textnorm.py — Textnormalisierung und Musterregeln, gemeinsam für alle Module.

Zwei Dinge, die sonst in planer.py und der Rezeptklassifizierung doppelt stünden
und dann garantiert auseinanderlaufen:

  norm()       Vergleichsform eines Textes: klein, Umlaute ausgeschrieben,
               Bindestrich und Schrägstrich als Leerzeichen.
  regel_passt  Wendet eine Regel im Format von synonyme.json an:
               {"treffer": [...], "alle": [[[...], [...]]], "nicht": [...]}

Regelsemantik, für synonyme.json und kategorien.json identisch:
  treffer  Muster greifen an einer Wortgrenze ("mett" nicht in "Limette").
           Mit "*" davor als reiner Teilstring ("*kaese" in "Hüttenkäse").
  alle     UND-Regeln: aus jedem Slot muss ein Muster als Teilstring vorkommen.
  nicht    Vetos, Teilstring, gelten für beide Trefferwege.
"""

import re
import unicodedata

_MUSTER_CACHE: dict[tuple, "re.Pattern"] = {}


def norm(text: str) -> str:
    # Umlaute VOR der NFKD-Zerlegung ersetzen, sonst zerfällt "ä" in a + Diärese
    # und wird zu "a" statt "ae" — Vetos wie "butterkaese" greifen dann nie.
    t = (text or "").lower()
    t = (t.replace("ä", "ae").replace("ö", "oe").replace("ü", "ue")
          .replace("ß", "ss"))
    t = unicodedata.normalize("NFKD", t)
    t = "".join(c for c in t if not unicodedata.combining(c))
    # Bindestriche und Schrägstriche zu Leerzeichen. Sonst greift ein Muster nur
    # in genau der Schreibweise, in der es notiert wurde.
    t = re.sub(r"[-/–—]", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def roh(muster: str) -> str:
    """Das Muster ohne den Stern-Vorsatz — für reine Teilstringvergleiche."""
    return muster[1:] if muster.startswith("*") else muster


def kompiliere(treffer: list[str]) -> "re.Pattern | None":
    if not treffer:
        return None
    schluessel = tuple(treffer)
    if schluessel not in _MUSTER_CACHE:
        _MUSTER_CACHE[schluessel] = re.compile("|".join(
            re.escape(t[1:]) if t.startswith("*") else r"\b" + re.escape(t)
            for t in treffer))
    return _MUSTER_CACHE[schluessel]


def normiere_regel(regel: dict) -> dict:
    """Alle Muster einer Regel durch norm() schicken — Schreibweise egal."""
    r = dict(regel)
    r["treffer"] = [("*" + norm(t[1:])) if t.startswith("*") else norm(t)
                    for t in regel.get("treffer", [])]
    r["alle"] = [[[norm(m) for m in slot] for slot in kombi]
                 for kombi in regel.get("alle", [])]
    r["nicht"] = sorted({norm(n) for n in regel.get("nicht", [])})
    return r


def regel_passt(text_norm: str, regel: dict, extra_nicht: list[str] = ()) -> bool:
    """True, wenn die (bereits normierte) Regel auf den normierten Text passt."""
    muster = kompiliere(regel.get("treffer", []))
    treffer = bool(muster and muster.search(text_norm))
    if not treffer:
        treffer = any(all(any(m in text_norm for m in slot) for slot in kombi)
                      for kombi in regel.get("alle", []))
    if not treffer:
        return False
    if any(v in text_norm for v in regel.get("nicht", [])):
        return False
    if any(v in text_norm for v in extra_nicht):
        return False
    return True
