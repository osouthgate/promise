# Feature tree example

One feature (Tasks), two sub-features (Task page, Assignment), and one capability on
Assignment. The `.feature` files hold the words a person reads and edits. `map.json`
holds the proof: tests and a verdict per row. `--check` keeps the two in step.

Run from the repository root:

```
CF=skills/promise/templates/starter-map/capability_find.py
python3 $CF --map examples/feature-tree/map.json --check
python3 $CF --map examples/feature-tree/map.json --page tasks.assignment
python3 $CF --map examples/feature-tree/map.json --coverage
```

The coverage report shows Task page as a sub-feature with no row: a visible gap,
not a missing doc. The rules are in `skills/promise/references/feature-tree.md`.

## Opt-in assignment pilot

The [assignment pilot](pilot/README.md) shows scoped lookup, the assignment page and live scenario proof with a watched renewal.
