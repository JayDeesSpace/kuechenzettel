"""Bestand und Historie, gelesen aus beispiel/rezepte — siehe ADR 0004."""

import argparse
import shutil

import pytest

import kochlog


def test_bestand_aus_allen_quellen():
    kand = kochlog.lies_kandidaten()
    quellen = {}
    for d in kand.values():
        quellen[d["quelle"]] = quellen.get(d["quelle"], 0) + 1
    assert quellen == {"karte": 3, "extern": 2, "idee": 4, "buch": 10}


def test_karte_liefert_anker_und_klasse():
    k = kochlog.lies_kandidaten()["sahnige-nudelpfanne"]
    assert k["klasse"] == "sehr schnell"
    assert k["anker"] == ["Nudeln", "Sahne", "Champignons", "Spinat", "Reibekäse"]
    assert k["weglassbar"] == ["pilze"]


def test_anker_json_gilt_fuer_gerichte_ohne_karte():
    assert kochlog.lies_kandidaten()["linsen-dal"]["anker"][0] == "Linsen"


def test_auswertung_nimmt_das_letzte_datum():
    log = [{"key": "x", "name": "X", "karte": None, "datum": d, "bewertung": b}
           for d, b in (("2026-01-01", "3/5"), ("2026-02-01", "5/5"))]
    x, = kochlog.auswerten(log, {})
    assert (x["zuletzt"], x["anzahl_gesamt"], x["bewertung_schnitt"]) == ("2026-02-01", 2, 4.0)


@pytest.fixture
def log(tmp_path, monkeypatch):
    """Kopie des Beispiel-Logs, damit cmd_add nicht ins Repo schreibt."""
    ziel = tmp_path / "kochlog.md"
    shutil.copy(kochlog.LOG, ziel)
    monkeypatch.setattr(kochlog, "LOG", ziel)
    return ziel


def eintrag(rezept, **felder):
    return argparse.Namespace(**{"rezept": rezept, "datum": "2026-12-01", "portionen": None,
                                 "bewertung": None, "notiz": None, **felder})


def test_add_haengt_nur_an_und_verlinkt_die_karte(log):
    vorher = log.read_text(encoding="utf-8")
    kochlog.cmd_add(eintrag("nudelpfanne", bewertung=4, notiz="a|b"))
    nachher = log.read_text(encoding="utf-8")
    assert nachher.startswith(vorher)
    assert nachher[len(vorher):] == (
        "| 2026-12-01 | [Sahnige Nudelpfanne](eigene/sahnige-nudelpfanne.md) |  | 4/5 | a/b |\n")


def test_add_raet_nicht_bei_mehreren_treffern(log):
    vorher = log.read_text(encoding="utf-8")
    with pytest.raises(SystemExit):
        kochlog.cmd_add(eintrag("suppe"))
    assert log.read_text(encoding="utf-8") == vorher
