#!/usr/bin/env python3
"""
edeka.py — aktuelle Edeka-Angebote eines Marktes abrufen.

Kein Edeka-Konto nötig: die Offers-API authentifiziert die App, nicht den
Nutzer. Die Client-Zugangsdaten der App stehen in .env (env.example.txt).

    python3 edeka.py --markt <PLZ>               # Märkte in der Nähe suchen
    python3 edeka.py --gln <GLN>                 # Angebote eines Marktes
    python3 edeka.py --gln <GLN> --json
    python3 edeka.py --gln <GLN> --csv edeka.csv
    python3 edeka.py --gln <GLN> --tag Sa        # nur am Samstag gültige

Liefert das gemeinsame Feldschema (siehe ANGEBOTE.md), damit die Listen aller
Händler zusammengeführt werden können.
"""

import argparse
import csv
import json
import os
import re
import socket
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

import requests
import urllib3.util.connection as urllib3_conn

TOKEN_URL = "https://b2b-login.api.edeka/auth/realms/b2b/protocol/openid-connect/token"
OFFERS_URL = "https://b2c-gw.api.edeka/v2/offers/mobile"
MARKETS_URL = "https://b2c-gw.api.edeka/v2/markets/zipCode"

# Client-Zugangsdaten der Edeka-Android-App. Sie authentifizieren die App,
# nicht dich — es braucht kein Edeka-Konto. Sie stehen bewusst nicht im Code,
# sondern in .env (EDEKA_CLIENT_ID, EDEKA_CLIENT_SECRET); woher sie kommen,
# steht in env.example.txt.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import konfig  # noqa: E402,F401  — lädt .env, auch beim Aufruf von Hand

CLIENT_ID = os.environ.get("EDEKA_CLIENT_ID", "")
CLIENT_SECRET = os.environ.get("EDEKA_CLIENT_SECRET", "")

UA = "okhttp/4.9.0"
PAGE_SIZE = 200

_token_cache = {"token": None, "expires": 0.0}


def force_ipv4() -> None:
    """urllib3 nur noch A-Records aufloesen lassen.

    Python probiert die Adressen aus getaddrinfo strikt der Reihe nach
    (kein Happy Eyeballs). Ist der AAAA-Record zuerst dran und der v6-Pfad
    tot, laeuft jeder Request in den vollen Connect-Timeout.
    """
    urllib3_conn.allowed_gai_family = lambda: socket.AF_INET


def diagnose() -> None:
    """DNS aufloesen und jede Adresse einzeln auf Port 443 testen."""
    hosts = sorted({urlsplit(u).hostname for u in (TOKEN_URL, OFFERS_URL)})
    for host in hosts:
        print(f"\n--- {host} ---")
        try:
            infos = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
        except socket.gaierror as e:
            print(f"  DNS FEHLER: {e}")
            continue

        seen = []
        for fam, _, _, _, addr in infos:
            label = "IPv6" if fam == socket.AF_INET6 else "IPv4"
            ip = addr[0]
            if (label, ip) in seen:
                continue
            seen.append((label, ip))
            t0 = time.time()
            sock = None
            try:
                sock = socket.socket(fam, socket.SOCK_STREAM)
                sock.settimeout(6)
                sock.connect(addr)
                print(f"  {label:5} {ip:42} OK   ({time.time()-t0:.2f}s)")
            except OSError as e:
                print(f"  {label:5} {ip:42} FEHLER: {type(e).__name__}: {e} ({time.time()-t0:.2f}s)")
            finally:
                if sock is not None:
                    sock.close()

        order = [l for l, _ in seen]
        if order and order[0] == "IPv6" and "IPv4" in order:
            print("  Hinweis: IPv6 kommt zuerst. Falls oben nur IPv4 gruen ist, hilft --ipv4")


# --------------------------------------------------------------------------

