"""Bewertung und Auswahl. Hält das heutige Verhalten fest."""

import pytest

import planer

SYN = {"reis": {"treffer": ["reis"], "alle": [], "nicht": [], "nicht_global": []},
       "mais": {"treffer": ["mais"], "alle": [], "nicht": [], "nicht_global": []}}


def bewerte(anker, angebote, **felder):
    d, = planer.bewerte([{"key": "g", "name": "Gericht", "anker": anker,
                          "tage_her": None, **felder}], SYN, angebote)
    return d


@pytest.mark.parametrize("tage, punkte", [
    (None, 6), (0, -15), (20, -15), (21, 0), (59, 0), (60, 5), (119, 5),
    (120, 10), (239, 10), (240, 14), (900, 14),
])
def test_rotationspunkte(tage, punkte):
    assert planer.rotationspunkte(tage)[0] == punkte


def test_score_setzt_sich_aus_drei_teilen_zusammen(angebot):
    d = bewerte(["Reis"], [angebot("Reis", discount_pct=20)],
                tage_her=130, bewertung_schnitt=5.0)
    assert (d["punkte_angebot"], d["punkte_rotation"], d["punkte_bewertung"]) == (10, 10, 6)
    assert d["score"] == 26


def test_rabattzuschlag_ist_gedeckelt(angebot):
    assert bewerte(["Reis"], [angebot("Reis", discount_pct=90)])["punkte_angebot"] == 14


def test_angebotspunkte_sind_gedeckelt(angebot):
    d = bewerte(["Reis", "Mais"] * 5, [angebot("Reis"), angebot("Mais")])
    assert d["punkte_angebot"] == 30


def test_heute_gewinnt_der_hoechste_rabatt(angebot):
    # Heutiges Verhalten, nicht der Zielzustand: siehe ADR 0001.
    teuer = angebot("Reis edel", discount_pct=20, base_price_eur=9.0)
    billig = angebot("Reis", base_price_eur=2.0, retailer="edeka")
    t, = bewerte(["Reis"], [billig, teuer])["treffer"]
    assert (t["produkt"], t["weitere"]) == ("Reis edel", 1)


@pytest.mark.xfail(reason="Fehler: PLANER.md verlangt die Mindestmenge, die Ausgabe enthält sie nicht")
def test_treffer_nennt_die_mindestmenge(angebot):
    t, = bewerte(["Reis"], [angebot("Reis", min_qty=3)])["treffer"]
    assert t["min_qty"] == 3


def test_nonfood_wird_vor_dem_abgleich_entfernt(angebot):
    assert planer.ist_nonfood(angebot("Whiskas Nassfutter mit Reis"))
    assert planer.ist_nonfood(angebot("Reis", category="Tiernahrung"))
    assert not planer.ist_nonfood(angebot("Reis"))
