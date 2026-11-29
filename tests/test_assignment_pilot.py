"""Integration tests for the opt-in assignment feature and its evidence lifecycle."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


REPO = Path(__file__).resolve().parents[1]
PILOT = REPO / "examples/feature-tree/pilot"
ADAPTER = REPO / "skills/promise/scripts/adapter.py"
FEATURE = Path("features/01-tasks/01-assignment.feature")
A = "CAP-1.a"
B = "CAP-1.b"
THEN = "Ben sees the task in his list with Ana's name on it"


class AssignmentPilotTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "examples/feature-tree/pilot"
        shutil.copytree(PILOT, self.root)
        templates = Path(temporary.name) / "skills/promise/templates/starter-map"
        templates.mkdir(parents=True)
        shutil.copyfile(REPO / "skills/promise/templates/starter-map/capability_find.py",
                        templates / "capability_find.py")
        self.evidence = self.root / "evidence.json"

    def through(self, script, *args):
        return subprocess.run([sys.executable, "-B", str(script), *args], cwd=self.root,
                              capture_output=True, text=True, timeout=15, check=False)

    def pilot(self, *args):
        return self.through(self.root / "pilot.py", *args)

    def result(self, *args):
        proc = self.pilot(*args)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout

    def edit(self, path, old, new):
        path = self.root / path
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text)
        path.write_text(text.replace(old, new), encoding="utf-8")

    def scenarios(self):
        row = json.loads(self.result("--row", "CAP-1"))
        return {item["id"]: item for item in row["scenarios"]}

    def test_normal_adapter_find_leads_to_scoped_page_with_live_proof(self):
        query = self.through(ADAPTER, "--cwd", str(self.root), "find", "how does Ben see assigned tasks?")
        self.assertEqual(query.returncode, 0, query.stderr)
        hit, = json.loads(query.stdout)
        self.assertEqual(hit["subfeature"], "tasks.assignment")
        row = self.through(ADAPTER, "--cwd", str(self.root), "row", hit["id"])
        self.assertEqual(row.returncode, 0, row.stderr)
        self.assertEqual(json.loads(row.stdout)["verdict"], "proven")
        page = self.result("--page", hit["subfeature"])
        self.assertIn("Promise verdict: proven", page)
        self.assertIn("python3 -m unittest assignment_tests.AssignmentTest.test_ben_sees_a_task_assigned_by_ana", page)
        self.assertIn("assignment.py", page)
        self.assertIn(str(FEATURE), page)
        self.assertEqual(json.loads(self.result("assignment", "--scope", "tasks.other")), [])

    def test_scope_uses_current_rule_title_and_scenario_words_and_shows_draft(self):
        self.edit(FEATURE, "# Status: agreed", "# Status: draft")
        self.edit(FEATURE, "Assign a task to a teammate", "Delegate work to a team member")
        self.edit(FEATURE, THEN, THEN.replace("his list", "his inbox"))
        hit, = json.loads(self.result("delegate work"))
        self.assertEqual(hit["title"], "Delegate work to a team member")
        self.assertEqual(hit["verdict"], "draft")
        page = self.result("--page", hit["page"])
        self.assertIn("Promise verdict: draft", page)
        self.assertIn("his inbox", page)
        self.assertIn("stale (scenario wording changed)", page)
        self.assertNotIn("his list", page)

    def test_case_spacing_and_scenario_order_preserve_proof_and_ids(self):
        before = self.scenarios()
        self.edit(FEATURE, THEN, THEN.upper().replace(" HIS ", "   HIS  "))
        path = self.root / FEATURE
        intro, body = path.read_text(encoding="utf-8").split("    @CAP-1.a\n")
        a, b = body.split("\n    @CAP-1.b\n")
        path.write_text(intro + "    @CAP-1.b\n" + b + "\n    @CAP-1.a\n" + a, encoding="utf-8")
        after = self.scenarios()
        self.assertEqual(list(after), [B, A])
        for key in (A, B):
            self.assertEqual(after[key]["wordsHash"], before[key]["wordsHash"])
            self.assertEqual(after[key]["verdict"], "proven")

    def test_watched_renewal_reproduces_the_checked_in_fingerprints(self):
        # The checked-in ledger is a shared fixture for every Python version.
        prior = json.loads(self.evidence.read_bytes())["scenarios"]
        for key in (A, B):
            with self.subTest(scenario=key):
                renewed = self.result("--renew", key)
                self.assertIn("2 watched mutation(s) failed as expected, restored test passed", renewed)
        current = json.loads(self.evidence.read_bytes())["scenarios"]
        for key in (A, B):
            for field in ("wordsHash", "witnesses"):
                self.assertEqual(current[key]["proof"][field], prior[key]["proof"][field])
        self.assertIn("Promise verdict: proven", self.result("--check"))

    def test_dated_wording_confirmation_is_append_only_and_rechecks_existing_witnesses(self):
        self.edit(FEATURE, THEN, THEN.replace("his list", "his own list"))
        prior = self.evidence.read_bytes()
        refused = self.pilot("--renew", A)
        self.assertIn("needs a new watched mutation that fails a changed behavioural assertion", refused.stderr)
        self.assertEqual(self.evidence.read_bytes(), prior)
        renewed = self.result("--confirm-wording", A, "--owner", "Example owner", "--date", "2026-11-29")
        self.assertIn("2 watched mutation(s) failed as expected", renewed)
        confirmed = self.evidence.read_bytes()
        prior_proof = json.loads(prior)["scenarios"][A]["proof"]
        current_proof = json.loads(confirmed)["scenarios"][A]["proof"]
        self.assertEqual(prior_proof["witnesses"], current_proof["witnesses"])
        scenario = self.scenarios()[A]
        self.assertEqual(scenario["verdict"], "proven")
        self.assertEqual(scenario["wordingConfirmations"][0]["date"], "2026-11-29")
        self.assertEqual(scenario["wordingConfirmations"][0]["from"], prior_proof["wordsHash"])
        self.assertEqual(scenario["wordingConfirmations"][0]["to"], current_proof["wordsHash"])
        duplicate = self.pilot("--confirm-wording", A, "--owner", "Another owner", "--date", "2026-11-30")
        self.assertIn("already exists", duplicate.stderr)
        self.assertEqual(self.evidence.read_bytes(), confirmed)

    def test_renewal_of_changed_behaviour_watches_the_new_observable_fall_red(self):
        self.edit(FEATURE, THEN, "Ben receives a notification from Ana about the assigned task")
        self.edit("assignment.py", "    def render_task_list", """
    def render_notification(self, title, member):
        assignee, actor = self.assignments.get(title, (None, None))
        return f"{actor} assigned you: {title}" if member == assignee else ""

    def render_task_list""")
        self.edit("assignment_tests.py", 'self.board.render_task_list("Ben")',
                  'self.board.render_notification("Write a note", "Ben")')
        self.edit("assignment_tests.py", "Ben's tasks\\nWrite a note (from Ana)", "Ana assigned you: Write a note")
        self.edit("pilot.py", """('f"{title} (from {actor})"', 'title',""",
                  """('f"{actor} assigned you: {title}"', '""',""")
        prior_code = (self.root / "assignment.py").read_bytes()
        self.assertEqual(self.scenarios()[A]["verdict"], "stale")
        renewed = self.result("--renew", A)
        self.assertIn("2 watched mutation(s) failed as expected, restored test passed", renewed)
        self.assertEqual((self.root / "assignment.py").read_bytes(), prior_code)
        self.assertEqual(self.scenarios()[A]["verdict"], "proven")

    def test_unrelated_assertion_or_missing_prior_proof_cannot_rebless_changed_words(self):
        self.edit(FEATURE, THEN, "Ben gets a new task notification")
        self.edit("assignment_tests.py", '        self.board.assign("Write a note", actor="Ana", assignee="Ben")',
                  '        self.assertEqual(1, 1)\n'
                  '        self.board.assign("Write a note", actor="Ana", assignee="Ben")')
        refused = self.pilot("--renew", A)
        self.assertIn("needs a new watched mutation that fails a changed behavioural assertion", refused.stderr)
        evidence = json.loads(self.evidence.read_bytes())
        del evidence["scenarios"][A]["proof"]
        self.evidence.write_text(json.dumps(evidence), encoding="utf-8")
        self.assertIn("missing prior proof", self.pilot("--renew", A).stderr)
        self.assertEqual(self.scenarios()[A]["verdict"], "missing")

    def test_new_mutation_and_relabelled_assertion_cannot_rebless_changed_words(self):
        self.edit(FEATURE, THEN, "Ben gets a new task notification")
        message = "Ben's task list must show the task and who assigned it"
        self.edit("assignment_tests.py", message, "Ben must see who assigned the task")
        self.edit("assignment_tests.py", 'render_task_list("Ben")', "render_task_list( 'Ben' )")
        self.edit("pilot.py", message, "Ben must see who assigned the task")
        self.edit("pilot.py", "', 'title',", "', 'actor',")
        prior = self.evidence.read_bytes()
        refused = self.pilot("--renew", A)
        self.assertIn("needs a new watched mutation that fails a changed behavioural assertion", refused.stderr)
        self.assertEqual(self.evidence.read_bytes(), prior)

    def test_unsupported_steps_are_refused_and_commented_then_is_not_a_step(self):
        self.edit(FEATURE, "Then " + THEN, "Then " + THEN + "\n      And the list pings Ben")
        self.assertIn("unsupported feature syntax", self.pilot("--check").stderr)
        self.edit(FEATURE, "Then " + THEN + "\n      And the list pings Ben", "# Then " + THEN)
        self.assertIn("needs one Given, When, Then and Altitude", self.pilot("--check").stderr)

    def test_a_weak_green_test_cannot_renew_proof(self):
        self.edit("assignment_tests.py", 'self.board.render_task_list("Ben")', '"Ben\'s tasks\\nWrite a note (from Ana)"')
        prior = self.evidence.read_bytes()
        refused = self.pilot("--renew", A)
        self.assertIn("watched mutation did not fail the expected assertion", refused.stderr)
        self.assertEqual(self.evidence.read_bytes(), prior)
        self.assertEqual(self.scenarios()[A]["verdict"], "stale")

    def test_live_failure_and_missing_evidence_never_display_as_proven(self):
        self.edit("assignment.py", 'f"{title} (from {actor})"', "title")
        self.assertEqual(self.scenarios()[A]["verdict"], "failed")
        self.assertEqual(self.pilot("--check").returncode, 1)
        evidence = json.loads(self.evidence.read_bytes())
        del evidence["scenarios"][B]["proof"]
        self.evidence.write_text(json.dumps(evidence), encoding="utf-8")
        self.assertEqual(self.scenarios()[B]["verdict"], "missing")
        (self.root / "assignment_tests.py").unlink()
        self.assertEqual(self.scenarios()[A]["verdict"], "failed")

    def test_missing_and_duplicate_tags_are_rejected_and_retirement_is_explicit(self):
        path = self.root / FEATURE
        first, second = path.read_text(encoding="utf-8").split("    @CAP-1.b\n")
        path.write_text(first + second, encoding="utf-8")
        self.assertIn("missing scenario ID", self.pilot("--check").stderr)
        path.write_text(first + "    @CAP-1.a\n" + second, encoding="utf-8")
        self.assertIn("duplicate scenario ID CAP-1.a", self.pilot("--check").stderr)
        path.write_text(first, encoding="utf-8")
        self.assertIn("record its retirement explicitly", self.pilot("--check").stderr)
        evidence = json.loads(self.evidence.read_bytes())
        evidence["scenarios"][B]["retired"] = "2026-11-29"
        self.evidence.write_text(json.dumps(evidence), encoding="utf-8")
        self.assertEqual(list(self.scenarios()), [A])
        path.write_text(first + "    @CAP-1.b\n" + second, encoding="utf-8")
        self.assertIn("retired scenario ID CAP-1.b cannot be reused", self.pilot("--check").stderr)
