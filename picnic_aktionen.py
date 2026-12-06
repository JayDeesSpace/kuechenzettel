#!/usr/bin/env python3
"""
picnic_aktionen.py — Picnic-Aktionstexte und Mengenangaben auswerten.

Hier steht die eine Stelle, die einen Aktionstext ("2+1 gratis", "3 fuer
6,66EUR", "5 = 20% Rabatt") in einen effektiven Stueckpreis und die dafuer
noetige Mindestmenge aufloest — plus die Ableitung des Grundpreises aus einer
Packungsangabe ("500 g", "6 x 33 cl").

Warum eigenes Modul: Jeder Picnic-Abrufweg muss Aktionstexte IDENTISCH
auswerten — picnic_adapter.py für picnic.py ebenso wie ein optionaler
Rückfallweg. Zwei Kopien der Logik würden garantiert auseinanderlaufen.

min_qty kommt ausschliesslich aus dem Aktionstext. Eine Packungsmenge wie
"2 x 70 g" ist eine Doppelpackung, keine Mengenaktion; daraus abgeleitet
wuerde sie den Preisvergleich still verfaelschen.

Neues Aktionsformat? In parse_deal ergaenzen, Reihenfolge der Muster beachten
(die Prozentvariante muss vor der Eurovariante stehen), und
ANGEBOTE.md um eine Zeile in der Formattabelle erweitern.
"""

import re

def parse_deal(label: str | None, price_c: int) -> tuple[int, int, str]:
    """-> (effektiver Stueckpreis in Cent, noetige Mindestmenge, Aktionstyp).

    Bei unbekanntem oder einfachem Label bleibt der Stueckpreis unveraendert.
    """
    if not label:
        return price_c, 1, "unbekannt"

    lab = label.replace("\u20ac", "EUR").strip()

    # "2+1 gratis" / "3+1 gratis"  -> zahle N, bekomme N+M
    m = re.match(r"^(\d+)\s*\+\s*(\d+)\s+gratis", lab, re.I)
    if m:
        pay, free = int(m.group(1)), int(m.group(2))
        total = pay + free
        return round(price_c * pay / total), total, "mengenrabatt"

    # "2 fuer 4.99EUR" / "3 für 2,22 EUR"
    m = re.match(r"^(\d+)\s*f(?:ue|ü)r\s*([\d.,]+)\s*EUR", lab, re.I)
    if m:
        qty = int(m.group(1))
        total_eur = float(m.group(2).replace(",", "."))
        return round(total_eur * 100 / qty), qty, "mengenrabatt"

    # "5 = 20% Rabatt"  -> ab 5 Stueck 20% auf jedes einzelne Stueck.
    # Muss VOR der EUR-Variante stehen, sonst wird "20" als Eurobetrag gelesen.
    m = re.match(r"^(\d+)\s*=\s*(\d+)\s*%\s*Rabatt", lab, re.I)
    if m:
        qty, pct = int(m.group(1)), int(m.group(2))
        return round(price_c * (1 - pct / 100)), qty, "mengenrabatt"

    # "2 = 1EUR Rabatt"  -> bei 2 Stueck insgesamt 1 EUR runter
    m = re.match(r"^(\d+)\s*=\s*([\d.,]+)\s*EUR\s+Rabatt", lab, re.I)
    if m:
        qty = int(m.group(1))
        off_c = float(m.group(2).replace(",", ".")) * 100
        return round((price_c * qty - off_c) / qty), qty, "mengenrabatt"

    # "-50% auf 2. Artikel"
    m = re.match(r"^-(\d+)%\s*auf\s*(\d+)\.\s*Artikel", lab, re.I)
    if m:
        pct, nth = int(m.group(1)), int(m.group(2))
        total = price_c * (nth - 1) + price_c * (1 - pct / 100)
        return round(total / nth), nth, "mengenrabatt"

    # "20% Rabatt" / "jetzt 2.79EUR" / "5EUR Rabatt" -> Preis gilt ab 1 Stueck
    return price_c, 1, "direkt"


# "500 gram", "1 kg", "6 x 33 cl", "250 g", "1,5 l"
UNIT_RE = re.compile(
    r"(?:(?P<mult>\d+)\s*[x\u00d7]\s*)?(?P<amount>\d+(?:[.,]\d+)?)\s*(?P<unit>kg|g|gram|l|ml|cl)\b",
    re.I,
)
TO_BASE = {
    "kg": ("kg", 1.0), "g": ("kg", 0.001), "gram": ("kg", 0.001),
    "l": ("l", 1.0), "ml": ("l", 0.001), "cl": ("l", 0.01),
}


def unit_qty(unit_quantity: str | None):
    """-> (Menge in kg bzw. l, Basiseinheit) oder (None, None)."""
    if not unit_quantity:
        return None, None
    m = UNIT_RE.search(unit_quantity)
    if not m:
        return None, None
    amount = float(m.group("amount").replace(",", "."))
    if m.group("mult"):
        amount *= int(m.group("mult"))
    base_unit, factor = TO_BASE[m.group("unit").lower()]
    qty = amount * factor
    return (qty, base_unit) if qty > 0 else (None, None)
