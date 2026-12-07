# agent-sandbox

Julkinen hiekkalaatikko Claude-agenttitiimin pilotille.

- Tehtävä annetaan issuena. Omistajan lisäämä label `agent-ready` käynnistää agentin, ja `agent-night` jättää tehtävän yöajoon.
- Pipelinen valitsee label `pipeline:research`, `pipeline:quick` (oletus) tai `pipeline:tiimi`.
- Agentin säännöt ovat tiedostossa [`CLAUDE.md`](CLAUDE.md), ja dispatcher on [`.github/workflows/agent-dispatch.yml`](.github/workflows/agent-dispatch.yml).
- Repo on julkinen, joten tänne ei laiteta mitään salaista.

Testit: `python3 -m unittest discover -s tests -t . -v`