def get_bearer() -> str:
    if _token_cache["token"] and time.time() < _token_cache["expires"] - 60:
        return _token_cache["token"]
    if not (CLIENT_ID and CLIENT_SECRET):
        sys.exit("EDEKA_CLIENT_ID / EDEKA_CLIENT_SECRET fehlen. Sie gehören in "
                 ".env, siehe env.example.txt — im Cron per "
                 "'set -a && . ./.env && set +a' geladen.")

    try:
        r = requests.post(
            TOKEN_URL,
            auth=(CLIENT_ID, CLIENT_SECRET),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            data={"grant_type": "client_credentials"},
            timeout=(10, 30),
        )
    except requests.exceptions.RequestException as e:
        sys.exit(f"Verbindung zu b2b-login.api.edeka fehlgeschlagen: "
                 f"{type(e).__name__}\nStarte 'python edeka.py --diagnose' "
                 f"oder probiere --ipv4")
    if not r.ok:
        sys.exit(f"Token fehlgeschlagen: {r.status_code} {r.text[:300]}")
    d = r.json()
    tok, exp = d.get("access_token"), d.get("expires_in", 0)
    if not tok or exp <= 0:
        sys.exit(f"Ungueltige Token-Antwort: {d}")
    # Defensive Grenzen wie in edekompile: min 2 Min, max 7 Tage
    exp = max(120, min(int(exp), 7 * 24 * 3600))
    _token_cache.update(token=tok, expires=time.time() + exp)
    return tok


def api_get_raw(url: str, params: dict):
    """Wie api_get, aber ohne Abbruch bei 4xx -> (status, json|text)."""
    try:
        r = requests.get(
            url,
            params=params,
            headers={
                "Authorization": f"Bearer {get_bearer()}",
                "Accept": "application/json",
                "User-Agent": UA,
            },
            timeout=(10, 30),
        )
    except requests.exceptions.RequestException as e:
        sys.exit(f"Verbindung zu {url} fehlgeschlagen: {type(e).__name__}\n"
                 f"Starte '--diagnose' oder probiere --ipv4")
    try:
        return r.status_code, r.json()
    except ValueError:
        return r.status_code, r.text


def api_get(url: str, params: dict) -> dict:
    try:
        r = requests.get(
            url,
            params=params,
            headers={
                "Authorization": f"Bearer {get_bearer()}",
                "Accept": "application/json",
                "User-Agent": UA,
            },
            timeout=(10, 30),
        )
    except requests.exceptions.RequestException as e:
        sys.exit(f"Verbindung zu {url} fehlgeschlagen: {type(e).__name__}\n"
                 f"Starte '--diagnose' oder probiere --ipv4")
    if not r.ok:
        sys.exit(f"{url} -> {r.status_code} {r.text[:400]}")
    return r.json()


GW = "https://b2c-gw.api.edeka"


def _unwrap_markets(d) -> list[dict]:
    """Die Markt-Endpoints verpacken die Liste je nach Version anders."""
    if isinstance(d, list):
        return d
    if not isinstance(d, dict):
        return []
    for key in ("markets", "content", "items", "result", "_embedded"):
        v = d.get(key)
        if isinstance(v, list):
            return v
        if isinstance(v, dict):
            for vv in v.values():
                if isinstance(vv, list):
                    return vv
    return []


def search_markets(query: str, limit: int = 20, by_name: bool = False) -> list[dict]:
    """Probiert die Endpoint-Varianten durch, bis eine antwortet."""
    if by_name:
        variants = [
            (f"{GW}/v2/markets/name/{query}", {"page": 0, "size": limit}),
            (f"{GW}/v3/markets", {"name": query, "limit": limit, "offset": 0}),
        ]
    else:
        variants = [
            (f"{GW}/v3/markets", {"zipCode": query, "limit": limit, "offset": 0}),
            (f"{GW}/v4/markets", {"zipCode": query, "size": limit, "page": 0}),
            (f"{GW}/v2/markets/zipCode/{query}", {"page": 0, "size": limit}),
        ]

    for url, params in variants:
        status, body = api_get_raw(url, params)
        markets = _unwrap_markets(body) if status == 200 else []
        if markets:
            print(f"# via {url}", file=sys.stderr)
            return markets
        note = "leer" if status == 200 else str(status)
        print(f"# {url} -> {note}", file=sys.stderr)

    return []


