# planer.py — Anleitung für den Agenten

Verbindet den Angebots-Snapshot mit den Angebotsankern der Rezepte und der
Kochhistorie. Liefert bewertete Vorschläge, keinen fertigen Wochenplan.

## Datenquellen

Der Cronjob (`angebote_cron.py`, siehe `ANGEBOTE.md`) schreibt neben die
Skripte:

| Datei | Inhalt |
|---|---|
| `snapshot.json` | alle Händler zusammen |
| `snapshot_picnic.json` | nur Picnic |
| `snapshot_edeka.json` | nur der konfigurierte Edeka-Markt |

Weitere Händler erzeugen automatisch eigene Dateien. Bei einem Teilausfall
bleibt die Datei des ausgefallenen Händlers auf dem letzten guten Stand, und
`snapshot.json` wird aus neuen plus letzten guten Daten zusammengesetzt.

Der Planer ruft **nichts** selbst ab. Ist `snapshot.json` älter als vier Tage,
ist vermutlich der Cron ausgefallen — melden und trotzdem damit arbeiten.

Der Snapshot enthält absichtlich **auch Non-Food** — so kann der Agent auch nach
Shampoo oder Katzenfutter gefragt werden. Der Planer filtert das beim Laden
selbst heraus (`ist_nonfood`, Muster aus `angebote.py`). Ohne diesen Filter
müsste jede Zutat ein Veto gegen jede Tierfuttermarke tragen — so traf
`Zucchini` Hundefutter mit Zucchini. Neue Drogerie- oder Tierfuttermarken gehören
deshalb in `NONFOOD_RE` in `angebote.py`, nicht in `synonyme.json`. Bei Edeka
greift zusätzlich `category` (`Tiernahrung`, `Drogerie`); Picnic liefert keine
Kategorie, dort ist der Markenname das einzige Signal.

## Aufrufe

```bash
python3 planer.py --json                      # Standard: 8 Vorschläge
python3 planer.py --json --anzahl 15
python3 planer.py --json --haendler picnic    # nur Lieferung
python3 planer.py --json --haendler edeka     # nur der Markt
python3 planer.py --json --klasse "sehr schnell"
python3 planer.py --json --mit-gemiedenen     # auch Gerichte mit gemiedenen,
                                              # aber weglassbaren Zutaten
python3 planer.py --json --inspiration 5
python3 planer.py --pruefe "Reibekäse"        # Matching nachvollziehen
python3 planer.py --vetokontrolle             # zu breite Vetos finden
python3 planer.py --ankercheck                # Ankerqualität prüfen
```

## Ausgabeformat

`--json` liefert ein **Objekt**, keine Liste:

```json
{ "vorschlaege": [ ... ], "inspiration": [ ... ] }
```

`vorschlaege` sind Gerichte mit mindestens einem Angebotstreffer.
`inspiration` enthält Gerichte, die per Definition keinen Treffer haben können
— Kochbuchrezepte und Ideen ohne Anker — sortiert danach, wie lange sie nicht
dran waren. Beide Teile gehören in die Antwort, die Inspiration knapper.

## Score

```
score = punkte_angebot + punkte_rotation + punkte_bewertung
```

- **punkte_angebot** — je Anker im Angebot 6 Punkte plus Rabattzuschlag (bis 8),
  gedeckelt bei 30. Der Deckel verhindert, dass lange Zutatenlisten allein durch
  Masse gewinnen. Bei 10 Punkten je Anker lag die Mehrheit der Rezepte am Deckel
  und war nicht mehr unterscheidbar — wenn wieder auffällig viele Vorschläge
  denselben Score tragen, ist das der erste Ort zum Nachsehen.
- **punkte_rotation** — von −15 (in den letzten drei Wochen gekocht) bis +14
  (über 240 Tage her). Nie geloggte Gerichte bekommen +6.
- **punkte_bewertung** — `(Note − 3) × 3`, nur bei vorhandener Bewertung.

**Scores sind zwischen Händlern nicht vergleichbar.** Nicht jede
Edeka-Regionalgesellschaft liefert Rabattdaten, dort fehlt der Rabattzuschlag durchgehend. Nur die Rangfolge
innerhalb eines Laufs ist aussagekräftig.

Der Score ist eine Sortierhilfe, kein Urteil. Ein Vorschlag mit Score 22 kann
der passendere sein, wenn er zum Wochentag passt.

## Präsentation

Nenne pro Vorschlag **warum** er kommt: welche Zutat gerade günstig ist und wie
lange es her war. Das ist der Nutzen, nicht die Rangliste.

Erwähne bei jedem Treffer mit `min_qty > 1`, dass der Preis erst ab dieser
Stückzahl gilt — das ist eine Kaufentscheidung, keine Fußnote.

