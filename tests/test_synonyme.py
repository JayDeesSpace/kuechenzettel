"""Passt ein Angebot zu einer Zutat? — siehe ADR 0002.

Die Beispiele stehen in synonyme_beispiele.json. Ein neuer Fehltreffer kommt
zuerst dorthin, dann wird synonyme.json angepasst (docs/ARBEITSWEISE.md).
"""

import json
from pathlib import Path

import pytest

import planer

BEISPIELE = json.loads(
    (Path(__file__).parent / "synonyme_beispiele.json").read_text(encoding="utf-8"))
SYN = planer.lade_synonyme()

FELDER = {"ja": (True, False), "nein": (False, False),
          "offen_ja": (True, True), "offen_nein": (False, True)}


def faelle():
    for anker, gruppen in BEISPIELE.items():
        if anker.startswith("_"):
            continue
        for feld, produkte in gruppen.items():
            soll, offen = FELDER[feld]
            marken = [pytest.mark.xfail(reason="bekannt, noch offen")] if offen else []
            for produkt in produkte:
                yield pytest.param(anker, produkt, soll, marks=marken,
                                   id=f"{anker}-{feld}-{produkt}")


@pytest.mark.parametrize("anker, produkt, soll", list(faelle()))
def test_beispiel(anker, produkt, soll, angebot):
    schluessel = planer.anker_schluessel(anker, SYN)
    assert schluessel, f"'{anker}' hat keinen Schlüssel in synonyme.json"
    a = angebot(produkt)
    trifft = not planer.ist_nonfood(a) and bool(planer.treffer_fuer(schluessel, SYN, [a]))
    assert trifft == soll


@pytest.mark.parametrize("anker, schluessel", [
    ("Käse", "kaese"),
    ("frische Eier", "eier"),
    ("Schweinehack", "schweinehack"),
    ("vegane Bratwurst", "fleischersatz"),
    ("Schmand", "creme fraiche"),
    ("Kochsahne", "sahne"),
    ("Kombu", None),
])
def test_anker_finden_ihren_schluessel(anker, schluessel):
    assert planer.anker_schluessel(anker, SYN) == schluessel


def test_hack_und_hackfleisch_sind_gleich():
    # "hack" ist eine bewusste Kopie, siehe PLANER.md. Beide gemeinsam pflegen.
    assert SYN["hack"] == SYN["hackfleisch"]


@pytest.mark.xfail(reason="Fehler: bei gleich langen Mustern entscheidet die Reihenfolge der Datei")
def test_reihenfolge_der_datei_ist_egal():
    umgekehrt = dict(reversed(list(SYN.items())))
    muster = {planer._roh(t) for regel in SYN.values() for t in regel["treffer"]}
    abweichend = [m for m in sorted(muster)
                  if planer.anker_schluessel(m, SYN) != planer.anker_schluessel(m, umgekehrt)]
    assert abweichend == []
