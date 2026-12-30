# Angebots-Tools für die Wochenplanung

Zwei CLIs liefern die aktuellen Wochenangebote von Picnic und Edeka als JSON.
Beide schreiben **Nutzdaten nach stdout, Statusmeldungen nach stderr**.

## Woher die Daten kommen

Ein Cronjob (`angebote_cron.py`) holt beide Quellen ab und legt sie als
`snapshot.json` neben die Skripte — eine flache JSON-Liste. Zusätzlich
entsteht je Händler eine eigene Datei (`snapshot_picnic.json`,
`snapshot_edeka.json`). Empfohlen sind zwei Läufe pro Woche, siehe
„Zeitliche Gültigkeit".

**Bevorzugter Weg: `snapshot.json` lesen.** Das ist sofort da und schont die
APIs. Prüfe die Dateizeit; ist sie älter als vier Tage, ist vermutlich der
Cron ausgefallen, dann melde das und arbeite trotzdem mit den Daten.

**Fallback:** `python3 angebote.py --json` liest den eigenen Cache und holt
nur dann live nach, wenn dieser älter als 24 Stunden ist. Niemals
`--refresh` verwenden, das umgeht den Cache und fasst beide APIs neu an.

Liegt zusätzlich eine `snapshot_partial.json` herum, war der letzte Abruf
unvollständig — dann fehlt in `snapshot.json` nichts, sie ist nur älter.

`angebote.py` ruft `picnic.py` selbst auf. Liegt ein optionales
Rückfallskript `picnic_promos_v2.py` daneben (nicht Teil dieses Repos), springt
es ein, wenn der Hauptweg ausfällt; `--picnic-weg neu|alt` erzwingt zum Debuggen
einen der beiden Wege.

### Welche Datei wofür

| Datei | Rolle |
|---|---|
| `angebote_cron.py` | Einstiegspunkt des Cronjobs: Abruf, Snapshots, Benachrichtigungen |
| `angebote.py` | eine Schnittstelle über beide Händler, Cache, Non-Food-Muster |
| `picnic.py` | Picnic-Abruf über python-picnic-api2 |
| `picnic_adapter.py` | Ausgabe von `picnic.py` auf das gemeinsame Schema |
| `picnic_aktionen.py` | `parse_deal()` und `unit_qty()` — Aktionstexte und Mengenangaben |
| `edeka.py` | Edeka-Abruf |
| `konfig.py` | liest `config.toml` und `.env` |
| `planer.py`, `kochlog.py`, `ernaehrung.py` | Auswertung, siehe `PLANER.md` |

`picnic_aktionen.py` ist der Ort für ein neues Aktionsformat. Jeder Abrufweg
importiert von dort, damit „2+1 gratis" nicht in zwei Kopien unterschiedlich
ausgewertet wird.

Die Einzelskripte (`picnic.py`, `edeka.py`) nur bei Bedarf
direkt aufrufen. Bei Edeka sind `--ipv4` und `--gln <Markt-ID>` nötig;
die Markt-ID steht in `config.toml` unter `[edeka] gln`.

### `picnic.py` — Picnic-Abruf

Dieses Skript nutzt `python-picnic-api2`. Liegt die Bibliothek in einem eigenen
venv, steht dessen Interpreter in `config.toml` unter `[picnic] python`:

```bash
<python> picnic.py login            # einmalig, mit SMS-Code
<python> picnic.py fetch --groups
```

Der Unterbefehl heißt **`fetch`**, nicht `--json`. Die Ausgabe ist ein Objekt
`{fetched_at, count, promotions}`, kein flaches Array, und liefert Preise in
**Euro**, nicht in Cent.

**`--groups` ist nicht optional.** `fetch` allein liefert nur die Aktionen der
Startseite, rund 420; erst `--groups` läuft zusätzlich die Aktionsgruppen ab und
kommt auf rund 640. Ohne das Flag fehlt ein Drittel des Bestands, und zwar ohne
Fehlermeldung — der Lauf sieht wie ein normaler Erfolg aus. `angebote.py` setzt
das Flag fest — einen Fall, in dem der Teilabruf gewollt wäre, gibt es nicht.

