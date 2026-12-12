#!/usr/bin/env python3
"""Merge-botti, katkaisija ja vahti agentin PR:ille (taso B).

Ajetaan vain oletushaarasta: workflow_run (CI valmis), workflow_dispatch ja push mainiin
(vahti). PR:n koodia ei koskaan ajeta eikä checkoutata. Päätöslogiikka on puhtaissa
funktioissa (forbidden_files, removed_tests, summarize_*, evaluate, vahti_alarm), joita
test_merge_bot.py testaa. Vain standardikirjasto.

Tila (repomuuttuja MERGE_BOT_MODE):
  off      ei tee mitään
  dry-run  oletus: arvioi ja kommentoi, ei mergeä eikä päivitä haaroja
  merge    mergeää ehdot täyttävät agentin PR:t ja päivittää jäljessä olevat haarat

GITHUB_TOKENin tekemät pushit ja mergeet eivät käynnistä push- tai pull_request-workflow'ta,
joten botti käynnistää CI:n itse workflow_dispatchilla (sallittu GITHUB_TOKENille).

Codex-katselmointi (repomuuttuja CODEX_REVIEW = off | required):
  required  merge vasta, kun Codexin katselmointi samalle commitille on valmis eikä siinä ole
            ratkaisemattomia löydöksiä. Codex ei hyväksy botin pyyntöä, joten `@codex review`
            kirjoitetaan omistajan tokenilla (CODEX_REQUEST_TOKEN, vain tämän repon PR:t).
            Löydökset, aikaraja ja muokattu tila ohjaavat PR:n omistajalle: korjausajon
            käynnistää omistaja (agent-ready). Botti ei käynnistä agenttia.
"""

from __future__ import annotations

import fnmatch
import json
import os
import posixpath
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

API = "https://api.github.com"
CI_WORKFLOW = "ci.yml"
LABEL_MAIN_BROKEN = "main-rikki"
LABEL_OPT_OUT = "ei-automergea"
LABEL_MERGED = "automerged"
LABEL_HUMAN = "needs-human"
MARK_CI_ISSUE = "<!-- merge-bot:main-ci -->"
MARK_VAHTI_ISSUE = "<!-- merge-bot:vahti -->"
BOT_LOGIN = "github-actions[bot]"
BOT_EMAIL = "41898282+github-actions[bot]@users.noreply.github.com"
ZERO_SHA = "0" * 40
# Codex: REST-login päättyy [bot], GraphQL-login ei.
CODEX_LOGINS = {"chatgpt-codex-connector", "chatgpt-codex-connector[bot]"}
CODEX_STATE_RE = re.compile(r"<!-- codex-review-state:v1 (\{.*?\}) -->", re.S)
CODEX_REQUEST_BODY = "@codex review"
CODEX_TIMEOUT = 30 * 60      # pyynnöstä valmiiseen katselmointiin

# Polut, joita agentin PR ei saa muuttaa ilman omistajaa. Kuvio ilman kauttaviivaa
# verrataan tiedoston nimeen missä tahansa kansiossa, kauttaviivallinen koko polkuun
# (fnmatch: * vastaa myös kauttaviivaa).
FORBIDDEN = (
    # Agentin ohjeet, asetukset ja automaatio: agentti ei saa muuttaa omia sääntöjään.
    ".github/*", ".claude/*", "*/.claude/*", ".codex/*", "*/.codex/*",
    "CLAUDE.md", "CLAUDE.local.md", "AGENTS.md", "AGENTS.override.md", ".mcp.json",
    "scripts/agent-init.sh", "docs/roadmap.md", "CODEOWNERS",
    # Deploy, infra ja tietokanta.
    "wrangler.*", "deploy/*", "*/deploy/*", "migrations/*", "*/migrations/*",
    "Dockerfile", "docker-compose*", "compose.y*ml",
    # Riippuvuudet ja build (toimitusketju).
    "package.json", "package-lock.json", "npm-shrinkwrap.json", "bun.lock", "bun.lockb",
    "pnpm-lock.yaml", "yarn.lock", ".npmrc", "requirements*.txt", "pyproject.toml",
    "poetry.lock", "uv.lock", "Pipfile*", "setup.py", "setup.cfg", "Makefile",
    # Salaisuudet.
    ".env*", "*.pem", "*.key",
)
TEST_FILES = (
    "tests/*", "*/tests/*", "test/*", "*/test/*", "__tests__/*", "*/__tests__/*",
    "test_*.py", "*_test.py", "*.test.*", "*.spec.*",
)
BAD_CONCLUSIONS = {"failure", "timed_out", "cancelled", "action_required", "startup_failure"}
COMPARE_FILE_LIMIT = 300   # compare-API palauttaa enintään 300 tiedostoa


# ------------------------------------------------------------------ puhtaat funktiot

def _match(path: str, patterns) -> bool:
    base = posixpath.basename(path)
    for pat in patterns:
        if fnmatch.fnmatchcase(path if "/" in pat else base, pat):
            return True
    return False


def parse_patterns(text: str | None) -> tuple:
    if not text:
        return ()
    parts = (p.strip() for p in text.replace("\n", ",").split(","))
    return tuple(p for p in parts if p)


