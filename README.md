# Küchenzettel

Wochenplanung aus Angeboten und Kochhistorie.

Ein paar Python-Skripte, die zweimal pro Woche die Angebote von **Picnic** und
einem **Edeka**-Markt abholen, mit den eigenen Rezepten abgleichen und daraus
Vorschläge machen: Was ist gerade günstig, und was war lange nicht dran?

```
1. Hähnchen-Reis-Pfanne [alltagstauglich]   Score 38.0
   vor 84 Tagen, Bewertung 4.0
   · Hähnchenbrust: Hähnchenfiletstreifen 5.49€, 13.72/kg -17% [picnic]
   · Reis: Langkornreis 1.29€, 1.29/kg -20% [picnic]

2. Sahnige Nudelpfanne [sehr schnell]   Score 36
   noch nie geloggt, PILZE WEGLASSEN
```

Gedacht für die Kommandozeile und für einen LLM-Agenten, der Dateien lesen und
Python starten kann: `PLANER.md` und `ANGEBOTE.md` sind als Anleitung für einen
solchen Agenten geschrieben.

> **Inoffiziell.** Keine Verbindung zu Picnic oder Edeka. Beide Abrufe nutzen
> nicht dokumentierte Schnittstellen, die sich jederzeit ändern können. Nur mit
> dem eigenen Konto und in Maßen benutzen — zweimal pro Woche reicht. Nutzung
> auf eigenes Risiko.

## Was drin ist

| Teil | Aufgabe |
|---|---|
| `angebote_cron.py` | holt beide Händler ab, schreibt `snapshot.json`, benachrichtigt bei Problemen (Pushover, ntfy, Mail, Home Assistant) |
| `angebote.py` | gemeinsame Schnittstelle über beide Händler, mit Cache und Filtern |
| `picnic.py` + `picnic_adapter.py` | Picnic über [python-picnic-api2](https://pypi.org/project/python-picnic-api2/), umgerechnet auf ein gemeinsames Schema mit effektivem Preis und Grundpreis nach Mengenrabatt |
| `edeka.py` | Wochenprospekt eines Edeka-Marktes |
| `kochlog.py` | Kochhistorie und Rezeptbestand |
| `planer.py` | gleicht Rezept-Anker mit Angeboten ab und bewertet |
| `synonyme.json` | welche Angebote zu welcher Zutat passen — mit Vetos, damit „Butterkäse" nicht als Butter zählt |
| `kategorien.json` + `ernaehrung.py` | was in einem Gericht steckt, und was davon man nicht will |

## Voraussetzungen

- Python 3.11 oder neuer, `requests`
- für Picnic: [python-picnic-api2](https://pypi.org/project/python-picnic-api2/) (Version in `requirements-picnic.txt`, braucht Python 3.13) und ein Picnic-Konto
- für Edeka: kein Konto, aber die Client-Zugangsdaten der Edeka-App (siehe `env.example.txt`)

## Einrichten

```bash
git clone <repo> && cd <repo>
python3 -m pip install -r requirements.txt

# Picnic-Bibliothek, gern in einem eigenen venv
python3 -m venv ~/.venvs/picnic
~/.venvs/picnic/bin/pip install -r requirements-picnic.txt

cp config.example.toml config.toml        # Markt, Rezeptordner, Ernährung
cp env.example.txt .env && chmod 600 .env  # Geheimnisse
```

In `config.toml`:

```toml
[edeka]
gln = "..."            # finden mit: python3 edeka.py --markt <PLZ>

[picnic]
python = "~/.venvs/picnic/bin/python"

[pfade]
rezepte = "beispiel/rezepte"   # zum Ausprobieren; später der eigene Ordner
```

Einmalig bei Picnic anmelden (fragt E-Mail, Passwort und SMS-Code; gespeichert
werden nur das Token und eine zufällige Geräte-ID, unter
`~/.config/picnic/token.json`):

```bash
~/.venvs/picnic/bin/python picnic.py login
```

Erster Abruf und erste Vorschläge:

```bash
python3 angebote_cron.py --kanaele-zeigen   # welche Benachrichtigung wohin geht
python3 angebote_cron.py                    # Abruf, schreibt snapshot.json
python3 planer.py                           # Vorschläge
```

## Cron

Picnic stellt samstags kurz nach Mitternacht um. Zwei Läufe pro Woche:

```cron
0 7  * * 6  cd /pfad/zum/repo && python3 angebote_cron.py --summary >> cron.log 2>&1
0 20 * * 2  cd /pfad/zum/repo && python3 angebote_cron.py >> cron.log 2>&1
```

`--summary` schickt zusätzlich eine Wochenübersicht. Läuft das Picnic-Token ab,
meldet der Cron das mit dem Login-Befehl, statt es selbst zu versuchen — jeder
Login löst eine SMS aus.

## Eigene Rezepte

Das Format des Rezeptordners steht in [`REZEPTE.md`](REZEPTE.md), ein
lauffähiges Beispiel unter `beispiel/rezepte/`. Kurz: Markdown-Karten mit einer
Zeile `**Angebotsanker:** Hähnchenbrust, Reis, Paprika`, eine Übersicht in
`index.md` und eine Kochhistorie in `kochlog.md`, die `kochlog.py add` pflegt.

```bash
python3 kochlog.py add "Hähnchen-Reis-Pfanne" --bewertung 4
python3 kochlog.py faellig          # was lange nicht dran war
```

## Ernährung

Was in einem Gericht steckt, wird aus Zutaten und Ankern abgeleitet. In
`config.toml` steht, was davon wegfällt:

```toml
[ernaehrung]
ausschliessen = ["fleisch", "fisch", "meeresfruechte"]   # nie vorschlagen
meiden = ["pilze"]       # nur auf Nachfrage, und nur wenn weglassbar
pruefen = ["nuesse"]     # vorschlagen, aber mit Hinweis
```

`python3 kochlog.py ausschluesse` zeigt, was warum nicht vorkommt.

> **Kein Allergieschutz.** Die Kategorien werden aus Zutatennamen geraten.
> Nüsse im fertigen Pesto, Spuren in Fertigprodukten oder eine Zutat, die
> `kategorien.json` nicht kennt, fallen durch.

## Wenn etwas nicht passt

Trifft eine Zutat Unsinn („Paprika" → Paprikachips), fehlt ein Veto:

```bash
python3 planer.py --pruefe Paprika      # was trifft, was wurde verworfen
python3 planer.py --vetokontrolle       # welche Vetos was aussortieren
```

Wie `synonyme.json` aufgebaut ist und wann ein Veto wohin gehört, steht in
[`PLANER.md`](PLANER.md). Drogerie und Tierfutter werden vorher schon über
`NONFOOD_RE` in `angebote.py` aussortiert.

## Mitentwickeln

Wie Änderungen entstehen und wie die Tests laufen, steht in
[`docs/ARBEITSWEISE.md`](docs/ARBEITSWEISE.md). Warum das Projekt so gebaut ist,
erklären die [Architekturentscheidungen](docs/adr/README.md).

## Lizenz

MIT, siehe [`LICENSE`](LICENSE). Die Picnic-Anbindung nutzt
[python-picnic-api2](https://github.com/codesalatdev/python-picnic-api)
(Apache-2.0) als Abhängigkeit; deren Code ist hier nicht enthalten.