def market_line(m: dict) -> str:
    """Feldnamen variieren zwischen den Versionen, daher tolerant auslesen."""
    gln = m.get("gln") or m.get("GLN") or m.get("id") or "?"
    name = m.get("name") or m.get("marketName") or ""
    contact = m.get("contact") or {}
    addr = contact.get("address") or m.get("address") or {}
    street = addr.get("street") or ""
    city = addr.get("city")
    if isinstance(city, dict):
        city = f"{city.get('zipCode','')} {city.get('name','')}".strip()
    return f"{str(gln):>16}  {name}  —  {street}, {city or ''}"


def fetch_offers(gln: str) -> dict:
    """Alle Seiten holen und zusammenfuehren."""
    combined, page = None, 0
    while True:
        d = api_get(OFFERS_URL, {
            "marketGln": gln,
            "page": page,
            "size": PAGE_SIZE,
            "sortedByCategory": "true",   # Pflichtparameter
        })
        offers = d.get("offers", [])
        if combined is None:
            combined = d
        else:
            combined["offers"].extend(offers)

        total = d.get("totalCount")
        if total is None or len(combined["offers"]) >= total or len(offers) < PAGE_SIZE:
            break
        page += 1
        time.sleep(0.3)
    return combined or {"offers": []}


# --------------------------------------------------------------------------
# Wochentags-Einschraenkung aus dem Titel
# --------------------------------------------------------------------------

DAYS = {
    "montag": "Mo", "dienstag": "Di", "mittwoch": "Mi", "donnerstag": "Do",
    "freitag": "Fr", "samstag": "Sa", "sonntag": "So",
}
DAY_ORDER = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]
DAYPAT = "|".join(DAYS)

AVAIL_RULES = [
    # "Donnerstag bis Samstag:"
    (re.compile(rf"(?i)^\*?\s*({DAYPAT})\s+bis\s+({DAYPAT})\s*:\s*"),
     lambda m: (DAYS[m.group(1).lower()], DAYS[m.group(2).lower()])),
    # "Nur Donnerstag:" / "Nur am Samstag:"
    (re.compile(rf"(?i)^\*?\s*nur\s+(?:am\s+)?({DAYPAT})\s*:\s*"),
     lambda m: (DAYS[m.group(1).lower()], DAYS[m.group(1).lower()])),
    # "Samstags-Knüller:" / "Freitags-Angebot:"
    (re.compile(rf"(?i)^\*?\s*({DAYPAT})s?[- ]\w+\s*:\s*"),
     lambda m: (DAYS[m.group(1).lower()], DAYS[m.group(1).lower()])),
    # "Donnerstag:" allein
    (re.compile(rf"(?i)^\*?\s*({DAYPAT})\s*:\s*"),
     lambda m: (DAYS[m.group(1).lower()], DAYS[m.group(1).lower()])),
]


def split_availability(title: str) -> tuple[str, list[str] | None]:
    """-> (bereinigter Titel, Liste gueltiger Wochentage oder None)."""
    for rx, fn in AVAIL_RULES:
        m = rx.match(title)
        if m:
            a, b = fn(m)
            i, j = DAY_ORDER.index(a), DAY_ORDER.index(b)
            days = DAY_ORDER[i:j + 1] if i <= j else DAY_ORDER[i:] + DAY_ORDER[:j + 1]
            return title[m.end():].strip(), days
    return title, None


# --------------------------------------------------------------------------
# Grundpreis
# --------------------------------------------------------------------------

# Edeka liefert den Grundpreis als Text in den Descriptions:
# "hell, aus Italien, Kl. I, 500 g, (1 kg = 2,22)"
BASE_RE = re.compile(r"\(\s*1\s*(kg|l)\s*=\s*(?:\u20ac|EUR)?\s*([\d.,]+)", re.I)
UNIT_RE = re.compile(
    r"(?:(?P<mult>\d+)\s*[x\u00d7]\s*)?(?P<amount>\d+(?:[.,]\d+)?)\s*(?P<unit>kg|g|l|ml|cl)\b",
    re.I,
)
TO_BASE = {"kg": ("kg", 1.0), "g": ("kg", 0.001),
           "l": ("l", 1.0), "ml": ("l", 0.001), "cl": ("l", 0.01)}