def forbidden_files(files, extra=()) -> list:
    patterns = FORBIDDEN + tuple(extra)
    hits = []
    for f in files:
        for path in (f.get("filename"), f.get("previous_filename")):
            if path and path not in hits and _match(path, patterns):
                hits.append(path)
    return hits


def removed_tests(files) -> list:
    """Poistetut testitiedostot ja testit, jotka on siirretty pois testikansiosta."""
    gone = []
    for f in files:
        name, prev, status = f.get("filename", ""), f.get("previous_filename"), f.get("status")
        if status == "removed" and _match(name, TEST_FILES):
            gone.append(name)
        elif status == "renamed" and prev and _match(prev, TEST_FILES) and not _match(name, TEST_FILES):
            gone.append(prev)
    return gone


def summarize_ci(runs) -> str:
    """CI-workflow'n tila commitille: success | pending | failure | missing (uusin ajo ratkaisee)."""
    if not runs:
        return "missing"
    newest = max(runs, key=lambda r: (r.get("run_started_at") or r.get("created_at") or "", r.get("id", 0)))
    if newest.get("status") != "completed":
        return "pending"
    return "success" if newest.get("conclusion") == "success" else "failure"


def summarize_checks(check_runs, combined_status) -> str:
    """Kaikkien tarkistusten tila: success | pending | failure."""
    state = "success"
    for c in check_runs or []:
        if c.get("status") != "completed":
            state = "pending"
        elif c.get("conclusion") in BAD_CONCLUSIONS:
            return "failure"
    if combined_status and combined_status.get("total_count", 0) > 0:
        s = combined_status.get("state")
        if s in ("failure", "error"):
            return "failure"
        if s == "pending":
            state = "pending"
    return state


def evaluate(pr, files, ci, checks, behind_by, mergeable, main_broken, cfg):
    """Päättää, mitä agentin PR:lle tehdään.

    Palauttaa (toiminto, syyt). Toiminto on jokin näistä:
      skip     ei botin asia (ei agentin PR, luonnos, opt-out)
      block    ehdot eivät täyty pysyvästi tälle commitille: omistajalle
      wait     odotetaan (CI kesken tai punainen, main rikki)
      run_ci   commitilla ei ole CI-ajoa: käynnistä se
      update   haara on jäljessä: päivitä ja aja CI uudelleen
      merge    kaikki ehdot täyttyvät
    """
    if (pr.get("user") or {}).get("login") != cfg["agent_login"]:
        return "skip", ["PR:n tekijä ei ole agentti"]
    if pr.get("state") != "open" or pr.get("draft"):
        return "skip", ["PR ei ole avoin tai on luonnos"]
    if (pr.get("base") or {}).get("ref") != cfg["default_branch"]:
        return "skip", ["PR ei kohdistu oletushaaraan"]
    if ((pr.get("head") or {}).get("repo") or {}).get("full_name") != cfg["repo"]:
        return "skip", ["PR tulee toisesta reposta"]
    if LABEL_OPT_OUT in {lbl.get("name") for lbl in pr.get("labels") or []}:
        return "skip", [f"label {LABEL_OPT_OUT}"]

    blockers = []
    hits = forbidden_files(files, cfg.get("extra_forbidden", ()))
    if hits:
        shown = ", ".join(f"`{h}`" for h in hits[:10])
        blockers.append(f"muuttaa suojattuja polkuja: {shown}" + (" …" if len(hits) > 10 else ""))
    gone = removed_tests(files)
    if gone:
        blockers.append("poistaa testejä: " + ", ".join(f"`{g}`" for g in gone[:10]))
    lines = int(pr.get("additions") or 0) + int(pr.get("deletions") or 0)
    if lines > cfg["max_lines"]:
        blockers.append(f"muutos on {lines} riviä (raja {cfg['max_lines']})")
    if len(files) >= COMPARE_FILE_LIMIT or int(pr.get("changed_files") or 0) > len(files):
        blockers.append("tiedostolista on epätäydellinen (liian monta tiedostoa)")
    if mergeable is False:
        blockers.append("konflikti oletushaaran kanssa: yhdistä `origin/main` haaraan")
    if blockers:
        return "block", blockers

    if ci == "missing":
        return "run_ci", ["commitilla ei ole CI-ajoa"]
    if ci == "pending" or checks == "pending":
        return "wait", ["CI on kesken"]
    if ci != "success" or checks == "failure":
        return "wait", ["CI ei ole vihreä"]
    if main_broken:
        return "wait", ["main on rikki"]
    if behind_by > 0:
        return "update", [f"haara on {behind_by} committia jäljessä oletushaarasta"]
    return "merge", []


def vahti_alarm(event, cfg) -> bool:
    """Päivittikö joku muu kuin omistaja (tai sallittu) oletushaaraa suoraan?

    Merge-botin GITHUB_TOKEN-mergeet eivät käynnistä push-ajoa, joten kaikki muut päivittäjät
    (agentin tili, sovellustunnukset) ovat poikkeamia. Sallitut: repomuuttuja VAHTI_ALLOW.
    """
    if event.get("ref") != f"refs/heads/{cfg['default_branch']}" or event.get("deleted"):
        return False
    sender = (event.get("sender") or {}).get("login")
    allowed = {cfg.get("owner")} | set(cfg.get("vahti_allow", ()))
    return not sender or sender not in allowed


