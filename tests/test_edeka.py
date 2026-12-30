"""Edeka-Angebote auf das gemeinsame Schema bringen — ohne Netz."""

import pytest

import edeka


def roh(**felder):
    return {"id": 1, "title": "Rispentomaten", "price": {"value": 1.11},
            "descriptions": ["Kl. I, 500 g, (1 kg = 2,22)"], **felder}


def test_grundpreis_von_edeka_hat_vorrang():
    a = edeka.to_record(roh())
    assert (a["base_price_eur"], a["base_unit"]) == (2.22, "kg")


def test_grundpreis_aus_der_packung():
    a = edeka.to_record(roh(descriptions=["2 x 250 g Packung"]))
    assert (a["base_price_eur"], a["base_unit"]) == (2.22, "kg")


def test_ohne_preis_kein_angebot():
    assert edeka.to_record(roh(price={})) is None


def test_ohne_rabattdaten_bleibt_der_rabatt_leer():
    assert edeka.to_record(roh())["discount_pct"] is None


@pytest.mark.parametrize("titel, name, tage", [
    ("Donnerstag bis Samstag: Lachs", "Lachs", ["Do", "Fr", "Sa"]),
    ("Nur am Samstag: Brot", "Brot", ["Sa"]),
    ("Freitags-Angebot: Eier", "Eier", ["Fr"]),
    ("Butter", "Butter", None),
])
def test_wochentage_aus_dem_titel(titel, name, tage):
    assert edeka.split_availability(titel) == (name, tage)


class Antwort:
    ok = True

    def __init__(self, daten):
        self._daten = daten

    def json(self):
        return self._daten


@pytest.fixture
def token_antwort(monkeypatch):
    def setzen(daten):
        gesendet = {}

        def post(_url, **kw):
            gesendet.update(kw)
            return Antwort(daten)
        monkeypatch.setattr(edeka, "CLIENT_ID", "test-client")
        monkeypatch.setattr(edeka, "CLIENT_SECRET", "test-wert")
        monkeypatch.setattr(edeka, "_token_cache", {"token": None, "expires": 0.0})
        monkeypatch.setattr(edeka.requests, "post", post)
        return gesendet
    return setzen


def test_anmeldung_nur_als_app(token_antwort):
    # ADR 0006: nie mit Kontodaten.
    gesendet = token_antwort({"access_token": "abc", "expires_in": 3600})
    assert edeka.get_bearer() == "abc"
    assert gesendet["data"] == {"grant_type": "client_credentials"}


@pytest.mark.xfail(reason="Fehler: die ganze Token-Antwort landet in der Meldung")
def test_ungueltige_antwort_verraet_kein_token(token_antwort):
    token_antwort({"access_token": "geheimes-token", "expires_in": 0})
    with pytest.raises(SystemExit) as fehler:
        edeka.get_bearer()
    assert "geheimes-token" not in str(fehler.value)
