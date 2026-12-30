# 0001 — Der Grundpreis ist die Vergleichsachse

**Status:** angenommen · **Datum:** nachgetragen am 2026-12-30

## Kontext

Picnic und Edeka führen verschiedene Produkte in verschiedenen Packungsgrößen.
Produktnamen lassen sich nicht gleichsetzen, und Rabattangaben fehlen je nach
Edeka-Region ganz. Ein Mengenangebot wie „2 für 1,99 €“ macht den
ausgezeichneten Stückpreis zusätzlich unbrauchbar.

## Entscheidung

Angebote werden über `base_price_eur` und `base_unit` verglichen, also in Euro
je Kilogramm oder Liter. Der Wert bezieht sich auf den **effektiven** Preis nach
Mengenrabatt. Der Grundpreis zum ausgezeichneten Preis steht daneben in
`list_base_price_eur`.

## Folgen

- Beide Händler sind ohne Produktabgleich vergleichbar.
- Stückware hat oft keinen Grundpreis und fällt aus dem Vergleich.
- Bei Konzentraten bezieht sich der Grundpreis auf die fertige Zubereitung und
  sieht zu günstig aus. Bei „ca. 300 g“ ist er eine Schätzung.
- Der Planer hält sich noch nicht daran: Er wählt den angezeigten Treffer nach
  dem höchsten Rabatt. Beschlossen am 2026-12-30: Produkte mit der Zutat im
  Namen zuerst, dann der Grundpreis, je Händler ein bester Treffer. Der Rabatt
  zählt nur noch im Score.