def parse_codex_state(body):
    """Codexin yhteenvetokommentin konekielinen tila: code_review-osa tai None."""
    m = CODEX_STATE_RE.search(body or "")
    if not m:
        return None
    try:
        review = (json.loads(m.group(1)).get("code_review") or {})
    except (ValueError, AttributeError):
        return None
    return review if isinstance(review, dict) else None


def codex_comment_trusted(node) -> bool:
    """Kirjoittiko kommentin Codex, ja onko sitä muokannut vain Codex? Repon write-oikeudella voi
    muokata kenen tahansa kommenttia, joten tekijä ei yksin riitä."""
    if ((node.get("author") or {}).get("login")) not in CODEX_LOGINS:
        return False
    editor = (node.get("editor") or {}).get("login")
    if editor is not None and editor not in CODEX_LOGINS:
        return False
    edits = node.get("userContentEdits") or {}
    nodes = edits.get("nodes") or []
    if int(edits.get("totalCount") or 0) > len(nodes):
        return False   # kaikkia muokkauksia ei nähty
    return all(((e.get("editor") or {}).get("login")) in CODEX_LOGINS for e in nodes)


def codex_gate(comments, threads, sha, requested_at, now, owner, timeout=CODEX_TIMEOUT, threads_complete=True):
    """Codex-portti, kun muut mergen ehdot täyttyvät. comments ja threads ovat GraphQL-solmuja.

    Ratkaistuiksi merkityt löydökset hyväksytään vain, jos kaikki ketjut on nähty
    (threads_complete) ja Codexin ketjut on ratkaissut omistaja. Varovainen valinta: myös
    vanhan commitin ketju, jonka on ratkaissut joku muu, estää mergen. Omistaja voi purkaa
    eston avaamalla ketjun ja ratkaisemalla sen itse.

    Palauttaa (tulos, syy): clean | request | wait | findings | timeout | tampered.
    """
    states = []
    for node in comments or []:
        if ((node.get("author") or {}).get("login")) not in CODEX_LOGINS:
            continue
        state = parse_codex_state(node.get("body"))
        if state is None:
            continue
        if not codex_comment_trusted(node):
            return "tampered", "Codexin tilakommenttia on muokannut joku muu kuin Codex"
        if state.get("commit_sha") == sha:
            states.append(state)
    done = [st for st in states if st.get("status") == "completed"]
    if done:
        st = done[-1]
        if st.get("has_unresolved_findings") is True:
            return "findings", "Codexin katselmoinnissa on ratkaisemattomia löydöksiä"
        if st.get("has_unresolved_findings") is not False:
            return "wait", "Codexin tila on epäselvä"
        if st.get("has_any_findings"):
            # Löydökset on merkitty ratkaistuiksi ilman uutta committia: vain omistaja saa ohittaa ne.
            if not threads_complete:
                return "findings", "katselmointiketjuja on enemmän kuin botti näkee (yli 100)"
            for t in threads or []:
                first = (((t.get("comments") or {}).get("nodes") or [{}])[0].get("author") or {}).get("login")
                if first in CODEX_LOGINS and t.get("isResolved") and \
                        ((t.get("resolvedBy") or {}).get("login")) != owner:
                    return "findings", "Codexin löydöksen on merkinnyt ratkaistuksi joku muu kuin omistaja"
        return "clean", "Codexin katselmointi on valmis eikä siinä ole ratkaisemattomia löydöksiä"
    if requested_at is None:
        return ("wait", "Codexin katselmointi on käynnissä") if states else \
               ("request", "Codexin katselmointia ei ole pyydetty tälle commitille")
    if now - requested_at > timeout:
        return "timeout", f"Codexin katselmointi ei valmistunut {timeout // 60} minuutissa"
    return "wait", "Codexin katselmointi on pyydetty"


def already_commented(comments, marker) -> bool:
    """Onko botti jo kirjoittanut kommentin tällä merkillä? Muiden kommentit eivät kelpaa."""
    return any((c.get("user") or {}).get("login") == BOT_LOGIN and marker in (c.get("body") or "")
               for c in comments or [])


def load_cfg(env, event) -> dict:
    try:
        max_lines = int(env.get("MERGE_BOT_MAX_LINES") or 300)
    except ValueError:
        max_lines = 300
    repo_info = event.get("repository") or {}
    mode = (env.get("MERGE_BOT_MODE") or "dry-run").strip()
    codex = (env.get("CODEX_REVIEW") or "off").strip()
    return {
        "mode": mode if mode in ("off", "dry-run", "merge") else "dry-run",
        # Tuntematon arvo tulkitaan required-tilaksi: kirjoitusvirhe ei saa ohittaa katselmointia.
        "codex": "off" if codex == "off" else "required",
        "codex_token": env.get("CODEX_REQUEST_TOKEN") or "",
        "agent_login": (env.get("AGENT_LOGIN") or "vektori-agent").strip(),
        "owner": ((repo_info.get("owner") or {}).get("login") or env.get("GITHUB_REPOSITORY_OWNER") or "").strip(),
        "vahti_allow": parse_patterns(env.get("VAHTI_ALLOW")),
        "max_lines": max_lines,
        "extra_forbidden": parse_patterns(env.get("MERGE_BOT_EXTRA_FORBIDDEN")),
        "repo": env.get("GITHUB_REPOSITORY") or repo_info.get("full_name", ""),
        "default_branch": repo_info.get("default_branch") or "main",
        "server": env.get("GITHUB_SERVER_URL") or "https://github.com",
        "run_url": "{}/{}/actions/runs/{}".format(env.get("GITHUB_SERVER_URL") or "https://github.com",
                                                   env.get("GITHUB_REPOSITORY") or "", env.get("GITHUB_RUN_ID") or ""),
    }