Trenne Picnic und Edeka: Picnic wird geliefert, Edeka bedeutet hinfahren. Ein
leicht besserer Grundpreis rechtfertigt keinen Extraweg.

Prüfe die Trefferzeilen auf Plausibilität. Matcht ein Anker offensichtlich
Unsinn, sag es dazu und schlage das fehlende Veto vor — behaupte nicht, das
Gericht sei günstig.

## Was gefiltert wird

Was ausgeschlossen wird, steht in `config.toml` unter `[ernaehrung]`, nicht im
Code und nicht im Rezeptindex:

| Feld | Verhalten |
|---|---|
| `ausschliessen` | nie vorschlagen |
| `meiden` | nur mit `--mit-gemiedenen`, und nur wenn die Zutat weglassbar ist — dann mit Hinweis „X WEGLASSEN" |
| `pruefen` | vorschlagen, aber mit Hinweis „X prüfen" |

Was ein Gericht **enthält**, leitet `kochlog.py` aus Zutatenliste und
Angebotsankern ab (`kategorien.json`); nur wo es keine Zutatenliste gibt — Ideen,
externe Links, Buchregister —, aus Name und Profil. Verneinte Angaben zählen
nicht: „ohne Champignons" oder „Champignons werden weggelassen" heisst, das
Gericht wird ohne gekocht. Eine Zutat mit „(optional)" gilt als weglassbar.

Auf der Rezeptkarte lässt sich das festlegen:

```markdown
**Enthält:** Hähnchen, Pilze
**Weglassbar:** Pilze
```

`**Enthält:**` **ersetzt** die Ableitung — so korrigiert man einen Fehlgriff.
`**Enthält:** keine` heisst: nichts davon.

Unabhängig von der Konfiguration bleiben draussen:

