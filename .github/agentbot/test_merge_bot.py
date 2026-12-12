"""Merge-botin testit. Ajo: python3 -m unittest discover -s .github/agentbot -v"""

import json
import os
import subprocess
import tempfile
import unittest
from unittest import mock

import merge_bot as mb

CFG = {
    "mode": "merge", "agent_login": "vektori-agent", "owner": "Vektori", "vahti_allow": (), "max_lines": 300, "extra_forbidden": (),
    "repo": "Vektori/agent-sandbox", "default_branch": "main",
    "server": "https://github.com", "run_url": "https://github.com/Vektori/agent-sandbox/actions/runs/1",
}


def pr(**over):
    base = {
        "number": 5, "title": "Lisää funktio", "state": "open", "draft": False,
        "user": {"login": "vektori-agent"}, "base": {"ref": "main"},
        "head": {"sha": "a" * 40, "ref": "claude/issue-4", "repo": {"full_name": "Vektori/agent-sandbox"}},
        "labels": [], "additions": 40, "deletions": 5, "changed_files": 2, "mergeable": True,
    }
    base.update(over)
    return base


FILES = [{"filename": "app/textutils.py", "status": "modified"},
         {"filename": "tests/test_textutils.py", "status": "modified"}]


def ev(p=None, files=FILES, ci="success", checks="success", behind=0, mergeable=True, broken=False, cfg=CFG):
    return mb.evaluate(p or pr(), files, ci, checks, behind, mergeable, broken, cfg)


class TestPatterns(unittest.TestCase):
    def test_protected_paths(self):
        for path in (".github/workflows/ci.yml", ".github/agentbot/merge_bot.py", ".claude/settings.json",
                     "sub/.claude/agents/x.md", "CLAUDE.md", "app/CLAUDE.md", "AGENTS.md", ".mcp.json",
                     "scripts/agent-init.sh", "docs/roadmap.md", "wrangler.jsonc", "web/wrangler.toml",
                     "deploy/update.sh", "db/migrations/001.sql", "package.json", "web/package.json",
                     "bun.lock", "requirements.txt", "requirements-dev.txt", "pyproject.toml",
                     ".env", ".env.production", "certs/server.pem", "Makefile", ".codex/config.toml"):
            with self.subTest(path=path):
                self.assertEqual(mb.forbidden_files([{"filename": path}]), [path])

    def test_ordinary_paths_allowed(self):
        for path in ("app/textutils.py", "tests/test_textutils.py", "docs/notes.md", "README.md",
                     "scripts/other.sh", "src/deploy_helper.py", "mypackage.json.md", "monkey.py"):
            with self.subTest(path=path):
                self.assertEqual(mb.forbidden_files([{"filename": path}]), [])

    def test_rename_out_of_protected_path_is_caught(self):
        f = [{"filename": "notes.md", "previous_filename": "AGENTS.md", "status": "renamed"}]
        self.assertEqual(mb.forbidden_files(f), ["AGENTS.md"])

    def test_extra_patterns(self):
        extra = mb.parse_patterns("src/billing/*,\n  *.sql ,")
        self.assertEqual(extra, ("src/billing/*", "*.sql"))
        self.assertEqual(mb.forbidden_files([{"filename": "src/billing/x.ts"}, {"filename": "a/b.sql"}], extra),
                         ["src/billing/x.ts", "a/b.sql"])
        self.assertEqual(mb.parse_patterns(None), ())

    def test_removed_tests(self):
        files = [{"filename": "tests/test_a.py", "status": "removed"},
                 {"filename": "app/x.py", "status": "removed"},
                 {"filename": "app/y.py", "previous_filename": "tests/test_y.py", "status": "renamed"},
                 {"filename": "tests/test_z.py", "previous_filename": "tests/test_old.py", "status": "renamed"},
                 {"filename": "web/a.test.ts", "status": "removed"}]
        self.assertEqual(mb.removed_tests(files), ["tests/test_a.py", "tests/test_y.py", "web/a.test.ts"])


class TestSummaries(unittest.TestCase):
    def test_ci_missing_pending_success_failure(self):
        self.assertEqual(mb.summarize_ci([]), "missing")
        self.assertEqual(mb.summarize_ci([{"id": 1, "status": "in_progress", "created_at": "2026-12-12T10:00:00Z"}]), "pending")
        self.assertEqual(mb.summarize_ci([{"id": 1, "status": "completed", "conclusion": "success"}]), "success")
        self.assertEqual(mb.summarize_ci([{"id": 1, "status": "completed", "conclusion": "cancelled"}]), "failure")

    def test_ci_newest_run_wins(self):
        runs = [{"id": 2, "status": "completed", "conclusion": "success", "run_started_at": "2026-12-12T10:05:00Z"},
                {"id": 1, "status": "completed", "conclusion": "failure", "run_started_at": "2026-12-12T10:00:00Z"}]
        self.assertEqual(mb.summarize_ci(runs), "success")
        runs[1]["run_started_at"] = "2026-12-12T10:10:00Z"
        self.assertEqual(mb.summarize_ci(runs), "failure")

    def test_checks(self):
        ok = {"status": "completed", "conclusion": "success"}
        self.assertEqual(mb.summarize_checks([ok, {"status": "completed", "conclusion": "skipped"}], None), "success")
        self.assertEqual(mb.summarize_checks([ok, {"status": "queued"}], None), "pending")
        self.assertEqual(mb.summarize_checks([{"status": "queued"}, {"status": "completed", "conclusion": "failure"}], None), "failure")
        # Tyhjä yhdistetty status on "pending" ilman tilastoja: ei saa estää.
        self.assertEqual(mb.summarize_checks([ok], {"state": "pending", "total_count": 0}), "success")
        self.assertEqual(mb.summarize_checks([ok], {"state": "failure", "total_count": 1}), "failure")
        self.assertEqual(mb.summarize_checks([ok], {"state": "pending", "total_count": 1}), "pending")


class TestEvaluate(unittest.TestCase):
    def test_happy_path_merges(self):
        self.assertEqual(ev(), ("merge", []))

    def test_skip_cases(self):
        cases = [pr(user={"login": "Vektori"}), pr(draft=True), pr(state="closed"), pr(base={"ref": "dev"}),
                 pr(head={"sha": "a" * 40, "ref": "x", "repo": {"full_name": "evil/fork"}}),
                 pr(head={"sha": "a" * 40, "ref": "x", "repo": None}),
                 pr(labels=[{"name": "ei-automergea"}])]
        for p in cases:
            with self.subTest(p=p):
                self.assertEqual(ev(p)[0], "skip")

    def test_block_cases(self):
        self.assertEqual(ev(files=FILES + [{"filename": "AGENTS.md", "status": "modified"}])[0], "block")
        self.assertEqual(ev(files=[{"filename": "tests/test_textutils.py", "status": "removed"}])[0], "block")
        self.assertEqual(ev(p=pr(additions=250, deletions=51))[0], "block")
        self.assertEqual(ev(p=pr(additions=250, deletions=50))[0], "merge")
        self.assertEqual(ev(mergeable=False)[0], "block")
        self.assertEqual(ev(p=pr(changed_files=5))[0], "block", "tiedostolista ei saa olla vajaa")

    def test_block_lists_all_reasons(self):
        action, reasons = ev(p=pr(additions=400), files=FILES + [{"filename": ".github/x.yml"}], mergeable=False)
        self.assertEqual(action, "block")
        self.assertEqual(len(reasons), 3)
        self.assertIn("`.github/x.yml`", reasons[0])

    def test_block_wins_over_pending_ci(self):
        self.assertEqual(ev(files=[{"filename": "CLAUDE.md"}], ci="pending")[0], "block")

    def test_mergeable_unknown_does_not_block(self):
        self.assertEqual(ev(mergeable=None)[0], "merge")

    def test_ci_states(self):
        self.assertEqual(ev(ci="missing")[0], "run_ci")
        self.assertEqual(ev(ci="pending")[0], "wait")
        self.assertEqual(ev(checks="pending")[0], "wait")
        self.assertEqual(ev(ci="failure")[0], "wait")
        self.assertEqual(ev(checks="failure")[0], "wait")

    def test_main_broken_waits(self):
        self.assertEqual(ev(broken=True)[0], "wait")

    def test_behind_updates(self):
        action, reasons = ev(behind=3)
        self.assertEqual(action, "update")
        self.assertIn("3 committia", reasons[0])

    def test_extra_forbidden_from_cfg(self):
        cfg = dict(CFG, extra_forbidden=("app/*",))
        self.assertEqual(ev(cfg=cfg)[0], "block")


class TestVahtiAndMisc(unittest.TestCase):
    def test_vahti_alarm(self):
        base = {"ref": "refs/heads/main", "sender": {"login": "Vektori"}}
        self.assertFalse(mb.vahti_alarm(base, CFG), "omistaja saa pushata")
        self.assertTrue(mb.vahti_alarm(dict(base, sender={"login": "vektori-agent"}), CFG))
        self.assertTrue(mb.vahti_alarm(dict(base, sender={"login": "dependabot[bot]"}), CFG), "kuka tahansa muu hälyttää")
        self.assertFalse(mb.vahti_alarm(dict(base, ref="refs/heads/claude/x", sender={"login": "vektori-agent"}), CFG))
        self.assertFalse(mb.vahti_alarm(dict(base, deleted=True, sender={"login": "vektori-agent"}), CFG))

    def test_vahti_alarm_without_sender_alarms(self):
        self.assertTrue(mb.vahti_alarm({"ref": "refs/heads/main"}, CFG))
        self.assertTrue(mb.vahti_alarm({"ref": "refs/heads/main", "sender": None}, CFG))
        self.assertTrue(mb.vahti_alarm({"ref": "refs/heads/main", "sender": {}}, CFG))

    def test_vahti_alarm_ignores_pusher(self):
        base = {"ref": "refs/heads/main"}
        self.assertFalse(mb.vahti_alarm(dict(base, sender={"login": "Vektori"}, pusher={"name": "vektori-agent"}), CFG))
        self.assertTrue(mb.vahti_alarm(dict(base, sender={"login": "vektori-agent"}, pusher={"name": "Vektori"}), CFG))

    def test_vahti_allow_list(self):
        cfg = dict(CFG, vahti_allow=("github-actions[bot]", "renovate[bot]"))
        base = {"ref": "refs/heads/main"}
        self.assertFalse(mb.vahti_alarm(dict(base, sender={"login": "renovate[bot]"}), cfg))
        self.assertFalse(mb.vahti_alarm(dict(base, sender={"login": "Vektori"}), cfg))
        self.assertTrue(mb.vahti_alarm(dict(base, sender={"login": "vektori-agent"}), cfg))

    def test_vahti_alarm_without_owner_in_cfg(self):
        cfg = {k: v for k, v in CFG.items() if k not in ("owner", "vahti_allow")}
        self.assertTrue(mb.vahti_alarm({"ref": "refs/heads/main", "sender": {"login": "x"}}, cfg))

    def test_vahti_alarm_custom_default_branch(self):
        cfg = dict(CFG, default_branch="trunk")
        self.assertTrue(mb.vahti_alarm({"ref": "refs/heads/trunk", "sender": {"login": "x"}}, cfg))
        self.assertFalse(mb.vahti_alarm({"ref": "refs/heads/main", "sender": {"login": "x"}}, cfg))

    def test_already_commented_only_counts_bot(self):
        m = "<!-- merge-bot:block:abc -->"
        self.assertFalse(mb.already_commented([{"user": {"login": "vektori-agent"}, "body": m}], m))
        self.assertTrue(mb.already_commented([{"user": {"login": "github-actions[bot]"}, "body": m + "\nx"}], m))
        self.assertFalse(mb.already_commented([], m))

    def test_load_cfg(self):
        cfg = mb.load_cfg({"MERGE_BOT_MODE": "MERGE!", "MERGE_BOT_MAX_LINES": "abc", "GITHUB_REPOSITORY": "o/r"},
                          {"repository": {"default_branch": "trunk"}})
        self.assertEqual(cfg["mode"], "dry-run", "tuntematon tila = dry-run")
        self.assertEqual(cfg["max_lines"], 300)
        self.assertEqual(cfg["default_branch"], "trunk")
        self.assertEqual(cfg["agent_login"], "vektori-agent")
        self.assertEqual(mb.load_cfg({"MERGE_BOT_MODE": "off"}, {})["mode"], "off")

    def test_load_cfg_owner_and_vahti_allow(self):
        event = {"repository": {"owner": {"login": "Vektori"}}}
        cfg = mb.load_cfg({"GITHUB_REPOSITORY_OWNER": "Other", "VAHTI_ALLOW": "a[bot], b\nc"}, event)
        self.assertEqual(cfg["owner"], "Vektori", "tapahtuman omistaja voittaa")
        self.assertEqual(cfg["vahti_allow"], ("a[bot]", "b", "c"))
        cfg = mb.load_cfg({"GITHUB_REPOSITORY_OWNER": " Fallback "}, {"repository": {"default_branch": "main"}})
        self.assertEqual(cfg["owner"], "Fallback")
        self.assertEqual(cfg["vahti_allow"], ())
        self.assertEqual(mb.load_cfg({}, {})["owner"], "")

    def test_next_link(self):
        link = '<https://api.github.com/x?page=2>; rel="next", <https://api.github.com/x?page=5>; rel="last"'
        self.assertEqual(mb._next_link(link), "https://api.github.com/x?page=2")
        self.assertIsNone(mb._next_link(None))


