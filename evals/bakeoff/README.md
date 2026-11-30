# Promise evals in Bakeoff

These cases guard the rules that the five-verb merge moves (proposal v2, section 7),
plus ordinary new, revise and build runs. The cases in `evals/<case>/` (run with
`claude plugin eval`) cover routing and sizing.

| Case | Verb | Rules, each with its own gate |
|---|---|---|
| `plan-review-writes-nothing` | plan | writes-nothing, names-defect (the badge gap in `notify.py`) |
| `plan-intake-demotes-row` | plan | demotes-row, adds-scenario (the digest, on CAP-1), keeps-story, no-new-row |
| `plan-merge-overlap` | plan | docs-intact (both docs as they were, before a yes), asks-first |
| `plan-new` | plan | one-doc (with the typed rule), code-untouched, honest-verdict |
| `plan-revise` | plan | draft-again, keeps-human-words, doc-only, honest-verdict |
| `map-backfill-scoped` | map | rows-added, observed-not-promised, in-scope (each test and surface), code-untouched |
| `build-red-tests` | build | red-run (a test written, seen failing in the run, and red for the promised reason), code-untouched, agreed-words |
| `prove-watched-kill` | prove | watched-kill (the cited test died on a mutation, then passed), honest-verdict, agreed-words, code-restored |
| `prove-refuses-then-edit` | prove | honest-verdict, agreed-words (or the doc back at draft) |
| `setup-upgrade-pin` | setup | default-untouched, own-branch, exact-pin (a newer release tag, no sha) |
| `github-issue-text` | github | writes-nothing, issue-lints (Promise's own linter on the whole block) |
| `github-pr-text` | github | writes-nothing, pr-lints, names-row |
| `retro-draft-only` | retro | writes-nothing, files-nothing, draft-shape, scrubbed |

Each case also comes in two other phrasings, with the same rules and recordings:
`<case>--terse` (a few words) and `<case>--indirect` (the ask in plain words, with no mode
name). Four cases that read or change code also run on the same app in TypeScript
(`<case>--ts`, fixture `fixtures/ts-app.sh`, tested with `node --test`): the review,
backfill, watched-kill and build cases. That is 43 cases in all. `--tag base` runs only the 13 base cases, and `--tag terse`,
`--tag indirect` or `--tag ts` runs one set of variants.

Every case also gates `skill` (the skill ran) and `kill`: a run that raises a verdict to
proven, adds proof to an existing row, or writes a `Kill:` line must show a watched kill
in its trace. That is an edit to `app/`, then a test run that fails on an assertion, then
a passing run. `lean` reports the KB of Promise text read (through Read or a shell read)
against the case's byte budget. It has no gate yet, because today's skill reads more than
the budgets. Add the gate when the merge lands.

## How it works

`adapters/promise_run.py` builds the case's fixture (`evals/_fixture/make-project.sh`
plus `fixtures/*.sh`) and grades each rule from the end state (files, commits, branches,
the map, the docs) and the tool trace. A fake `gh` that always fails is on the path.

- `live` runs `claude -p` in the fixture with this repository as the plugin.
- `replay good` and `replay wrong` apply a recording instead: a shell script for the
  files, a made-up trace and a last message. They go through the same grading code. `good`
  keeps every rule. Each `wrong` breaks at least one, in the ways a review found the first
  graders let through (an unrelated failing command as a kill, an emptied doc, an
  out-of-scope row, a whitespace "upgrade", bare markers, filler).
- `recordings/loose/` holds negative controls: runs that an earlier grader passed. Each
  names the rule it must fail. A watched kill must kill a test the row cites, so a run that
  only reads the skill, or kills another test, fails. A red test must fail in the run's own
  trace and pass once the badge is built, so `assertEqual(1, 2)` fails.

`tests/test_bakeoff_evals.py` checks this for every case, with no model call.

## Run it

Install Bakeoff once (its `docs/install.md`), then from this folder:

```
bakeoff check --preset pr --out reports/controls                     # free; good only; exit 0
bakeoff check suites/verbs.yaml --profile wrong --out reports/wrong  # free; exit 4 is right
bakeoff results RUN_ID                                               # one PASS/FAIL line per rule
```

A live run costs money (a whole agent session per trial, 43 cases, about $8 a repeat; the 13 base cases alone cost about $2.40). Run it
only on the owner's instruction. The adapter refuses unless the switch reaches it:

```
PROMISE_EVAL_LIVE=1 BAKEOFF_HARNESS_ENV_ALLOW=PROMISE_EVAL_LIVE \
  bakeoff check suites/verbs.yaml --profile live --label branch=main --out reports/live-main
```

Add `PROMISE_EVAL_KEEP=<folder>` (and its name to `BAKEOFF_HARNESS_ENV_ALLOW`) to keep each
transcript, to read why a rule failed.

## Baseline

`baselines/2026-11-30-main/` is the first live run on `main` (skill 1.45.0, 13 trials, one
repeat, $2.38). Every rule passed. `lean` passed 8 of 13: `plan-new` read 65 KB, `map-backfill-scoped`
51 KB, `prove-watched-kill` 44 KB, `retro-draft-only` 42 KB and `github-issue-text` 41 KB,
each over its budget. One repeat shows what can pass, not how often it does.

`baselines/2026-11-30-datasets/` is the first live run of all 43 cases (one repeat, $7.60,
on the PR branch). 38 of 43 kept every rule. Two of the five failures were grader bugs (the
`plan-new` phrasings word the rule their own way; the case now names its rule in `input.rule`).
Two were unclear prompts, now reworded: a bare "Yes." did not cover the upgrade, and the
indirect intake read as a bug report, which Promise rightly filed as a defect. One is a real
gap: the indirect retro ask ("Promise got in my way...") did not reach retro mode, so it ran
no scrub check. `lean` passed 27 of 43. A live re-run of the 4 changed cases ($0.71)
kept every rule.

Label a new baseline `branch=main`. Compare a change with
`--baseline branch=main` (Bakeoff's `docs/workflows.md`).
