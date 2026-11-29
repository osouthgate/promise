Read before this: references/altitude.md · references/anti-rationalizations.md
Read at Apply, not before: the project's `map.recipe` and `map.index`, if a map is configured — the match and route steps need only the adapter's output.
Phase 0 line: mode `intake` (say if inferred), framework source, docs home and its source, the item count, whether the input is a feedback list, a single "add a scenario to `<row>`" ask, or a "which promise covers X" lookup (then run only the match step and answer), whether a map is configured (orient's `mapUsable`), whether any `commands.*` is configured, and whether the project is adopted.
Writes: per the recipe when a map is configured; else the outcome docs' §6 (Acceptance) and §9 (Open questions); nothing with a sibling map (§ Match each item).

# Intake — feedback in, promise changes out

Feedback in, **row changes out** — each item filed where the map, or the doc,
already keeps that kind of claim.

## Invariants — state them, never trade them for speed

1. **A promise is its scenarios.** A row is one story plus 1–5 `Scenario:` blocks;
   new promises are appended as scenarios, and the story is never rewritten to fit
   one.
2. **Proof is per scenario, recorded per row.** An unproven scenario appended to a
   proven row demotes the row. That is the honest state — record it, do not avoid
   it by leaving the scenario out.
3. **The recipe's lockstep rule is never traded for speed, and no ceiling or ratchet
   is ever loosened.** A row change touches every file the recipe names, in one
   commit, or it is not filed yet.
4. **Findings are dated append-logs, never rewritten.** The oldest line is the
   record of what was believed then; add to it, do not edit it.
5. **Altitude decides the lane** — `references/altitude.md`.
6. **Reproduce before believing.** A feedback item that says something is broken is
   a claim; read the code the row cites before filing it as a defect.
7. **Delegate enumeration, never decisions.** Sub-agents may rank, read and draft;
   you make the relation call for every item, and the user sees all of them in one
   table, each with its recommendation.

## Split the input into atomic items

One item per distinct observable claim; only the relation call below makes a row, and
most items land on one that exists. Keep the person's words verbatim — they
carry forward into the row as a paraphrase, and titles rarely share vocabulary with
how a need is actually asked.

| # | Verbatim | Kind (guess) | Surface |
|---|---|---|---|
| 1 | "…" | defect / new outcome / new need / wording-only | … |

A sentence carrying two claims is two items. Do not paraphrase in this table.

## Match each item (also: the only step for a single ask or a lookup)

For every item, in this order:

1. (Gated once per session — SKILL.md Phase 0 asks before the first configured
   command runs.) Write the verbatim item to a scratch file with the Write tool,
   then run `python3 "${CLAUDE_SKILL_DIR}/scripts/adapter.py" find --query-file
   <that file>`; compare the short hits (up to five). Rank guides the choice.
   The item never appears on a command line — the
   same rule Phase 0 applies to the user's message.
2. Open the best one or two candidates with `adapter.py row <id>`. Check the story,
   scenarios, verdict and evidence before deciding. If neither fits, refine the search.
   **Read the finding to the
   end**; the lede is the oldest claim.
3. No map → `python3 "${CLAUDE_SKILL_DIR}/scripts/outcome_rows.py" --search-file
   <that file> --dir <docsHome>` ranks every §6 row and §0 rule across the
   outcome docs by shared words; read the top hits in their docs before
   deciding. A low score is where to start reading, never a licence to file a
   new row — titles rarely share vocabulary with how a need is asked.
4. Decide the relation:

   | Relation | Meaning |
   |---|---|
   | EXISTING-SCENARIO | A scenario already promises this `Then`, and the product honours it → nothing to file beyond the paraphrase; check the row's verdict |
   | DEFECT | A scenario already promises this `Then`, and the product breaks it → an issue on the existing row, no new scenario |
   | EXTEND | Same story, new observable `Then` → a new scenario on that row |
   | NEW-ROW | No row states the need — a new "so that" |
   | SURFACE | Only about the screen — a placement, a wording, a colour |
   | KEEPS | Changes how, not what — a refactor, config, a speed or cost fix no caller sees → nothing to file; name the rows whose tests must still pass. A promised `Then` the product breaks is DEFECT, never KEEPS |
   | DECISION | A wording quarrel with an existing `Then`, or "should the product…" |

   **EXTEND vs NEW-ROW:** does the item serve the row's "so that"? Yes → EXTEND: a
   scenario on that row, with the story as it stands. No → NEW-ROW. A limit, an error
   path, a permission or an undo of the row's job is a scenario, never a row of its
   own (`references/sizing.md` § How big a row is). A row already at five scenarios continues
   in a chain (a child row with `parent`), and the chain is shown at the approval.

More than ~5 items → **delegate steps 1–2**, one sub-agent per item, each required
to run `map.find` and quote the scenario it matched; a candidate with no quoted
scenario is discarded. Do step 4 (the relation call) yourself.

**A sibling map** (orient's `sibling` is set, `mapUsable` false: `"map": false`, and the rows
live in another repository's map, `references/config.md` § Without a map). Steps 1–2
run as written: `adapter.py find` and `row` read the sibling's checkout. Name the
sibling's rows, each with its id and the sibling's `repo`, and file nothing locally —
no doc, no row. An EXTEND, NEW-ROW or DEFECT item goes under **Needs you**: which row
in which repo needs the change. There is no `learn`, recipe or `checks` step there
(the adapter refuses them). No checkout at `sibling.path` → step 3, and say under
**Not checked** that the sibling's rows were not read.

Match, draft (below) and name the gap (below) for every item first, then present
**one** table — relation, draft, gap — and **stop once, for approval, before Apply**.
Recommend one relation per item — **(Recommended)** first — with one concrete
reason. An EXISTING-SCENARIO or SURFACE item whose matching `Then` you quoted needs no
approval: file it and list it under Decided for you. Nor does a KEEPS item, which files
nothing: list it there with the rows whose tests must still pass
(`references/sizing.md` § Batch).

**Teach the map the words it missed.** At Apply, for each item settled on an
existing row (EXISTING-SCENARIO, DEFECT, EXTEND) that step 1's `find` did not rank
first, run `python3 "${CLAUDE_SKILL_DIR}/scripts/adapter.py" learn --query-file <that
item's scratch file> --row <id> --source <person | issue:<owner>/<repo>#<n>>` when
`map.learn` is set. It records the item's own words as one of the row's asks, and
keeps them only if `find` then ranks the row in the top three. Only a person's or a
work item's words go in, never a paraphrase or a synonym you made up. Say which asks
were added; a refusal (a near-duplicate, an email address or a handle) is reported,
not worked around.

## Draft the Gherkin

For EXTEND and NEW-ROW items only, in the map's voice:

- No screens, clicks or component names in a scenario. "I am told," not "a toast
  appears" — a screen fact is a SURFACE item instead.
- Every `Then` has an observable, and states its **altitude** beside it.
- EXTEND reuses the row's `As / I want / so that` unchanged: the scenario serves its
  "so that", and the story is never rewritten to fit it.
- NEW-ROW gets a real "so that" — why it matters, not what it does — and 1–3
  scenarios.

Show each draft beside the row's existing scenarios so the user can see whether it
is a genuine extension or a restatement. The user's edit is what enters, not the
draft.

## Find the tests, then name the gap

For each approved item, per the recipe's own commands (`map.row`, or its
equivalent for a project with no map): every evidence array, and any test that
already declares itself for the row but that no evidence array cites.

| Item | Row | Relation | Existing tests | Altitude | Lane + file to add | Kill mutation |
|---|---|---|---|---|---|---|

**Kill mutation is mandatory** for anything you intend to call proven: name the
source change that would break the scenario's `Then`. Cannot name one → the
scenario is not testable as written; say so and route it to DECISION instead.

## Apply (after the one approval)

Work one commit per row or small group.

Before filing any issue, `issueTracker` configured → **search it first**, by the
row id and by the promise in plain words, open and closed. Ask: *would closing that
issue do this work?* Yes → comment there, do not file. Adjacent → file, and
cross-link both ways. Record the search terms and what you found in the issue body.

Per relation:

- **DEFECT** — search first (above); open an issue titled with the scenario's
  `Then`, quoting the verbatim feedback and the row; append a dated finding with a
  severity; leave the row's Status unchanged unless it claimed tested for the
  `Then` you just broke. Intake writes no code, but the fix restores a promise
  already made, so it is a tiny ask of its own (`references/sizing.md`): offer it
  under Needs you in the closing message — "say fix it: a red test at the `Then`,
  the fix, the test passing" — rather than as a question of its own.
- **EXTEND** — append the scenario to the row (and to its `Rule:`, with a tree); append a dated finding in every
  place the recipe names, saying what the scenario adds and what proves it — or
  that nothing does yet, in which case demote the verdict and touch everything the
  recipe's lockstep names; add the verbatim feedback as a paraphrase on the row.
- **NEW-ROW** — everything the recipe's lockstep names (with a tree, its sub-feature and `Rule:`), in one commit. A
  must-priority row lands with a real test or a dated, reasoned
  accepted-uncovered exemption — or it is not must yet.
- **SURFACE** and **DECISION** — per the recipe's own shape for each.
- **KEEPS** — nothing to file; name the rows whose tests must still pass.

No map — the same relations land in the docs instead, and only there:

| Relation | Where it goes |
|---|---|
| EXISTING-SCENARIO | nothing to file; note the paraphrase in the row's §9 answer or §8 entry if it sharpens the promise |
| DEFECT | a dated §8 entry naming the AT row broken, plus a non-blocking §9 note — the promise stands, only the product is wrong, so the lint stays green; whether the doc drops back to `draft` stays the human's call, under Needs you |
| EXTEND | a new AT row appended to §6 of the doc whose story holds it, with its `Altitude` cell filled; §0's tag for the rule it serves is re-stamped; `Scenarios:` re-counted |
| NEW-ROW | a new outcome doc through the `new` procedure — never a row bolted onto a doc with a different story |
| SURFACE | a line in §10 (out of scope) naming the doc that owns the surface, or a §9 non-blocking note when none does |
| KEEPS | nothing to file; name the AT rows whose tests must still pass |
| DECISION | a §9 question with an owner and a BLOCKING flag |

## Verify and hand back

The same sequence every writing mode runs. Run
`python3 "${CLAUDE_SKILL_DIR}/scripts/adapter.py" checks` if a map is configured
and `map.checks` is set (the adapter refuses with exit 2 otherwise — that is not a
failed check); then `adapter.py --json verify` if any `commands.*` is configured
— `[]` means nothing was verified: report it as "not verified (no commands
configured)", never as a pass, and list the `op`s that actually ran; then
`python3 "${CLAUDE_SKILL_DIR}/scripts/lint_outcome.py" <doc>` on every outcome
doc this run touched, always.

Report per item: what was filed, where, what proves it now, and what is still owed
(a missing lane, a decision, a kill witness). Offer a reading assignment — the
1–3 `file:line` spots that let the user own the verdicts — and leave taking it
to them.