# ------------------------------------------------------------------ GitHub-kutsut

class GhError(RuntimeError):
    pass


class Gh:
    def __init__(self, token: str, repo: str):
        self.token, self.repo = token, repo

    def request(self, method, path, body=None, params=None):
        url = path if path.startswith("https://") else f"{API}/repos/{self.repo}/{path}"
        if params:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers={
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "agent-merge-bot",
            **({"Content-Type": "application/json"} if data is not None else {}),
        })
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw, status, headers = resp.read(), resp.status, resp.headers
        except urllib.error.HTTPError as e:
            raw, status, headers = e.read(), e.code, e.headers
        try:
            payload = json.loads(raw) if raw else None
        except ValueError:
            payload = {"raw": raw[:500].decode(errors="replace")}
        return status, payload, headers

    def get(self, path, **params):
        status, data, _ = self.request("GET", path, params=params or None)
        if status >= 300:
            raise GhError(f"GET {path}: HTTP {status}: {str(data)[:300]}")
        return data

    def paginate(self, path, key=None, **params):
        params.setdefault("per_page", 100)
        url, items = path, []
        while url:
            status, data, headers = self.request("GET", url, params=params)
            if status >= 300:
                raise GhError(f"GET {url}: HTTP {status}: {str(data)[:300]}")
            items.extend(data[key] if key else data)
            url, params = _next_link(headers.get("Link")), None
        return items

    def graphql(self, query, **variables):
        status, data, _ = self.request("POST", f"{API}/graphql", body={"query": query, "variables": variables})
        if status >= 300 or not isinstance(data, dict) or data.get("errors"):
            raise GhError(f"GraphQL: HTTP {status}: {str((data or {}).get('errors', data))[:300]}")
        return data["data"]

    def call(self, method, path, body=None, ok=(200, 201, 202, 204)):
        status, data, _ = self.request(method, path, body=body)
        if status not in ok:
            raise GhError(f"{method} {path}: HTTP {status}: {str((data or {}).get('message', data))[:300]}")
        return data


def _next_link(link):
    for part in (link or "").split(","):
        if 'rel="next"' in part:
            return part[part.index("<") + 1:part.index(">")]
    return None


def log(msg):
    print(msg, flush=True)


# ------------------------------------------------------------------ toimenpiteet

def comment_once(gh, number, marker, text):
    comments = gh.paginate(f"issues/{number}/comments")
    if already_commented(comments, marker):
        return False
    gh.call("POST", f"issues/{number}/comments", {"body": f"{marker}\n{text}"})
    return True


def add_label(gh, number, label):
    gh.call("POST", f"issues/{number}/labels", {"labels": [label]})


def block_once(gh, number, marker, text):
    """Ohjaa PR:n omistajalle kerran per merkki. Label lisätään ennen kommenttia: jos label
    kaatuu, kommenttia ei synny ja seuraava ajo yrittää molempia uudelleen."""
    if already_commented(gh.paginate(f"issues/{number}/comments"), marker):
        return False
    add_label(gh, number, LABEL_HUMAN)
    gh.call("POST", f"issues/{number}/comments", {"body": f"{marker}\n{text}"})
    return True


def dispatch_ci(gh, ref):
    gh.call("POST", f"actions/workflows/{CI_WORKFLOW}/dispatches", {"ref": ref})
    log(f"CI käynnistetty haaralle {ref}")


def breaker_issues(gh, marks=(MARK_CI_ISSUE, MARK_VAHTI_ISSUE)):
    """Botin itse avaamat katkaisijaissuet. Labelia ei käytetä hakuun: agentti voisi lisätä
    tai poistaa sen, mutta ei kirjoittaa issueta botin nimissä."""
    issues = gh.paginate("issues", state="open")
    return [i for i in issues if "pull_request" not in i and (i.get("user") or {}).get("login") == BOT_LOGIN
            and any(m in (i.get("body") or "") for m in marks)]


def main_is_broken(gh) -> bool:
    return bool(breaker_issues(gh))


def pr_state(gh, number):
    pr = gh.get(f"pulls/{number}")
    for _ in range(4):
        if pr.get("mergeable") is not None or pr.get("state") != "open":
            break
        time.sleep(3)
        pr = gh.get(f"pulls/{number}")
    return pr


