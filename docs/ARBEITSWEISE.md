# Arbeitsweise

Wie eine Änderung in dieses Repo kommt. Gilt für Menschen und für Agenten.

## Ablauf

1. **Issue** — beschreibt das Problem oder den Wunsch.
2. **Spec** — legt das gewünschte Verhalten an Beispielen fest
   (`docs/specs/`, Vorlage dort). Nur bei neuem oder geändertem Verhalten.
3. **Rot** — aus jedem Beispiel der Spec wird ein Test. Er muss scheitern, und
   zwar aus dem erwarteten Grund.
4. **Grün** — die kleinste Änderung, die den Test besteht.
5. **Aufräumen** — Code verbessern, Tests bleiben grün, Verhalten bleibt gleich.
6. **Pull Request** — nennt das Issue (`Closes #12`). Die Tests laufen
   automatisch. Gemergt wird mit Squash.

## Was braucht was?

| Änderung | Issue | Spec | Test | ADR |
|---|:-:|:-:|:-:|:-:|
| Fehltreffer in `synonyme.json` | – | – | ja, als Beispiel | – |
| Fehler im Code | ja | – | ja | – |
| Neues oder geändertes Verhalten | ja | ja | ja | – |
| Grundsatzentscheidung | ja | – | – | ja |
| Doku, Tippfehler, Abhängigkeiten | – | – | – | – |

Ein ADR (`docs/adr/`) lohnt sich, wenn die Entscheidung später jemand in Frage
stellen könnte und die Antwort nicht im Code steht.

## Tests

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt -r requirements-dev.txt
.venv/bin/pytest
```

- Tests gehen **nie ins Netz**; `tests/conftest.py` sperrt Verbindungen. Ein
  Test, der bei Picnic anfragt, könnte eine SMS auslösen (siehe ADR 0005).
- Tests hängen nicht an der eigenen `config.toml` und nicht an den eigenen
  Rezepten. Sie nutzen `beispiel/rezepte/`.
- Für den Bestand halten Tests das **heutige** Verhalten fest. Sie sagen nicht,
  dass es so bleiben soll. Ändert eine Spec es, ändert sich zuerst der Test.
- Bekannte Fehler stehen als `xfail` in den Tests. Wer den Fehler behebt,
  bekommt einen roten Test, bis die Markierung entfernt ist.

## Fehltreffer beheben

Die Beispiele stehen in `tests/synonyme_beispiele.json`, je Anker:

| Feld | Bedeutung |
|---|---|
| `ja` | Produkt muss als Treffer gelten |
| `nein` | Produkt darf kein Treffer sein |
| `offen_ja` | müsste treffen, tut es noch nicht |
| `offen_nein` | dürfte nicht treffen, tut es noch |

1. Produkt mit vollem Namen aus dem Angebot unter `nein` (oder `ja`) eintragen.
2. `pytest tests/test_synonyme.py` — muss scheitern.
3. `synonyme.json` anpassen. Regeln dafür stehen in `PLANER.md`.
4. Tests wieder laufen lassen. Scheitert ein anderes Beispiel, ist das neue
   Veto zu breit.

Fällt etwas auf, das gerade niemand behebt, kommt es unter `offen_…`.

## Was nie ins Repo gehört

Das Repo ist öffentlich, Issues und Pull Requests ebenso. Keine Namen, Orte,
Postleitzahlen, Markt-IDs, Tokens, Hostnamen und keine eigenen Rezepte. Vor
jedem Push läuft `gitleaks git -v`.
