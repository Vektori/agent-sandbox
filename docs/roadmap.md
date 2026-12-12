# Roadmap: agent-sandbox

Omistajan hyväksymä suunta. Agentti lukee tämän ajon alussa, mutta ei muokkaa sitä.

## Tavoite

Hiekkalaatikko, jossa agenttien työnkulku testataan ennen oikeita repoja: kortti → agentti → PR → CI → merge-botti → luettavaksi.

## Nyt (joulukuu 2026)

- `app/textutils.py`: pieniä, hyvin testattuja tekstifunktioita koetehtäviksi.
- Koetehtävät mittaavat kiintiön kulutusta per kortti: tavallinen funktio ja kaksiosainen jatkotehtävä, jossa toinen osa nojaa ensimmäisen muistiinpanoon.

## Periaatteet

- Vain Pythonin standardikirjasto.
- Jokaisella funktiolla on docstring ja yksikkötestit, myös reunatapauksille (tyhjä merkkijono, ääkköset, pitkät syötteet).
- Funktiot ovat puhtaita: ei tiedosto- eikä verkkokäsittelyä.

## Ei nyt

- Ulkoiset riippuvuudet, verkkokutsut, käyttöliittymä.