def process_pr(gh, number, cfg, broken):
    pr = pr_state(gh, number)
    if (pr.get("user") or {}).get("login") != cfg["agent_login"]:
        return
    sha = pr["head"]["sha"]
    # Tiedostot, rivit, CI ja merge (sha-parametri) sidotaan samaan committiin. PR:n files-lista
    # kuvaisi hakuhetken headia, joka voi olla eri kuin tarkistettu commit.
    cmp = gh.get(f"compare/{cfg['default_branch']}...{sha}")
    files = cmp.get("files") or []
    view = dict(pr, additions=sum(int(f.get("additions") or 0) for f in files),
                deletions=sum(int(f.get("deletions") or 0) for f in files))
    ci = summarize_ci(gh.get(f"actions/workflows/{CI_WORKFLOW}/runs", head_sha=sha, per_page=20)["workflow_runs"])
    checks = summarize_checks(gh.get(f"commits/{sha}/check-runs", per_page=100)["check_runs"],
                              gh.get(f"commits/{sha}/status"))
    action, reasons = evaluate(view, files, ci, checks, cmp.get("behind_by", 0), pr.get("mergeable"), broken, cfg)
    log(f"PR #{number} ({sha[:7]}): {action} {'; '.join(reasons)}")
    if action == "wait":
        notify_wait(gh, view, ci, checks, broken)
        return
    if action == "merge" and cfg.get("codex") == "required" and not codex_review_step(gh, view, cfg):
        return
    act(gh, view, action, reasons, cfg)


CODEX_QUERY = """
query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      comments(last: 100) {
        nodes { author { login } body editor { login }
                userContentEdits(first: 100) { totalCount nodes { editor { login } } } }
      }
      reviewThreads(first: 100) {
        totalCount
        nodes { isResolved resolvedBy { login } comments(first: 1) { nodes { author { login } } } }
      }
    }
  }
}
"""


def codex_review_step(gh, pr, cfg):
    """Codex-portti mergen edessä. Palauttaa True, jos merge saa jatkua."""
    number, sha = pr["number"], pr["head"]["sha"]
    owner_name, repo_name = cfg["repo"].split("/", 1)
    data = gh.graphql(CODEX_QUERY, owner=owner_name, name=repo_name, number=number)
    node = data["repository"]["pullRequest"]
    marker = f"<!-- merge-bot:codex-request:{sha} -->"
    requested = [c for c in gh.paginate(f"issues/{number}/comments")
                 if (c.get("user") or {}).get("login") == BOT_LOGIN and marker in (c.get("body") or "")]
    requested_at = _epoch(requested[0]["created_at"]) if requested else None
    threads = node["reviewThreads"]
    result, reason = codex_gate(node["comments"]["nodes"], threads["nodes"], sha, requested_at, time.time(),
                                cfg["owner"], threads_complete=int(threads.get("totalCount") or 0) <= len(threads["nodes"]))
    log(f"PR #{number} ({sha[:7]}): Codex {result}: {reason}")
    if result == "clean":
        return True
    if result == "request":
        request_codex(gh, pr, cfg, marker)
    elif result in ("findings", "timeout", "tampered"):
        texts = {
            "findings": "**Codex löysi korjattavaa.** Lue Codexin katselmointi. Korjausajo: lisää `agent-ready` "
                        "tämän PR:n issueen, jolloin agentti jatkaa tätä PR:ää ja käsittelee löydökset. "
                        "Jos löydös on mielestäsi väärä, merkitse ketju ratkaistuksi: botti hyväksyy vain sinun ratkaisusi.",
            "timeout": "**Codexin katselmointi ei valmistunut.** Codexin kiintiö on ehkä lopussa. "
                       "Kirjoita `@codex review` uudelleen tai mergeä itse.",
            "tampered": "**Codexin tilakommenttia on muokannut joku muu kuin Codex.** Merge vaatii omistajan.",
        }
        block_once(gh, number, f"<!-- merge-bot:codex-{result}:{sha} -->",
                   f"{texts[result]}\n\n{reason} (commit `{sha[:7]}`).")
    return False


def request_codex(gh, pr, cfg, marker):
    """Pyytää Codexin katselmoinnin kerran per commit. Botin merkki kirjoitetaan ensin, jotta pyyntö
    lähtee enintään kerran ja aikaraja lasketaan siitä."""
    number, sha = pr["number"], pr["head"]["sha"]
    if cfg["mode"] != "merge":
        comment_once(gh, number, f"<!-- merge-bot:dry-codex:{sha} -->",
                     f"dry-run: muut ehdot täyttyvät commitille `{sha[:7]}`. Merge-tilassa pyytäisin Codexin katselmoinnin.")
        return
    if not cfg.get("codex_token"):
        block_once(gh, number, f"<!-- merge-bot:codex-token:{sha} -->",
                   "**Codex-katselmointi on pakollinen (CODEX_REVIEW), mutta CODEX_REQUEST_TOKEN puuttuu.** "
                   "Tallenna token environmentiin `routine` tai aseta CODEX_REVIEW=off.")
        return
    mark = gh.call("POST", f"issues/{number}/comments",
                   {"body": f"{marker}\nPyydän Codexin katselmoinnin commitille `{sha[:7]}` (omistajan tokenilla)."})
    status, data, headers = Gh(cfg["codex_token"], cfg["repo"]).request(
        "POST", f"issues/{number}/comments", body={"body": CODEX_REQUEST_BODY})
    if status != 201:
        # Merkki pois, jotta seuraava ajo yrittää uudelleen (esim. kun tokenin oikeudet on korjattu).
        mark_id = (mark or {}).get("id") if isinstance(mark, dict) else None
        if mark_id:
            try:
                gh.call("DELETE", f"issues/comments/{mark_id}")
            except GhError as e:
                log(f"::warning::Pyyntömerkin poisto epäonnistui: {e}")
        msg = (data or {}).get("message", "") if isinstance(data, dict) else ""
        needed = (headers or {}).get("X-Accepted-GitHub-Permissions") or ""
        block_once(gh, number, f"<!-- merge-bot:codex-token:{sha} -->",
                   f"**Codexin katselmointipyyntö epäonnistui** (HTTP {status}: {msg[:200]}"
                   + (f"; GitHub vaatii: `{needed[:100]}`" if needed else "") + "). "
                   "Tarkista CODEX_REQUEST_TOKENin oikeudet ja voimassaolo tai aseta CODEX_REVIEW=off. "
                   "Botti yrittää uudelleen seuraavalla ajolla.")


