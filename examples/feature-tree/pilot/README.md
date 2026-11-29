# Assignment pilot

This opt-in example keeps the assignment Rule and scenario wording in its [feature](features/01-tasks/01-assignment.feature). The [evidence ledger](evidence.json) binds each stable scenario ID to its test, assertion fingerprint, watched mutation and current source files. It stores a 16-character SHA-256 prefix over Given, When, Then and altitude after collapsing whitespace and folding case. Moving a scenario or renumbering its line leaves the proof intact.

Run these commands from the repository root:

```sh
python3 skills/promise/scripts/adapter.py --cwd examples/feature-tree/pilot find "how does Ben see assigned tasks?"
python3 examples/feature-tree/pilot/pilot.py --page tasks.assignment
python3 skills/promise/scripts/adapter.py --cwd examples/feature-tree/pilot checks
python3 -m unittest discover -s tests -p test_assignment_pilot.py -v
```

The page reports the feature status, current words, individual evidence verdicts and code and test locations. The perception test reads Ben's rendered task list, including Ana's name. The rejection test checks the response Ana receives and that the task stays unassigned.

To change an agreed rule, use two commits in one PR. The first commit changes the standalone marker to `# Status: draft` and amends the feature. For a behaviour change, update the implementation and assertions and choose a mutation that removes the new observable. Run `python3 examples/feature-tree/pilot/pilot.py --renew CAP-1.a`. The live test must pass, the new mutation must fail at a changed assertion in a temporary copy, and the restored test must pass. Restore the reviewed ledger if prior proof is missing.

The owner reviews whether the words, assertions and watched failure describe the same behaviour. Once satisfied, the owner makes the second commit, changing only the marker back to `# Status: agreed`. Keep the two commits available to CI while it checks the PR. The guard checks the marker sequence and reviewed wording. Use PR review to verify who approved the wording.

For a wording-only change, the owner can use `--confirm-wording CAP-1.a --owner "Owner Name" --date YYYY-MM-DD` in place of `--renew CAP-1.a`. This rechecks the existing watches against unchanged code and tests and appends a dated entry with both wording hashes. The integration tests demonstrate both paths in disposable copies.

Keep both scenario IDs in the ledger. To retire one, remove its scenario from the feature and record `"retired": "YYYY-MM-DD"` on that ID in the ledger. The reader refuses a removed scenario without a retirement entry, a reused retired ID or a duplicate.
