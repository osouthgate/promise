"""CI checks for the isolated Vitest witness using synthetic feature and test files."""

import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest


TRIAL = Path(__file__).resolve().parent / 'fixtures/vitest-trial/trial.py'
NODE_CI = TRIAL.parent.parent / 'node-ci'
SPEC = importlib.util.spec_from_file_location('vitest_trial', TRIAL)
assert SPEC and SPEC.loader
trial = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(trial)

TEST = 'src/assignment.test.js'
CODE = 'src/assignment.js'
TAG = 'CAP-1.a'
HEADING = "import { result } from './assignment.js'\n"
TITLE = "test('[CAP-1.a] draws the result', async (context) => {\n"
ASSERTION = "  expect(result).toBe('normal')\n"


class NodeCiContractTest(unittest.TestCase):
    def test_node_jobs_install_the_pinned_lockfile(self):
        manager = json.loads((NODE_CI / 'package.json').read_text())['packageManager']
        self.assertRegex(manager, r'^pnpm@\d+\.\d+\.\d+$')
        workflow = (NODE_CI.parents[2] / '.github/workflows/tests.yml').read_text()
        for job, selector in (('mod', 'promise-claude-mod'), ('vitest-witness', '"promise-vitest-$VITEST"')):
            with self.subTest(job=job):
                match = re.search(rf'(?ms)^  {job}:\n(.*?)(?=^  [\w-]+:\n|\Z)', workflow)
                self.assertIsNotNone(match)
                self.assertIn('runs-on: ubuntu-latest', match[1])
                self.assertIn('working-directory: tests/fixtures/node-ci', match[1])
                self.assertIn(f'run: corepack pnpm --filter {selector} --fail-if-no-match install --frozen-lockfile',
                              match[1])
                self.assertNotRegex(match[1], r'\b(?:npm|npx|pnpm)\s+(?:exec|add)|\bnpm\s+install\b')
        self.assertIn('vitest: [v3, v4]', workflow)
        self.assertEqual(workflow.count('mod/node_modules/.bin/claude plugin '), 2)
        lock = (NODE_CI / 'pnpm-lock.yaml').read_text()
        for project, package in (('mod', '@anthropic-ai/claude-code'), ('v3', 'vitest'), ('v4', 'vitest')):
            with self.subTest(project=project):
                manifest = json.loads((NODE_CI / project / 'package.json').read_text())
                version = manifest['devDependencies'][package]
                self.assertRegex(version, r'^\d+\.\d+\.\d+$')
                section = re.search(rf'(?ms)^  {project}:\n(.*?)(?=^  [\w-]+:\n|^packages:\n)', lock)
                self.assertIsNotNone(section)
                self.assertIn(f'specifier: {version}\n', section[1])
                self.assertIn(f'version: {version}', section[1])