def notify_wait(gh, pr, ci, checks, broken):
    """Odotus on yleensä hiljainen. Kaksi poikkeusta, joissa kukaan muu ei herää."""
    number, sha = pr["number"], pr["head"]["sha"]
    if ci == "failure" and ((gh.get(f"commits/{sha}").get("author") or {}).get("login")) == BOT_LOGIN:
        # Botin haarapäivitys rikkoi CI:n: agentin ajo on jo päättynyt.
        block_once(gh, number, f"<!-- merge-bot:block:{sha} -->",
                   "**CI on punainen botin tekemän haarapäivityksen jälkeen.** Mainin muutokset eivät sovi "
                   "tämän PR:n kanssa yhteen. Omistaja päättää: korjaa itse tai anna agentille korjaustehtävä.")
    elif broken and ci == "success" and checks == "success":
        comment_once(gh, number, f"<!-- merge-bot:wait-main:{sha} -->",
                     "Merge odottaa: main on rikki (katso avoin main-rikki-issue). Merge jatkuu itsestään, "
                     "kun mainin CI on vihreä. Mainin korjaavan PR:n mergeää omistaja.")


def act(gh, pr, action, reasons, cfg):
    number, sha = pr["number"], pr["head"]["sha"]
    dry = cfg["mode"] != "merge"
    if action in ("skip", "wait"):
        return
    if action == "block":
        text = ("**Merge-botti ei mergeä tätä PR:ää automaattisesti.** Omistaja päättää.\n\n"
                + "\n".join(f"- {r}" for r in reasons)
                + f"\n\nCommit `{sha[:7]}`. Uusi push arvioidaan uudelleen.")
        block_once(gh, number, f"<!-- merge-bot:block:{sha} -->", text)
        return
    if action == "run_ci":
        updated = pr.get("updated_at") or ""
        if not updated or time.time() - _epoch(updated) < 120:
            log("PR päivittyi alle 2 min sitten: CI käynnistyy todennäköisesti itse.")
            return
        if dry:
            comment_once(gh, number, f"<!-- merge-bot:dry-ci:{sha} -->",
                         f"dry-run: commitilla `{sha[:7]}` ei ole CI-ajoa. Merge-tilassa käynnistäisin sen.")
            return
        dispatch_ci(gh, pr["head"]["ref"])
        return
    if action == "update":
        if dry:
            comment_once(gh, number, f"<!-- merge-bot:dry-update:{sha} -->",
                         f"dry-run: ehdot täyttyvät, mutta {reasons[0]}. Merge-tilassa päivittäisin haaran ja ajaisin CI:n.")
            return
        status, data, _ = gh.request("PUT", f"pulls/{number}/update-branch", {"expected_head_sha": sha})
        if status != 202:
            msg = (data or {}).get("message", "") if isinstance(data, dict) else ""
            block_once(gh, number, f"<!-- merge-bot:block:{sha} -->",
                       f"**Merge-botti ei saanut päivitettyä haaraa** (HTTP {status}: {msg[:200]}). "
                       "Yhdistä `origin/main` haaraan, niin botti arvioi PR:n uudelleen.")
            return
        new_sha = sha
        for _ in range(10):
            time.sleep(3)
            new_sha = gh.get(f"pulls/{number}")["head"]["sha"]
            if new_sha != sha:
                break
        if new_sha == sha:
            log("Haaran päivitys ei näkynyt 30 sekunnissa: seuraava ajo jatkaa.")
            return
        dispatch_ci(gh, pr["head"]["ref"])
        return
    if action == "merge":
        lines = int(pr.get("additions") or 0) + int(pr.get("deletions") or 0)
        if dry:
            comment_once(gh, number, f"<!-- merge-bot:dry-merge:{sha} -->",
                         f"dry-run: **kaikki ehdot täyttyvät** (CI vihreä commitille `{sha[:7]}`, ei suojattuja polkuja, "
                         f"{lines} riviä, haara ajan tasalla). Merge-tilassa mergeäisin tämän.")
            return
        status, data, _ = gh.request("PUT", f"pulls/{number}/merge", {
            "merge_method": "squash", "sha": sha, "commit_title": f"{pr['title']} (#{number})"})
        if status != 200:
            msg = (data or {}).get("message", "") if isinstance(data, dict) else ""
            block_once(gh, number, f"<!-- merge-bot:block:{sha} -->",
                       f"**Merge epäonnistui** (HTTP {status}: {msg[:200]}). Omistaja päättää.")
            return
        # Merge on tehty. Mainin CI ensin: GITHUB_TOKENin merge ei käynnistä push-ajoa, ja ilman
        # CI:tä katkaisija ei huomaa rikkinäistä mainia. Label ja kommentti parhaan yrityksen varassa.
        dispatch_ci(gh, cfg["default_branch"])
        human = LABEL_HUMAN in {lbl.get("name") for lbl in pr.get("labels") or []}
        for step in (lambda: add_label(gh, number, LABEL_MERGED),
                     # Aiempi esto (esim. Codexin löydös) on ratkaistu: needs-human pois mergetystä PR:stä.
                     *([lambda: gh.call("DELETE", f"issues/{number}/labels/{LABEL_HUMAN}")] if human else []),
                     lambda: gh.call("POST", f"issues/{number}/comments", {"body": (
                         f"Merge-botti mergesi PR:n: CI vihreä commitille `{sha[:7]}`, ei suojattuja polkuja, {lines} riviä. "
                         f"Muutos näkyy Luettavaksi-listassa, kunnes lisäät labelin `luettu`.")})):
            try:
                step()
            except GhError as e:
                log(f"::warning::PR #{number} mergetty, mutta jälkitoimi epäonnistui: {e}")