class FakeGh:
    """Tallentaa kutsut. Vastaukset: responses[(metodi, polku)] = (status, data)."""

    def __init__(self, responses=None, comments=None):
        self.calls, self.responses, self.comments = [], responses or {}, comments or []

    def request(self, method, path, body=None, params=None):
        self.calls.append((method, path, body))
        status, data = self.responses.get((method, path), (200, {}))
        return status, data, {}

    def get(self, path, **params):
        self.calls.append(("GET", path, params))
        return self.responses.get(("GET", path), (200, {}))[1]

    def paginate(self, path, key=None, **params):
        self.calls.append(("GET", path, params))
        if ("GET", path) in self.responses:
            return self.responses[("GET", path)][1]
        return self.comments if path.endswith("/comments") else []

    def call(self, method, path, body=None, ok=(200, 201, 202, 204)):
        self.calls.append((method, path, body))
        return self.responses.get((method, path), (200, {"number": 99}))[1]

    def posted(self, method, suffix):
        return [c for c in self.calls if c[0] == method and c[1].endswith(suffix)]


class TestAct(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(mb.time, "sleep")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_dry_run_merge_only_comments(self):
        gh = FakeGh()
        mb.act(gh, pr(), "merge", [], dict(CFG, mode="dry-run"))
        self.assertEqual(gh.posted("PUT", "/merge"), [])
        body = gh.posted("POST", "issues/5/comments")[0][2]["body"]
        self.assertIn("dry-run", body)
        self.assertIn("<!-- merge-bot:dry-merge:" + "a" * 40, body)

    def test_dry_run_comment_not_repeated(self):
        marker = "<!-- merge-bot:dry-merge:" + "a" * 40 + " -->"
        gh = FakeGh(comments=[{"user": {"login": "github-actions[bot]"}, "body": marker}])
        mb.act(gh, pr(), "merge", [], dict(CFG, mode="dry-run"))
        self.assertEqual(gh.posted("POST", "/comments"), [])

    def test_merge_squashes_with_sha_labels_and_runs_main_ci(self):
        gh = FakeGh({("PUT", "pulls/5/merge"): (200, {"merged": True})})
        mb.act(gh, pr(), "merge", [], CFG)
        put = gh.posted("PUT", "pulls/5/merge")[0][2]
        self.assertEqual(put["merge_method"], "squash")
        self.assertEqual(put["sha"], "a" * 40)
        self.assertEqual(gh.posted("POST", "issues/5/labels")[0][2], {"labels": ["automerged"]})
        self.assertEqual(gh.posted("POST", "ci.yml/dispatches")[0][2], {"ref": "main"})

    def test_merge_removes_needs_human_label(self):
        gh = FakeGh()
        mb.act(gh, pr(labels=[{"name": "needs-human"}]), "merge", [], CFG)
        self.assertTrue(gh.posted("DELETE", "issues/5/labels/needs-human"))
        gh2 = FakeGh()
        mb.act(gh2, pr(), "merge", [], CFG)
        self.assertEqual(gh2.posted("DELETE", "issues/5/labels/needs-human"), [])

    def test_merge_failure_blocks_without_dispatch(self):
        gh = FakeGh({("PUT", "pulls/5/merge"): (405, {"message": "Repository rule violations found"})})
        mb.act(gh, pr(), "merge", [], CFG)
        self.assertIn("Repository rule violations", gh.posted("POST", "issues/5/comments")[0][2]["body"])
        self.assertEqual(gh.posted("POST", "issues/5/labels")[0][2], {"labels": ["needs-human"]})
        self.assertEqual(gh.posted("POST", "/dispatches"), [])

    def test_block_comments_once_and_labels(self):
        gh = FakeGh()
        mb.act(gh, pr(), "block", ["muuttaa suojattuja polkuja: `AGENTS.md`"], CFG)
        self.assertIn("AGENTS.md", gh.posted("POST", "issues/5/comments")[0][2]["body"])
        self.assertEqual(gh.posted("POST", "issues/5/labels")[0][2], {"labels": ["needs-human"]})

    def test_update_success_dispatches_ci_on_head_branch(self):
        gh = FakeGh({("PUT", "pulls/5/update-branch"): (202, {}),
                     ("GET", "pulls/5"): (200, {"head": {"sha": "b" * 40}})})
        mb.act(gh, pr(), "update", ["haara on 1 committia jäljessä oletushaarasta"], CFG)
        self.assertEqual(gh.posted("PUT", "update-branch")[0][2], {"expected_head_sha": "a" * 40})
        self.assertEqual(gh.posted("POST", "ci.yml/dispatches")[0][2], {"ref": "claude/issue-4"})

    def test_update_conflict_blocks(self):
        gh = FakeGh({("PUT", "pulls/5/update-branch"): (422, {"message": "merge conflict"})})
        mb.act(gh, pr(), "update", ["x"], CFG)
        self.assertIn("merge conflict", gh.posted("POST", "issues/5/comments")[0][2]["body"])
        self.assertEqual(gh.posted("POST", "/dispatches"), [])

    def test_update_dry_run_does_not_touch_branch(self):
        gh = FakeGh()
        mb.act(gh, pr(), "update", ["haara on 2 committia jäljessä oletushaarasta"], dict(CFG, mode="dry-run"))
        self.assertEqual(gh.posted("PUT", "update-branch"), [])

    def test_run_ci_waits_for_recently_updated_pr(self):
        gh = FakeGh()
        mb.act(gh, pr(updated_at="2999-01-01T00:00:00Z"), "run_ci", [], CFG)
        self.assertEqual(gh.posted("POST", "/dispatches"), [])

    def test_run_ci_dispatches_for_old_pr(self):
        gh = FakeGh()
        mb.act(gh, pr(updated_at="2020-01-01T00:00:00Z"), "run_ci", [], CFG)
        self.assertEqual(gh.posted("POST", "ci.yml/dispatches")[0][2], {"ref": "claude/issue-4"})

    def test_run_ci_without_updated_at_waits(self):
        gh = FakeGh()
        mb.act(gh, pr(), "run_ci", [], CFG)
        self.assertEqual([c for c in gh.calls if c[0] != "GET"], [])

    def test_run_ci_dry_run_comments_once_instead_of_dispatching(self):
        gh = FakeGh()
        mb.act(gh, pr(updated_at="2020-01-01T00:00:00Z"), "run_ci", [], dict(CFG, mode="dry-run"))
        self.assertEqual(gh.posted("POST", "/dispatches"), [])
        self.assertIn("dry-run", gh.posted("POST", "issues/5/comments")[0][2]["body"])

    def test_skip_and_wait_do_nothing(self):
        for action in ("skip", "wait"):
            gh = FakeGh()
            mb.act(gh, pr(), action, [], CFG)
            self.assertEqual([c for c in gh.calls if c[0] != "GET"], [])




SHA = "a" * 40
CFILES = [{"filename": "app/textutils.py", "status": "modified", "additions": 30, "deletions": 3},
          {"filename": "tests/test_textutils.py", "status": "modified", "additions": 10, "deletions": 2}]


class ListGh(FakeGh):
    """FakeGh, joka osaa myös sivutetut listat (lists[polku]) ja GhError-virheet (fail[(metodi, polku)])."""

    def __init__(self, responses=None, comments=None, lists=None, fail=()):
        super().__init__(responses, comments)
        self.lists, self.fail = lists or {}, set(fail)

    def _check(self, method, path):
        if (method, path) in self.fail:
            raise mb.GhError(f"{method} {path}: HTTP 500")

    def get(self, path, **params):
        self._check("GET", path)
        return super().get(path, **params)

    def call(self, method, path, body=None, ok=(200, 201, 202, 204)):
        self._check(method, path)
        return super().call(method, path, body, ok)

    def paginate(self, path, key=None, **params):
        self._check("GET", path)
        if path in self.lists:
            self.calls.append(("GET", path, params))
            return self.lists[path]
        return super().paginate(path, key, **params)

    def touched(self, fragment):
        return [c for c in self.calls if fragment in c[1]]


BOT_CI_ISSUE = {"number": 1, "user": {"login": "github-actions[bot]"}, "body": mb.MARK_CI_ISSUE}
BOT_VAHTI_ISSUE = {"number": 2, "user": {"login": "github-actions[bot]"}, "body": mb.MARK_VAHTI_ISSUE}


def green_responses(number=5, sha=SHA, p=None, ci="success", behind=0, issues=(), files=None):
    """Vastaukset, joilla process_pr päätyy haluttuun toimintoon. Tiedostot tulevat compare-vastauksesta."""
    runs = [] if ci == "missing" else [{"id": 1, "status": "completed", "conclusion": ci}]
    return {
        ("GET", "issues"): (200, list(issues)),
        ("GET", f"pulls/{number}"): (200, p or pr(number=number)),
        ("GET", "actions/workflows/ci.yml/runs"): (200, {"workflow_runs": runs}),
        ("GET", f"commits/{sha}/check-runs"): (200, {"check_runs": []}),
        ("GET", f"commits/{sha}/status"): (200, {"total_count": 0, "state": "pending"}),
        ("GET", f"compare/main...{sha}"): (200, {"behind_by": behind, "files": CFILES if files is None else files}),
        ("PUT", f"pulls/{number}/merge"): (200, {"merged": True}),
    }


class SleepPatched(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(mb.time, "sleep")
        patcher.start()
        self.addCleanup(patcher.stop)


class TestErrFormatting(unittest.TestCase):
    def test_str_stderr(self):
        self.assertEqual(mb._err(subprocess.CalledProcessError(1, "git", stderr="oops")), "oops")

    def test_bytes_stderr_decoded_with_replacement(self):
        out = mb._err(subprocess.CalledProcessError(1, "git", stderr=b"bad \xff byte \xc3\xa4"))
        self.assertIn("byte ä", out)
        self.assertNotIn("b'", out)

    def test_empty_stderr_falls_back_to_exception_text(self):
        for stderr in (None, "", b""):
            with self.subTest(stderr=stderr):
                self.assertIn("returned non-zero", mb._err(subprocess.CalledProcessError(1, "git", stderr=stderr)))

    def test_plain_exception(self):
        self.assertEqual(mb._err(mb.GhError("HTTP 500")), "HTTP 500")
        self.assertIn("invalid start byte", mb._err(UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte")))

    def test_truncated_to_400(self):
        self.assertEqual(len(mb._err(RuntimeError("x" * 1000))), 400)
        self.assertEqual(len(mb._err(subprocess.CalledProcessError(1, "git", stderr=b"y" * 1000))), 400)


class TestBreakerIssues(unittest.TestCase):
    def gh(self, issues):
        return FakeGh({("GET", "issues"): (200, issues)})

    def test_request_parameters(self):
        gh = self.gh([])
        mb.breaker_issues(gh)
        call = [c for c in gh.calls if c[1] == "issues"][0]
        self.assertEqual(call[2].get("state"), "open")
        self.assertNotIn("labels", call[2], "label ei ole hakuehto")
        self.assertNotIn("creator", call[2])

    def test_uses_pagination_so_old_issues_beyond_first_page_are_seen(self):
        gh = ListGh(lists={"issues": [dict(BOT_CI_ISSUE, number=n, body="x") for n in range(120)] + [BOT_VAHTI_ISSUE]})
        self.assertEqual([i["number"] for i in mb.breaker_issues(gh)], [2])
        self.assertEqual([c for c in gh.calls if c[1] == "issues"][0][0], "GET")
        self.assertEqual(gh.touched("issues")[0][1], "issues")

    def test_bot_issue_without_label_counts(self):
        self.assertEqual([i["number"] for i in mb.breaker_issues(self.gh([BOT_CI_ISSUE, BOT_VAHTI_ISSUE]))], [1, 2])

    def test_agent_made_issue_with_marker_does_not_count(self):
        forged = {"number": 4, "user": {"login": "vektori-agent"}, "body": mb.MARK_CI_ISSUE, "labels": [{"name": "main-rikki"}]}
        self.assertEqual(mb.breaker_issues(self.gh([forged])), [])

    def test_label_only_issue_does_not_count(self):
        labelled = {"number": 4, "user": {"login": "github-actions[bot]"}, "body": "ei merkkiä",
                    "labels": [{"name": "main-rikki"}]}
        self.assertEqual(mb.breaker_issues(self.gh([labelled])), [])
        self.assertFalse(mb.main_is_broken(self.gh([labelled])))

    def test_marks_filter_and_missing_fields(self):
        self.assertEqual([i["number"] for i in mb.breaker_issues(self.gh([BOT_CI_ISSUE, BOT_VAHTI_ISSUE]),
                                                               marks=(mb.MARK_CI_ISSUE,))], [1])
        self.assertEqual(mb.breaker_issues(self.gh([{"number": 9}, {"number": 8, "user": None, "body": None}])), [])

    def test_pull_requests_are_excluded(self):
        self.assertEqual(mb.breaker_issues(self.gh([dict(BOT_CI_ISSUE, pull_request={})])), [])

    def test_main_is_broken(self):
        self.assertTrue(mb.main_is_broken(self.gh([BOT_VAHTI_ISSUE])))
        self.assertFalse(mb.main_is_broken(self.gh([])))


class TestProcessPr(SleepPatched):
    def test_agent_pr_green_and_current_merges(self):
        gh = ListGh(green_responses())
        mb.process_pr(gh, 5, CFG, broken=False)
        self.assertEqual(len(gh.posted("PUT", "pulls/5/merge")), 1)
        self.assertEqual(gh.posted("POST", "issues/5/labels")[0][2], {"labels": ["automerged"]})
        self.assertEqual(gh.posted("POST", "ci.yml/dispatches")[0][2], {"ref": "main"})

    def test_does_not_fetch_pull_files_list(self):
        gh = ListGh(green_responses())
        mb.process_pr(gh, 5, CFG, broken=False)
        self.assertEqual(gh.touched("pulls/5/files"), [])
        self.assertEqual(len(gh.posted("GET", f"compare/main...{SHA}")), 1, "yksi compare-kutsu riittää")

    def test_green_pr_in_dry_run_only_comments(self):
        gh = ListGh(green_responses())
        mb.process_pr(gh, 5, dict(CFG, mode="dry-run"), broken=False)
        self.assertEqual(gh.posted("PUT", "/merge"), [])
        self.assertEqual(len(gh.posted("POST", "issues/5/comments")), 1)

    def test_dry_run_comment_uses_line_count_from_compare(self):
        # PR:n omat additions/deletions (40+5) eroavat compare-listasta (45): compare ratkaisee.
        files = [{"filename": "app/a.py", "status": "modified", "additions": 7, "deletions": 1},
                 {"filename": "app/b.py", "status": "modified", "additions": 2, "deletions": 0}]
        gh = ListGh(green_responses(files=files))
        mb.process_pr(gh, 5, dict(CFG, mode="dry-run"), broken=False)
        self.assertIn("10 riviä", gh.posted("POST", "issues/5/comments")[0][2]["body"])

    def test_non_agent_pr_makes_no_further_calls(self):
        gh = ListGh(green_responses(p=pr(user={"login": "Vektori"})))
        mb.process_pr(gh, 5, CFG, broken=False)
        self.assertEqual(gh.calls, [("GET", "pulls/5", {})])

    def test_red_ci_waits_without_mutations(self):
        gh = ListGh(green_responses(ci="failure"))
        mb.process_pr(gh, 5, CFG, broken=False)
        self.assertEqual([c for c in gh.calls if c[0] != "GET"], [])

    def test_main_broken_waits(self):
        gh = ListGh(green_responses())
        mb.process_pr(gh, 5, CFG, broken=True)
        self.assertEqual(gh.posted("PUT", "/merge"), [])
        self.assertEqual(gh.posted("POST", "/dispatches"), [])
        self.assertEqual(gh.posted("POST", "/labels"), [])

    def test_main_broken_with_green_pr_comments_once(self):
        gh = ListGh(green_responses())
        mb.process_pr(gh, 5, CFG, broken=True)
        body = gh.posted("POST", "issues/5/comments")[0][2]["body"]
        self.assertIn(f"<!-- merge-bot:wait-main:{SHA} -->", body)
        self.assertEqual(gh.posted("POST", "/labels"), [], "wait-main-kommentti ei lisää labelia")
        marker = f"<!-- merge-bot:wait-main:{SHA} -->"
        gh2 = ListGh(green_responses(), comments=[{"user": {"login": "github-actions[bot]"}, "body": marker}])
        mb.process_pr(gh2, 5, CFG, broken=True)
        self.assertEqual(gh2.posted("POST", "/comments"), [])

    def test_main_broken_with_pending_ci_is_silent(self):
        resp = green_responses()
        resp[("GET", "actions/workflows/ci.yml/runs")] = (200, {"workflow_runs": [
            {"id": 1, "status": "in_progress", "conclusion": None}]})
        gh = ListGh(resp)
        mb.process_pr(gh, 5, CFG, broken=True)
        self.assertEqual([c for c in gh.calls if c[0] != "GET"], [])

    def test_red_ci_after_bot_branch_update_blocks_for_owner(self):
        resp = green_responses(ci="failure")
        resp[("GET", f"commits/{SHA}")] = (200, {"author": {"login": "github-actions[bot]"}})
        gh = ListGh(resp)
        mb.process_pr(gh, 5, CFG, broken=False)
        self.assertEqual(gh.posted("POST", "issues/5/labels")[0][2], {"labels": ["needs-human"]})
        self.assertIn(f"<!-- merge-bot:block:{SHA} -->", gh.posted("POST", "issues/5/comments")[0][2]["body"])
        self.assertEqual(gh.posted("PUT", "/merge"), [])

    def test_red_ci_on_agents_own_commit_stays_silent(self):
        resp = green_responses(ci="failure")
        resp[("GET", f"commits/{SHA}")] = (200, {"author": {"login": "vektori-agent"}})
        gh = ListGh(resp)
        mb.process_pr(gh, 5, CFG, broken=False)
        self.assertEqual([c for c in gh.calls if c[0] != "GET"], [])

    def test_red_ci_with_unknown_commit_author_stays_silent(self):
        for commit in ({}, {"author": None}):
            with self.subTest(commit=commit):
                resp = green_responses(ci="failure")
                resp[("GET", f"commits/{SHA}")] = (200, commit)
                gh = ListGh(resp)
                mb.process_pr(gh, 5, CFG, broken=False)
                self.assertEqual([c for c in gh.calls if c[0] != "GET"], [])

    def test_behind_by_comes_from_compare(self):
        resp = green_responses(behind=2)
        resp[("PUT", "pulls/5/update-branch")] = (202, {})
        gh = ListGh(resp)
        mb.process_pr(gh, 5, CFG, broken=False)
        self.assertEqual(len(gh.posted("PUT", "update-branch")), 1)
        self.assertEqual(gh.posted("PUT", "/merge"), [])

    def test_missing_ci_old_commit_dispatches(self):
        resp = green_responses(ci="missing", p=pr(updated_at="2020-01-01T00:00:00Z"))
        gh = ListGh(resp)
        mb.process_pr(gh, 5, CFG, broken=False)
        self.assertEqual(gh.posted("POST", "ci.yml/dispatches")[0][2], {"ref": "claude/issue-4"})

    def test_protected_file_in_compare_blocks_and_labels(self):
        files = CFILES + [{"filename": "CLAUDE.md", "status": "modified", "additions": 1, "deletions": 0}]
        gh = ListGh(green_responses(files=files, p=pr(changed_files=3)))
        mb.process_pr(gh, 5, CFG, broken=False)
        self.assertEqual(gh.posted("PUT", "/merge"), [])
        self.assertEqual(gh.posted("POST", "issues/5/labels")[0][2], {"labels": ["needs-human"]})
        self.assertIn("CLAUDE.md", gh.posted("POST", "issues/5/comments")[0][2]["body"])

    def test_renamed_from_protected_path_in_compare_blocks(self):
        files = CFILES + [{"filename": "notes.md", "previous_filename": "AGENTS.md", "status": "renamed",
                           "additions": 0, "deletions": 0}]
        gh = ListGh(green_responses(files=files, p=pr(changed_files=3)))
        mb.process_pr(gh, 5, CFG, broken=False)
        self.assertEqual(gh.posted("PUT", "/merge"), [])
        self.assertIn("AGENTS.md", gh.posted("POST", "issues/5/comments")[0][2]["body"])

    def test_incomplete_file_list_blocks(self):
        gh = ListGh(green_responses(p=pr(changed_files=5)))  # compare palautti vain 2 tiedostoa
        mb.process_pr(gh, 5, CFG, broken=False)
        self.assertEqual(gh.posted("PUT", "/merge"), [])
        self.assertIn("epätäydellinen", gh.posted("POST", "issues/5/comments")[0][2]["body"])

    def test_compare_limit_of_300_files_blocks(self):
        files = [{"filename": f"app/f{i}.py", "status": "added", "additions": 0, "deletions": 0} for i in range(300)]
        gh = ListGh(green_responses(files=files, p=pr(changed_files=300)))
        mb.process_pr(gh, 5, CFG, broken=False)
        self.assertEqual(gh.posted("PUT", "/merge"), [])
        self.assertEqual(gh.posted("POST", "issues/5/labels")[0][2], {"labels": ["needs-human"]})

    def test_299_files_is_still_allowed(self):
        files = [{"filename": f"app/f{i}.py", "status": "added", "additions": 0, "deletions": 0} for i in range(299)]
        gh = ListGh(green_responses(files=files, p=pr(changed_files=299)))
        mb.process_pr(gh, 5, CFG, broken=False)
        self.assertEqual(len(gh.posted("PUT", "pulls/5/merge")), 1)

    def test_line_limit_uses_compare_not_pr_counts(self):
        files = [{"filename": "app/big.py", "status": "added", "additions": 301, "deletions": 0}]
        gh = ListGh(green_responses(files=files, p=pr(changed_files=1, additions=1, deletions=0)))
        mb.process_pr(gh, 5, CFG, broken=False)
        self.assertEqual(gh.posted("PUT", "/merge"), [])
        self.assertIn("301 riviä", gh.posted("POST", "issues/5/comments")[0][2]["body"])

    def test_compare_without_files_key_does_not_crash(self):
        resp = green_responses(p=pr(changed_files=0))
        resp[("GET", f"compare/main...{SHA}")] = (200, {"behind_by": 0})
        gh = ListGh(resp)
        mb.process_pr(gh, 5, CFG, broken=False)  # ei saa kaatua

    def test_removed_test_in_compare_blocks(self):
        files = [{"filename": "tests/test_textutils.py", "status": "removed", "additions": 0, "deletions": 20}]
        gh = ListGh(green_responses(files=files, p=pr(changed_files=1)))
        mb.process_pr(gh, 5, CFG, broken=False)
        self.assertEqual(gh.posted("PUT", "/merge"), [])
        self.assertIn("poistaa testejä", gh.posted("POST", "issues/5/comments")[0][2]["body"])

    def test_mergeable_null_is_retried_then_gives_up(self):
        gh = ListGh(green_responses(p=pr(mergeable=None)))
        mb.process_pr(gh, 5, CFG, broken=False)
        self.assertEqual(len(gh.posted("GET", "pulls/5")), 5)  # 1 + 4 uusintaa
        self.assertEqual(len(gh.posted("PUT", "pulls/5/merge")), 1, "mergeable=None ei saa estää")


class TestProcessAll(SleepPatched):
    def setUp(self):
        super().setUp()
        resp = green_responses(number=5)
        resp.update(green_responses(number=7, p=pr(number=7, head={
            "sha": SHA, "ref": "claude/issue-7", "repo": {"full_name": "Vektori/agent-sandbox"}})))
        self.resp = resp
        self.pulls = [pr(number=5), pr(number=6, user={"login": "Vektori"}), pr(number=7)]
        self.lists = {"pulls": self.pulls}

    def gh(self, **kw):
        return ListGh(self.resp, lists=self.lists, **kw)

    def test_only_agent_prs_are_processed(self):
        gh = self.gh()
        mb.process_all(gh, CFG)
        self.assertEqual(len(gh.posted("PUT", "pulls/5/merge")), 1)
        self.assertEqual(len(gh.posted("PUT", "pulls/7/merge")), 1)
        self.assertEqual(gh.touched("pulls/6"), [], "ei-agentin PR:ään ei kosketa")

    def test_only_filter(self):
        gh = self.gh()
        mb.process_all(gh, CFG, only=7)
        self.assertEqual(gh.touched("pulls/5"), [])
        self.assertEqual(len(gh.posted("PUT", "pulls/7/merge")), 1)

    def test_only_filter_pointing_to_non_agent_pr_does_nothing(self):
        gh = self.gh()
        mb.process_all(gh, CFG, only=6)
        self.assertEqual([c for c in gh.calls if c[0] != "GET"], [])
        self.assertEqual(gh.touched("pulls/6"), [])

    def test_only_filter_unknown_number_does_nothing(self):
        gh = self.gh()
        mb.process_all(gh, CFG, only=99)
        self.assertEqual([c for c in gh.calls if c[0] != "GET"], [])

    def test_only_zero_matches_nothing(self):
        gh = self.gh()
        mb.process_all(gh, CFG, only=0)
        self.assertEqual([c for c in gh.calls if c[0] != "GET"], [])

    def test_open_main_broken_issue_stops_merges(self):
        for issue in (BOT_CI_ISSUE, BOT_VAHTI_ISSUE):
            with self.subTest(issue=issue["number"]):
                self.resp[("GET", "issues")] = (200, [issue])
                gh = self.gh()
                mb.process_all(gh, CFG)
                self.assertEqual(gh.posted("PUT", "/merge"), [])

    def test_breaker_lookup_lists_open_issues_with_pagination(self):
        gh = self.gh()
        mb.process_all(gh, CFG)
        params = [c[2] for c in gh.calls if c[1] == "issues"][0]
        self.assertEqual(params.get("state"), "open")
        self.assertNotIn("labels", params)

    def test_label_alone_does_not_stop_merges(self):
        """Label ei ole luotettava: agentti voi lisätä tai poistaa sen. Vain botin oma, merkillä varustettu issue laskee."""
        human = {"number": 3, "user": {"login": "Vektori"}, "body": "x", "labels": [{"name": "main-rikki"}]}
        forged = {"number": 4, "user": {"login": "vektori-agent"}, "body": mb.MARK_CI_ISSUE}
        bot_other = {"number": 5, "user": {"login": "github-actions[bot]"}, "body": "ei merkkiä"}
        self.resp[("GET", "issues")] = (200, [human, forged, bot_other])
        gh = self.gh()
        mb.process_all(gh, CFG)
        self.assertEqual(len(gh.posted("PUT", "/merge")), 2)

    def test_labelled_pull_request_does_not_count_as_main_broken(self):
        self.resp[("GET", "issues")] = (200, [dict(BOT_CI_ISSUE, pull_request={})])
        gh = self.gh()
        mb.process_all(gh, CFG)
        self.assertEqual(len(gh.posted("PUT", "/merge")), 2)

    def test_github_error_in_one_pr_does_not_stop_others(self):
        gh = self.gh(fail=[("GET", "pulls/5")])
        mb.process_all(gh, CFG)
        self.assertEqual(gh.posted("PUT", "pulls/5/merge"), [])
        self.assertEqual(len(gh.posted("PUT", "pulls/7/merge")), 1)

    def test_lists_open_prs_against_default_branch(self):
        gh = self.gh()
        mb.process_all(gh, dict(CFG, default_branch="trunk"))
        listing = [c for c in gh.calls if c[1] == "pulls"][0]
        self.assertEqual(listing[2].get("base"), "trunk")


def ci_run(id=1, conclusion="success", status="completed", event="push", started="2026-12-12T10:00:00Z", url=None):
    return {"id": id, "conclusion": conclusion, "status": status, "event": event, "run_started_at": started,
            "html_url": url or f"https://example/runs/{id}"}


class TestMainCiState(unittest.TestCase):
    HEAD = "c" * 40

    def gh(self, runs):
        return FakeGh({("GET", "commits/main"): (200, {"sha": self.HEAD}),
                       ("GET", "actions/workflows/ci.yml/runs"): (200, {"workflow_runs": list(runs)})})

    def test_queries_runs_for_head_sha_of_default_branch(self):
        gh = self.gh([ci_run()])
        head, state, url = mb.main_ci_state(gh, CFG)
        self.assertEqual((head, state, url), (self.HEAD, "success", "https://example/runs/1"))
        runs_call = [c for c in gh.calls if c[1] == "actions/workflows/ci.yml/runs"][0]
        self.assertEqual(runs_call[2]["head_sha"], self.HEAD)
        self.assertEqual(len([c for c in gh.calls if c[0] == "GET"]), 2)

    def test_default_branch_name_used(self):
        gh = FakeGh({("GET", "commits/trunk"): (200, {"sha": self.HEAD}),
                     ("GET", "actions/workflows/ci.yml/runs"): (200, {"workflow_runs": []})})
        self.assertEqual(mb.main_ci_state(gh, dict(CFG, default_branch="trunk"))[:2], (self.HEAD, "missing"))

    def test_no_runs_is_missing(self):
        self.assertEqual(mb.main_ci_state(self.gh([]), CFG), (self.HEAD, "missing", ""))

    def test_pull_request_runs_are_ignored(self):
        self.assertEqual(mb.main_ci_state(self.gh([ci_run(event="pull_request", conclusion="failure")]), CFG)[1], "missing")

    def test_cancelled_skipped_neutral_are_ignored(self):
        for conclusion in ("cancelled", "skipped", "neutral"):
            with self.subTest(conclusion=conclusion):
                self.assertEqual(mb.main_ci_state(self.gh([ci_run(conclusion=conclusion)]), CFG)[1], "missing")

    def test_newer_cancelled_run_does_not_hide_older_failure(self):
        runs = [ci_run(1, "failure", started="2026-12-12T10:00:00Z"),
                ci_run(2, "cancelled", started="2026-12-12T10:05:00Z")]
        head, state, url = mb.main_ci_state(self.gh(runs), CFG)
        self.assertEqual(state, "failure")
        self.assertEqual(url, "https://example/runs/1", "URL osoittaa ajoon, jonka tila raportoidaan")

    def test_newest_non_cancelled_run_wins(self):
        runs = [ci_run(1, "failure", started="2026-12-12T10:00:00Z"),
                ci_run(2, "success", started="2026-12-12T10:05:00Z"),
                ci_run(3, "cancelled", started="2026-12-12T10:09:00Z")]
        self.assertEqual(mb.main_ci_state(self.gh(runs), CFG)[1:], ("success", "https://example/runs/2"))

    def test_in_progress_is_pending(self):
        self.assertEqual(mb.main_ci_state(self.gh([ci_run(status="in_progress", conclusion=None)]), CFG)[1], "pending")

    def test_timed_out_is_failure(self):
        self.assertEqual(mb.main_ci_state(self.gh([ci_run(conclusion="timed_out")]), CFG)[1], "failure")

    def test_dispatch_event_run_counts(self):
        self.assertEqual(mb.main_ci_state(self.gh([ci_run(event="workflow_dispatch")]), CFG)[1], "success")


class TestCheckMain(unittest.TestCase):
    HEAD = "c" * 40

    def gh(self, runs=(), issues=(), prs=(), date="2020-01-01T00:00:00Z"):
        return FakeGh({("GET", "commits/main"): (200, {"sha": self.HEAD}),
                       ("GET", "actions/workflows/ci.yml/runs"): (200, {"workflow_runs": list(runs)}),
                       ("GET", "issues"): (200, list(issues)),
                       ("GET", f"commits/{self.HEAD}/pulls"): (200, list(prs)),
                       ("GET", f"commits/{self.HEAD}"): (200, {"commit": {"committer": {"date": date}}})})

    def run_(self, mode="merge", **kw):
        gh = self.gh(**kw)
        mb.check_main(gh, dict(CFG, mode=mode))
        return gh

    @staticmethod
    def mutations(gh):
        return [c for c in gh.calls if c[0] != "GET"]

    CI_ISSUE = {"number": 7, "user": {"login": "github-actions[bot]"}, "body": mb.MARK_CI_ISSUE}

    def test_success_closes_only_bot_ci_issues(self):
        vahti_issue = {"number": 8, "user": {"login": "github-actions[bot]"}, "body": mb.MARK_VAHTI_ISSUE}
        forged = {"number": 9, "user": {"login": "vektori-agent"}, "body": mb.MARK_CI_ISSUE}
        pr_like = {"number": 10, "user": {"login": "github-actions[bot]"}, "body": mb.MARK_CI_ISSUE, "pull_request": {}}
        gh = self.run_(runs=[ci_run()], issues=[self.CI_ISSUE, vahti_issue, forged, pr_like])
        self.assertEqual([c[1] for c in gh.posted("PATCH", "")], ["issues/7"])
        self.assertEqual(gh.posted("PATCH", "")[0][2], {"state": "closed"})
        self.assertIn("https://example/runs/1", gh.posted("POST", "issues/7/comments")[0][2]["body"])

    def test_success_without_issues_does_nothing(self):
        self.assertEqual(self.mutations(self.run_(runs=[ci_run()])), [])

    def test_success_closes_issue_in_dry_run_too(self):
        gh = self.run_(mode="dry-run", runs=[ci_run()], issues=[self.CI_ISSUE])
        self.assertEqual(len(gh.posted("PATCH", "issues/7")), 1)

    def test_failure_opens_issue_with_label(self):
        gh = self.run_(runs=[ci_run(conclusion="failure")])
        issue = gh.posted("POST", "issues")[0][2]
        self.assertEqual(issue["labels"], ["main-rikki"])
        self.assertIn(mb.MARK_CI_ISSUE, issue["body"])
        self.assertIn("https://example/runs/1", issue["body"])
        self.assertEqual(len(gh.posted("POST", "issues")), 1)

    def test_failure_with_existing_issue_only_comments_once(self):
        gh = self.run_(runs=[ci_run(conclusion="failure")], issues=[self.CI_ISSUE])
        self.assertEqual(gh.posted("POST", "issues"), [])
        self.assertEqual(len(gh.posted("POST", "issues/7/comments")), 1)
        marker = f"<!-- merge-bot:main-ci:{self.HEAD} -->"
        gh2 = FakeGh(gh.responses, comments=[{"user": {"login": "github-actions[bot]"}, "body": marker}])
        mb.check_main(gh2, CFG)
        self.assertEqual(gh2.posted("POST", "/comments"), [], "sama commit kommentoidaan vain kerran")

    def test_failure_ignores_forged_ci_issue(self):
        forged = {"number": 9, "user": {"login": "vektori-agent"}, "body": mb.MARK_CI_ISSUE}
        gh = self.run_(runs=[ci_run(conclusion="failure")], issues=[forged])
        self.assertEqual(len(gh.posted("POST", "issues")), 1)

    def test_failure_with_automerged_pr_opens_revert_in_merge_mode(self):
        merged = {"number": 4, "title": "t", "user": {"login": "vektori-agent"}, "labels": [{"name": "automerged"}]}
        gh = self.gh(runs=[ci_run(conclusion="failure")], prs=[merged])
        with mock.patch.object(mb, "open_restore_pr", return_value=21) as restore:
            mb.check_main(gh, CFG)
        self.assertEqual(restore.call_args[0][2], "revert/ccccccc")
        self.assertIn("Palautus-PR: #21.", gh.posted("POST", "issues")[0][2]["body"])

    def test_failure_with_automerged_pr_dry_run_only_notes(self):
        merged = {"number": 4, "title": "t", "user": {"login": "vektori-agent"}, "labels": [{"name": "automerged"}]}
        gh = self.gh(runs=[ci_run(conclusion="failure")], prs=[merged])
        with mock.patch.object(mb, "open_restore_pr") as restore:
            mb.check_main(gh, dict(CFG, mode="dry-run"))
        restore.assert_not_called()
        self.assertIn("dry-run", gh.posted("POST", "issues")[0][2]["body"])

    def test_revert_failure_still_opens_issue_whatever_the_error(self):
        merged = {"number": 4, "title": "t", "user": {"login": "vektori-agent"}, "labels": [{"name": "automerged"}]}
        errors = [mb.GhError("HTTP 500"), subprocess.CalledProcessError(1, "git", stderr=b"conflict \xff"),
                  UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte"), OSError("x"), RuntimeError("y")]
        for exc in errors:
            with self.subTest(exc=repr(exc)):
                gh = self.gh(runs=[ci_run(conclusion="failure")], prs=[merged])
                with mock.patch.object(mb, "open_restore_pr", side_effect=exc):
                    mb.check_main(gh, CFG)
                issues = gh.posted("POST", "issues")
                self.assertEqual(len(issues), 1)
                self.assertIn("epäonnistui", issues[0][2]["body"])
                self.assertIn(mb.MARK_CI_ISSUE, issues[0][2]["body"])

    def test_failure_without_automerged_pr_gets_no_revert(self):
        other = {"number": 4, "title": "t", "user": {"login": "Vektori"}, "labels": [{"name": "automerged"}]}
        unlabelled = {"number": 5, "title": "t", "user": {"login": "vektori-agent"}, "labels": []}
        gh = self.gh(runs=[ci_run(conclusion="failure")], prs=[other, unlabelled])
        with mock.patch.object(mb, "open_restore_pr") as restore:
            mb.check_main(gh, CFG)
        restore.assert_not_called()
        self.assertEqual(len(gh.posted("POST", "issues")), 1)

    def test_pending_does_nothing(self):
        gh = self.run_(runs=[ci_run(status="in_progress", conclusion=None)], issues=[self.CI_ISSUE])
        self.assertEqual(self.mutations(gh), [])

    def test_cancelled_only_run_does_nothing_in_dry_run(self):
        gh = self.run_(mode="dry-run", runs=[ci_run(conclusion="cancelled")], issues=[self.CI_ISSUE])
        self.assertEqual(self.mutations(gh), [])

    def test_cancelled_run_does_not_close_existing_issue(self):
        runs = [ci_run(1, "failure", started="2026-12-12T10:00:00Z"), ci_run(2, "cancelled", started="2026-12-12T10:05:00Z")]
        gh = self.run_(runs=runs, issues=[self.CI_ISSUE])
        self.assertEqual(gh.posted("PATCH", ""), [])
        self.assertEqual(len(gh.posted("POST", "issues/7/comments")), 1)

    def test_pull_request_failure_is_not_main_failure(self):
        gh = self.run_(runs=[ci_run(event="pull_request", conclusion="failure")])
        self.assertEqual(gh.posted("POST", "issues"), [])

    def test_missing_with_old_commit_dispatches_main_ci_in_merge_mode(self):
        gh = self.run_(runs=[])
        self.assertEqual(gh.posted("POST", "ci.yml/dispatches")[0][2], {"ref": "main"})
        self.assertEqual(len(self.mutations(gh)), 1)

    def test_missing_in_dry_run_does_nothing(self):
        self.assertEqual(self.mutations(self.run_(mode="dry-run", runs=[])), [])

    def test_missing_with_fresh_commit_waits(self):
        self.assertEqual(self.mutations(self.run_(runs=[], date="2999-01-01T00:00:00Z")), [])

    def test_missing_without_commit_date_does_nothing(self):
        gh = self.gh(runs=[])
        gh.responses[("GET", f"commits/{self.HEAD}")] = (200, {"commit": {}})
        mb.check_main(gh, CFG)
        self.assertEqual(self.mutations(gh), [])

    def test_missing_does_not_close_issues(self):
        gh = self.run_(runs=[], issues=[self.CI_ISSUE])
        self.assertEqual(gh.posted("PATCH", ""), [])

    def test_github_error_propagates_to_caller(self):
        gh = ListGh({("GET", "commits/main"): (200, {"sha": self.HEAD})}, fail=[("GET", "commits/main")])
        with self.assertRaises(mb.GhError):
            mb.check_main(gh, CFG)


class TestHandleVahti(unittest.TestCase):
    def event(self, **over):
        e = {"ref": "refs/heads/main", "sender": {"login": "vektori-agent"},
             "before": "1" * 40, "after": "f" * 40}
        e.update(over)
        return e

    def test_no_alarm_does_nothing(self):
        gh = FakeGh()
        with mock.patch.object(mb, "git") as git, mock.patch.object(mb, "open_restore_pr") as restore:
            mb.handle_vahti(gh, self.event(sender={"login": "Vektori"}), CFG)
        self.assertEqual(gh.calls, [])
        git.assert_not_called()
        restore.assert_not_called()

    def test_allowed_sender_does_nothing(self):
        gh = FakeGh()
        with mock.patch.object(mb, "open_restore_pr") as restore:
            mb.handle_vahti(gh, self.event(sender={"login": "renovate[bot]"}), dict(CFG, vahti_allow=("renovate[bot]",)))
        self.assertEqual(gh.calls, [])
        restore.assert_not_called()

    def test_zero_before_makes_issue_without_git(self):
        gh = FakeGh()
        with mock.patch.object(mb, "git") as git, mock.patch.object(mb, "open_restore_pr") as restore:
            mb.handle_vahti(gh, self.event(before="0" * 40), CFG)
        git.assert_not_called()
        restore.assert_not_called()
        issue = gh.posted("POST", "issues")[0][2]
        self.assertEqual(issue["labels"], ["main-rikki"])
        self.assertIn(mb.MARK_VAHTI_ISSUE, issue["body"])
        self.assertIn("aiempaa committia ei ole", issue["body"])
        self.assertEqual(len(gh.posted("POST", "issues")), 1)

    def test_missing_or_empty_before_behaves_like_zero(self):
        for variant in ("missing", ""):
            with self.subTest(before=variant):
                gh = FakeGh()
                ev_ = self.event()
                if variant == "missing":
                    del ev_["before"]
                else:
                    ev_["before"] = ""
                with mock.patch.object(mb, "git") as git, mock.patch.object(mb, "open_restore_pr") as restore:
                    mb.handle_vahti(gh, ev_, CFG)
                git.assert_not_called()
                restore.assert_not_called()
                self.assertEqual(len(gh.posted("POST", "issues")), 1)

    def test_issue_names_actual_sender(self):
        gh = FakeGh()
        with mock.patch.object(mb, "open_restore_pr", return_value=1):
            mb.handle_vahti(gh, self.event(sender={"login": "dependabot[bot]"}), CFG)
        issue = gh.posted("POST", "issues")[0][2]
        self.assertIn("dependabot[bot]", issue["title"])
        self.assertIn("dependabot[bot]", issue["body"])

    def test_missing_sender_still_alarms_with_placeholder(self):
        gh = FakeGh()
        ev_ = self.event()
        del ev_["sender"]
        with mock.patch.object(mb, "open_restore_pr", return_value=1):
            mb.handle_vahti(gh, ev_, CFG)
        self.assertEqual(len(gh.posted("POST", "issues")), 1)

    def test_with_before_opens_restore_pr_and_mentions_it(self):
        gh = FakeGh()
        with mock.patch.object(mb, "open_restore_pr", return_value=12) as restore:
            mb.handle_vahti(gh, self.event(), CFG)
        args = restore.call_args[0]
        self.assertEqual(args[2], "vahti/palautus-fffffff")
        self.assertIn("Palautus-PR: #12.", gh.posted("POST", "issues")[0][2]["body"])

    def test_prepare_command_order_and_bytes_patch(self):
        gh = FakeGh()
        manager = mock.Mock()
        before, after = "1" * 40, "f" * 40

        def fake_restore(gh_, cfg, branch, title, body, prepare):
            prepare()
            return 3

        def fake_run(cmd, **kw):
            return mock.Mock(stdout=b"DIFF\r\n\xff\n\n" if cmd[1] == "diff" else b"")
        manager.run.side_effect = fake_run
        manager.git.return_value = ""
        with mock.patch.object(mb, "open_restore_pr", side_effect=fake_restore), \
                mock.patch.object(mb, "git", manager.git), mock.patch.object(mb.subprocess, "run", manager.run):
            mb.handle_vahti(gh, self.event(), CFG)
        calls = manager.mock_calls
        self.assertEqual([c[0] for c in calls], ["git", "run", "run", "git"])
        self.assertEqual(calls[0].args, ("fetch", "--no-tags", "origin", before, after))
        self.assertEqual(calls[1].args[0], ["git", "diff", "--binary", before, after])
        self.assertTrue(calls[1].kwargs["check"])
        self.assertNotIn("text", calls[1].kwargs, "diff luetaan tavuina")
        self.assertEqual(calls[2].args[0], ["git", "apply", "-R", "--index"])
        self.assertEqual(calls[2].kwargs["input"], b"DIFF\r\n\xff\n\n", "sama tavujono sellaisenaan, ilman strip-kutsua")
        self.assertTrue(calls[2].kwargs["check"])
        self.assertFalse(calls[2].kwargs.get("text"))
        self.assertEqual(calls[3].args[:2], ("commit", "--allow-empty"))
        self.assertIn("1111111..fffffff", calls[3].args[-1])

    def test_existing_branch_noted(self):
        gh = FakeGh()
        with mock.patch.object(mb, "open_restore_pr", return_value=None):
            mb.handle_vahti(gh, self.event(), CFG)
        self.assertIn("jo olemassa", gh.posted("POST", "issues")[0][2]["body"])

    def test_restore_failure_still_opens_issue_whatever_the_error(self):
        errors = [mb.GhError("HTTP 422"),
                  subprocess.CalledProcessError(1, "git", stderr="fatal: boom"),
                  subprocess.CalledProcessError(1, "git", stderr=b"fatal: bytes boom \xff"),
                  UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte"),
                  OSError("git puuttuu"), RuntimeError("yllätys"), KeyError("number")]
        for exc in errors:
            with self.subTest(exc=repr(exc)):
                gh = FakeGh()
                with mock.patch.object(mb, "open_restore_pr", side_effect=exc):
                    mb.handle_vahti(gh, self.event(), CFG)
                issues = gh.posted("POST", "issues")
                self.assertEqual(len(issues), 1, "hälytysissue tehdään aina")
                self.assertIn("epäonnistui", issues[0][2]["body"])
                self.assertIn(mb.MARK_VAHTI_ISSUE, issues[0][2]["body"])

    def test_bytes_stderr_is_decoded_in_issue(self):
        gh = FakeGh()
        exc = subprocess.CalledProcessError(1, "git", stderr="error: patch failed: ääkkönen.txt".encode())
        with mock.patch.object(mb, "open_restore_pr", side_effect=exc):
            mb.handle_vahti(gh, self.event(), CFG)
        body = gh.posted("POST", "issues")[0][2]["body"]
        self.assertIn("ääkkönen.txt", body)
        self.assertNotIn("b'", body)

    def test_dry_run_does_not_push_or_open_restore_pr_but_opens_issue(self):
        for mode in ("dry-run",):
            gh = FakeGh()
            with mock.patch.object(mb, "open_restore_pr") as restore, mock.patch.object(mb, "git") as git:
                mb.handle_vahti(gh, self.event(), dict(CFG, mode=mode))
            restore.assert_not_called()
            git.assert_not_called()
            self.assertEqual(len(gh.posted("POST", "issues")), 1, "issue (hälytys) tehdään silti")
            self.assertIn("dry-run", gh.posted("POST", "issues")[0][2]["body"])


class TestVahtiRealGit(unittest.TestCase):
    """Ajaa vahdin prepare()-vaiheen oikealla gitillä paikallisessa väliaikaisrepossa (ei verkkoa)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cwd = os.getcwd()
        self.addCleanup(os.chdir, self.cwd)
        env = mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull,
                                           "GIT_CONFIG_NOSYSTEM": "1"})
        env.start()
        self.addCleanup(env.stop)
        root = self.tmp.name
        self.work = os.path.join(root, "work")
        self.sh("init", "-q", "--bare", os.path.join(root, "origin.git"), cwd=root)
        self.sh("clone", "-q", os.path.join(root, "origin.git"), self.work, cwd=root)
        self.sh("checkout", "-q", "-b", "main")

    def sh(self, *args, cwd=None):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd or self.work,
                              check=True, capture_output=True, text=True).stdout.strip()

    def write(self, name, data: bytes):
        with open(os.path.join(self.work, name), "wb") as f:
            f.write(data)

    def read(self, name) -> bytes:
        with open(os.path.join(self.work, name), "rb") as f:
            return f.read()

    def commit(self, msg):
        self.sh("add", "-A")
        self.sh("commit", "-qm", msg)
        return self.sh("rev-parse", "HEAD")

    def revert_via_vahti(self, before, after):
        self.sh("push", "-q", "origin", "main")
        os.chdir(self.work)

        def fake_restore(gh, cfg, branch, title, body, prepare):
            mb.git("checkout", "-q", "-B", branch, "origin/main")
            prepare()
            return 1
        gh = FakeGh()
        event = {"ref": "refs/heads/main", "sender": {"login": "vektori-agent"}, "before": before, "after": after}
        with mock.patch.object(mb, "open_restore_pr", side_effect=fake_restore):
            mb.handle_vahti(gh, event, CFG)
        return gh.posted("POST", "issues")[0][2]["body"]

    def test_plain_change_is_reverted(self):
        self.write("f.txt", b"a\nb\nc\nd\ne\nf\ng\nh\n")
        before = self.commit("c1")
        self.write("f.txt", b"a\nb\nCHANGED\nd\ne\nf\ng\nh\n")
        after = self.commit("c2")
        body = self.revert_via_vahti(before, after)
        self.assertNotIn("epäonnistui", body)
        self.assertEqual(self.read("f.txt"), b"a\nb\nc\nd\ne\nf\ng\nh\n")

    def test_later_owner_changes_are_kept(self):
        self.write("f.txt", b"1\n2\n3\n")
        before = self.commit("c1")
        self.write("agent.txt", b"bad\n")
        after = self.commit("agent")
        self.write("owner.txt", b"good\n")
        self.commit("owner")
        body = self.revert_via_vahti(before, after)
        self.assertNotIn("epäonnistui", body)
        self.assertFalse(os.path.exists(os.path.join(self.work, "agent.txt")))
        self.assertEqual(self.read("owner.txt"), b"good\n")

    def test_change_whose_last_context_line_is_blank(self):
        """merge_bot.py:152,552-553: git() tekee .strip() diffille, joten patchin viimeinen tyhjä
        kontekstirivi (' ') katoaa ja git apply raportoi 'corrupt patch'."""
        self.write("g.txt", b"k\nl\nm\nn\n\n")
        before = self.commit("c1")
        self.write("g.txt", b"k\nL\nm\nn\n\n")
        after = self.commit("c2")
        body = self.revert_via_vahti(before, after)
        self.assertNotIn("epäonnistui", body)
        self.assertEqual(self.read("g.txt"), b"k\nl\nm\nn\n\n")

    def test_crlf_file_change_is_reverted(self):
        """merge_bot.py:452-454,552: git() lukee tulosteen text=True-tilassa, joten \\r\\n muuttuu
        \\n:ksi ja patch ei enää täsmää CRLF-tiedostoon."""
        self.write("w.txt", b"x\r\ny\r\nz\r\n")
        before = self.commit("c1")
        self.write("w.txt", b"x\r\nY\r\nz\r\n")
        after = self.commit("c2")
        body = self.revert_via_vahti(before, after)
        self.assertNotIn("epäonnistui", body)
        self.assertEqual(self.read("w.txt"), b"x\r\ny\r\nz\r\n")

    def test_trailing_whitespace_line_is_reverted_exactly(self):
        self.write("t.txt", b"a\nb  \n")
        before = self.commit("c1")
        self.write("t.txt", b"a\nB  \n")
        after = self.commit("c2")
        body = self.revert_via_vahti(before, after)
        self.assertNotIn("epäonnistui", body)
        self.assertEqual(self.read("t.txt"), b"a\nb  \n")

    def test_non_utf8_text_file_is_reverted(self):
        self.write("l1.txt", "ääkköset\n".encode("latin-1") + b"keskirivi\nloppu\n")
        before = self.commit("c1")
        self.write("l1.txt", "ööykköset\n".encode("latin-1") + b"keskirivi\nloppu\n")
        after = self.commit("c2")
        body = self.revert_via_vahti(before, after)
        self.assertNotIn("epäonnistui", body)
        self.assertEqual(self.read("l1.txt"), "ääkköset\n".encode("latin-1") + b"keskirivi\nloppu\n")

    def test_conflicting_later_change_gives_issue_not_crash(self):
        self.write("f.txt", b"1\n2\n3\n")
        before = self.commit("c1")
        self.write("f.txt", b"1\nAGENT\n3\n")
        after = self.commit("agent")
        self.write("f.txt", b"1\nOWNER\n3\n")
        self.commit("owner")
        body = self.revert_via_vahti(before, after)
        self.assertIn("epäonnistui", body)
        self.assertIn(mb.MARK_VAHTI_ISSUE, body)

    def test_binary_file_is_reverted(self):
        """Sama juurisyy (merge_bot.py:452-454): git diff --binary päättyy tyhjään riviin, jonka .strip() poistaa."""
        self.write("b.bin", bytes(range(256)))
        before = self.commit("c1")
        self.write("b.bin", bytes(reversed(range(256))))
        after = self.commit("c2")
        body = self.revert_via_vahti(before, after)
        self.assertNotIn("epäonnistui", body)
        self.assertEqual(self.read("b.bin"), bytes(range(256)))


class TestActResilience(SleepPatched):
    def test_block_label_failure_leaves_no_comment_so_next_run_retries(self):
        comments = []

        class Flaky(ListGh):
            label_attempts = 0

            def call(self, method, path, body=None, ok=(200, 201, 202, 204)):
                if method == "POST" and path.endswith("/labels"):
                    Flaky.label_attempts += 1
                    if Flaky.label_attempts == 1:
                        raise mb.GhError("HTTP 500")
                if method == "POST" and path.endswith("/comments"):
                    comments.append({"user": {"login": "github-actions[bot]"}, "body": body["body"]})
                return super().call(method, path, body, ok)

        gh = Flaky()
        gh.comments = comments
        with self.assertRaises(mb.GhError):
            mb.act(gh, pr(), "block", ["x"], CFG)
        self.assertEqual(comments, [], "kommentti vasta labelin jälkeen")
        mb.act(gh, pr(), "block", ["x"], CFG)
        self.assertEqual(Flaky.label_attempts, 2)
        self.assertEqual(len(comments), 1)

    def test_block_once_adds_label_before_comment(self):
        gh = FakeGh()
        self.assertTrue(mb.block_once(gh, 5, "<!-- m -->", "teksti"))
        kinds = [c[1].rsplit("/", 1)[-1] for c in gh.calls if c[0] == "POST"]
        self.assertEqual(kinds, ["labels", "comments"])
        self.assertTrue(gh.posted("POST", "comments")[0][2]["body"].startswith("<!-- m -->\n"))

    def test_block_once_is_silent_when_marker_already_commented(self):
        marker = "<!-- m -->"
        gh = FakeGh(comments=[{"user": {"login": "github-actions[bot]"}, "body": marker}])
        self.assertFalse(mb.block_once(gh, 5, marker, "teksti"))
        self.assertEqual([c for c in gh.calls if c[0] == "POST"], [])

    def test_block_once_ignores_marker_from_non_bot(self):
        marker = "<!-- m -->"
        gh = FakeGh(comments=[{"user": {"login": "vektori-agent"}, "body": marker}])
        self.assertTrue(mb.block_once(gh, 5, marker, "teksti"))

    def test_failed_merge_and_failed_update_use_block_once(self):
        gh = FakeGh({("PUT", "pulls/5/merge"): (409, {"message": "sha mismatch"})})
        mb.act(gh, pr(), "merge", [], CFG)
        self.assertEqual(gh.posted("POST", "issues/5/labels")[0][2], {"labels": ["needs-human"]})
        self.assertIn("sha mismatch", gh.posted("POST", "issues/5/comments")[0][2]["body"])
        self.assertEqual(gh.posted("POST", "/dispatches"), [])

    def test_merge_dispatches_main_ci_before_label_and_survives_label_failure(self):
        gh = ListGh({("PUT", "pulls/5/merge"): (200, {"merged": True})}, fail=[("POST", "issues/5/labels")])
        mb.act(gh, pr(), "merge", [], CFG)  # ei saa nostaa poikkeusta
        self.assertEqual(len(gh.posted("POST", "ci.yml/dispatches")), 1)
        self.assertEqual(len(gh.posted("POST", "issues/5/comments")), 1, "kommentti yritetään silti")

    def test_merge_survives_comment_failure(self):
        gh = ListGh({("PUT", "pulls/5/merge"): (200, {"merged": True})}, fail=[("POST", "issues/5/comments")])
        mb.act(gh, pr(), "merge", [], CFG)
        self.assertEqual(len(gh.posted("POST", "ci.yml/dispatches")), 1)
        self.assertEqual(gh.posted("POST", "issues/5/labels")[0][2], {"labels": ["automerged"]})

    def test_merge_order_dispatch_first(self):
        gh = FakeGh({("PUT", "pulls/5/merge"): (200, {"merged": True})})
        mb.act(gh, pr(), "merge", [], CFG)
        order = [c[1] for c in gh.calls if c[0] in ("PUT", "POST")]
        self.assertEqual(order[0], "pulls/5/merge")
        self.assertTrue(order[1].endswith("dispatches"))

    def test_dispatch_failure_after_merge_propagates(self):
        gh = ListGh({("PUT", "pulls/5/merge"): (200, {"merged": True})},
                    fail=[("POST", "actions/workflows/ci.yml/dispatches")])
        with self.assertRaises(mb.GhError):
            mb.act(gh, pr(), "merge", [], CFG)
        self.assertEqual(len(gh.posted("POST", "issues/5/labels")), 0,
                         "dokumentoi nykytila: dispatchin virhe ohittaa automerged-labelin")


class TestMain(unittest.TestCase):
    def run_main(self, event, name="workflow_run", argv=("merge_bot.py",), env=None, check_main_error=None):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "event.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(event, f)
            environ = {"GITHUB_EVENT_PATH": path, "GITHUB_EVENT_NAME": name, "GH_TOKEN": "tok",
                       "GITHUB_REPOSITORY": "Vektori/agent-sandbox", "MERGE_BOT_MODE": "merge"}
            environ.update(env or {})
            manager = mock.Mock()
            with mock.patch.dict(os.environ, environ, clear=True), \
                    mock.patch.object(mb, "Gh") as gh_cls, \
                    mock.patch.object(mb, "process_all", manager.process_all) as process_all, \
                    mock.patch.object(mb, "check_main", manager.check_main) as check_main, \
                    mock.patch.object(mb, "handle_vahti") as vahti:
                if check_main_error:
                    manager.check_main.side_effect = check_main_error
                rc = mb.main(list(argv))
        self.gh_cls, self.manager, self.vahti = gh_cls, manager, vahti
        self.process_all, self.check_main = manager.process_all, manager.check_main
        return rc

    @staticmethod
    def wr(branch="main", event="push", conclusion="success"):
        return {"repository": {"default_branch": "main", "full_name": "Vektori/agent-sandbox"},
                "workflow_run": {"head_branch": branch, "event": event, "conclusion": conclusion, "head_sha": "c" * 40}}

    def test_mode_off_does_nothing_and_needs_no_token(self):
        rc = self.run_main(self.wr(), env={"MERGE_BOT_MODE": "off"})
        self.assertEqual(rc, 0)
        self.gh_cls.assert_not_called()
        self.process_all.assert_not_called()
        self.check_main.assert_not_called()

    def test_mode_off_also_silences_vahti(self):
        rc = self.run_main({"repository": {}}, name="push", argv=("merge_bot.py", "vahti"), env={"MERGE_BOT_MODE": "off"})
        self.assertEqual(rc, 0)
        self.vahti.assert_not_called()

    def test_check_main_runs_before_process_all_for_every_event(self):
        events = [("workflow_run", self.wr()), ("workflow_run", self.wr(branch="claude/issue-4", event="pull_request")),
                  ("workflow_dispatch", {"repository": {"default_branch": "main"}}),
                  ("schedule", {"repository": {"default_branch": "main"}})]
        for name, ev_ in events:
            with self.subTest(event=name, branch=ev_.get("workflow_run", {}).get("head_branch")):
                self.assertEqual(self.run_main(ev_, name=name), 0)
                self.assertEqual([c[0] for c in self.manager.mock_calls], ["check_main", "process_all"])
                self.gh_cls.assert_called_once_with("tok", "Vektori/agent-sandbox")

    def test_check_main_receives_gh_and_cfg(self):
        self.run_main(self.wr(), env={"MERGE_BOT_MODE": "dry-run"})
        args = self.check_main.call_args[0]
        self.assertIs(args[0], self.gh_cls.return_value)
        self.assertEqual(args[1]["mode"], "dry-run")
        self.assertEqual(self.process_all.call_args[0][1]["mode"], "dry-run")

    def test_check_main_github_error_is_logged_and_prs_still_processed(self):
        rc = self.run_main(self.wr(), check_main_error=mb.GhError("GET commits/main: HTTP 500"))
        self.assertEqual(rc, 0)
        self.process_all.assert_called_once()

    def test_dispatch_pr_input(self):
        cases = (("12", 12), (" 7 ", 7), ("", None), ("abc", None), ("#12", None), ("1.5", None), ("0", 0),
                 ("²", None), ("١٢", None), ("-3", None))
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.run_main({"repository": {"default_branch": "main"}, "inputs": {"pr": raw}}, name="workflow_dispatch")
                self.assertEqual(self.process_all.call_args[0][2], expected)

    def test_dispatch_without_inputs(self):
        self.run_main({"repository": {"default_branch": "main"}}, name="workflow_dispatch")
        self.assertIsNone(self.process_all.call_args[0][2])
        self.run_main({"repository": {"default_branch": "main"}, "inputs": None}, name="workflow_dispatch")
        self.assertIsNone(self.process_all.call_args[0][2])

    def test_workflow_run_never_filters_to_one_pr(self):
        self.run_main(self.wr(branch="claude/issue-4", event="pull_request"), env={})
        self.assertIsNone(self.process_all.call_args[0][2])

    def test_vahti_argument_runs_only_vahti(self):
        ev_ = {"repository": {"default_branch": "main"}, "ref": "refs/heads/main"}
        rc = self.run_main(ev_, name="push", argv=("merge_bot.py", "vahti"))
        self.assertEqual(rc, 0)
        self.vahti.assert_called_once()
        self.process_all.assert_not_called()
        self.check_main.assert_not_called()

    def test_vahti_receives_owner_and_allow_list(self):
        ev_ = {"repository": {"default_branch": "main", "owner": {"login": "Vektori"}}}
        self.run_main(ev_, name="push", argv=("merge_bot.py", "vahti"), env={"VAHTI_ALLOW": "renovate[bot]"})
        cfg = self.vahti.call_args[0][2]
        self.assertEqual(cfg["owner"], "Vektori")
        self.assertEqual(cfg["vahti_allow"], ("renovate[bot]",))



# ------------------------------------------------------------------ Codex-portti

SHA = "a" * 40
OLD = "b" * 40


def codex_body(sha=SHA, status="completed", anyf=False, unresolved=False):
    state = {"code_review": {"commit_sha": sha, "has_any_findings": anyf,
                             "has_unresolved_findings": unresolved, "status": status},
             "security_review": {"commit_sha": None, "status": None}}
    return "<!-- codex-pull-request-review-summary -->\n<!-- codex-review-state:v1 " + json.dumps(state) + " -->\nteksti"


def node(body, author="chatgpt-codex-connector", editor=None, edits=(), total=None):
    return {"author": {"login": author}, "body": body,
            "editor": {"login": editor} if editor else None,
            "userContentEdits": {"totalCount": len(edits) if total is None else total,
                                 "nodes": [{"editor": {"login": e}} for e in edits]}}


def thread(resolved, by=None, author="chatgpt-codex-connector"):
    return {"isResolved": resolved, "resolvedBy": {"login": by} if by else None,
            "comments": {"nodes": [{"author": {"login": author}}]}}


def gate(comments=(), threads=(), requested_at=None, now=10_000.0):
    return mb.codex_gate(list(comments), list(threads), SHA, requested_at, now, "Vektori")[0]


class TestCodexGate(unittest.TestCase):
    def test_parse_state(self):
        self.assertEqual(mb.parse_codex_state(codex_body(unresolved=True))["has_unresolved_findings"], True)
        self.assertIsNone(mb.parse_codex_state("ei tilaa"))
        self.assertIsNone(mb.parse_codex_state("<!-- codex-review-state:v1 {rikki} -->"))
        self.assertIsNone(mb.parse_codex_state(None))

    def test_clean_review_for_head_allows_merge(self):
        edits = ("chatgpt-codex-connector", "chatgpt-codex-connector")
        self.assertEqual(gate([node(codex_body(), editor="chatgpt-codex-connector", edits=edits)]), "clean")

    def test_findings_block(self):
        self.assertEqual(gate([node(codex_body(anyf=True, unresolved=True))]), "findings")

    def test_running_waits(self):
        self.assertEqual(gate([node(codex_body(status="running", unresolved=None))], requested_at=9_000.0), "wait")

    def test_running_without_our_request_waits(self):
        # Esim. omistajan oma pyyntö on käynnissä: ei pyydetä toista.
        self.assertEqual(gate([node(codex_body(status="running", unresolved=None))]), "wait")

    def test_running_too_long_times_out(self):
        self.assertEqual(gate([node(codex_body(status="running", unresolved=None))], requested_at=0.0,
                              now=mb.CODEX_TIMEOUT + 1.0), "timeout")

    def test_no_state_requests_once_then_waits_then_times_out(self):
        self.assertEqual(gate([]), "request")
        self.assertEqual(gate([], requested_at=9_000.0), "wait")
        self.assertEqual(gate([], requested_at=0.0, now=mb.CODEX_TIMEOUT + 1.0), "timeout")

    def test_state_for_old_commit_does_not_count(self):
        self.assertEqual(gate([node(codex_body(sha=OLD))]), "request")

    def test_unclear_state_waits(self):
        self.assertEqual(gate([node(codex_body(unresolved=None))]), "wait")

    def test_forged_author_is_ignored(self):
        # Agentti kirjoittaa oman "Codex-tilan": ei kelpaa, katselmointi pyydetään.
        self.assertEqual(gate([node(codex_body(), author="vektori-agent")]), "request")

    def test_codex_comment_edited_by_agent_is_tampered(self):
        self.assertEqual(gate([node(codex_body(), editor="vektori-agent", edits=("vektori-agent",))]), "tampered")
        self.assertEqual(gate([node(codex_body(), editor="chatgpt-codex-connector",
                                    edits=("chatgpt-codex-connector", "vektori-agent"))]), "tampered")

    def test_unseen_edits_are_not_trusted(self):
        self.assertEqual(gate([node(codex_body(), editor="chatgpt-codex-connector",
                                    edits=("chatgpt-codex-connector",), total=150)]), "tampered")

    def test_tampering_with_old_state_also_blocks(self):
        self.assertEqual(gate([node(codex_body(sha=OLD), editor="vektori-agent", edits=("vektori-agent",))]), "tampered")

    def test_resolved_findings_need_owner(self):
        c = [node(codex_body(anyf=True, unresolved=False))]
        self.assertEqual(gate(c, [thread(True, by="vektori-agent")]), "findings")
        self.assertEqual(gate(c, [thread(True, by="Vektori")]), "clean")
        # Muiden kuin Codexin ketjut eivät vaikuta.
        self.assertEqual(gate(c, [thread(True, by="vektori-agent", author="Vektori")]), "clean")

    def test_incomplete_thread_list_fails_closed(self):
        c = [node(codex_body(anyf=True, unresolved=False))]
        self.assertEqual(mb.codex_gate(c, [thread(True, by="Vektori")], SHA, None, 1.0, "Vektori",
                                       threads_complete=False)[0], "findings")
        # Ilman löydöksiä ketjuilla ei ole merkitystä.
        self.assertEqual(mb.codex_gate([node(codex_body())], [], SHA, None, 1.0, "Vektori",
                                       threads_complete=False)[0], "clean")

    def test_latest_completed_state_wins(self):
        c = [node(codex_body(anyf=True, unresolved=True)), node(codex_body())]
        self.assertEqual(gate(c), "clean")

    def test_load_cfg_codex(self):
        self.assertEqual(mb.load_cfg({}, {})["codex"], "off")
        self.assertEqual(mb.load_cfg({"CODEX_REVIEW": "required"}, {})["codex"], "required")
        # Kirjoitusvirhe ei saa ohittaa katselmointia.
        self.assertEqual(mb.load_cfg({"CODEX_REVIEW": "requird"}, {})["codex"], "required")
        self.assertEqual(mb.load_cfg({"CODEX_REQUEST_TOKEN": "x"}, {})["codex_token"], "x")


class GraphGh(FakeGh):
    def __init__(self, comments_nodes=(), threads=(), rest_comments=None, **kw):
        super().__init__(comments=rest_comments or [], **kw)
        self.nodes, self.threads, self.total = list(comments_nodes), list(threads), None

    def graphql(self, query, **variables):
        self.calls.append(("GRAPHQL", "graphql", variables))
        return {"repository": {"pullRequest": {"comments": {"nodes": self.nodes},
                                               "reviewThreads": {"totalCount": self.total if self.total is not None
                                                                 else len(self.threads), "nodes": self.threads}}}}


class TestCodexStep(unittest.TestCase):
    CFG = dict(CFG, codex="required", codex_token="tok")

    def test_clean_lets_merge_continue(self):
        gh = GraphGh([node(codex_body())])
        self.assertTrue(mb.codex_review_step(gh, pr(), self.CFG))
        self.assertEqual(gh.posted("POST", "issues/5/comments"), [])

    def test_request_writes_bot_marker_then_owner_comment(self):
        gh = GraphGh()
        sent = []
        with mock.patch.object(mb, "Gh") as owner_cls:
            owner_cls.return_value.request.side_effect = lambda *a, **k: (sent.append((a, k)), (201, {}, {}))[1]
            self.assertFalse(mb.codex_review_step(gh, pr(), self.CFG))
        owner_cls.assert_called_once_with("tok", "Vektori/agent-sandbox")
        marker = gh.posted("POST", "issues/5/comments")[0][2]["body"]
        self.assertTrue(marker.startswith(f"<!-- merge-bot:codex-request:{SHA} -->"))
        self.assertEqual(sent[0][1]["body"], {"body": "@codex review"})

    def test_existing_marker_waits_without_new_request(self):
        rest = [{"user": {"login": "github-actions[bot]"}, "created_at": "2099-01-01T00:00:00Z",
                 "body": f"<!-- merge-bot:codex-request:{SHA} -->\nPyydän"}]
        gh = GraphGh(rest_comments=rest)
        with mock.patch.object(mb, "Gh") as owner_cls:
            self.assertFalse(mb.codex_review_step(gh, pr(), self.CFG))
        owner_cls.assert_not_called()
        self.assertEqual(gh.posted("POST", "issues/5/comments"), [])

    def test_marker_by_someone_else_does_not_count(self):
        rest = [{"user": {"login": "vektori-agent"}, "created_at": "2099-01-01T00:00:00Z",
                 "body": f"<!-- merge-bot:codex-request:{SHA} -->"}]
        gh = GraphGh(rest_comments=rest)
        with mock.patch.object(mb, "Gh") as owner_cls:
            owner_cls.return_value.request.return_value = (201, {}, {})
            mb.codex_review_step(gh, pr(), self.CFG)
        owner_cls.assert_called_once()

    def test_missing_token_blocks_instead_of_merging(self):
        gh = GraphGh()
        with mock.patch.object(mb, "Gh") as owner_cls:
            self.assertFalse(mb.codex_review_step(gh, pr(), dict(self.CFG, codex_token="")))
        owner_cls.assert_not_called()
        self.assertTrue(gh.posted("POST", "issues/5/labels"))
        self.assertIn("CODEX_REQUEST_TOKEN puuttuu", gh.posted("POST", "issues/5/comments")[0][2]["body"])

    def test_failed_request_blocks_with_status(self):
        gh = GraphGh(responses={("POST", "issues/5/comments"): (201, {"id": 77})})
        with mock.patch.object(mb, "Gh") as owner_cls:
            owner_cls.return_value.request.return_value = (
                403, {"message": "Resource not accessible by personal access token"},
                {"X-Accepted-GitHub-Permissions": "issues=write; pull_requests=write"})
            mb.codex_review_step(gh, pr(), self.CFG)
        bodies = [c[2]["body"] for c in gh.posted("POST", "issues/5/comments")]
        self.assertTrue(any("HTTP 403" in b and "issues=write; pull_requests=write" in b for b in bodies))
        self.assertTrue(gh.posted("POST", "issues/5/labels"))
        # Merkki poistetaan, jotta seuraava ajo yrittää uudelleen.
        self.assertEqual(gh.posted("DELETE", "issues/comments/77")[0][0], "DELETE")

    def test_failed_request_without_marker_id_still_blocks(self):
        gh = GraphGh(responses={("POST", "issues/5/comments"): (201, {})})
        with mock.patch.object(mb, "Gh") as owner_cls:
            owner_cls.return_value.request.return_value = (401, {"message": "Bad credentials"}, {})
            mb.codex_review_step(gh, pr(), self.CFG)
        self.assertEqual(gh.posted("DELETE", "issues/comments/"), [])
        self.assertTrue(any("HTTP 401" in c[2]["body"] for c in gh.posted("POST", "issues/5/comments")))

    def test_dry_run_only_comments(self):
        gh = GraphGh()
        with mock.patch.object(mb, "Gh") as owner_cls:
            mb.codex_review_step(gh, pr(), dict(self.CFG, mode="dry-run"))
        owner_cls.assert_not_called()
        body = gh.posted("POST", "issues/5/comments")[0][2]["body"]
        self.assertIn("dry-codex", body)
        self.assertNotIn("codex-request", body)

    def test_step_passes_thread_completeness(self):
        gh = GraphGh([node(codex_body(anyf=True, unresolved=False))], [thread(True, by="Vektori")])
        gh.total = 150
        self.assertFalse(mb.codex_review_step(gh, pr(), self.CFG))
        self.assertIn("yli 100", gh.posted("POST", "issues/5/comments")[0][2]["body"])
        gh2 = GraphGh([node(codex_body(anyf=True, unresolved=False))], [thread(True, by="Vektori")])
        self.assertTrue(mb.codex_review_step(gh2, pr(), self.CFG))

    def test_findings_hand_over_to_owner_once(self):
        gh = GraphGh([node(codex_body(anyf=True, unresolved=True))])
        self.assertFalse(mb.codex_review_step(gh, pr(), self.CFG))
        body = gh.posted("POST", "issues/5/comments")[0][2]["body"]
        self.assertIn(f"<!-- merge-bot:codex-findings:{SHA} -->", body)
        self.assertIn("agent-ready", body)
        self.assertTrue(gh.posted("POST", "issues/5/labels"))

    def test_process_pr_runs_gate_only_when_codex_required(self):
        with mock.patch.object(mb, "evaluate", return_value=("merge", [])), \
             mock.patch.object(mb, "pr_state", return_value=pr()), \
             mock.patch.object(mb, "summarize_ci", return_value="success"), \
             mock.patch.object(mb, "summarize_checks", return_value="success"), \
             mock.patch.object(mb, "act") as act, \
             mock.patch.object(mb, "codex_review_step", return_value=False) as step:
            gh = FakeGh(responses={("GET", "actions/workflows/ci.yml/runs"): (200, {"workflow_runs": []}),
                                   ("GET", f"commits/{SHA}/check-runs"): (200, {"check_runs": []})})
            mb.process_pr(gh, 5, dict(CFG, codex="off"), False)
            step.assert_not_called()
            act.assert_called_once()
            act.reset_mock()
            mb.process_pr(gh, 5, dict(CFG, codex="required"), False)
            step.assert_called_once()
            act.assert_not_called()


    def test_main_issue_comment_processes_only_that_pr(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump({"issue": {"number": 31, "pull_request": {}}, "repository": {"full_name": "Vektori/agent-sandbox"}}, f)
        self.addCleanup(os.unlink, f.name)
        env = {"GITHUB_EVENT_PATH": f.name, "GITHUB_EVENT_NAME": "issue_comment", "GH_TOKEN": "t",
               "MERGE_BOT_MODE": "merge", "GITHUB_REPOSITORY": "Vektori/agent-sandbox"}
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(mb, "check_main"), \
             mock.patch.object(mb, "process_all") as pa:
            mb.main(["merge_bot.py"])
        self.assertEqual(pa.call_args[0][2], 31)


if __name__ == "__main__":
    unittest.main()