class VitestTrialTest(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name) / 'project'
        self.config = {'ruleGlobs': ['features/**/*.feature'], 'testGlobs': ['src/*.test.js']}
        self.add_rule(TAG, 'assignment')
        self.write(TEST, HEADING + TITLE + ASSERTION + '})\n')

    def write(self, name, contents):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents, encoding='utf-8')

    def add_rule(self, tag, name):
        rule, _ = tag.split('.')
        self.write(f'features/{name}.feature', f"""# Status: draft
Feature: {name}
@{rule}
Rule: {name}
  @{tag}
  Scenario: A visible result
    # Altitude: response
    Given a {name} request
    When the user submits it
    Then the viewer sees the result
""")
        self.write(f'src/{name}.js', "export const result = 'normal'\n")
        self.write(f'src/{name}.test.js', f"import {{ result }} from './{name}.js'\n"
                   f"test('[{tag}] draws the result', () => {{\n{ASSERTION}}})\n")

    def native(self):
        runner = os.environ.get('PROMISE_TEST_VITEST')
        if not runner:
            self.skipTest('set PROMISE_TEST_VITEST to the pinned CI Vitest executable')
        self.config['command'] = [runner, 'run', '--globals', '--testTimeout=250', '{test}', '-t',
                                  '{scenario}', '--reporter=json', '--outputFile={report}']

    def watch(self, *, tag=TAG, code=CODE, after='wrong'):
        return trial.watch(self.root, self.config, tag, code, 'normal', after)

    def test_snapshot_remaps_dependency_links_and_omits_local_files(self):
        store = 'node_modules/.pnpm/installed@1/node_modules/installed'
        self.write(f'{store}/dist/cache', 'clean')
        self.write('packages/local/cache', 'clean')
        self.write('.env.local', 'private fixture')
        (self.root / 'outside.js').symlink_to(self.root / CODE)
        with self.assertRaisesRegex(ValueError, 'expected a project-relative regular file path'):
            self.watch(code='outside.js')
        (self.root / 'node_modules/installed').symlink_to(self.root / store)
        (self.root / 'node_modules/workspace').symlink_to(self.root / 'packages/local')
        (self.root / 'node_modules/secret').symlink_to(self.root / '.env.local')
        with tempfile.TemporaryDirectory() as external:
            (self.root / 'node_modules/external').symlink_to(external)
            copy = self.root.parent / 'copy'
            trial.snapshot(self.root, copy)
        for excluded in ('.env.local', 'outside.js', 'node_modules/secret', 'node_modules/external'):
            self.assertFalse((copy / excluded).exists())
            self.assertFalse((copy / excluded).is_symlink())
        for path in ('node_modules/installed/dist/cache', 'node_modules/workspace/cache'):
            (copy / path).write_text('modified', encoding='utf-8')
            self.assertEqual((self.root / path).read_text(encoding='utf-8'), 'clean')

    def test_shared_hook_assertion_does_not_witness_tagged_test_body(self):
        self.write(TEST, HEADING + TITLE + "  /* unmatched { inside comment */\n})\n"
                   "afterEach(() => {\n" + ASSERTION + "})\n")
        with self.assertRaisesRegex(ValueError, 'no supported standalone expect comparison'):
            self.watch()

    def test_word_and_comparison_hashes_distinguish_rule_changes_from_labels(self):
        other = 'CAP-2.a'
        self.add_rule(other, 'sorting')
        first = trial.scenario_words(self.root, self.config, TAG)
        original = trial.scenario_words(self.root, self.config, other)
        feature = 'features/sorting.feature'
        self.write(feature, (self.root / feature).read_text().replace('sees the result', 'sees the order'))
        self.assertNotEqual(trial.scenario_words(self.root, self.config, other), original)
        self.assertEqual(trial.scenario_words(self.root, self.config, TAG), first)
        assertion = trial.comparison(ASSERTION)['assertion']
        labelled = ASSERTION.replace('expect(result)', "expect(result, 'new label')")
        self.assertEqual(trial.comparison(labelled)['assertion'], assertion)
        changed = labelled.replace('expect(result,', 'expect(result.trim(),')
        self.assertNotEqual(trial.comparison(changed)['assertion'], assertion)

    def test_native_vitest_replays_one_tagged_assertion_and_reads_other_rules(self):
        self.native()
        first = self.watch()
        self.assertEqual(first['runs'], ['green', 'red', 'restored green'])
        self.assertEqual(first['assertionAt'], TEST + ':3')
        self.assertIn('expected', first['failure'])
        self.assertEqual((self.root / CODE).read_text(), "export const result = 'normal'\n")
        self.add_rule('CAP-2.a', 'sorting')
        settings = self.root / 'trial.json'
        settings.write_text(json.dumps(self.config))
        run = subprocess.run([sys.executable, '-B', str(TRIAL), '--config', str(settings),
                              'CAP-2.a', '--code', 'src/sorting.js', '--before', 'normal',
                              '--after', 'wrong'], check=True, capture_output=True, text=True,
                             timeout=30)
        self.assertEqual(json.loads(run.stdout)['assertionAt'], 'src/sorting.test.js:3')
        self.write(TEST, "test('neighbour', () => {})\n" + (self.root / TEST).read_text())
        self.write(CODE, '// neighbour\n' + (self.root / CODE).read_text())
        replay = self.watch()
        self.assertEqual(replay['assertionAt'], TEST + ':4')
        self.assertEqual(replay['codeAt'], CODE + ':2')
        for key in ('wordsHash', 'titleHash', 'testHash', 'assertion', 'mutation', 'comparisonIndex'):
            self.assertEqual(first[key], replay[key])
        self.write(TEST, HEADING + TITLE + ASSERTION.rstrip() + '; void 0\n})\n')
        with self.assertRaisesRegex(ValueError, 'no supported standalone expect comparison'):
            self.watch()

    def test_native_vitest_rejects_other_failures(self):
        self.native()
        for name, body, message in (
            ('helper in subject', "  expect(subject()).toBe('normal')\n", 'did not fail a behavioural'),
            ('helper in expected', "  expect('normal').toBe(subject())\n", 'did not fail a behavioural'),
            ('unexecuted on green', "  if (result !== 'normal') {\n" + ASSERTION + "  }\n", 'no evidence'),
            ('runtime skip', "  if (result !== 'normal') context.skip()\n" + ASSERTION,
             'did not complete a clean failed run'),
            ('timeout', "  if (result !== 'normal') await new Promise(() => {})\n" + ASSERTION,
             'did not fail a behavioural'),
            ('unhandled rejection', "  if (result !== 'normal') Promise.reject(new Error('worker failure'))\n"
             + ASSERTION, 'did not complete a clean failed run'),
        ):
            with self.subTest(name=name):
                helper = "function subject() { expect(result).toBe('normal'); return result }\n"
                self.write(TEST, HEADING + helper + TITLE + body + '})\n')
                with self.assertRaisesRegex(ValueError, message):
                    self.watch()
                self.assertEqual((self.root / CODE).read_text(), "export const result = 'normal'\n")

    def test_native_vitest_reports_no_evidence_without_a_recorded_chai_comparison(self):
        self.native()
        for hook in ('', '  assert() {}\n'):
            with self.subTest(chai_hook=bool(hook)):
                # A clean matcher return with, or without, an available hook.
                self.write(TEST, HEADING + "class Matcher {\n" + hook
                           + "  __flags = {}\n  toBe() {}\n}\n"
                           + "const expect = () => new Matcher()\n" + TITLE + ASSERTION + '})\n')
                with self.assertRaisesRegex(ValueError, 'no evidence'):
                    self.watch()

    def test_native_vitest_requires_explicit_json_reporter(self):
        self.native()
        self.write('vitest.config.mjs', "export default { test: { reporters: ['json'] } }\n")
        self.config['command'].remove('--reporter=json')
        with self.assertRaisesRegex(ValueError, 'must explicitly include --reporter=json'):
            self.watch()
