"""Gemeinsame Testumgebung.

Die Module lesen config.toml, .env und den Rezeptordner schon beim Import.
Deshalb wird hier zuerst alles auf neutrale Werte gestellt, damit ein Lauf auf
jedem Rechner dasselbe ergibt und nie eigene Daten anfasst.
"""

import os
import socket
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent

os.environ["REZEPTE_DIR"] = str(REPO / "beispiel" / "rezepte")
os.environ.pop("EDEKA_GLN", None)
os.environ.pop("PICNIC_WEG", None)

import konfig  # noqa: E402

konfig.DATEI = REPO / "tests" / "keine-config.toml"   # gibt es absichtlich nicht
konfig.lade(neu=True)


@pytest.fixture(autouse=True)
def kein_netz(monkeypatch):
    """Kein Test darf nach draußen — siehe ADR 0005."""
    def gesperrt(*_a, **_k):
        raise AssertionError("Test wollte ins Netz")
    monkeypatch.setattr(socket.socket, "connect", gesperrt)
    monkeypatch.setattr(socket, "getaddrinfo", gesperrt)


@pytest.fixture
def angebot():
    """Baut ein Angebot im gemeinsamen Schema, wie es im Snapshot steht."""
    from textnorm import norm

    def bauen(name, **felder):
        a = {"retailer": "picnic", "name": name, "price_eur": 2.0,
             "effective_price_eur": 2.0, "min_qty": 1, "base_price_eur": 4.0,
             "list_base_price_eur": 4.0, "base_unit": "kg", "discount_pct": None}
        a.update(felder)
        a["_norm"] = norm(name)
        return a
    return bauen
