# Rezeptordner — Format

`kochlog.py` und `planer.py` lesen einen Ordner mit einfachen Markdown-Dateien.
Ein lauffähiges Beispiel liegt unter `beispiel/rezepte/`.

```
rezepte/
  index.md                       Übersicht: eigene Karten und externe Rezepte
  ideen-und-noch-zu-erfassen.md  Gerichte ohne Rezept, nur Name
  kochlog.md                     Kochhistorie, wird von kochlog.py geschrieben
  anker.json                     Angebotsanker für Gerichte ohne eigene Karte
  eigene/*.md                    eigene Rezeptkarten
  extern/*.md                    Zutatenkarten zu fremden Rezepten (optional)
  kochbuecher/*.md               Kochbuchregister (Ordner darf auch buecher/ heissen)
  buecher/rezepte/*.md           Zutatenkarten zu Buchrezepten (optional)
```

Nichts davon ist Pflicht. Ohne `index.md` gibt es eben keine eigenen Karten,
ohne Kochbuchregister keine Buchrezepte.

## Rezeptkarte

```markdown
# Sahnige Nudelpfanne

**Klasse:** sehr schnell · **Portionen:** 3 · **Zeit:** ca. 20 Minuten
**Profil:** vegetarisch
**Angebotsanker:** Nudeln, Sahne, Champignons, Spinat, Reibekäse
**Weglassbar:** Pilze

## Zutaten
- 400 g Nudeln
- 250 g Champignons
- 200 ml Sahne

## Zubereitung
...
```

| Feld | Bedeutung |
|---|---|
| `Klasse` | Zeitaufwand: `sehr schnell`, `alltagstauglich`, `entspannt`, `Projekt/Gäste` — frei wählbar, `planer.py --klasse` filtert danach |
| `Angebotsanker` | Zutaten, nach denen in den Angeboten gesucht wird. Nur, was es realistisch im Angebot gibt — Gewürze und Backzutaten sind keine guten Anker |
| `Profil` | Freitext. Wo es keine Zutatenliste gibt, liest die Ernährungsprüfung hier mit („vegetarisch" schliesst Fleisch aus) |
| `Enthält` | optional: legt fest, welche Kategorien das Gericht enthält, und **ersetzt** die Ableitung aus den Zutaten. `keine` heisst: nichts davon |
| `Weglassbar` | optional: Kategorien, die man weglassen kann, ohne dass das Gericht kippt |

Die Felder dürfen in einer Zeile stehen, getrennt durch ` · `, oder je eine
Zeile haben. Die Zutatenliste unter `## Zutaten` wird für die Ernährungsprüfung
gelesen; eine Zeile mit „(optional)" oder „nach Belieben" gilt als weglassbar.

Kategorien: `fleisch` (umfasst `schwein`, `rind`, `gefluegel`, `lamm`, `wild`),
`fisch`, `meeresfruechte`, `pilze`, `nuesse`, `erdnuesse`, `sesam`, `alkohol`.
In `Enthält` und `Weglassbar` gehen auch natürliche Wörter („Hähnchen, Pilze").

## index.md

Markdown-Tabellen, erste Spalte der Name. Eigene Karten verlinken auf
`eigene/<datei>.md` — irgendwo in der Zeile:

```markdown
| Rezept | Klasse | Profil | Karte |
|---|---|---|---|
| Sahnige Nudelpfanne | sehr schnell | vegetarisch | [Karte](eigene/sahnige-nudelpfanne.md) |
```

Externe Rezepte ohne eigene Karte in einer weiteren Tabelle, vierte Spalte die
Quelle. Verneinungen im Profil werden verstanden: „Champignons werden
weggelassen" heisst, das Gericht wird ohne gekocht.

## Ideenliste

Aufzählung unter Überschriften; die Überschrift wird zum Profil.

```markdown
## Herzhaft

- Frikadellen mit Kartoffelsalat
- Chili con carne
```

## Kochbuchregister

Nur Titel und Seitenzahlen, kein Buchinhalt. Unter `## Rezeptregister` je
Kapitel eine Zeile:

```markdown
- **Suppen:** Kartoffelsuppe (12), Tomatensuppe (16)
- **Desserts:** Apfelstrudel (52; Mandeln), Grießbrei (54)
- **Basics:** Gemüsebrühe (60), Mürbeteig (62)
```

In Klammern nach der Seite ein Hinweis; `ausgeschlossen` sperrt das Rezept.
Kapitel namens Basics, Basis oder Grundrezepte gelten als Grundrezepte und
kommen nicht in den Wochenplan, Kapitel namens Drinks oder Getränke ebenso
nicht. Eine Zeile `- **Ausgeschlossen:** Rezept A, Rezept B` irgendwo in der
Datei sperrt mehrere Rezepte auf einmal.

## anker.json

Anker für externe Rezepte und Ideen. Schlüssel ist der Name in Kleinbuchstaben
mit Bindestrichen, Umlaute ausgeschrieben:

```json
{ "linsen-dal": ["Linsen", "Kokosmilch", "Tomaten"] }
```

## kochlog.md

Wird von `kochlog.py add` gepflegt. Eine Tabellenzeile pro Kochereignis:

```markdown
| Datum | Rezept | Portionen | Bewertung | Notiz |
|---|---|---:|---:|---|
| 2026-11-21 | [Kichererbsen-Gemüse-Curry](eigene/kichererbsen-gemuese-curry.md) | 2 | 4/5 | mit Kokosmilch |
```

Zum Anlaufen lohnt es sich, ein paar Gerichte mit geschätztem Datum
nachzutragen (`kochlog.py add "Name" --datum 2026-06-01`) — ohne Historie hat
der Rotationsteil des Scores keine Grundlage.
