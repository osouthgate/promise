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
CHECK = REPO / "skills/promise/scripts/check.py"
START = REPO / "skills/promise/scripts/start_map.py"
READER = REPO / "skills/promise/templates/starter-map/capability_find.py"
FEATURE = Path("features/01-tasks/01-assignment.feature")
A = "CAP-1.a"
B = "CAP-1.b"
C = "CAP-2.a"
THEN = "Ben sees the task in his list with Ana's name on it"


class AssignmentPilotTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "examples/feature-tree/pilot"
        shutil.copytree(PILOT, self.root)
        templates = Path(temporary.name) / READER.parent.relative_to(REPO)
        shutil.copytree(READER.parent, templates, ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copyfile(START.with_name("lookup_preview.py"), templates / "lookup_preview.py")
        self.evidence = self.root / "evidence.json"
        self.edit(FEATURE, "# Status: draft", "# Status: agreed")
        self.git("init", "-q")
        self.commit("Before the pilot", "--allow-empty")
        self.git("add", ".")
        self.commit("Trusted pilot baseline")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")

    def commit(self, message, *args):
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.test",
                 "commit", "-qm", message, *args)

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.root, capture_output=True,
                              text=True, timeout=15, check=True).stdout.strip()

    def through(self, script, *args):
        return subprocess.run([sys.executable, "-B", str(script), *args], cwd=self.root,
                              capture_output=True, text=True, timeout=15, check=False)

    def pilot(self, *args):
        return self.through(READER, "--map", "map.json", *args)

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

    def change_watches(self, update):
        ledger = json.loads(self.evidence.read_bytes())
        update(ledger["scenarios"][A]["spec"]["watches"])
        self.evidence.write_text(json.dumps(ledger, indent=2) + "\n", encoding="utf-8")

    def test_normal_adapter_find_leads_to_scoped_page_with_recorded_proof(self):
        query = self.through(ADAPTER, "--cwd", str(self.root), "find", "how does Ben see assigned tasks?")
        self.assertEqual(query.returncode, 0, query.stderr)
        hit = json.loads(query.stdout)[0]
        self.assertEqual(hit["subfeature"], "tasks.assignment")
        direct_hit = json.loads(self.result("how does Ben see assigned tasks?"))[0]
        self.assertEqual(direct_hit["evidenceMode"], "recorded")
        row = self.through(ADAPTER, "--cwd", str(self.root), "row", hit["id"])
        self.assertEqual(row.returncode, 0, row.stderr)
        self.assertEqual(json.loads(row.stdout)["verdict"], "proven")
        self.assertEqual(json.loads(row.stdout)["evidenceMode"], "recorded")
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
        page = self.result("--page", hit["subfeature"])
        self.assertIn("Promise verdict: draft", page)
        self.assertIn("his inbox", page)
        self.assertIn("scenario wording changed; proof owed", page)
        self.assertNotIn("his list", page)

    def test_draft_evidence_can_pass_live_check_without_agreeing_the_promise(self):
        self.edit(FEATURE, "# Status: agreed", "# Status: draft")
        self.assertEqual(json.loads(self.result("--row", "CAP-1"))["verdict"], "draft")
        check = self.result("--check")
        self.assertIn("CAP-1: Promise verdict: draft", check)
        self.assertIn("Evidence check: active scenario watches passed", check)
        self.assertNotIn("Watched assertion", check)  # the check prints a verdict line per Rule, not pages

    def test_one_assertion_watched_by_two_mutations_is_listed_once(self):
        page = self.result("--page", "tasks.assignment")
        line = "Watched assertion: Ben's task list must show the task and who assigned it (2 mutations)"
        self.assertEqual(page.count("Watched assertion: Ben's task list"), 1, page)
        self.assertIn(line, page)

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
        for key, count in ((A, 2), (B, 2), (C, 1)):
            with self.subTest(scenario=key):
                renewed = self.result("--renew", key)
                self.assertIn(f"{count} watched mutation(s) failed as expected, restored test passed", renewed)
        current = json.loads(self.evidence.read_bytes())["scenarios"]
        for key in (A, B, C):
            for field in ("wordsHash", "witnesses"):
                self.assertEqual(current[key]["proof"][field], prior[key]["proof"][field])
        self.assertIn("Promise verdict: proven", self.result("--check"))

    def test_dated_wording_proposal_rechecks_existing_witnesses_but_needs_review(self):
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
        self.assertEqual(scenario["verdict"], "stale")
        self.assertEqual(scenario["wordingConfirmations"], [])
        candidate, = json.loads(confirmed)["scenarios"][A]["confirmations"]
        self.assertEqual(candidate["date"], "2026-11-29")
        self.assertEqual(candidate["from"], prior_proof["wordsHash"])
        self.assertEqual(candidate["to"], current_proof["wordsHash"])
        check = self.pilot("--check")
        self.assertEqual(check.returncode, 1)
        self.assertIn("authorised GitHub Approve review", check.stderr)
        self.assertIn(f"-Then {THEN}", check.stdout)
        self.assertIn(f"+Then {THEN.replace('his list', 'his own list')}", check.stdout)
        self.assertIn("still needs a separate GitHub review check", self.result("--replay-watches"))
        self.git("add", ".")
        self.commit("Propose a wording confirmation")
        self.assertIn("authorised GitHub Approve review", self.pilot("--check").stderr)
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
        def change(watches):
            watches[1][:2] = ['f"{actor} assigned you: {title}"', '""']

        self.change_watches(change)
        prior_code = (self.root / "assignment.py").read_bytes()
        self.assertEqual(self.scenarios()[A]["verdict"], "stale")
        renewed = self.result("--renew", A)
        self.assertIn("2 watched mutation(s) failed as expected, restored test passed", renewed)
        self.assertEqual((self.root / "assignment.py").read_bytes(), prior_code)
        self.assertEqual(self.scenarios()[A]["verdict"], "proven")
        self.assertEqual(self.scenarios()[B]["verdict"], "proven")
        self.assertIn("Promise verdict: proven", self.result("--check"))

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
        def change(watches):
            for watch in watches:
                watch[2] = "Ben must see who assigned the task"
            watches[1][1] = "actor"

        self.change_watches(change)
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
        self.assertEqual(self.scenarios()[A]["verdict"], "proven")

    def test_readers_keep_recorded_status_without_executing_tests(self):
        evidence_before = self.evidence.read_bytes()
        self.edit("assignment.py", 'f"{title} (from {actor})"', "title")
        self.assertEqual(self.scenarios()[A]["verdict"], "proven")
        self.assertIn("cited test failed", self.pilot("--check").stderr)
        (self.root / "assignment_tests.py").unlink()
        self.assertIn("watched proof recorded", self.result("--page", "tasks.assignment"))
        self.assertEqual(json.loads(self.result("assign a task to a teammate"))[0]["verdict"], "proven")
        self.assertEqual(self.evidence.read_bytes(), evidence_before)
        evidence = json.loads(self.evidence.read_bytes())
        del evidence["scenarios"][B]["proof"]
        self.evidence.write_text(json.dumps(evidence), encoding="utf-8")
        self.assertEqual(self.scenarios()[B]["verdict"], "missing")

    def test_check_compares_updated_hash_to_trusted_feature_words(self):
        self.edit(FEATURE, THEN, "Ben receives a text notification")
        evidence = json.loads(self.evidence.read_bytes())
        proof = evidence["scenarios"][A]["proof"]
        old_hash = proof["wordsHash"]
        proof["wordsHash"] = self.scenarios()[A]["wordsHash"]
        self.git("add", self.evidence.name)
        self.evidence.write_text(json.dumps(evidence), encoding="utf-8")
        self.assertIn("proof owed", self.scenarios()[A]["why"])
        page = self.result("--page", "tasks.assignment")
        self.assertIn("proof owed", page)
        self.assertIn("needs a new watched mutation", self.pilot("--check").stderr)
        self.assertIn("trusted git baseline unavailable", self.pilot("--check", "--base", "missing-ref").stderr)
        base = self.git("rev-parse", "HEAD")
        self.git("add", ".")
        self.commit("Edited words and matching hash")
        self.assertIn("needs a new watched mutation", self.pilot("--check").stderr)
        self.assertIn("proof owed", self.scenarios()[A]["why"])
        self.assertIn("needs a new watched mutation", self.pilot("--check", "--base", base).stderr)
        checked = self.through(CHECK, "--cwd", str(self.root), "--base", base, "--no-map", "--map-checks")
        self.assertEqual(checked.returncode, 1, checked.stdout + checked.stderr)
        self.assertIn("needs a new watched mutation", checked.stdout + checked.stderr)
        evidence["scenarios"][A]["confirmations"] = [{
            "from": old_hash[::-1], "to": proof["wordsHash"], "owner": "Owner", "date": "2026-11-29",
        }]
        self.evidence.write_text(json.dumps(evidence), encoding="utf-8")
        self.assertIn("must match the trusted old and current wording",
                      self.pilot("--check", "--base", base).stderr)

    def test_first_adoption_needs_an_explicit_base_without_either_record(self):
        self.assertIn("Promise verdict: proven", self.result("--check", "--base", "HEAD^"))
        original = self.evidence.read_bytes()
        self.git("rm", self.evidence.name)
        self.commit("Remove only the ledger")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.evidence.write_bytes(original)
        for args in (("--check",), ("--check", "--base", "HEAD")):
            self.assertIn("trusted git baseline must contain both", self.pilot(*args).stderr)

    def test_check_fails_closed_without_a_remote_baseline(self):
        self.git("update-ref", "-d", "refs/remotes/origin/main")
        check = self.pilot("--check")
        self.assertEqual(check.returncode, 1)
        self.assertIn("trusted git baseline unavailable", check.stderr)
        self.assertNotIn("shallow", check.stderr)  # the fix-it hint is only for a shallow clone

    def test_a_shallow_clone_is_told_how_to_get_a_baseline(self):
        shallow = self.root.parent / "shallow"
        subprocess.run(["git", "clone", "-q", "--depth", "1", self.root.as_uri(), str(shallow)],
                       capture_output=True, timeout=30, check=True)
        check = subprocess.run([sys.executable, "-B", str(READER), "--map", "map.json", "--check",
                                "--base", "no-such-ref"], cwd=shallow, capture_output=True, text=True, timeout=15)
        self.assertEqual(check.returncode, 1)
        self.assertIn("This clone is shallow: run git fetch --unshallow, or pass --base <ref>", check.stderr)

    def test_first_opt_in_of_existing_feature_uses_the_trusted_manifest(self):
        path = self.root / "map.json"
        current = path.read_text(encoding="utf-8")
        legacy = json.loads(current)
        del legacy["scenarioEvidence"]
        ledger = self.evidence.read_bytes()
        path.write_text(json.dumps(legacy), encoding="utf-8")
        self.git("rm", self.evidence.name)
        self.git("add", "map.json")
        self.commit("Feature tree exists before opting into scenario evidence")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        path.write_text(current, encoding="utf-8")
        self.evidence.write_bytes(ledger)
        self.assertIn("Evidence check: active scenario watches passed", self.result("--check"))

    def test_first_map_for_existing_feature_needs_an_explicit_base_with_no_ledger(self):
        path = self.root / "map.json"
        manifest, ledger = path.read_bytes(), self.evidence.read_bytes()
        self.git("checkout", "--orphan", "unmapped-features")
        self.git("rm", "-f", "map.json", self.evidence.name)
        self.commit("Existing features before the first map")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        path.write_bytes(manifest)
        self.evidence.write_bytes(ledger)
        implicit = self.pilot("--check")
        self.assertEqual(implicit.returncode, 1)
        self.assertIn("trusted git baseline must contain both", implicit.stderr)
        self.assertIn("Evidence check: active scenario watches passed", self.result("--check", "--base", "HEAD"))

    def test_missing_baseline_manifest_does_not_bypass_existing_ledger(self):
        path = self.root / "map.json"
        manifest = path.read_bytes()
        self.git("rm", "map.json")
        self.commit("Evidence pre-dates this manifest")
        path.write_bytes(manifest)
        self.edit(FEATURE, "# Status: agreed", "# Status: draft")
        ledger = json.loads(self.evidence.read_bytes())
        ledger["scenarios"][A].pop("proof")
        self.evidence.write_text(json.dumps(ledger), encoding="utf-8")
        checked = self.pilot("--check", "--base", "HEAD")
        self.assertEqual(checked.returncode, 1)
        self.assertIn(f"{A}: missing: no watched proof recorded", checked.stderr)

    def test_draft_in_same_feature_can_owe_proof_while_agreed_rule_replays(self):
        self.edit(FEATURE, "and Ana is told why", """and Ana is told why

  @CAP-3
  Rule: Assign a due date
    # Status: draft

    @CAP-3.a
    Scenario: An upcoming due date
      # Altitude: perception
      Given Ben owns a task
      When he adds a due date
      Then Ben sees the date""")
        row = json.loads(self.result("--row", "CAP-3"))
        self.assertEqual(row["verdict"], "draft")
        self.assertIn("proof owed", row["scenarios"][0]["why"])
        self.assertIn("proof owed", self.result("--page", "tasks.assignment"))
        self.assertIn("Promise verdict: proven", self.result("--check"))
        ledger = json.loads(self.evidence.read_bytes())
        ledger["scenarios"]["CAP-3.a"] = {"spec": {"watches": []}}
        self.evidence.write_text(json.dumps(ledger), encoding="utf-8")
        self.assertIn("Promise verdict: proven", self.result("--check"))
        self.edit(FEATURE, "# Status: draft", "# Status: agreed")
        self.assertIn("CAP-3.a: missing", self.pilot("--check").stderr)

    def test_rejects_unknown_altitude_and_mismatched_unittest_module(self):
        learner = "features/01-tasks/02-task-page.feature"
        self.edit(learner, "Altitude: perception", "Altitude: imagined")
        self.assertIn("altitude 'imagined' is not one of", self.pilot("--check").stderr)
        self.edit(learner, "Altitude: imagined", "Altitude: perception")
        self.edit("evidence.json", '"test": "task_pages.page_tests.TaskPageTest',
                  '"test": "assignment_tests.TaskPageTest')
        failure = "dotted unittest module assignment_tests does not resolve to task_pages/page_tests.py"
        self.assertIn(failure, self.pilot("--row", "CAP-2").stderr)
        self.assertIn(failure, self.pilot("--check").stderr)

    def test_skip_and_unexecuted_assertions_cannot_renew_or_check(self):
        path = "assignment_tests.py"
        statement = '        self.board.assign("Write a note", actor="Ana", assignee="Ben")'
        for prefix in ("        self.skipTest('skip')", "        return"):
            with self.subTest(prefix=prefix):
                self.edit(path, statement, prefix + "\n" + statement)
                for args in (("--renew", A), ("--check",)):
                    self.assertIn("did not execute every watched assertion", self.pilot(*args).stderr)
                self.edit(path, prefix + "\n" + statement, statement)

    def test_helper_assertion_with_same_message_does_not_witness_mutation(self):
        self.edit("assignment_tests.py", "class AssignmentTest", """def checked_render(board):
    result = board.render_task_list("Ben")
    assert "from Ana" in result, "Ben's task list must show the task and who assigned it"
    return result


class AssignmentTest""")
        self.edit("assignment_tests.py", '            self.board.render_task_list("Ben"),',
                  '            checked_render(self.board),')
        for args in (("--renew", A), ("--check",)):
            self.assertIn("watched mutation did not fail the expected assertion", self.pilot(*args).stderr)
        self.edit("assignment_tests.py",
                  '''    assert "from Ana" in result, "Ben's task list must show the task and who assigned it"''',
                  '''    if "from Ana" not in result:
        raise KeyError("unexpected missing assignee")''')
        for args in (("--renew", A), ("--check",)):
            self.assertIn("watched mutation did not fail the expected assertion", self.pilot(*args).stderr)

    def test_changed_assertion_does_not_stale_neighbouring_scenario(self):
        before = self.scenarios()[B]
        self.edit("assignment_tests.py", "Ben's tasks\\nWrite a note (from Ana)", "a changed expectation")
        self.assertEqual(self.scenarios()[B], before)
        self.assertIn("cited test failed", self.pilot("--renew", A).stderr)
        self.assertIn("restored test passed", self.result("--renew", B))
        self.assertEqual(self.scenarios()[B]["witnesses"], before["witnesses"])

    def test_unrelated_code_and_draft_rule_leave_assignment_proof_current(self):
        self.edit("assignment.py", "class TaskBoard", "note = 'unrelated'\n\n\nclass TaskBoard")
        self.edit("assignment_tests.py", "class AssignmentTest",
                  "# This unrelated comment moves every assertion's source line.\nclass AssignmentTest")
        self.edit("features/01-tasks/02-task-page.feature", "Show the task description on its page",
                  "Show the task description below the title")
        self.assertEqual(list(self.scenarios()), [A, B])
        self.assertEqual(json.loads(self.result("--row", "CAP-2"))["verdict"], "draft")
        self.assertIn("Promise verdict: proven", self.result("--check"))

    def test_installed_reader_opens_legacy_and_thin_rows_without_test_imports(self):
        (self.root / "promise.config.json").write_text('{"version": 1, "map": null}', encoding="utf-8")
        installed = self.through(START, "--cwd", str(self.root), "--scenario-evidence")
        self.assertEqual(installed.returncode, 0, installed.stderr)
        folder = self.root / "docs" / "capabilities"
        map_data = json.loads((self.root / "map.json").read_bytes())
        legacy = {
            "id": "CAP-ENG-412b", "title": "Assign a task with a template",
            "story": "Reuse an old task assignment template", "verdict": "not-built", "doc": None,
            "feature": "tasks", "subfeature": "tasks.assignment",
            "scenarios": [{"given": "A saved template", "when": "Ana assigns a task",
                           "then": "The task uses the template", "altitude": "response"}],
            "tests": [], "e2eTests": [], "evalTests": [], "siblingTests": [],
        }
        map_data.update(docRoot="../..", rows=[legacy])
        (folder / "map.json").write_text(json.dumps(map_data), encoding="utf-8")
        self.edit(FEATURE, "and Ana is told why", """and Ana is told why

  @CAP-ENG-412b @not-built
  Rule: Assign a task with a template

    Scenario: Reuse a template
      Given A saved template
      When Ana assigns a task
      Then The task uses the template""")
        self.git("add", ".")
        self.commit("Legacy Rule sharing a feature file with scenario evidence")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")

        def local(*args, ok=True):
            proc = subprocess.run([sys.executable, "-I", "-B", str(folder / "capability_find.py"), *args],
                                  cwd=self.root.parent, capture_output=True, text=True, timeout=15)
            if ok:
                self.assertEqual(proc.returncode, 0, proc.stderr)
            return proc

        self.assertIn("Evidence check: active scenario watches passed", local("--check").stdout)
        mixed_page = local("--page", "tasks.assignment").stdout
        self.assertIn("Assign a task with a template (CAP-ENG-412b)", mixed_page)
        self.assertIn("Assign a task to a teammate (CAP-1)", mixed_page)
        for path in ("assignment_tests.py", "task_pages/page_tests.py"):
            target = self.root / path
            target.write_text('raise RuntimeError("lookup launched a test")\n', encoding="utf-8")
        hits = json.loads(local("assign a task").stdout)
        self.assertTrue({"CAP-1", legacy["id"]} <= {hit["id"] for hit in hits})
        self.assertEqual(json.loads(local("--row", legacy["id"]).stdout), legacy)
        hit = json.loads(local("description beneath its title").stdout)[0]
        self.assertEqual((hit["id"], hit["subfeature"]), ("CAP-2", "tasks.task-page"))
        row = json.loads(local("--row", hit["id"]).stdout)
        scenario, = row["scenarios"]
        self.assertEqual((scenario["id"], scenario["verdict"]), (C, "proven"))
        self.assertIn("task_pages.page_tests.TaskPageTest.test_description_below_title",
                      local("--page", hit["subfeature"]).stdout)
        self.assertIn("cited test is missing", local("--check", ok=False).stderr)

        forged = dict(legacy, id="CAP-1", title="A replacement assignment row")
        map_data["rows"].append(forged)
        (folder / "map.json").write_text(json.dumps(map_data), encoding="utf-8")
        evidence = json.loads(self.evidence.read_bytes())
        del evidence["scenarios"][A]
        del evidence["scenarios"][B]
        self.evidence.write_text(json.dumps(evidence), encoding="utf-8")
        self.assertIn("trusted scenario-evidence Rule cannot be replaced", local("--row", "CAP-1", ok=False).stderr)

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
