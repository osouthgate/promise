"""Integration tests for the opt-in assignment feature and its evidence lifecycle."""

import json
import os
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
        templates = Path(temporary.name) / "skills/promise/templates/starter-map"
        source = REPO / "skills/promise/templates/starter-map"
        templates.mkdir(parents=True)
        for name in ("capability_find.py", "capability_evidence.py", "capability_baseline.py"):
            shutil.copyfile(source / name, templates / name)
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
        self.assertIn("Promise verdict: draft", check)
        self.assertIn("Evidence check: active scenario watches passed", check)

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
        installed = self.through(START, "--cwd", str(self.root))
        self.assertEqual(installed.returncode, 0, installed.stderr)
        folder = self.root / "docs" / "capabilities"
        map_data = json.loads((self.root / "map.json").read_bytes())
        legacy = {
            "id": "CAP-ENG-412b", "title": "Assign a task with a template",
            "story": "Reuse an old task assignment template", "verdict": "not-built", "doc": None,
            "scenarios": [{"given": "A saved template", "when": "Ana assigns a task",
                           "then": "The task uses the template", "altitude": "response"}],
            "tests": [], "e2eTests": [], "evalTests": [], "siblingTests": [],
        }
        map_data.update(docRoot="../..", rows=[legacy])
        (folder / "map.json").write_text(json.dumps(map_data), encoding="utf-8")

        def local(*args, ok=True):
            proc = subprocess.run([sys.executable, "-I", "-B", str(folder / "capability_find.py"), *args],
                                  cwd=self.root.parent, capture_output=True, text=True, timeout=15)
            if ok:
                self.assertEqual(proc.returncode, 0, proc.stderr)
            return proc

        self.assertIn("Evidence check: active scenario watches passed", local("--check").stdout)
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


# Exercise the reporter contract without requiring Node or a package download in Python CI.
REPORTER_FIXTURE = '''
import json
import os
from pathlib import Path
import re
import sys

test, selector, report, json_reporter, trial_reporter = sys.argv[1:]
assert json_reporter == '--reporter=json'
assert trial_reporter.endswith('/vitest-run-reporter.mjs')
assert not Path('.env.local').exists()
assert not Path('outside.js').exists()
test = Path(test)
lines = test.read_text().splitlines()
index = next(i for i, line in enumerate(lines) if re.search(selector, line))
title = lines[index].split("'")[1]
source = test.with_suffix('').with_suffix('.js').read_text()
passed = 'normal' in source
status = 'passed' if passed else 'failed'
Path(os.environ['PROMISE_TRIAL_RUN_SUMMARY']).write_text(json.dumps({
    'moduleCount': 1, 'unhandledCount': 0, 'reason': status,
}))
assertion = next(int(match[1]) for line in lines
                 if (match := re.search(r'__promise_trial_[a-f0-9]{32}\\((\\d+),', line)))
failure = 'TypeError: expected the displayed result'
if 'crash' not in source:
    state = 'passed' if passed else 'failed'
    failure = f'Error: {os.environ["PROMISE_TRIAL_RUN"]}:{assertion}'
    if not passed or 'NO_GREEN_COMPARISON' not in ''.join(lines):
        Path(os.environ['PROMISE_TRIAL_TRACE']).write_text(json.dumps({
            'line': assertion, 'status': state, 'failure': 'expected the displayed result',
        }) + '\\n')
case = {'title': title, 'fullName': title, 'status': status,
        'failureMessages': [] if passed else [failure]}
Path(report).write_text(json.dumps({'success': passed, 'numPassedTests': int(passed),
    'numFailedTests': int(not passed), 'testResults': [{'name': str(test.resolve()),
    'status': status, 'assertionResults': [case]}]}))
sys.exit(int(not passed))
'''


class ReusableTrialTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.write('reporter.py', REPORTER_FIXTURE)
        self.write('trial.json', json.dumps({
            'ruleGlobs': ['features/**/*.feature'], 'testGlobs': ['src/*.test.js'],
            'command': [sys.executable, 'reporter.py', '{test}', '{scenario}', '{report}', '--reporter=json'],
        }))
        self.feature = 'features/views/assignment.feature'
        self.add_rule(self.feature, 1, 'assignment', 'the viewer sees the assignee', sibling=True)

    def write(self, relative, contents):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents, encoding='utf-8')

    def add_rule(self, path, number, name, outcome, *, sibling=False):
        body = f'''  @CAP-{number}.a
  Scenario: A visible result
    # Altitude: response
    Given a {name} request
    When the user submits it
    Then {outcome}
'''
        extra = body.replace(f'CAP-{number}.a', f'CAP-{number}.b') if sibling else ''
        self.write(path, f'# Status: draft\nFeature: {name}\n@CAP-{number}\nRule: {name}\n' + body + extra)
        self.write(f'src/{name}.js', "export const result = 'normal'\n")
        self.write(f'src/{name}.test.js', f"import {{ result }} from './{name}.js'\n"
                   f"test('[CAP-{number}.a] draws the result', () => {{\n"
                   "  expect(result).toBe('normal')\n})\n")

    def trial(self, *args, status=0):
        proc = subprocess.run([sys.executable, '-B', str(PILOT / 'trial.py'), '--config',
                               str(self.root / 'trial.json'), *args], cwd=self.root,
                              capture_output=True, text=True, timeout=15, check=False)
        self.assertEqual(proc.returncode, status, proc.stderr)
        return proc.stderr if proc.stderr else proc.stdout

    def prove(self, scenario, code, after='wrong', *, status=0):
        return self.trial('prove', scenario, '--code', code, '--before', 'normal', '--after', after,
                          status=status)

    def test_second_rule_works_without_changing_configuration_and_words_can_stale_only_it(self):
        self.add_rule('features/results/sorting.feature', 2, 'sorting', 'the results sort numerically')
        hits = json.loads(self.trial('find', 'sort results numerically'))
        self.assertEqual(hits[0]['id'], 'CAP-2.a')
        expanded = json.loads(self.trial('expand', 'CAP-2.a'))
        self.assertEqual(expanded['verdict'], 'missing')
        self.assertEqual(expanded['code'], ['src/sorting.js'])
        self.assertIn('src/sorting.test.js', expanded['command'])

        first = json.loads(self.prove('CAP-1.a', 'src/assignment.js'))
        second = json.loads(self.prove('CAP-2.a', 'src/sorting.js'))
        self.assertEqual(second['runs'], ['green', 'red', 'restored green'])
        self.assertEqual(second['assertionAt'], 'src/sorting.test.js:3')
        self.assertIn('draft / current (live green/red/restored green)', self.trial('check', 'CAP-2.a'))

        head, body = (self.root / self.feature).read_text().split('  @CAP-1.a\n')
        a, b = body.split('  @CAP-1.b\n')
        self.write(self.feature, head + '  @CAP-1.b\n' + b + '  @CAP-1.a\n' + a)
        self.assertEqual(json.loads(self.trial('expand', 'CAP-1.a'))['wordsHash'], first['wordsHash'])
        self.assertIn('live green', self.trial('check', 'CAP-1.a'))

        path = 'features/results/sorting.feature'
        self.write(path, (self.root / path).read_text().replace('numerically', 'chronologically'))
        expanded = json.loads(self.trial('expand', 'CAP-2.a'))
        self.assertEqual(expanded['verdict'], 'stale')
        self.assertNotEqual(expanded['wordsHash'], second['wordsHash'])
        self.assertIn('stale', self.trial('check', 'CAP-2.a', status=1))
        self.assertIn('need a new mutation and assertion', self.prove('CAP-2.a', 'src/sorting.js', status=1))
        test = 'src/sorting.test.js'
        self.write(test, (self.root / test).read_text().replace("expect(result)", "expect(result, 'new label')"))
        self.assertIn('need a new mutation and assertion',
                      self.prove('CAP-2.a', 'src/sorting.js', 'other', status=1))
        contents = (self.root / test).read_text()
        self.write(test, contents.replace(".toBe('normal')", ".toBe('normal'); void 0"))
        self.assertIn('no supported standalone expect comparison',
                      self.prove('CAP-2.a', 'src/sorting.js', 'other', status=1))
        self.write(test, contents.replace('expect(result,', 'expect(result.trim(),'))
        replacement = json.loads(self.prove('CAP-2.a', 'src/sorting.js', 'other'))
        self.assertNotEqual(replacement['assertion'], second['assertion'])

    def test_unrelated_error_cannot_create_proof_and_snapshot_omits_local_files(self):
        self.write('.env.local', 'fixture value, must stay outside scratch\n')
        source = self.root / 'src/assignment.js'
        (self.root / 'outside.js').symlink_to(source)
        original = source.read_bytes()
        self.assertIn('expected a project-relative regular file path',
                      self.prove('CAP-1.a', 'outside.js', status=1))
        self.assertIn('did not fail a behavioural expect assertion',
                      self.prove('CAP-1.a', 'src/assignment.js', 'crash', status=1))
        self.assertFalse((self.root / 'trial-evidence.json').exists())
        self.assertEqual(source.read_bytes(), original)
        self.assertEqual(json.loads(self.prove('CAP-1.a', 'src/assignment.js'))['runs'],
                         ['green', 'red', 'restored green'])

    def test_snapshot_copies_dependency_files_and_remaps_workspace_links(self):
        package = 'packages/local/index.js'
        self.write(package, "export const result = 'normal'\n")
        self.write('packages/local/cache', 'clean')
        store = 'node_modules/.pnpm/installed@1/node_modules/installed'
        self.write(f'{store}/dist/cache', 'clean')
        (self.root / 'node_modules/installed').symlink_to(f'../{store}')
        (self.root / 'node_modules/local').symlink_to(self.root / 'packages/local')
        self.write('.env.local', 'local configuration')
        (self.root / 'node_modules/excluded').symlink_to('../.env.local')
        with tempfile.TemporaryDirectory() as external:
            (self.root / 'node_modules/external').symlink_to(external)
            reporter = REPORTER_FIXTURE.replace(
                "source = test.with_suffix('').with_suffix('.js').read_text()", """
assert not Path('node_modules/external').is_symlink()
assert not Path('node_modules/excluded').is_symlink()
Path('node_modules/installed/dist/cache').write_text('modified')
Path('node_modules/local/cache').write_text('modified')
source = Path('node_modules/local/index.js').read_text()
""")
            self.write('reporter.py', reporter)
            proof = json.loads(self.prove('CAP-1.a', package))
            self.assertEqual(proof['runs'], ['green', 'red', 'restored green'])
        self.assertEqual((self.root / f'{store}/dist/cache').read_text(), 'clean')
        self.assertEqual((self.root / 'packages/local/cache').read_text(), 'clean')
        self.assertEqual((self.root / package).read_text(), "export const result = 'normal'\n")

    def test_shared_hook_assertion_does_not_witness_tagged_test_body(self):
        self.write('src/assignment.test.js', """import { result } from './assignment.js'
test('[CAP-1.a] draws the result', () => {
  /* an unmatched { inside a comment cannot move the end of the body
  */
})
afterEach(() => {
  expect(result).toBe('normal')
})
""")
        self.assertIn('no supported standalone expect comparison inside the tagged test body',
                      self.prove('CAP-1.a', 'src/assignment.js', status=1))
        self.assertFalse((self.root / 'trial-evidence.json').exists())

    def test_neighbour_edits_preserve_live_check_and_tracked_baseline_refuses_rebound_words(self):
        ledger = self.root / 'trial-evidence.json'
        self.prove('CAP-1.a', 'src/assignment.js')
        for command in [('init', '-q'), ('add', '.'), ('-c', 'user.name=Fixture', '-c',
                        'user.email=fixture@example.test', 'commit', '-qm', 'Reviewed fixture')]:
            subprocess.run(['git', *command], cwd=self.root, check=True, capture_output=True)
        test = 'src/assignment.test.js'
        self.write(test, "test('neighbour', () => {})\n" + (self.root / test).read_text())
        code = 'src/assignment.js'
        self.write(code, '// neighbour\n' + (self.root / code).read_text())
        self.assertIn('live green/red/restored green', self.trial('check', 'CAP-1.a'))
        expanded = json.loads(self.trial('expand', 'CAP-1.a'))
        self.assertEqual(expanded['currentLocations'], {'assertionAt': f'{test}:4', 'codeAt': f'{code}:2'})
        self.assertEqual(expanded['witness']['assertionAt'], f'{test}:3')
        self.assertEqual(expanded['witness']['codeAt'], f'{code}:1')
        for locator, expected in zip(expanded['currentLocations'].values(), ("expect(result)", "normal")):
            path, line = locator.rsplit(':', 1)
            self.assertIn(expected, (self.root / path).read_text().splitlines()[int(line) - 1])

        feature = (self.root / self.feature).read_text()
        self.write(self.feature, feature.replace('sees the assignee', 'sees the unassigned task'))
        expanded = json.loads(self.trial('expand', 'CAP-1.a'))
        edited = json.loads(ledger.read_text())
        edited['CAP-1.a']['wordsHash'] = expanded['wordsHash']
        self.write('trial-evidence.json', json.dumps(edited))
        self.assertIn('need a new mutation and assertion', self.trial('check', 'CAP-1.a', status=1))
        self.assertIn('need a new mutation and assertion', self.prove('CAP-1.a', 'src/assignment.js', status=1))

    def test_new_rule_can_replay_as_candidate_agreement_without_a_previously_landed_draft(self):
        def git(*args):
            return subprocess.run(['git', *args], cwd=self.root, check=True, capture_output=True, text=True)

        git('init', '-q')
        git('add', 'trial.json')
        git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.test',
            'commit', '-qm', 'Before the new feature')
        base = git('rev-parse', 'HEAD').stdout.strip()
        self.prove('CAP-1.a', 'src/assignment.js')
        feature = (self.root / self.feature).read_text()
        self.write(self.feature, feature.replace('# Status: draft', '# Status: agreed'))
        self.assertIn('candidate agreement', self.trial('--base', base, 'check', 'CAP-1.a'))

        git('add', self.feature)
        git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.test',
            'commit', '-qm', 'An existing Rule without a baseline witness')
        self.assertIn('agreed proof requires a tracked review baseline',
                      self.trial('check', 'CAP-1.a', status=1))

    def test_native_vitest_witnesses_the_comparison_and_rejects_other_errors(self):
        runner = os.environ.get('PROMISE_TEST_VITEST') or shutil.which('vitest')
        if not runner:
            self.skipTest('set PROMISE_TEST_VITEST to a locally installed Vitest executable')
        config = self.root / 'trial.json'
        settings = json.loads(config.read_text())
        settings['command'] = [runner, 'run', '--globals', '--testTimeout=250', '{test}', '-t', '{scenario}',
                               '--reporter=json', '--outputFile={report}']
        self.write('trial.json', json.dumps(settings))
        self.assertIn('restored green', self.prove('CAP-1.a', 'src/assignment.js'))
        self.assertIn('live green/red/restored green', self.trial('check', 'CAP-1.a'))

        test = 'src/assignment.test.js'
        heading = "import { result } from './assignment.js'\n"
        title = "test('[CAP-1.a] draws the result', async (context) => {\n"
        for name, body, message in (
            ('helper in subject', "  expect(subject()).toBe('normal')\n", 'did not fail a behavioural'),
            ('helper in expected', "  expect('normal').toBe(subject())\n", 'did not fail a behavioural'),
            ('unexecuted green', "  if (result !== 'normal') {\n    expect(result).toBe('normal')\n  }\n",
             'did not pass in both green runs'),
            ('runtime skip', "  if (result !== 'normal') context.skip()\n"
             "  expect(result).toBe('normal')\n", 'did not complete a clean failed run'),
            ('timeout', "  if (result !== 'normal') await new Promise(() => {})\n"
             "  expect(result).toBe('normal')\n", 'did not fail a behavioural'),
            ('unhandled rejection alongside comparison',
             "  if (result !== 'normal') Promise.reject(new Error('worker failure'))\n"
             "  expect(result).toBe('normal')\n", 'did not complete a clean failed run'),
        ):
            with self.subTest(name=name):
                helper = "function subject() { expect(result).toBe('normal'); return result }\n"
                self.write(test, heading + helper + title + body + '})\n')
                self.assertIn(message, self.prove('CAP-1.a', 'src/assignment.js', status=1))

        self.write(test, heading + title + "  expect(result).toBe('normal')\n})\n")
        self.write('vitest.config.mjs', "export default { test: { reporters: ['json'] } }\n")
        settings['command'].remove('--reporter=json')
        self.write('trial.json', json.dumps(settings))
        self.assertIn('must explicitly include --reporter=json',
                      self.prove('CAP-1.a', 'src/assignment.js', status=1))