def _err(e):
    detail = getattr(e, "stderr", None) or e
    if isinstance(detail, bytes):
        detail = detail.decode("utf-8", errors="replace")
    return str(detail)[:400]


def _epoch(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def process_all(gh, cfg, only=None):
    broken = main_is_broken(gh)
    pulls = gh.paginate("pulls", state="open", base=cfg["default_branch"])
    for p in pulls:
        if only is not None and p["number"] != only:
            continue
        if (p.get("user") or {}).get("login") != cfg["agent_login"]:
            continue
        try:
            process_pr(gh, p["number"], cfg, broken)
        except GhError as e:
            log(f"::warning::PR #{p['number']}: {e}")


def git(*args):
    return subprocess.run(["git", "-c", f"user.name={BOT_LOGIN}", "-c", f"user.email={BOT_EMAIL}", *args],
                          check=True, capture_output=True, text=True).stdout.strip()


def branch_exists(gh, branch):
    status, _, _ = gh.request("GET", f"git/ref/heads/{branch}")
    return status == 200


def open_restore_pr(gh, cfg, branch, title, body, prepare):
    """Tekee haaran oletushaaran päälle, ajaa prepare()-gitkomennot ja avaa PR:n. Palauttaa PR-numeron."""
    if branch_exists(gh, branch):
        log(f"Haara {branch} on jo olemassa.")
        return None
    default = cfg["default_branch"]
    git("fetch", "--no-tags", "origin", default)
    git("checkout", "-B", branch, f"origin/{default}")
    prepare()
    git("push", "origin", f"HEAD:refs/heads/{branch}")
    pr = gh.call("POST", "pulls", {"title": title, "head": branch, "base": default, "body": body})
    dispatch_ci(gh, branch)
    return pr["number"]


def main_ci_state(gh, cfg):
    """Oletushaaran HEAD, sen CI-tila (success | failure | pending | missing) ja uusimman ajon URL.
    Peruttuja ja ohitettuja ajoja ei lasketa."""
    head = gh.get(f"commits/{cfg['default_branch']}")["sha"]
    runs = gh.get(f"actions/workflows/{CI_WORKFLOW}/runs", head_sha=head, per_page=20)["workflow_runs"]
    runs = [r for r in runs if r.get("event") != "pull_request"
            and r.get("conclusion") not in ("cancelled", "skipped", "neutral")]
    state = summarize_ci(runs)
    newest = max(runs, key=lambda r: (r.get("run_started_at") or r.get("created_at") or "", r.get("id", 0)), default={})
    return head, state, newest.get("html_url", "")


def check_main(gh, cfg):
    """Katkaisija. Ajetaan joka ajolla tilasta, ei tapahtumasta: syrjäytetty ajo ei hukkaa punaista mainia."""
    default = cfg["default_branch"]
    head, state, url = main_ci_state(gh, cfg)
    ci_issues = breaker_issues(gh, marks=(MARK_CI_ISSUE,))
    if state == "success":
        for i in ci_issues:
            gh.call("POST", f"issues/{i['number']}/comments",
                    {"body": f"Main on taas vihreä (commit `{head[:7]}`, {url}). Suljen issuen."})
            gh.call("PATCH", f"issues/{i['number']}", {"state": "closed"})
        return
    if state == "missing":
        commit = gh.get(f"commits/{head}")
        date = (commit.get("commit") or {}).get("committer", {}).get("date", "")
        if cfg["mode"] == "merge" and date and time.time() - _epoch(date) >= 120:
            dispatch_ci(gh, default)
        return
    if state != "failure":
        return
    if ci_issues:
        comment_once(gh, ci_issues[0]["number"], f"<!-- merge-bot:main-ci:{head} -->",
                     f"CI on edelleen punainen commitille `{head[:7]}`: {url}")
        return
    note = "Viimeisin commit ei ole merge-botin mergeämä agentin PR, joten palautus-PR:ää ei tehty."
    prs = gh.get(f"commits/{head}/pulls")
    merged = next((p for p in prs if (p.get("user") or {}).get("login") == cfg["agent_login"]
                   and LABEL_MERGED in {lbl.get("name") for lbl in p.get("labels") or []}), None)
    if merged and cfg["mode"] == "merge":
        try:
            num = open_restore_pr(
                gh, cfg, f"revert/{head[:7]}", f"Palauta: {merged['title']} (#{merged['number']})",
                f"Merge-botti: mainin CI punainen ({url}). Tämä PR palauttaa "
                f"agentin PR:n #{merged['number']}. Mergeä, jos vika johtuu siitä.",
                lambda: git("revert", "--no-edit", head))
            note = f"Palautus-PR: #{num}." if num else "Palautushaara on jo olemassa."
        except Exception as e:   # issue tehdään aina, vaikka palautus kaatuisi
            note = f"Palautus-PR:n teko epäonnistui: {_err(e)}"
    elif merged:
        note = f"dry-run: merge-tilassa avaisin palautus-PR:n agentin PR:lle #{merged['number']}."
    gh.call("POST", "issues", {
        "title": f"Main rikki: CI punainen ({head[:7]})",
        "labels": [LABEL_MAIN_BROKEN],
        "body": (f"{MARK_CI_ISSUE}\nCI epäonnistui oletushaarassa commitille `{head[:7]}`: {url}\n\n"
                 f"{note}\n\nNiin kauan kuin tämä issue on auki, dispatcher ei käynnistä uusia agentteja "
                 "(paitsi tälle issuelle) eikä merge-botti mergeä. Issue sulkeutuu itse, kun mainin CI on vihreä."),
    })


def handle_vahti(gh, event, cfg):
    if not vahti_alarm(event, cfg):
        log("Vahti: ei hälytystä.")
        return
    before, after = event.get("before", ZERO_SHA), event.get("after", "")
    sender = (event.get("sender") or {}).get("login") or "?"
    note = "Palautus-PR:ää ei tehty, koska aiempaa committia ei ole."
    if cfg["mode"] != "merge":
        note = f"dry-run: merge-tilassa avaisin palautus-PR:n, joka kumoaa muutoksen `{(before or '')[:7]}..{after[:7]}`."
    elif before and before != ZERO_SHA:
        def prepare():
            # Vain poikkeava muutos (before..after) kumotaan nykyisen mainin päältä, jotta
            # omistajan myöhemmät merget säilyvät. Konfliktissa git apply kaatuu: PR jää tekemättä.
            git("fetch", "--no-tags", "origin", before, after)
            patch = subprocess.run(["git", "diff", "--binary", before, after],   # tavuina: ei UTF-8-oletusta
                                   check=True, capture_output=True).stdout
            subprocess.run(["git", "apply", "-R", "--index"], input=patch, check=True, capture_output=True)
            git("commit", "--allow-empty", "-m", f"Vahti: kumoa {before[:7]}..{after[:7]}")
        try:
            num = open_restore_pr(
                gh, cfg, f"vahti/palautus-{after[:7]}", f"Vahti: kumoa {before[:7]}..{after[:7]}",
                f"{sender} päivitti oletushaaraa suoraan. Tämä PR kumoaa muutoksen {before[:7]}..{after[:7]}. "
                f"Vertaa: {cfg['server']}/{cfg['repo']}/compare/{before[:12]}...{after[:12]}", prepare)
            note = f"Palautus-PR: #{num}." if num else "Palautushaara on jo olemassa."
        except Exception as e:   # hälytysissue tehdään aina, vaikka palautus kaatuisi
            note = f"Palautus-PR:n teko epäonnistui: {_err(e)}"
    gh.call("POST", "issues", {
        "title": f"Vahti: {sender} päivitti {cfg['default_branch']}-haaraa suoraan",
        "labels": [LABEL_MAIN_BROKEN],
        "body": (f"{MARK_VAHTI_ISSUE}\n`{sender}` päivitti haaraa `{cfg['default_branch']}` ohi merge-botin "
                 f"(`{before[:7]}` → `{after[:7]}`). Ajo: {cfg['run_url']}\n\n{note}\n\n"
                 "Dispatcher ja merge-botti ovat pysähdyksissä, kunnes suljet tämän issuen. "
                 "Huom: push-workflow ajetaan pushatusta commitista, joten tämä vahti on pehmeä tarkistus."),
    })


def main(argv) -> int:
    event = json.load(open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8"))
    cfg = load_cfg(os.environ, event)
    if cfg["mode"] == "off":
        log("MERGE_BOT_MODE=off: ei toimenpiteitä.")
        return 0
    gh = Gh(os.environ["GH_TOKEN"], cfg["repo"])
    if argv[1:2] == ["vahti"]:
        handle_vahti(gh, event, cfg)
        return 0
    name = os.environ.get("GITHUB_EVENT_NAME", "")
    only = None
    try:
        check_main(gh, cfg)
    except GhError as e:
        log(f"::warning::Mainin tarkistus epäonnistui: {e}")
    if name == "workflow_dispatch":
        raw = ((event.get("inputs") or {}).get("pr") or "").strip()
        only = int(raw) if raw.isascii() and raw.isdecimal() else None
    elif name == "issue_comment":
        only = (event.get("issue") or {}).get("number")   # Codexin kommentti: vain tämä PR
    process_all(gh, cfg, only)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
