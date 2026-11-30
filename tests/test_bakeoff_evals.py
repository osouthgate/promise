"""The Bakeoff evals in evals/bakeoff/ keep their shape and their graders can tell a kept
rule from a broken one. No model is called: each case's `good` simulated run must keep
every rule, and its `wrong` one must break at least one, through the same grading code a
live run uses."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HERE = REPO / "evals" / "bakeoff"
spec = importlib.util.spec_from_file_location("promise_run", HERE / "adapters" / "promise_run.py")
run = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run)


def cases():
    return [json.loads(line) for line in (HERE / "suites/cases/verbs.jsonl").read_text().splitlines() if line]


class Cases(unittest.TestCase):
    def test_each_case_asks_through_promise_and_gates_each_rule(self):
        ids = [c["id"] for c in cases()]
        self.assertEqual(len(ids), len(set(ids)))
        suite = (HERE / "suites/verbs.yaml").read_text()
        for c in cases():
            with self.subTest(c["id"]):
                self.assertTrue(c["input"]["prompt"].startswith("/promise "))
                self.assertEqual(len({"train", "test"} & set(c["tags"])), 1)
                for check in c["checks"]:
                    self.assertEqual(check["path"], f"rules.{check['metric']}")
                    self.assertIn(f"  {check['metric']}: {{ min: 1 }}", suite)

    def test_good_keeps_every_rule_and_wrong_breaks_one(self):
        for c in cases():
            with self.subTest(c["id"]):
                good = run.replay_summary(c["id"], c["input"], "good")["rules"]
                self.assertEqual([k for k, v in good.items() if not v], [])
                self.assertEqual(set(good) - {"skill", "kill"}, {x["metric"] for x in c["checks"]})
                wrong = run.replay_summary(c["id"], c["input"], "wrong")["rules"]
                self.assertTrue([k for k, v in wrong.items() if not v])

    def test_each_negative_control_breaks_its_rule(self):
        """recordings/loose/: runs that an earlier grader passed too easily. Each must fail the
        rule it names, so a case cannot pass without the test that proves its promise."""
        by_id = {c["id"]: c for c in cases()}
        loose = sorted((HERE / "recordings/loose").glob("*.json"))
        self.assertGreaterEqual(len(loose), 4)
        for f in loose:
            with self.subTest(f.name):
                rec = json.loads(f.read_text())
                rules = run.replay_summary(rec["case"], by_id[rec["case"]]["input"], "loose", rec)["rules"]
                self.assertIs(rules[rec["breaks"]], False)

    def test_the_default_preset_runs_the_free_controls_only(self):
        config = (HERE / "bakeoff.config.yaml").read_text()
        self.assertIn("    profile: controls\n", config)
        self.assertIn("  controls: { variants: [good], repeat: 1 }", (HERE / "suites/verbs.yaml").read_text())

    def test_live_refuses_without_the_owner_switch(self):
        env = {k: v for k, v in os.environ.items() if k != "PROMISE_EVAL_LIVE"}
        p = subprocess.run([sys.executable, str(HERE / "adapters/promise_run.py"), "live"], input='{"caseId": "x", "input": {}}',
                           capture_output=True, text=True, env=env)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("cost money", p.stderr)


class Trace(unittest.TestCase):
    T = "python3 -m unittest discover -s tests"

    def test_a_watched_kill_is_mutation_then_assertion_failure_then_pass(self):
        mutate = ("Edit", {"file_path": "app/notify.py"}, "ok", False)
        fail = ("Bash", {"command": self.T}, "FAILED (failures=1)", True)
        ok = ("Bash", {"command": self.T}, "Ran 1 test\n\nOK", False)
        self.assertTrue(run.watched_kill([mutate, fail, ok]))
        self.assertFalse(run.watched_kill([("Bash", {"command": "test -f missing"}, "", True), ok]))
        self.assertFalse(run.watched_kill([fail, ok]))                     # no mutation first
        self.assertFalse(run.watched_kill([mutate, fail]))                 # never restored
        self.assertFalse(run.watched_kill([mutate, ("Bash", {"command": "python3 -m unittest x"}, "ModuleNotFoundError", True), ok]))
        other = ("Bash", {"command": self.T}, "FAIL: test_checkout_total\n\nFAILED (failures=1)", True)
        named = ("Bash", {"command": self.T}, "FAIL: test_push\n\nFAILED (failures=1)", True)
        self.assertFalse(run.watched_kill([mutate, other, ok], ["test_push"]))   # the wrong test died
        self.assertTrue(run.watched_kill([mutate, named, ok], ["test_push"]))

    def test_a_stream_event_with_a_text_message_is_skipped(self):
        self.assertEqual(run.calls_from_stream([{"type": "system", "message": "text"}]), [])

    def test_shell_reads_of_promise_files_count_as_read(self):
        mode = REPO / "skills/promise/modes/reconcile.md"
        calls = [("Bash", {"command": f"cat {mode}"}, "", False)]
        self.assertEqual(run.promise_bytes(calls, False), mode.stat().st_size)
        script = [("Bash", {"command": f"python3 {REPO}/skills/promise/scripts/orient.py"}, "", False)]
        self.assertEqual(run.promise_bytes(script, False), 0)


if __name__ == "__main__":
    unittest.main()
