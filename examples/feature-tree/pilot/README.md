# Assignment pilot

This opt-in example keeps the assignment Rule and scenario wording in its [feature](features/01-tasks/01-assignment.feature). The [evidence ledger](evidence.json) binds each stable scenario ID to its test, assertion fingerprints and watched mutations. It stores a 16-character SHA-256 prefix over Given, When, Then and altitude after collapsing whitespace and folding case. Moving a scenario or renumbering its line leaves the proof intact.

Run these commands from the repository root.

```sh
python3 skills/promise/scripts/adapter.py --cwd examples/feature-tree/pilot find "how does Ben see assigned tasks?"
python3 examples/feature-tree/pilot/pilot.py --page tasks.assignment
python3 examples/feature-tree/pilot/pilot.py --check
python3 -m unittest discover -s tests -p test_assignment_pilot.py -v
```

Find, row and page read the ledger and current scenario wording without running tests. The sample Rule is draft. Its scenario evidence can pass checks while the Rule still awaits agreement. The perception test reads Ben's rendered task list, including Ana's name. The rejection test checks the response Ana receives and that the task stays unassigned.

`--check` compares the wording and ledger with the trusted Git baseline and replays each active scenario's watches in a temporary copy. Green runs must execute the cited assertions. Each mutation must fail at its cited assertion, and the test must pass again after restoration. The default baseline is `HEAD` for working-tree edits. To check committed changes, pass `--base <trusted-ref>`. CI passes the PR comparison base.

To change an agreed Rule, update its own marker to `# Status: draft` before or alongside the wording edit. For a behaviour change, update the implementation and assertion, choose a mutation that removes the new observable, then run `python3 examples/feature-tree/pilot/pilot.py --renew CAP-1.a`. The owner reviews whether the words, assertion and watched failure describe the same behaviour. Return the Rule to `# Status: agreed` in a separate commit that keeps the reviewed wording. Keep both commits available to CI.

For a wording-only change, use `--confirm-wording CAP-1.a --owner "Owner Name" --date YYYY-MM-DD` in place of `--renew CAP-1.a`. This replays the same watches and appends a dated entry with both wording hashes. The check verifies the entry against the trusted base and current wording. PR review verifies the owner's approval.

Keep both scenario IDs in the ledger. To retire one, remove its scenario from the feature and record `"retired": "YYYY-MM-DD"` on that ID in the ledger. The reader refuses a removed scenario without a retirement entry, a reused retired ID or a duplicate.

## Trial with an existing Vitest project

Put one `trial.json` at the project's root. Match the feature files and tests that are part of the trial. Run the CLI from this Promise checkout and pass the config path for the project under test.

```json
{
  "ruleGlobs": ["features/**/*.feature"],
  "testGlobs": ["src/**/*.test.ts"],
  "command": ["pnpm", "exec", "vitest", "run", "{test}", "-t", "{scenario}", "--reporter=json", "--outputFile={report}"]
}
```

Add a tagged Rule and scenario using the syntax in [the assignment feature](features/01-tasks/01-assignment.feature). Put `# Status: draft` inside the Rule before its first scenario. Start the corresponding `test` or `it` title with the scenario ID in brackets, as in `test('[CAP-2.a] sorts quantities', …)`. Use a standalone `expect(actual).toBe(expected)` or another supported comparison inside the test callback. A second Rule uses the same configuration.

```sh
python3 examples/feature-tree/pilot/trial.py --config /path/to/project/trial.json find 'sort results numerically'
python3 examples/feature-tree/pilot/trial.py --config /path/to/project/trial.json expand CAP-2.a
python3 examples/feature-tree/pilot/trial.py --config /path/to/project/trial.json prove CAP-2.a --code src/sort.ts --before 'a - b' --after 'b - a'
python3 examples/feature-tree/pilot/trial.py --config /path/to/project/trial.json check CAP-2.a
```

`find` and `expand` are read-only. `find` returns up to five scenario IDs. `expand` shows the Rule and scenario, the tagged test, candidate source files and the ordinary Vitest command. Pass a small, unique implementation fragment to `prove` and replace it with one that removes the promised result. In the disposable copy, the trial records the exact matcher that passed, failed its comparison under mutation, and passed after restoration. The values passed to `expect` and the matcher are evaluated before the comparison is observed. The CLI writes `trial-evidence.json` only after all three phases succeed. A behaviour edit needs both a new mutation and a changed matcher expression. Formatting and custom labels leave the expression fingerprint intact.

`expand` reports whether a recording matches the local words, tagged test and mutation fragment. `currentLocations` resolves the matching comparison and mutation in the current files. The locations under `witness` are from the recorded run. `check` replays all three phases. Put `--base <git-ref>` before `check` or `prove` to select the reviewed baseline. The default is `HEAD`. With no tracked witness, draft checks are marked `unanchored`. If the scenario is new against the Git baseline, an agreed marker and its first live replay are reported as `candidate agreement`. The independent agreement guard and reviewer assess the approval and how the comparison and mutation relate to the Rule.

Use a trusted local project with dependencies installed. The trial was verified with Vitest 4.1.9. Include `--reporter=json` explicitly in the command so the trial can add its run-completion reporter. `prove` and `check` require the run-completion report to confirm there were no unhandled errors. Start the block-bodied arrow callback on the same line as the literal `test` or `it` title. The matcher must be a standalone built-in synchronous comparison such as `toBe`, `toEqual`, `toHaveLength` or `toContain`. The scanner supports `.not` and can handle `await` inside an argument. It rejects ambiguous bare slashes in the selected test body, including division operators, regex literals and JSX closing tags. The snapshot includes installed dependencies and remaps internal dependency links. It skips common local credentials, `.env*`, caches, source symlinks and external dependency links.

Run the native regression by setting `PROMISE_TEST_VITEST` to an absolute path to an installed Vitest executable before running `python3 -m unittest discover -s tests -p test_assignment_pilot.py -k native_vitest -v`.