def parse_base_price(desc: str, price: float):
    """Zuerst Edekas eigenen Grundpreis, sonst aus der Gebindegroesse rechnen."""
    m = BASE_RE.search(desc)
    if m:
        return round(float(m.group(2).replace(",", ".")), 2), m.group(1).lower()

    m = UNIT_RE.search(desc)
    if not m:
        return None, None
    amount = float(m.group("amount").replace(",", "."))
    if m.group("mult"):
        amount *= int(m.group("mult"))
    base_unit, factor = TO_BASE[m.group("unit").lower()]
    qty = amount * factor
    return (round(price / qty, 2), base_unit) if qty > 0 else (None, None)


def to_record(o: dict, zeitraum: tuple[str, str] = ("", "")) -> dict | None:
    price_raw = (o.get("price") or {}).get("value")
    if price_raw is None:
        return None
    try:
        price = float(str(price_raw).replace(",", "."))
    except ValueError:
        return None

    title, days = split_availability(o.get("title") or "")
    desc = o.get("description") or " ".join(o.get("descriptions") or [])
    bp, bu = parse_base_price(desc, price)

    lowest = o.get("lowestPrice")
    discount = o.get("discountInPercentage")
    if discount is None and o.get("discount"):
        m = re.search(r"(\d+)", str(o["discount"]))
        discount = m.group(1) if m else None
    if discount is None and isinstance(lowest, (int, float)) and lowest > price:
        discount = round((1 - price / lowest) * 100)

    return {
        "retailer": "edeka",
        "product_id": str(o.get("id")),
        "promotion_id": str(o.get("id")),
        "name": title,
        "price_eur": round(price, 2),
        "effective_price_eur": round(price, 2),
        "min_qty": 1,
        "deal_type": "direkt",
        "unit": o.get("baseUnit") or desc or None,
        "base_price_eur": bp,
        "list_base_price_eur": bp,
        "base_unit": bu,
        "label": o.get("priceLabel") or o.get("discount") or None,
        "original_price_eur": round(float(lowest), 2) if isinstance(lowest, (int, float)) else None,
        "discount_pct": int(discount) if discount not in (None, "") else None,
        "category": (o.get("category") or {}).get("name"),
        "tags": [c.get("name") for c in (o.get("criteria") or []) if c.get("name")],
        "valid_days": days,
        "valid_from": str(o.get("validFrom") or zeitraum[0]),
        "valid_till": str(o.get("validTill") or zeitraum[1]),
        "image_id": (o.get("image") or {}).get("imageUrl"),
    }


# --------------------------------------------------------------------------