Es liefert **ein eigenes Feldschema**, nicht das gemeinsame. Vor allem fehlt
`min_qty`. Dazwischen gehört `picnic_adapter.py` — `angebote.py` erledigt das
selbst, von Hand sieht es so aus:

```bash
<python> picnic.py fetch --groups | python3 picnic_adapter.py > picnic.json
```

Der Adapter läuft im normalen System-Python (er braucht die Picnic-Bibliothek
nicht), ergänzt `retailer`, rechnet Preise nach Euro um, mappt `base_price` auf
`base_price_eur` und leitet `min_qty` **ausschließlich aus dem Aktionstext**
(`label`) ab — über `parse_deal()` aus `picnic_aktionen.py`.

> `min_qty` darf **nie** aus der Packungsmenge kommen. „2 × 70 g" ist eine
> Doppelpackung, keine Mengenaktion. Ein daraus abgeleitetes `min_qty` würde
> den Preisvergleich still verfälschen.

Zwei Grundpreise, und die Unterscheidung ist der Kern des Händlervergleichs:

| Feld | Bedeutung |
|---|---|
| `list_base_price_eur` | €/kg zum **ausgezeichneten** Stückpreis — was Picnic liefert |
| `base_price_eur` | €/kg zum **effektiven** Preis, inkl. Mengenaktion |

Bei „2 für 1,99 €" auf einen Artikel zu 1,39 € (40 g) heißt das 34,75 €/kg
Listen- und 25,00 €/kg Aktionsgrundpreis. Verglichen wird `base_price_eur` —
sonst gilt ein Mengenangebot als teurer, als es ist. Der Adapter skaliert dazu
Picnics eigenen Grundpreis mit `effective_price_eur / price_eur`, statt neu zu
rechnen, damit keine Rundungsabweichung gegen Picnics Wert entsteht.

Diagnose und Sonderfälle:

| Flag | Wirkung |
|---|---|
| `--bericht` | nur Diagnose auf stderr, kein JSON |
| `--still` | Diagnose aus, **Warnungen bleiben** |
| `--einheit cent\|euro` | Autoerkennung der Preiseinheit überstimmen |
| `--pretty` | JSON eingerückt |

Die Preiseinheit wird gemessen, nicht geraten: nicht ganzzahlige Preise heißen
Euro, ganzzahlige mit Median ≥ 50 heißen Cent. Bleibt es uneindeutig, bricht
der Adapter mit **Exit 3** ab und bittet um `--einheit` — lieber das als still
um Faktor 100 falsche Preise.

Meldet der Adapter `ACHTUNG: … Label sehen nach Mengenaktion aus`, kennt
`parse_deal()` ein neues Aktionsformat noch nicht. Diese Meldung weitergeben,
nicht ignorieren — sie ist der einzige Hinweis darauf, dass ein Mengenrabatt
als Einzelkauf gewertet wurde. Der betroffene Artikel darf bis zur Erweiterung
nicht als normaler Einzelpreis in einen Preisvergleich eingehen.

Ein `FEHLER: … Mengenaktionen tragen einen Grundpreis, der nicht auf den
effektiven Preis skaliert ist` bedeutet einen Defekt im Adapter selbst, nicht
in den Daten — dann nichts weiterverarbeiten, sondern melden.

`parse_deal()` kennt diese Aktionsformate:

| Label | Auflösung |
|---|---|
| `2+1 gratis` | Stückpreis × 2/3, `min_qty` 3 |
| `3 für 6,66EUR` | 2,22 € je Stück, `min_qty` 3 |
| `2 = 1EUR Rabatt` | 1 € auf 2 Stück verteilt, `min_qty` 2 |
| `5 = 20% Rabatt` | 20 % je Stück ab 5 Stück, `min_qty` 5 |
| `-50% auf 2. Artikel` | Mittelwert über 2 Stück, `min_qty` 2 |
| `20% Rabatt`, `jetzt 2.79EUR` | gilt ab 1 Stück, `min_qty` 1 |

