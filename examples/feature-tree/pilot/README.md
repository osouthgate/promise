# Python scenario evidence example

The draft [assignment](features/01-tasks/01-assignment.feature) and [task page](features/01-tasks/02-task-page.feature) Rules hold the scenario wording. The [ledger](evidence.json) holds the cited Python tests and mutation watches. The [map](map.json) ties them together. Scenario hashes ignore case, repeated whitespace and line moves.

Run these commands from the repository root.

```sh
python3 skills/promise/scripts/adapter.py --cwd examples/feature-tree/pilot find "how does Ben see assigned tasks?"
python3 skills/promise/templates/starter-map/capability_find.py --map examples/feature-tree/pilot/map.json --page tasks.task-page
python3 skills/promise/templates/starter-map/capability_find.py --map examples/feature-tree/pilot/map.json --check --base origin/main
python3 -m unittest discover -s tests -p test_assignment_pilot.py -v
```

To change `CAP-1.a`, run the same reader with `--renew CAP-1.a` for a behaviour change or `--confirm-wording CAP-1.a --owner "Owner Name" --date YYYY-MM-DD` for a wording proposal. Follow the [Python evidence recipe](../../../skills/promise/templates/starter-map/recipe.md#python-scenario-evidence) for proof and [Agreeing a Rule](../../../skills/promise/references/feature-tree.md#agreeing-a-rule) for review.

To retire a scenario, remove it from the feature and mark that ledger ID `"retired": "YYYY-MM-DD"`. Keep the ID in the ledger.
