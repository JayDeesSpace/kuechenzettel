import pytest

from textnorm import norm, normiere_regel, regel_passt


@pytest.mark.parametrize("roh, erwartet", [
    ("Käse", "kaese"),
    ("Weißkohl", "weisskohl"),
    ("Crème fraîche", "creme fraiche"),
    ("Hot-Dog-Brötchen", "hot dog broetchen"),
    ("Hähnchen/Pute", "haehnchen pute"),
    ("  viel   Platz ", "viel platz"),
    ("", ""),
    (None, ""),
])
def test_norm(roh, erwartet):
    assert norm(roh) == erwartet


def test_norm_laesst_punkte_stehen():
    # Heutiges Verhalten: ein Veto "dr oetker" greift deshalb nie.
    assert norm("Dr. Oetker") == "dr. oetker"


def passt(text, **regel):
    return regel_passt(norm(text), normiere_regel(regel))


def test_muster_greift_nur_an_der_wortgrenze():
    assert passt("Mett grob", treffer=["mett"])
    assert not passt("Limette", treffer=["mett"])


def test_stern_sucht_auch_am_wortende():
    assert not passt("Hüttenkäse", treffer=["kaese"])
    assert passt("Hüttenkäse", treffer=["*kaese"])


def test_und_regel_braucht_jeden_slot():
    regel = {"alle": [[["vegan", "veget"], ["bratwurst", "hack"]]]}
    assert passt("Vegane Bratwurst", **regel)
    assert not passt("Vegane Schokolade", **regel)
    assert not passt("Bratwurst", **regel)


def test_veto_schlaegt_beide_trefferwege():
    assert not passt("Butterkäse", treffer=["butter"], nicht=["Butterkäse"])
    assert not passt("Vegane Hack-Buns", alle=[[["vegan"], ["hack"]]], nicht=["buns"])