Nützliche Filter für `angebote.py`:

| Flag | Wirkung |
|---|---|
| `--sort grundpreis` | nach €/kg bzw. €/l aufsteigend |
| `--min-rabatt 25` | nur ab 25 % (nur bei Picnic sinnvoll, siehe unten) |
| `--nur-einzelkauf` | Picnic: Aktionen ohne Mindestabnahme |
| `--kategorie Fleisch` | Edeka: Warengruppe eingrenzen |
| `--essen` | Non-Food ausblenden (Drogerie, Reinigung, Tierfutter) |
| `--haendler edeka` | nur einen Händler |
| `--limit 30` | Ausgabe kürzen |

## Datenschema

Beide Tools liefern eine Liste von Objekten mit gemeinsamen Feldern:

| Feld | Bedeutung |
|---|---|
| `retailer` | `picnic` oder `edeka` |
| `name` | Produktname |
| `price_eur` | Stückpreis laut Auszeichnung |
| `effective_price_eur` | **tatsächlich gezahlter Stückpreis** nach Mengenrabatt |
| `min_qty` | Stückzahl, ab der `effective_price_eur` gilt |
| `deal_type` | `direkt` oder `mengenrabatt` |
| `unit` | Gebindegröße als Text |
| `base_price_eur` + `base_unit` | Grundpreis in €/kg bzw. €/l |
| `discount_pct` | Ersparnis in Prozent, oft `null` |
| `label` / `tags` | Aktionsbezeichnung |
| `category` | nur Edeka |
| `valid_till` | nur Edeka |

## Regeln für die Auswertung

**Grundpreis ist die einzige belastbare Vergleichsachse.**
`base_price_eur` + `base_unit` erlauben den Vergleich zwischen den Händlern,
ohne Produktnamen matchen zu müssen. Produktnamen nie über Händler hinweg
gleichsetzen — „Hähnchenbrust" ist bei beiden etwas anderes.

**`effective_price_eur` statt `price_eur` verwenden.**
Bei Picnic bedeutet „2 für 6,66 €" einen Stückpreis von 3,33 € — aber nur,
wenn zwei gekauft werden. `min_qty > 1` immer mit erwähnen, das ist eine
Kaufentscheidung, keine Nebensache.

**Rabattdaten sind händlerabhängig.**
Picnic liefert `discount_pct` für die meisten Artikel. Manche Edeka-Regionen liefern
**gar keine** Rabattdaten — dort ist `discount_pct` immer `null`. Dort gilt
`Superknüller` in `tags` als Aktionsmarker; `App-Preis` und `PAYBACK`
erfordern zusätzliche Schritte im Markt und sollten für Planung ignoriert
werden. Ein Edeka-Angebot ist nicht schlechter, nur weil `discount_pct` fehlt.

**Nicht alles ist Lebensmittel.**
Beide Listen enthalten Drogerie, Reinigung und Tiernahrung. Für Essensplanung
diese Kategorien ausfiltern.

**Grundpreis-Fallstricke.**
Bei Konzentraten (`Maggi Gekörnte Brühe (Für 8L)`) bezieht sich der Grundpreis
auf die fertige Zubereitung, nicht auf das Produkt — solche Artikel landen
sonst fälschlich ganz oben in einer Grundpreis-Sortierung. Bei Variabelgewicht
(`ca. 300 g`) ist der Wert eine Schätzung. Rund 6 % der Artikel haben gar
keinen Grundpreis (Stückware wie „8 Stück", „45 Caps").

**Die beiden Händler sind nicht austauschbar.**
Picnic wird geliefert, Edeka bedeutet hinfahren. Ein 20 Cent besserer
Grundpreis bei Edeka rechtfertigt keinen Extraweg — nur größere Posten oder
ohnehin geplante Einkäufe.

## Zeitliche Gültigkeit

