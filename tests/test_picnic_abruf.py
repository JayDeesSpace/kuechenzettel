"""Token und Geräte-ID in picnic.py. Die Bibliothek ist hier nachgebaut:
Sie ist in der Testumgebung nicht installiert, und kein Test darf ins Netz."""

import importlib
import json
import stat
import sys
import types

import pytest


class FalschePicnicAPI:
    """Verhält sich bei Token und Geräte-ID wie python-picnic-api2 ab 2.0.3."""
    erzeugt = []
    neues_token = None
    fehler = None

    def __init__(self, country_code="NL", auth_token=None, device_id=None):
        self.device_id = device_id or f"NEU{len(self.erzeugt)}"
        self.session = types.SimpleNamespace(auth_token=auth_token)
        self.erzeugt.append(self)

    device_id = None

    def _get(self, _pfad, add_picnic_headers=False):
        if self.fehler:
            raise self.fehler
        self.session.auth_token = self.neues_token or self.session.auth_token
        return {}

    def login(self, _name, _passwort):
        self.session.auth_token = "token-nach-login"


def lade_picnic(monkeypatch, api):
    paket = types.ModuleType("python_picnic_api2")
    paket.PicnicAPI = api
    modelle = types.ModuleType("python_picnic_api2.models")
    modelle.pml = types.SimpleNamespace(walk=lambda _seite: [], strip_colors=str)
    monkeypatch.setitem(sys.modules, "python_picnic_api2", paket)
    monkeypatch.setitem(sys.modules, "python_picnic_api2.models", modelle)
    monkeypatch.delitem(sys.modules, "picnic", raising=False)
    return importlib.import_module("picnic")


@pytest.fixture
def picnic(monkeypatch, tmp_path):
    api = type("PicnicAPI", (FalschePicnicAPI,), {"erzeugt": []})
    modul = lade_picnic(monkeypatch, api)
    monkeypatch.setattr(modul, "TOKEN_FILE", tmp_path / "picnic" / "token.json")
    yield modul
    sys.modules.pop("picnic", None)


def ablage(picnic, **felder):
    picnic.TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    picnic.TOKEN_FILE.write_text(json.dumps(felder))


def gespeichert(picnic):
    return json.loads(picnic.TOKEN_FILE.read_text())


def test_abruf_benutzt_die_gespeicherte_geraete_id(picnic):
    ablage(picnic, auth_token="t", country_code="DE", device_id="ABC")
    picnic.cmd_fetch(None, None, False)
    assert picnic.PicnicAPI.erzeugt[0].device_id == "ABC"


def test_alte_ablage_ohne_id_bekommt_genau_eine(picnic):
    ablage(picnic, auth_token="t", country_code="DE")
    picnic.cmd_fetch(None, None, False)
    picnic.cmd_fetch(None, None, False)
    erster, zweiter = picnic.PicnicAPI.erzeugt
    assert erster.device_id == zweiter.device_id
    assert gespeichert(picnic) == {"auth_token": "t", "country_code": "DE",
                                   "device_id": erster.device_id}


def test_neue_id_bleibt_auch_nach_fehlgeschlagenem_abruf(picnic):
    ablage(picnic, auth_token="t", country_code="DE")
    picnic.PicnicAPI.fehler = ValueError("HTTP 403")
    with pytest.raises(SystemExit):
        picnic.cmd_fetch(None, None, False)
    assert gespeichert(picnic)["device_id"] == picnic.PicnicAPI.erzeugt[0].device_id


def test_erneuertes_token_behaelt_die_id(picnic):
    ablage(picnic, auth_token="alt", country_code="DE", device_id="ABC")
    picnic.PicnicAPI.neues_token = "neu"
    picnic.cmd_fetch(None, None, False)
    assert gespeichert(picnic) == {"auth_token": "neu", "country_code": "DE",
                                   "device_id": "ABC"}


@pytest.mark.parametrize("vorher, erwartet", [
    ('{"auth_token": "alt", "device_id": "ABC"}', "ABC"),
    (None, "NEU0"),
    ("kaputt", "NEU0"),
])
def test_login_behaelt_eine_vorhandene_id(picnic, monkeypatch, vorher, erwartet):
    if vorher:
        picnic.TOKEN_FILE.parent.mkdir(parents=True)
        picnic.TOKEN_FILE.write_text(vorher)
    monkeypatch.setattr("builtins.input", lambda _frage: "name")
    monkeypatch.setattr(picnic, "getpass", lambda _frage: "passwort")
    picnic.cmd_login("de")
    assert gespeichert(picnic) == {"auth_token": "token-nach-login",
                                   "country_code": "DE", "device_id": erwartet}
    assert stat.S_IMODE(picnic.TOKEN_FILE.stat().st_mode) == 0o600


def test_zu_alte_bibliothek_wird_verstaendlich_gemeldet(monkeypatch):
    with pytest.raises(SystemExit) as fehler:
        lade_picnic(monkeypatch, type("PicnicAPI", (), {}))
    assert "requirements-picnic.txt" in str(fehler.value)


def test_veraltete_bibliothek_gilt_nicht_als_fehlender_login(monkeypatch):
    import angebote
    with pytest.raises(SystemExit) as fehler:
        lade_picnic(monkeypatch, type("PicnicAPI", (), {}))
    assert not angebote.braucht_login(str(fehler.value))
