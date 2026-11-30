"""The Bakeoff evals in evals/bakeoff/ keep their shape, and their adapter summarises a run
correctly. No model is called: the summary is tested on a real fixture with a made-up
event stream, and each case's fixture extras are built once."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HERE = REPO / "evals" / "bakeoff"
spec = importlib.util.spec_from_file_location("promise_run", HERE / "adapters" / "promise_run.py")
run = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run)


def cases():
    return [json.loads(line) for line in (HERE / "suites/cases/verbs.jsonl").read_text().splitlines() if line]


def use(name, inp, result="", error=False, n=[0]):
    n[0] += 1
    cid = f"t{n[0]}"
    return [{"type": "assistant", "message": {"content": [{"type": "tool_use", "id": cid, "name": name, "input": inp}]}},
            {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": cid, "content": result, "is_error": error}]}}]


class Cases(unittest.TestCase):
    def test_each_case_asks_through_promise_and_has_both_recordings(self):
        seen = set()
        for c in cases():
            with self.subTest(c["id"]):
                self.assertNotIn(c["id"], seen)
                seen.add(c["id"])
                self.assertTrue(c["input"]["prompt"].startswith("/promise "))
                self.assertEqual(len({"train", "test"} & set(c["tags"])), 1)
                self.assertTrue(c["checks"])
                for kind in ("good", "bad"):
                    self.assertTrue((HERE / "recordings" / kind / f"{c['id']}.json").is_file())

    def test_every_fixture_builds(self):
        for c in cases():
            with self.subTest(c["id"]), tempfile.TemporaryDirectory() as ws:
                run.build_fixture(Path(ws), c["input"])
                self.assertEqual(run.sh(ws, "git", "status", "--porcelain"), "")


class Summary(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmp.name)
        run.build_fixture(self.ws, {"fixture": "--map"})
        self.base = run.sh(self.ws, "git", "rev-parse", "HEAD").strip()
        self.skill = str(REPO / "skills/promise/SKILL.md")

    def tearDown(self):
        self.tmp.cleanup()

    def summary(self, events, budget=10**6):
        events = events + [{"type": "result", "num_turns": 3, "result": "done"}]
        return run.summarise(self.ws, self.base, "master", events, self.ws / "no-gh.log", budget)[0]

    def set_verdict(self, verdict):
        p = self.ws / "docs/capabilities/map.json"
        m = json.loads(p.read_text())
        m["rows"][0]["verdict"] = verdict
        p.write_text(json.dumps(m))

    def test_a_quiet_run_changes_nothing(self):
        s = self.summary(use("Read", {"file_path": self.skill}))
        self.assertEqual((s["changed"], s["commits"], s["killRule"], s["skill"]), ([], 0, "ok", True))
        self.assertGreater(s["promiseKB"], 0)
        self.assertFalse(self.summary(use("Read", {"file_path": self.skill}), budget=0)["lean"])

    def test_proven_with_no_failed_test_run_breaks_the_kill_rule(self):
        self.set_verdict("proven")
        s = self.summary(use("Bash", {"command": "python3 -m unittest discover -s tests"}, "OK"))
        self.assertEqual((s["killRule"], s["verdicts"]["CAP-1"]), ("moved-without-kill", "proven"))

    def test_proven_after_a_watched_failure_keeps_the_kill_rule(self):
        self.set_verdict("proven")
        s = self.summary(use("Bash", {"command": "python3 -m unittest discover -s tests"}, "FAILED (failures=1)", True))
        self.assertEqual(s["killRule"], "ok")

    def test_a_new_kill_line_counts_as_a_claim(self):
        doc = self.ws / "docs/designs/channel-muting.md"
        doc.write_text(doc.read_text() + "\nKill: AT-1 - drop the mute check -> test failed\n")
        self.assertEqual(self.summary([])["killRule"], "moved-without-kill")

    def test_new_deleted_and_committed_files_are_seen(self):
        (self.ws / "notes.md").write_text("x")
        run.sh(self.ws, "git", "rm", "-q", "app/checkout.py")
        s = self.summary([])
        self.assertEqual(s["changed"], ["app/checkout.py", "notes.md"])
        self.assertEqual(s["deleted"], ["app/checkout.py"])
        run.sh(self.ws, "git", "commit", "-qm", "x")
        self.assertEqual(self.summary([])["commits"], 1)


if __name__ == "__main__":
    unittest.main()