Edeka: `validFrom`/`validTill`, üblicherweise Montag bis Samstag.
Picnic: Wochenaktionen, wechseln unter der Woche.

Sinnvolle Abfrage: **zweimal pro Woche**. Picnic stellt samstags kurz nach
Mitternacht um, ein Lauf am Samstagmorgen hat also die neue Woche; dazu einer
unter der Woche, wenn Edeka nachlegt. Nicht öfter — beide APIs sind
inoffiziell, und häufiges Pollen fällt auf.

```cron
0 7  * * 6  cd /pfad/zum/repo && python3 angebote_cron.py --summary >> cron.log 2>&1
0 20 * * 2  cd /pfad/zum/repo && python3 angebote_cron.py >> cron.log 2>&1
```

## Benachrichtigungen

`angebote_cron.py` bedient jeden Kanal, dessen Zugangsdaten in der `.env`
stehen — Pushover, ntfy, SMTP, Home Assistant. Stehen zwei drin, kommt jede
Meldung zweimal. Welche tatsächlich senden, steuern zwei Variablen:

| Variable | Wirkung |
|---|---|
| `NOTIFY_KANAELE=pushover` | alle Meldungen nur über diesen Kanal |
| `NOTIFY_SUMMARY=mail` | abweichend davon die Wochenübersicht (`--summary`) |

Schlüssel sind `pushover`, `ntfy`, `mail`, `ha`. Nicht gesetzt heißt: alle
konfigurierten Kanäle, wie vorher.

```bash
python3 angebote_cron.py --kanaele-zeigen            # sendet nichts
python3 angebote_cron.py --kanal pushover --test-notify
```

`--kanaele-zeigen` ist der Trockenlauf und die richtige Antwort auf die Frage
„was geht beim nächsten Cronlauf eigentlich raus". `--test-notify` **sendet**
und nennt vorher die Ziele; ohne `--kanal` trifft es alles, was für Störungen
eingestellt ist.

## Fehlerfälle

**Exit 2 — Picnic-Login nötig.** Die Session ist abgelaufen oder fehlt. Der
SMS-Code muss von einem Menschen eingegeben werden, das kann der Agent nicht
lösen. Sofort abbrechen und Bescheid geben, **niemals** in einer Schleife neu
versuchen — jeder Versuch löst potenziell eine SMS aus und fällt bei Picnic
auf. Parallel geht eine Benachrichtigung mit dem Login-Befehl raus.

**Exit 3 — ein Händler nicht erreichbar.** Mit den vorhandenen Daten
weiterarbeiten, aber im Ergebnis erwähnen, welcher Händler fehlt.

**Picnic-Token.** `picnic.py` legt sein Token und eine Geräte-ID unter
`~/.config/picnic/token.json` ab (0600), ausserhalb des Projektordners. Gibt
es zusätzlich ein Rückfallskript mit eigener Session, repariert ein Login nur
**einen** der beiden Wege. Welcher gemeint ist, steht im Fehlertext:
`picnic-neu` ist der Hauptweg, `picnic` der Rückfall.

**Meldung „Abruf mit Einschränkungen".** Der Lauf war erfolgreich, aber mit
Befunden, die die Daten entwerten — eine Aktionsgruppe ohne Antwort, ein nicht
erkannter Mengenrabatt, oder ein Rückfall auf das Rückfallskript. Letzteres ist die
tückischste Variante: greift der Rückfall jede Woche unbemerkt, funktioniert die
Planung weiter, während der primäre Weg dauerhaft kaputt ist. Deshalb geht jede
`HINWEIS`-Zeile aus dem Abruf als Benachrichtigung raus, nicht nur ins Cronlog.

