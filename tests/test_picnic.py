"""Aktionstexte und Preise — siehe ADR 0001 und 0007."""

import pytest

from picnic_adapter import erkenne_einheit, normalisiere, normalisiere_alle, warnungen
from picnic_aktionen import parse_deal, unit_qty


@pytest.mark.parametrize("label, preis, erwartet", [
    ("2+1 gratis", 300, (200, 3, "mengenrabatt")),
    ("3 für 6,66EUR", 299, (222, 3, "mengenrabatt")),
    ("2 fuer 4.99€", 299, (250, 2, "mengenrabatt")),
    ("2 = 1EUR Rabatt", 250, (200, 2, "mengenrabatt")),
    ("5 = 20% Rabatt", 100, (80, 5, "mengenrabatt")),
    ("-50% auf 2. Artikel", 200, (150, 2, "mengenrabatt")),
    ("20% Rabatt", 200, (200, 1, "direkt")),
    ("jetzt 2.79EUR", 279, (279, 1, "direkt")),
    (None, 200, (200, 1, "unbekannt")),
])
def test_parse_deal(label, preis, erwartet):
    assert parse_deal(label, preis) == erwartet


@pytest.mark.parametrize("text, menge, einheit", [
    ("500 g", 0.5, "kg"),
    ("6 x 33 cl", 1.98, "l"),
    ("1,5 l", 1.5, "l"),
    ("250 gram", 0.25, "kg"),
])
def test_unit_qty(text, menge, einheit):
    m, e = unit_qty(text)
    assert (round(m, 6), e) == (menge, einheit)


@pytest.mark.parametrize("text", ["8 Stück", "", None])
def test_unit_qty_ohne_gewicht(text):
    assert unit_qty(text) == (None, None)


def artikel(**felder):
    return {"name": "Riegel", "price": 1.39, "unit": "40 g",
            "base_price": 34.75, "base_unit": "kg", **felder}


def test_doppelpackung_ist_keine_mengenaktion():
    a = normalisiere(artikel(unit="2 x 70 g", label="20% Rabatt"), "euro")
    assert a["min_qty"] == 1


def test_grundpreis_folgt_dem_effektiven_preis():
    a = normalisiere(artikel(label="2 für 1,99€"), "euro")
    assert (a["price_eur"], a["effective_price_eur"], a["min_qty"]) == (1.39, 1.0, 2)
    assert a["list_base_price_eur"] == 34.75
    assert a["base_price_eur"] == 25.0


def test_mengenaktion_traegt_heute_keinen_rabatt():
    # Heutiges Verhalten. Dadurch zählt sie im Planer wie ein Angebot ohne Rabatt.
    assert normalisiere(artikel(label="2 für 1,99€"), "euro")["discount_pct"] is None


def test_preiseinheit_wird_gemessen():
    assert erkenne_einheit([2.79, 1.0])[0] == "euro"
    assert erkenne_einheit([279, 199, 99])[0] == "cent"
    assert erkenne_einheit([30, 30])[0] == "unklar"


def test_unklare_preiseinheit_bricht_ab():
    with pytest.raises(ValueError, match="Preiseinheit"):
        normalisiere_alle([artikel(price=30)])


def test_unbekannte_mengenaktion_wird_gemeldet():
    a = normalisiere(artikel(label="3x kaufen"), "euro")
    assert a["min_qty"] == 1
    assert "sehen nach Mengenaktion aus" in warnungen([a])[0]


def test_normaler_rabatt_wird_nicht_gemeldet():
    assert warnungen([normalisiere(artikel(label="20% Rabatt"), "euro")]) == []
