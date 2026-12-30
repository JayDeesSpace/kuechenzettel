# 0002 — Synonymtabelle statt Embeddings

**Status:** angenommen · **Datum:** nachgetragen am 2026-12-30

## Kontext

Der Planer muss entscheiden, ob ein Angebot zu einer Zutat passt. Typische
Fehler sind Fertigprodukte, die eine Zutat im Namen tragen: Butterkäse ist keine
Butter, Tomatensuppe keine Tomate. Ein semantisches Modell hält solche Paare
gerade für ähnlich.

## Entscheidung

Die Zuordnung steht als lesbare Tabelle in `synonyme.json`: Muster, die
treffen, UND-Regeln und Vetos. Sie wächst **reaktiv**, also dann, wenn ein
konkreter Fehltreffer auffällt.

## Folgen

- Zu jedem Fehltreffer ist die verursachende Regel erkennbar und gezielt
  abstellbar (`planer.py --pruefe`).
- Kein Modell, kein Dienst, keine Kosten.
- Die Tabelle braucht laufende Pflege. Jede Korrektur kommt deshalb mit einem
  Beispiel in `tests/synonyme_beispiele.json`, damit sie nicht wieder verloren
  geht.
- Zu breite Vetos verwerfen still das Richtige. Beide Richtungen prüfen.