| Kategorie | Verhalten |
|---|---|
| `ausgeschlossen` | per `**Ausgeschlossen:**` im Buchregister von Hand gesperrt |
| `grundrezept` | Saucen, Teige, Gewürzmischungen (Kapitel „Basics") |
| `getraenk` | Drinks-Kapitel |

Hinweise wie `PILZE WEGLASSEN` oder `Nüsse prüfen` stehen in der Ausgabe hinter
der Kopfzeile — weitergeben.

**Warum kommt X nie vor?** `python3 kochlog.py ausschluesse` listet jedes
Gericht, das nicht planbar ist, mit Grund. `--mit-pilzen` funktioniert weiter
als anderer Name für `--mit-gemiedenen`.

Die Kategorien sind eine Heuristik aus Zutatennamen und **kein Allergieschutz**.

## Diagnose

**`--pruefe <anker>`** zeigt, welche Angebote ein Anker trifft und welche die
Vetos verworfen haben. Erster Griff bei einem Fehltreffer.

`--pruefe` zeigt die eigenen Vetos des Schlüssels ausgeschrieben und die
globalen nur als Anzahl — sonst stehen in jedem Schlüssel 50 Zeilen. Was
global gilt, steht unter `_nicht_global` am Ende von `synonyme.json`.

**`--vetokontrolle`** listet alle durch Vetos verworfenen Angebote mit
auslösender Regel. Steht dort etwas, das man als die gemeinte Zutat kaufen
würde, ist das Veto zu breit und gehört **präzisiert, nicht gelöscht**
(`suppe` → `tomatensuppe`). Sonst kehren die alten Fehltreffer zurück.

**`--ankercheck`** meldet zwei Dinge:

- *Anker ohne Synonym-Schlüssel* — wirkungslos, bis sie in `synonyme.json`
  stehen. Häufigste Ursache ist aber ein schlechter Anker, nicht eine
  Tabellenlücke: Gewürze, Backzutaten und Spezialprodukte tauchen in deutschen
  Wochenangeboten nie auf und sind keine Angebotsanker.
- *Verdächtig breite Zuordnung* — der Anker löst auf, aber über ein viel
  kürzeres Muster oder nur über einen Teilstring. `nur ueber Teilstring` ist ein
  echter Prüfpunkt (so fiel „Rind" still auf `rinderrouladen`), die
  `ueber '<muster>'`-Zeilen sind meist Fehlalarm (`Dosentomaten → tomaten` ist
  richtig). Nicht jede Zeile abarbeiten.

Nach jedem Ankerimport `--ankercheck` laufen lassen.

## Synonymtabelle pflegen

`synonyme.json` wächst **reaktiv**: nicht vorausschauend ausbauen, sondern beim
konkreten Fehltreffer nachziehen. Wiederkehrendes Muster sind Fertigprodukte mit
einer Zutat im Namen — Tomatensuppe ist keine Tomate, Butterkäse keine Butter.

Ein Schlüssel hat drei Felder; mindestens einer der beiden Trefferwege muss da
sein, `nicht` ist optional:

```json
"fleischersatz": {
  "treffer": ["tofu", "green mountain"],
  "alle":    [[["vegan", "veget"], ["bratwurst", "frikadell", "chicken"]]],
  "nicht":   ["joghurtalternative", "buns"]
}
```

- **`treffer`** — Muster, die **allein** schon eindeutig sind. Sie greifen an
  einer Wortgrenze, damit `mett` nicht in „Limette" und `essig` nicht in
  „flüssig" steckt. Komposita mit dem Muster **vorne** („Hackfleischsoße")
  passen trotzdem.
  Steht das Muster im Kompositum **hinten** — „Rostbratwurst", „Fruchtjoghurt",
  „Hüttenkäse", „Kesselschinken" —, scheitert die Wortgrenze. Solche Muster
  bekommen ein `*` davor (`"*kaese"`) und werden dann als reiner Teilstring
  gesucht. Das ist nur für lange, eindeutige Wörter vertretbar: bei `lauch`
  wäre „Bärlauch" die Folge, bei `wiener` „Schlawiener". Aktuell mit `*`:
  `kaese`, `joghurt`, `bratwurst`, `hackfleisch`, `schinken`, `schnitzel`,
  `kotelett`, `ketchup`, `quark`, `nudeln`, `paprika`, `wuerstchen`,
  `bockwurst`.
- **`alle`** — UND-Regeln für Fälle, in denen **kein** Einzelwort taugt. Eine
  Regel ist eine Liste von Slots; aus jedem Slot muss eines der Muster im Namen
  vorkommen. Beispiel Fleischersatz: `vegan` allein findet Joghurtalternative,
  Müsli, Schokolade, Streusel, Burger Buns und Meerrettich; `bratwurst` allein
  findet das Original aus Fleisch. Erst die Kombination trifft. Mehrere Regeln
  pro Schlüssel sind ODER-verknüpft. Anders als bei `treffer` matchen die Muster
  hier als Teilstring ohne Wortgrenze — deshalb genügt `wuerst` für „Würstchen"
  und `veget` für „vegetarische".
- **`nicht`** — Vetos, Teilstring, gelten für beide Trefferwege.

Dazu ein Block `_nicht_global` am Ende der Datei, der für **jeden** Schlüssel
gilt: Babynahrung, Knabberzeug, Fertiggerichte, Pizza — alles, was nie die
gesuchte Zutat ist. Neue Vetos dieser Art gehören dorthin, nicht in jeden
Schlüssel kopiert — sonst fehlen sie genau in dem Schlüssel, der sie braucht. Will ein Schlüssel eines davon ausnahmsweise
nicht, listet er es unter `trotzdem`.

Die Schreibweise ist gleichgültig: Muster, Schlüsselnamen und Produktnamen
laufen durch dieselbe Normalisierung (klein, `ae/oe/ue/ss`, Bindestrich und
Schrägstrich zu Leerzeichen, siehe `textnorm.py`) — `hot dog` trifft also auch
„Hot-Dog".

Eine UND-Regel ist die **Ausnahme**, nicht der Normalfall. Sie lohnt sich nur,
wenn ein Attribut und ein Produktwort erst gemeinsam aussagekräftig sind. Alles
andere gehört in `treffer` plus Veto.

Anker werden über denselben Mechanismus aufgelöst, wobei der **längere gefundene
Text** gewinnt: „vegane Bratwurst" landet auf `fleischersatz` (vegan + bratwurst)
und nicht auf `bratwurst`. `--pruefe` zeigt die UND-Regeln als `und:`-Zeile mit,
und `--ankercheck` gibt bei einem Kombitreffer beide Muster aus (`vegan +
bratwurst`), sodass die Zuordnung nachvollziehbar bleibt.

## Grenzen

- Rund ein Drittel der Anker hat in einer typischen Woche kein Angebot. Normal,
  kein Defekt.
- Gerichte ohne Anker erscheinen nur im Inspirationsteil. Anker für Rezepte ohne
  eigene Karte stehen in `anker.json` im Rezeptordner bzw. in Zutatenkarten
  unter `extern/` und `buecher/rezepte/` (Format: `REZEPTE.md`).

## Nach dem Kochen

Wenn erwähnt wird, was es gab, direkt loggen:

```bash
python3 kochlog.py add "Käse-Lauch-Suppe mit Hack" --portionen 4 --bewertung 4 \
                   --notiz "mehr Muskat"
```

`add` findet Rezepte auch unscharf und schreibt den korrekten Link. Nie eine
Rezeptkarte um ein „zuletzt gekocht" ergänzen — `kochlog.md` ist die einzige
Wahrheit dafür. Ohne Log verliert der Rotationsteil des Scores seine Grundlage.