def main() -> None:
    ap = argparse.ArgumentParser(description="Edeka Angebote abrufen")
    ap.add_argument("--markt", metavar="PLZ", help="Maerkte per Postleitzahl suchen")
    ap.add_argument("--name", metavar="TEXT", help="Märkte per Namen suchen")
    ap.add_argument("--diagnose", action="store_true", help="DNS/Konnektivitaet pruefen")
    ap.add_argument("--ipv4", action="store_true", help="IPv6 ueberspringen")
    ap.add_argument("--gln", help="Markt-GLN (aus --markt)")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--csv", metavar="DATEI")
    ap.add_argument("--raw", metavar="DATEI")
    ap.add_argument("--min-rabatt", type=int, default=0, metavar="PCT")
    ap.add_argument("--tag", choices=DAY_ORDER, help="nur an diesem Wochentag gueltige")
    ap.add_argument("--kriterium", metavar="TEXT",
                    help="nur Angebote mit diesem Kriterium, z.B. Superknueller")
    ap.add_argument("--kategorie", metavar="TEXT", help="nur diese Warengruppe")
    ap.add_argument("--sort", choices=["rabatt", "preis", "grundpreis", "name", "kategorie"],
                    default="rabatt")
    args = ap.parse_args()

    if args.diagnose:
        diagnose()
        return
    if args.ipv4:
        force_ipv4()

    if args.markt or args.name:
        ms = search_markets(args.name or args.markt, by_name=bool(args.name))
        if not ms:
            print("Kein Markt gefunden. Versuche --name statt --markt, "
                  "oder eine Nachbar-PLZ.", file=sys.stderr)
            return
        for m in ms:
            print(market_line(m))
        return

    if not args.gln:
        ap.error("--gln, --markt oder --name angeben")

    data = fetch_offers(args.gln)
    if args.raw:
        Path(args.raw).write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

    zeitraum = (str(data.get("validFrom") or ""), str(data.get("validTill") or ""))
    recs = [r for r in (to_record(o, zeitraum) for o in data.get("offers", [])) if r]

    if args.tag:
        recs = [r for r in recs if r["valid_days"] is None or args.tag in r["valid_days"]]
    if args.kriterium:
        k = args.kriterium.lower()
        recs = [r for r in recs if any(k in t.lower() for t in r["tags"])]
    if args.kategorie:
        kat = args.kategorie.lower()
        recs = [r for r in recs if kat in (r["category"] or "").lower()]
    if args.min_rabatt:
        mit_rabatt = sum(1 for r in recs if r["discount_pct"] is not None)
        if mit_rabatt == 0:
            print("# Hinweis: diese Regionalgesellschaft liefert keine Rabattdaten "
                  "(kein discount/lowestPrice). --min-rabatt wirkt hier nicht; "
                  "nutze --kriterium Superknueller oder --sort grundpreis.",
                  file=sys.stderr)
        else:
            recs = [r for r in recs if (r["discount_pct"] or 0) >= args.min_rabatt]

    keys = {
        "rabatt": lambda r: -(r["discount_pct"] or 0),
        "preis": lambda r: r["price_eur"],
        "grundpreis": lambda r: (r["base_price_eur"] is None, r["base_price_eur"] or 0),
        "name": lambda r: r["name"].lower(),
        "kategorie": lambda r: (r["category"] or "", -(r["discount_pct"] or 0)),
    }
    recs.sort(key=keys[args.sort])

    if args.csv:
        with open(args.csv, "w", newline="", encoding="utf-8-sig") as f:
            if recs:
                rows = [{**r,
                         "valid_days": ",".join(r["valid_days"]) if r["valid_days"] else "",
                         "tags": ",".join(r["tags"])}
                        for r in recs]
                w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
                w.writeheader()
                w.writerows(rows)
        print(f"# {len(recs)} Angebote -> {args.csv}", file=sys.stderr)

    if args.json:
        json.dump(recs, sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")
        return

    if not recs:
        print("Keine Angebote.")
        return

    gueltig = data.get("validFrom", ""), data.get("validTill", "")
    print(f"Gueltig {gueltig[0]} bis {gueltig[1]}\n")
    hat_rabatt = any(r["discount_pct"] is not None for r in recs)
    spalte = "Rabatt" if hat_rabatt else "Aktion"
    print(f"{spalte:>13}  {'Preis':>7}  {'Grundpreis':>13}  Produkt")
    print("-" * 105)
    for r in recs:
        if hat_rabatt:
            links = f"{r['discount_pct']}%" if r["discount_pct"] else ""
        else:
            links = (r["tags"][0] if r["tags"] else "")[:13]
        gp = f"{r['base_price_eur']:.2f}/{r['base_unit']}" if r["base_price_eur"] else ""
        desc = f"  |  {r['unit']}" if r["unit"] and not r["base_price_eur"] else ""
        print(f"{links:>13}  {r['price_eur']:>6.2f}\u20ac  {gp:>13}  {r['name']}{desc}")

    from collections import Counter
    tagcount = Counter(t for r in recs for t in r["tags"])
    extra = ", ".join(f"{v}x {k}" for k, v in tagcount.most_common()) or "keine"
    print(f"\n{len(recs)} Angebote  |  Kriterien: {extra}")


if __name__ == "__main__":
    main()
