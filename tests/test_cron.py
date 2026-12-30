"""Abruf und Meldungen — siehe ADR 0003 und 0005. Alles ohne echten Abruf."""

import json
import subprocess

import pytest

import angebote
import angebote_cron as cron


def liste(haendler, anzahl):
    return [{"retailer": haendler, "name": f"{haendler} {i}"} for i in range(anzahl)]


@pytest.fixture
def lauf(tmp_path, monkeypatch):
    """Startet cron.main() mit vorgegebener Antwort von angebote.py."""
    meldungen, aufrufe = [], []
    monkeypatch.setattr(cron, "HERE", tmp_path)
    monkeypatch.setattr(cron, "SNAPSHOT", tmp_path / "snapshot.json")
    monkeypatch.setattr(cron, "STATE", tmp_path / "cron_state.json")
    monkeypatch.setattr(cron, "benachrichtige",
                        lambda titel, *_a, **_k: meldungen.append(titel) or [])
    monkeypatch.setattr("sys.argv", ["angebote_cron.py"])

    def starten(records, code=0, stderr=""):
        meldungen.clear()
        aufrufe.clear()

        def run(cmd, **_kw):
            aufrufe.append(cmd)
            return subprocess.CompletedProcess(cmd, code, json.dumps(records), stderr)
        monkeypatch.setattr(cron.subprocess, "run", run)
        try:
            cron.main()
            exit_code = 0
        except SystemExit as e:
            exit_code = e.code
        return exit_code, list(meldungen), len(aufrufe)

    def snapshot():
        zaehler = {}
        for r in json.loads((tmp_path / "snapshot.json").read_text(encoding="utf-8")):
            zaehler[r["retailer"]] = zaehler.get(r["retailer"], 0) + 1
        return zaehler
    starten.snapshot = snapshot
    return starten


ALLES = liste("picnic", 100) + liste("edeka", 40)


def test_normaler_lauf_meldet_nichts(lauf):
    assert lauf(ALLES) == (0, [], 1)
    assert lauf.snapshot() == {"picnic": 100, "edeka": 40}


def test_mengeneinbruch_wird_gemeldet(lauf):
    lauf(ALLES)
    _, meldungen, _ = lauf(liste("picnic", 74) + liste("edeka", 40))
    assert meldungen == ["Angebote: auffaellig wenige Treffer"]


def test_kleiner_rueckgang_ist_normal(lauf):
    lauf(ALLES)
    assert lauf(liste("picnic", 75) + liste("edeka", 40))[1] == []


def test_ausfall_behaelt_die_letzten_guten_daten(lauf):
    lauf(ALLES)
    code, meldungen, _ = lauf(liste("edeka", 41), code=3, stderr="# picnic: Timeout")
    assert code == 3
    assert meldungen == ["Angebote: ein Händler nicht erreichbar"]
    assert lauf.snapshot() == {"picnic": 100, "edeka": 41}


def test_login_noetig_wird_einmal_gemeldet_und_nie_wiederholt(lauf):
    lauf(ALLES)
    erster = lauf(liste("edeka", 40), code=2, stderr="# picnic-neu: LOGIN")
    zweiter = lauf(liste("edeka", 40), code=2, stderr="# picnic-neu: LOGIN")
    assert erster == (2, ["Angebote: Picnic-Login nötig"], 1)
    assert zweiter == (2, [], 1)


def test_hinweise_gehen_in_die_meldung(lauf):
    _, meldungen, _ = lauf(ALLES, stderr="HINWEIS picnic: 3 von 47 Aktionsgruppen fehlen")
    assert meldungen == ["Angebote: Abruf mit Einschränkungen"]


@pytest.mark.parametrize("text", [
    "Kein Token gefunden. Zuerst einmalig:  picnic.py login",
    "Token ggf. abgelaufen -> 'picnic.py login' erneut ausführen.",
    "EOFError: EOF when reading a line",
])
def test_fehlender_login_wird_erkannt(text):
    assert angebote.braucht_login(text)


def test_timeout_ist_kein_login():
    assert not angebote.braucht_login("ReadTimeout: HTTPSConnectionPool")


def test_abruf_holt_immer_die_aktionsgruppen():
    assert "--groups" in angebote.PICNIC_ARGS


def test_ohne_rueckfallskript_genau_ein_versuch(monkeypatch, tmp_path):
    aufrufe = []
    monkeypatch.setattr(angebote, "PICNIC", tmp_path / "gibt-es-nicht.py")
    monkeypatch.setattr(angebote, "PICNIC_WEG", "auto")

    def run(cmd, **_kw):
        aufrufe.append(cmd)
        return subprocess.CompletedProcess(cmd, 1, "", "Kein Token gefunden.")
    monkeypatch.setattr(angebote.subprocess, "run", run)
    recs, fehler = angebote.fetch_picnic()
    assert recs == [] and "LOGIN" in fehler
    assert len(aufrufe) == 1
