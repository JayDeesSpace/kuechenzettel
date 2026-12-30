#!/usr/bin/env python3
"""
Picnic-Angebote ("Alle Aktionen") lokal abrufen.

Basis: python-picnic-api2 (Version in requirements-picnic.txt) — dieselbe
Bibliothek, die Home Assistant Core benutzt. Damit erben wir deren Session-,
Login-, 2FA- und Header-Pflege statt sie zu duplizieren.

Ergänzt wird nur, was der Bibliothek fehlt: der Abruf der Aktionsseite
    GET /pages/promo-page-root
(und je Aktionsgruppe /pages/promo-group-deep-dive) und das Parsen des
PML-/Fusion-Baums zu flachen Angebotsdatensätzen.

Auth-Modell:
  - `login`: interaktiv (Benutzer/Passwort/OTP), speichert NUR Auth-Token
    und Geräte-ID, nie die Zugangsdaten.
  - `fetch`: unbeaufsichtigt mit gespeichertem Token.
  - Die Geräte-ID ist eine Zufallszahl der Bibliothek. Ohne sie zu speichern,
    wäre jeder Abruf für Picnic ein neues Gerät.

Ablage: ~/.config/picnic/token.json, 0600 — bewusst ausserhalb des Projekt-
ordners, damit es weder in ein Repo noch in einen synchronisierten Ordner gerät.

Die Bibliothek braucht ein eigenes Python-Environment, wenn sie nicht im
System-Python installiert werden soll; dessen Interpreter steht dann in
config.toml unter [picnic] python. Aufruf von Hand:
    <python> picnic.py login
    <python> picnic.py fetch --groups

Die Ausgabe ist ein eigenes Schema; picnic_adapter.py bringt sie auf das
gemeinsame Format der übrigen Skripte.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import stat
import sys
from datetime import datetime
from getpass import getpass
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

try:
    from python_picnic_api2 import PicnicAPI
    from python_picnic_api2.models import pml
except ModuleNotFoundError:
    sys.exit(
        "python-picnic-api2 fehlt. Einrichten, z. B. in einem eigenen venv:\n"
        "  python3 -m venv ~/.venvs/picnic\n"
        "  ~/.venvs/picnic/bin/pip install -r requirements-picnic.txt\n"
        "und den Interpreter in config.toml unter [picnic] python eintragen."
    )
if not hasattr(PicnicAPI, "device_id"):
    sys.exit(
        "python-picnic-api2 ist zu alt, nötig ist mindestens 2.0.3. In der "
        "Umgebung aus config.toml [picnic] python aktualisieren:\n"
        f"  {sys.executable} -m pip install -r requirements-picnic.txt"
    )

PROMO_PAGE = "promo-page-root"          # DE-Aktionsseite ("Alle Aktionen")
GROUP_PAGE = "promo-group-deep-dive"    # Detailseite je Aktionsgruppe
GROUP_ID_RE = re.compile(r"promo_group_id=([0-9a-f-]{36})", re.I)
TOKEN_FILE = Path.home() / ".config" / "picnic" / "token.json"


# ------------------------------------------------------------------ Token-Ablage

def save_token(token: str, country: str, device_id: str) -> None:
    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    TOKEN_FILE.write_text(json.dumps({"auth_token": token, "country_code": country,
                                      "device_id": device_id}))
    os.chmod(TOKEN_FILE, stat.S_IRUSR | stat.S_IWUSR)  # 0600


def load_token() -> tuple[str, str, str | None]:
    if not TOKEN_FILE.exists():
        sys.exit("Kein Token gefunden. Zuerst einmalig:  picnic.py login")
    blob = json.loads(TOKEN_FILE.read_text())
    return blob["auth_token"], blob.get("country_code", "DE"), blob.get("device_id")


def bekannte_geraete_id() -> str | None:
    """Fürs erneute Anmelden: dasselbe Gerät bleiben, auch wenn das Token weg ist."""
    try:
        return json.loads(TOKEN_FILE.read_text()).get("device_id")
    except (OSError, ValueError, AttributeError):
        return None


def bibliothek() -> str:
    try:
        return f"python-picnic-api2=={version('python-picnic-api2')}"
    except PackageNotFoundError:
        return "python-picnic-api2"


# -------------------------------------------------------------------- PML-Parsing
# Struktur je Angebotskachel (verifiziert gegen mcp-picnic):
#   tile.content.sellingUnit              -> id, name, display_price, unit_quantity
#   tile.analytics.contexts[].data        -> promotion_id, price, promotion_label,
#                                            strikethrough_price
# Der Baum variiert laut Upstream je Land und A/B-Test, daher wird er vollständig
# durchlaufen und nie auf feste Pfade gematcht.

# Grundpreis-Ableitung aus der Mengenangabe ("500 g", "2 x 1,5 l", "1 kg").
_UNIT_RE = re.compile(
    r"(?:(?P<mult>\d+)\s*[x×]\s*)?(?P<amount>\d+(?:[.,]\d+)?)\s*(?P<unit>kg|g|gramm?|l|ml|cl)\b",
    re.I,
)
_TO_BASE = {
    "kg": ("kg", 1.0), "g": ("kg", 0.001), "gram": ("kg", 0.001), "gramm": ("kg", 0.001),
    "l": ("l", 1.0), "ml": ("l", 0.001), "cl": ("l", 0.01),
}


def _base_price(price_cents: float, unit_quantity: str | None):
    """Grundpreis in EUR je kg bzw. l. (None, None) wenn nicht ableitbar."""
    if not unit_quantity:
        return None, None
    m = _UNIT_RE.search(unit_quantity)
    if not m:
        return None, None
    amount = float(m.group("amount").replace(",", "."))
    if m.group("mult"):
        amount *= int(m.group("mult"))
    base_unit, factor = _TO_BASE[m.group("unit").lower()]
    qty = amount * factor
    if qty <= 0:
        return None, None
    return round(price_cents / 100 / qty, 2), base_unit


def _promotion_context(tile: dict) -> dict | None:
    contexts = (tile.get("analytics") or {}).get("contexts")
    if not isinstance(contexts, list):
        return None
    for ctx in contexts:
        if isinstance(ctx, dict):
            data = ctx.get("data")
            if isinstance(data, dict) and isinstance(data.get("promotion_id"), str):
                return data
    return None


def _to_promotion(tile: dict) -> dict | None:
    content = tile.get("content")
    unit = content.get("sellingUnit") if isinstance(content, dict) else None
    promo = _promotion_context(tile)
    if not isinstance(unit, dict) or not promo:
        return None
    if not isinstance(unit.get("id"), str) or not isinstance(unit.get("name"), str):
        return None

    price = promo.get("price")
    if not isinstance(price, (int, float)):
        price = unit.get("display_price")
    if not isinstance(price, (int, float)):
        return None

    out = {
        "product_id": unit["id"],
        "promotion_id": promo["promotion_id"],
        "name": unit["name"],
        "price": round(price / 100, 2),  # Picnic liefert Cent
    }
    unit_q = unit.get("unit_quantity")
    if isinstance(unit_q, str):
        out["unit"] = unit_q
        bp, bu = _base_price(price, unit_q)
        if bp is not None:
            out["base_price"] = bp
            out["base_unit"] = bu
    label = promo.get("promotion_label")
    if isinstance(label, str):
        out["label"] = pml.strip_colors(label)  # Farbcodes aus dem PML-Markdown
    strike = promo.get("strikethrough_price")
    if isinstance(strike, (int, float)) and promo.get("show_strikethrough_price") is not False:
        out["original_price"] = round(strike / 100, 2)
        if strike:
            out["discount_pct"] = round((1 - price / strike) * 100)
    return out


def extract_promotions(page) -> list[dict]:
    """Nutzt pml.walk() der Bibliothek — deckt auch in Listen verschachtelte Dicts ab."""
    found, seen = [], set()
    for node in pml.walk(page):
        promo = _to_promotion(node)
        if not promo:
            continue
        key = (promo["product_id"], promo["promotion_id"])
        if key not in seen:
            seen.add(key)
            found.append(promo)
    return found


# --------------------------------------------------------------------- Kommandos

def cmd_login(country: str) -> None:
    print("Zugangsdaten werden nur lokal verwendet und NICHT gespeichert.")
    username = input("Picnic E-Mail: ").strip()
    password = getpass("Picnic Passwort: ")

    # PicnicAPI löst bei 2FA-Pflicht Picnic2FARequired aus; die Session hält
    # bereits das Zwischentoken, deshalb wird dasselbe Objekt weiterbenutzt.
    api = PicnicAPI(country_code=country.upper(), device_id=bekannte_geraete_id())
    try:
        api.login(username, password)
    except Exception as exc:
        if type(exc).__name__ != "Picnic2FARequired":
            raise
        print("Zwei-Faktor-Authentifizierung erforderlich.")
        channel = (input("Kanal [SMS/EMAIL], Enter = SMS: ").strip() or "SMS").upper()
        api.generate_2fa_code(channel)
        api.verify_2fa_code(input("Code eingeben: ").strip())
    finally:
        del password

    token = api.session.auth_token
    if not token:
        sys.exit("Login fehlgeschlagen: kein Auth-Token erhalten.")
    save_token(token, country.upper(), api.device_id)
    print(f"OK — Token gespeichert in {TOKEN_FILE} (0600).")


def find_group_ids(page) -> list[str]:
    """Aktionsgruppen-IDs aus Deeplinks im Layoutbaum ziehen."""
    return sorted(set(GROUP_ID_RE.findall(json.dumps(page))))


def cmd_fetch(out_path: str | None, raw_path: str | None, groups: bool) -> None:
    token, country, device_id = load_token()
    api = PicnicAPI(auth_token=token, country_code=country, device_id=device_id)
    if not device_id:
        # Vor dem ersten Abruf sichern: scheitert er, soll der nächste Lauf
        # trotzdem mit derselben ID kommen.
        save_token(token, country, api.device_id)

    # add_picnic_headers=True setzt x-picnic-agent/-did; ohne sie antworten
    # die /pages/*-Endpunkte nicht.
    try:
        page = api._get(f"/pages/{PROMO_PAGE}", add_picnic_headers=True)
    except Exception as exc:
        sys.exit(f"Abruf fehlgeschlagen ({type(exc).__name__}): {exc}\n"
                 "Token ggf. abgelaufen -> 'picnic.py login' erneut ausführen.")

    if isinstance(page, dict) and page.get("error"):
        sys.exit(f"Picnic-Fehler: {json.dumps(page['error'], ensure_ascii=False)}")

    fresh = api.session.auth_token
    if fresh and fresh != token:
        save_token(fresh, country, api.device_id)  # Token rotiert im Betrieb -> mitziehen

    promos = extract_promotions(page)
    by_key = {(p["product_id"], p["promotion_id"]): p for p in promos}
    group_stats = None

    if groups:
        gids = find_group_ids(page)
        ok = 0
        for gid in gids:
            try:
                sub = api._get(f"/pages/{GROUP_PAGE}?promo_group_id={gid}",
                               add_picnic_headers=True)
            except Exception:
                continue
            if isinstance(sub, dict) and sub.get("error"):
                continue
            ok += 1
            for p in extract_promotions(sub):
                by_key.setdefault((p["product_id"], p["promotion_id"]), p)
        group_stats = {"found": len(gids), "fetched": ok}

    promos = sorted(by_key.values(),
                    key=lambda p: p.get("discount_pct") or 0, reverse=True)

    if raw_path:
        Path(raw_path).write_text(json.dumps(page, ensure_ascii=False, indent=2))

    result = {
        "fetched_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source": {"page_id": PROMO_PAGE, "country": country,
                   "library": bibliothek()},
        "count": len(promos),
        "promotions": promos,
    }
    if group_stats:
        result["source"]["groups"] = group_stats

    text = json.dumps(result, ensure_ascii=False, indent=2)

    if out_path:
        Path(out_path).write_text(text)
        msg = f"{len(promos)} Angebote -> {out_path}"
        if group_stats:
            msg += f" (inkl. {group_stats['fetched']}/{group_stats['found']} Aktionsgruppen)"
        print(msg)
    else:
        print(text)

    if not promos:
        print("WARNUNG: keine Angebote erkannt — PML-Struktur könnte sich geändert "
              "haben. Mit --raw den Rohbaum sichern und prüfen.", file=sys.stderr)


def main() -> None:
    ap = argparse.ArgumentParser(description="Picnic-Angebote lokal abrufen")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_login = sub.add_parser("login", help="Einmalig anmelden, Token speichern")
    p_login.add_argument("--country", default="DE")

    p_fetch = sub.add_parser("fetch", help="Aktuelle Angebote abrufen")
    p_fetch.add_argument("-o", "--out", help="Ziel-JSON (Standard: stdout)")
    p_fetch.add_argument("--raw", help="Rohen PML-Baum zusätzlich hier ablegen")
    p_fetch.add_argument("--groups", action="store_true",
                         help="Zusätzlich alle Aktionsgruppen crawlen (langsamer)")

    args = ap.parse_args()
    cmd_login(args.country) if args.cmd == "login" else cmd_fetch(
        args.out, args.raw, args.groups)


if __name__ == "__main__":
    main()
