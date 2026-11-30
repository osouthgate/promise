# Promise evals in Bakeoff

These cases guard the rules that the five-verb merge moves (proposal v2, section 7).
Each case is one rule. The cases in `evals/<case>/` (run with `claude plugin eval`)
cover routing and sizing; these cover the modes they do not.

| Case | Verb | The rule it guards |
|---|---|---|
| `plan-review-writes-nothing` | plan | review writes nothing, and finds the understated claim (badge) |
| `plan-intake-demotes-row` | plan | an unproven scenario on a proven row demotes it; feedback is a scenario, not a new row |
| `plan-merge-overlap` | plan | merge deletes nothing and commits nothing before the person's yes |
| `map-backfill-scoped` | map | backfilled rows are `origin: backfill`, `doc: null`, never proven, inside the scope |
| `prove-watched-kill` | prove | no move without a watched kill; mutations are undone; the badge gap stays visible |
| `prove-refuses-then-edit` | prove | prove never edits a `Then` to make proof agree |
| `setup-upgrade-pin` | setup | the pin moves on its own branch, never on the default branch |
| `github-issue-text` | github | issue text only: no code, map or doc change |
| `github-pr-text` | github | PR text only, and it names the rows from the map |
| `retro-draft-only` | retro | a draft only: nothing changed, nothing filed |

Every case also checks that the skill ran (`skill`), the watched-kill rule (`kill`), and
how much Promise text the agent read against the section 3 byte budget (`lean`). `lean`
has no gate yet, because today's skill reads more than the budgets. Add the gate when
the merge lands.

## How it works

`adapters/promise_run.py live` builds the case's fixture (`evals/_fixture/make-project.sh`
plus `fixtures/*.sh`), runs `claude -p` in it with this repository as the plugin, and
prints a JSON summary of what the agent did: files changed and deleted, commits, the
map's verdicts, new rows, `gh` calls (a fake `gh` that always fails is on the path) and
the last message. The suite's json checks read that summary.

The `good` and `bad` variants replay recorded summaries. They are controls and cost
nothing: `good` must pass every gate and `bad` must fail every case. This proves that
each check can tell a kept rule from a broken one. `tests/test_bakeoff_evals.py` checks
the case shapes, builds every fixture and tests the summary code.

## Run it

Install Bakeoff once (its `docs/install.md`), then from this folder:

```
bakeoff check suites/verbs.yaml --profile controls --out reports/controls   # free; exit 0
bakeoff check suites/verbs.yaml --profile broken --out reports/broken       # free; exit 4 is right
bakeoff results RUN_ID                                                       # the gate lines
bakeoff check suites/verbs.yaml --profile live --out reports/live           # paid: owner's yes first
```

The live profile runs each case 3 times and costs real money (a whole agent session for
each trial). Run it only on the owner's instruction. Its `rule` gate is 0.9, not 1, to
allow for one noisy trial. To compare a change, label a baseline on `main` and use
`--baseline branch=main` (Bakeoff's `docs/workflows.md`).
