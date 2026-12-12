# agent-sandbox

Julkinen hiekkalaatikko Claude-agenttitiimin pilotille ja agenttivalmiin repon malli.

- Tehtävä annetaan issuena. Omistajan lisäämä label `agent-ready` käynnistää agentin, ja `agent-night` jättää tehtävän yöajoon.
- Pipelinen valitsee label `pipeline:research`, `pipeline:quick` (oletus) tai `pipeline:tiimi`.
- Säännöt: yhteiset [`AGENTS.md`](AGENTS.md) (Claude ja Codex) ja Claude-kohtaiset [`CLAUDE.md`](CLAUDE.md). Suunta: [`docs/roadmap.md`](docs/roadmap.md).
- Automaatio (`.github/workflows/`):
  - `agent-dispatch.yml` käynnistää agentin labelista ja hoitaa yöjonon.
  - `ci.yml` ajaa testit.
  - `merge-bot.yml` mergeää ehdot täyttävät agentin PR:t ja pysäyttää jonon, kun main on rikki. Tila valitaan repomuuttujalla `MERGE_BOT_MODE` (`off`, `dry-run` tai `merge`).
  - `vahti.yml` hälyttää, jos agentin tili päivittää mainia suoraan.
- Luettavaksi (botin mergeämät, lukematta): hae `is:pr is:merged label:automerged -label:luettu`.
- Repo on julkinen, joten tänne ei laiteta mitään salaista.

Testit: `python3 -m unittest discover -s tests -t . -v` · savutesti: `bash scripts/agent-init.sh --smoke`
