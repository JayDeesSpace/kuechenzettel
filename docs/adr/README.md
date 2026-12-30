# Architekturentscheidungen

Warum das Projekt so gebaut ist, wie es ist. Ein ADR wird nicht umgeschrieben:
Gilt eine Entscheidung nicht mehr, ersetzt sie ein neuer ADR, und der alte
bekommt den Status „ersetzt durch …“. Vorlage: [`vorlage.md`](vorlage.md).

| Nr. | Entscheidung | Status |
|---|---|---|
| [0001](0001-grundpreis-als-vergleichsachse.md) | Der Grundpreis ist die Vergleichsachse | angenommen |
| [0002](0002-synonymtabelle-statt-embeddings.md) | Synonymtabelle statt Embeddings | angenommen |
| [0003](0003-cron-holt-agent-interpretiert.md) | Der Cron holt, der Agent interpretiert | angenommen |
| [0004](0004-kochlog-einzige-wahrheit.md) | Das Kochlog ist die einzige Wahrheit über Gekochtes | angenommen |
| [0005](0005-kein-automatischer-picnic-login.md) | Kein automatischer Picnic-Login | angenommen |
| [0006](0006-edeka-nur-mit-app-zugangsdaten.md) | Edeka nur mit App-Zugangsdaten | angenommen |
| [0007](0007-mindestmenge-nur-aus-dem-label.md) | Die Mindestmenge kommt nur aus dem Aktionslabel | angenommen |
| [0008](0008-rezept-sagt-inhalt-konfiguration-sagt-ausschluss.md) | Das Rezept sagt, was drin ist, die Konfiguration, was wegfällt | angenommen |

Die ADRs 0001 bis 0008 wurden am 2026-12-30 nachgetragen. Die Entscheidungen
selbst sind älter.
