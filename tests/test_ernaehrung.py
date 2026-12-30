"""Was drin ist und was wegfällt — siehe ADR 0008."""

import pytest

import ernaehrung
import kochlog


def cfg(**ern):
    return {"ernaehrung": {"ausschliessen": [], "meiden": [], "pruefen": [], **ern}}


def gericht(**felder):
    d = {"name": "Testgericht", "profil": "", **felder}
    kochlog.klassifiziere(d)
    return d


def stufe(d, **ern):
    return ernaehrung.einstufung(d, cfg(**ern))["stufe"]


def test_zutaten_bestimmen_den_inhalt():
    assert "pilze" in gericht(zutaten=["250 g Champignons"])["enthaelt"]


def test_name_zaehlt_nur_ohne_zutatenliste():
    assert "rind" in gericht(name="Rindergulasch")["enthaelt"]
    assert "rind" not in gericht(name="Rindergulasch", zutaten=["Linsen"])["enthaelt"]


@pytest.mark.parametrize("profil", ["ohne Champignons", "Champignons werden weggelassen"])
def test_verneinung(profil):
    assert "pilze" not in gericht(profil=profil)["enthaelt"]


def test_vegetarisches_profil_schlaegt_den_namen():
    assert gericht(name="Hackfleisch-Pfanne", profil="vegetarisch")["enthaelt"] == []


def test_optional_heisst_weglassbar():
    d = gericht(zutaten=["200 g Champignons (optional)"])
    assert d["enthaelt"] == d["weglassbar"] == ["pilze"]


def test_karte_ersetzt_die_ableitung():
    d = gericht(zutaten=["Champignons"], enthaelt_karte="keine")
    assert d["enthaelt"] == []


def test_ausschluss_wirkt_auf_unterarten():
    assert stufe(gericht(zutaten=["Schweinefilet"]), ausschliessen=["fleisch"]) == "ausgeschlossen"


def test_unklare_fleischsorte_gibt_nur_einen_hinweis():
    e = ernaehrung.einstufung({"enthaelt": ["fleisch"]}, cfg(ausschliessen=["schwein"]))
    assert e["stufe"] == "planbar"
    assert "prüfen" in e["hinweise"][0]


def test_gemiedenes_nur_wenn_weglassbar_und_auf_nachfrage():
    weglassbar = gericht(zutaten=["Champignons (optional)"])
    fest = gericht(zutaten=["Champignons"])
    meiden = cfg(meiden=["pilze"])
    assert stufe(fest, meiden=["pilze"]) == "ausgeschlossen"
    assert stufe(weglassbar, meiden=["pilze"]) == "optional"
    assert not ernaehrung.planbar(weglassbar, meiden)
    assert ernaehrung.planbar(weglassbar, meiden, mit_gemiedenen=True)
    assert ernaehrung.kurzhinweis(weglassbar, meiden) == "PILZE WEGLASSEN"


def test_pruefen_schliesst_nicht_aus():
    e = ernaehrung.einstufung({"enthaelt": ["nuesse"]}, cfg(pruefen=["nuesse"]))
    assert (e["stufe"], e["hinweise"]) == ("planbar", ["Nüsse prüfen"])