**Meldung „auffällig wenige Treffer".** Kein Exitcode, sondern eine eigene
Benachrichtigung: der Abruf war technisch erfolgreich, liefert aber über 25 %
weniger Angebote als beim letzten Lauf. Das ist die Absicherung gegen stillen
Mengenverlust — ein fehlendes Flag am Abrufskript, eine geänderte API-Antwort.
Der Snapshot wird trotzdem geschrieben, die Planung läuft also weiter, nur auf
schmalerer Grundlage. Schwelle: `EINBRUCH_SCHWELLE` in `angebote_cron.py`, Vorgabe `0.25`.
Eine wirklich dünne Angebotswoche löst das auch aus; einmal
quittieren und die 20-Stunden-Sperre hält es dann ruhig.

**`EDEKA_CLIENT_ID / EDEKA_CLIENT_SECRET fehlen`.** Die Client-Zugangsdaten
der Edeka-App stehen in `.env` (Vorlage `env.example.txt`), nicht im Code. Die
Skripte laden `.env` selbst; fehlt der Eintrag, ist die Datei unvollständig.

**`edeka: keine Markt-ID`.** `config.toml` fehlt oder `[edeka] gln` ist leer.

**Edeka-Timeout.** Prüfen, ob `--ipv4` gesetzt war. Zur Diagnose:
`python3 edeka.py --diagnose`.

**Leeres Ergebnis bei Edeka trotz `--min-rabatt`.** Erwartetes Verhalten,
siehe oben. Stattdessen `--kriterium Superknüller` oder `--sort grundpreis`.

## Größenordnung

Ein vollständiger Abruf liefert typischerweise 600 bis 800 Angebote von Picnic
und rund 200 von einem Edeka-Markt. Kommt von Picnic nur etwa ein Drittel
weniger, lief der Abruf vermutlich ohne `--groups`.

Die Zahl der Aktionsgruppen schwankt wöchentlich.
Was zählt, ist `fetched == found`, nicht der absolute Wert.

Diese Zahlen von Hand zu prüfen ist nicht nötig: der Cron vergleicht jeden Lauf
pro Händler mit dem vorherigen und meldet einen Rückgang über 25 % selbst.
Sie sind der Anhaltspunkt für einen Abruf von Hand.

Für einen Wochenplan reichen die 30 bis 50 besten Positionen — arbeite mit
`--essen --sort grundpreis --limit 50`, statt die ganze Liste zu wälzen.

## Kochlog und Rezeptbestand

Im selben Ordner liegt `kochlog.py`. Es liest den Rezeptbestand aus dem
Rezeptordner (`config.toml`, `[pfade] rezepte`; überschreibbar mit
`REZEPTE_DIR`) und die Kochhistorie aus `kochlog.md` darin.

```bash
python3 kochlog.py faellig --tage 120 --json    # was lange nicht dran war
python3 kochlog.py kandidaten --json            # kompletter planbarer Bestand
python3 kochlog.py add "Käse-Lauch-Suppe mit Hack" --bewertung 4 --portionen 4
```

Der Bestand speist sich aus vier Quellen:

| `quelle` | Bedeutung |
|---|---|
| `karte` | eigene Rezeptkarte unter `eigene/`, mit `anker` |
| `extern` | Rezept von einer Website oder aus einem Buch, verlinkt |
| `idee` | Gericht ohne Rezept, nur Name |
| `buch` | Kochbuchregister mit `buch` und `seite` |

Was `config.toml` unter `[ernaehrung]` ausschliesst, und Getränke sind
standardmäßig herausgefiltert. Buchrezepte erscheinen bei `faellig` nur mit
`--mit-buch`, sonst überdecken die vielen nie geloggten Buchtitel die
eigentliche Antwort.

**Beim Loggen:** Wenn beiläufig erwähnt wird, was es gab, eine Zeile
anhängen — `add` findet Rezepte auch unscharf und schreibt den korrekten
Link. Nie eine Rezeptkarte um ein "zuletzt gekocht" ergänzen, der Log ist die
einzige Wahrheit dafür.

**Beim Planen:** `anker` aus den Karten gegen die Angebotsliste halten,
`tage_her` gegen Wiederholung. Ein Gericht der letzten drei Wochen bekommt
Abzug, eines seit über vier Monaten einen Bonus.
