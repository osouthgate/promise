# Python scenario evidence example

The [assignment](features/01-tasks/01-assignment.feature) and [task page](features/01-tasks/02-task-page.feature) features keep the Rule titles and scenario wording. The [evidence ledger](evidence.json) records each scenario's Python test, watched mutations and proof. It hashes Given, When, Then and altitude after collapsing whitespace and folding case. Moving a scenario or renumbering its line leaves the proof intact.

Run these commands from the repository root.

```sh
python3 skills/promise/scripts/adapter.py --cwd examples/feature-tree/pilot find "how does Ben see assigned tasks?"
python3 skills/promise/templates/starter-map/capability_find.py --map examples/feature-tree/pilot/map.json --page tasks.task-page
python3 examples/feature-tree/pilot/pilot.py --check --base origin/main
python3 -m unittest discover -s tests -p test_assignment_pilot.py -v
```

Find, row and page open the current wording and recorded evidence without running tests. Both sample Rules are draft. The assignment checks cover Ben's rendered list and the response after a rejected assignment. The task page check covers the rendered description.

`--check` compares the wording and ledger with the trusted Git baseline and replays each active scenario in a temporary copy. Each mutation must fail at its cited assertion. Green runs must execute the cited assertions before and after restoration. Local checks default to the merge base with `origin/main`. Pass `--base <trusted-ref>` to select another reviewed base. CI supplies the PR base and verifies any required GitHub approval separately.

To change an agreed Rule, update its own marker to `# Status: draft` before or alongside the wording edit. For a behaviour change, update the implementation and assertion, choose a mutation that removes the new observable, then run `python3 examples/feature-tree/pilot/pilot.py --renew CAP-1.a`. The owner reviews whether the words, assertion and watched failure describe the same behaviour. Return the Rule to `# Status: agreed` in a separate commit that keeps the reviewed wording. Keep both commits available to CI.

For a wording-only change, use `--confirm-wording CAP-1.a --owner "Owner Name" --date YYYY-MM-DD` in place of `--renew CAP-1.a`. This replays the same watches and proposes a dated entry with both wording hashes. The protected PR check verifies the owner's approval of the exact revision.

Keep all scenario IDs in the ledger. To retire one, remove its scenario from the feature and record `"retired": "YYYY-MM-DD"` on that ID in the ledger. The reader rejects a missing retirement, a reused retired ID or a duplicate.
