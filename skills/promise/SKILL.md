---
name: promise
description: |
  Carries a capability from intent to proof, inside a feature tree a person owns
  (.feature files: feature, sub-feature, one Rule per capability). Five verbs:
  map, plan, build, prove, setup. Use for "/promise", "outcome doc for X",
  "design / plan / spec this", a braindump, transcript or ticket, a doc to change,
  review or merge, "start building", feedback or "which capability covers this",
  "we shipped X", "update" or "backfill the map", an issue or PR text, and to set
  up, check, upgrade or improve Promise. Tiny changes need no doc.
argument-hint: "[map|plan|build|prove|setup] <what you want, in plain words>"
allowed-tools:
  - Bash
  - Read
  - Write
  - Edit
  - Grep
  - Glob
  - Agent
  - AskUserQuestion
---

# /promise

`outcome-framework.md`, beside this file, is the contract for the doc (section rules,
lifecycle, review rubric) and wins over this skill; `templates/outcome-doc.md` is the
skeleton. This skill writes the doc up to `draft`, then carries out the transitions a human
calls for; it never implements the capability the doc describes. With a capability map,
**build** files an `agreed` doc's acceptance rows there and the map becomes their home;
no map → the doc, always.

**Other hosts** (Codex, Cursor): `references/quickstart.md`. CLAUDE_SKILL_DIR is this
file's directory; a line starting with an exclamation mark and a backtick runs at load time — if it did not, run it first.

## Phase 0 — orient

!`python3 "${CLAUDE_SKILL_DIR}/scripts/orient.py" 2>&1 || true`

If the block above is empty or shows an error, run that exact command by hand first. No
`python3` → `references/quickstart.md` § No Python. Never substitute a second implementation.

User text is never composed into a command. Write the message to a scratch file, run
`orient.py --input-file <that file>`, and read `suggestedVerb`, `suggestedMode`, `ambiguous`
and `suggestedSize`: hints; the sections below decide. A query reaches `adapter.py find`
through `--query-file` the same way.

State, in one line, what Phase 0 resolved: verb and mode, size, framework source, docs home
and its source, `mapUsable` (`map: false` is "no map, on purpose"), `adopted`, `skillVersion`.

Configured commands never run as composed shell strings: every `map.*` and verify command
runs through `scripts/adapter.py` (`check.py` the same way). They come from the project's
config and run as you. Before the first one in a session, print `adapter.py show` and ask —
**(Recommended)** run them, one reason — and run nothing configured until the yes; on no,
continue as if no map and no `commands` were configured, and say so.

`adopted: false` → say once per session, in one line, that "set this project up" routes
every agent here; not a question.

## Size the ask first — before the mode, every time

An empty request, or one for help starting Promise, is **map** first; size the product change once the person has chosen it.

Do the least the ask needs. Write the one line a release note would carry for it, then (detail: `references/sizing.md`):

| Size | The release-note line | What promise does |
|---|---|---|
| **tiny** | none: wording, styling, layout, an internal rename or refactor, config that changes no behaviour, test-only work, or a fix that makes the product do what a row or §0 rule already promises | **No doc, no row, no mode, no question but the session's first-command yes** or which reading of a two-way ask, and no tree edit. Write the one check that shows it done, build it (a fix starts with a failing test: `references/sizing.md` § A tiny fix), run `adapter.py verify`, name the row whose tests it keeps green, record the run (`session_report.py --record --size tiny`) |
| **capability** | a behaviour a person would notice: a new job, or a new rule, case or limit on a job a row already makes | Name the sub-feature first (`references/feature-tree.md`); none fits → propose one and wait. A line that fits a row's "so that" unchanged adds scenarios to that row or revises its doc; a new job gets a new doc from the person's own words, asking once for what is missing. A new §0 rule is the human's |
| **risky** | a protected category (money, data retention, destructive migration, legal text, security or access, a public or persisted contract such as a database column or API field, an irreversible effect, regulated, third-party), even as a rename or a bump | a new doc as written, at `spec` |

**Build first** is a flag on any size, not a size: the person's own words ask to build first ("ship it first", "hotfix", "spike", "promise it later"). No doc, row or mode, but every protected decision is still asked; run the tests there are; the close out and pull request say `Size: build-first — owes: <each promise touched or made>`, paid later by **prove**.

orient never suggests tiny. In doubt, take the larger. An ask that reads two ways that build
different things is one question first, with the Recommended reading. A tiny ask that turns
out to change a promise or touch a protected category stops and is sized again. Say the size
and its reason in the Phase 0 line. The skill decides whether anything is filed and at what
size; the project's recipe decides how, and wins only there.

## Verbs

The person says what they want in plain words; a leading verb is a shortcut, never a
requirement. orient's `suggestedVerb` and `suggestedMode` name the verb and the one file
under `modes/` that the input points at (a verb alone runs its first file; if you read a different verb than orient did, run orient again with that verb as the first word). Name the verb in
one line ("Reading this as **prove**: you named a PR") and proceed. Never refuse for syntax;
ask only when `ambiguous` is true, as one question with a **(Recommended)** option first and one reason.

| Verb | When the person… |
|---|---|
| **map** | wants to start, name the product's features and sub-features (`references/feature-tree.md`), or map a product that already exists |
| **plan** | has an idea, ticket, transcript or braindump ("design / plan / spec this"), a doc plus a change, a doc to critique, or docs to fold together. Also the prototype door: "I built a prototype", "start from my prototype", "promise this prototype", "lock in what I built" (`references/sizing.md` § The prototype door) |
| **build** | has an `agreed` doc and says "start building" or "write the red tests" |
| **prove** | names a PR, branch, commit or test ("we shipped X", "update the map"), a scenario, feedback ("which capability covers X"), or asks for issue or PR text |
| **setup** | wants Promise set up, checked, upgraded or improved |

A named scenario in a map with `scenarioEvidence` is **prove**: read `modes/reconcile.md`.

Read only `modes/<suggestedMode>.md` and the references its header names; for framework
sections, only those: `python3 "${CLAUDE_SKILL_DIR}/scripts/framework_section.py" "The contract" "Lifecycle"`.

## Rules that hold in every mode

- The doc's `Decision policy:` (orient's `decisionPolicy`, `auto` when unset, never asked per doc) says which product
  decisions go to the user; the agent records the rest in §8 with a rollback; a protected category, or doubt, is always asked. Every decision put to the user is one option marked
  **(Recommended)** first, with one concrete reason — never a silent pick. The user's edit enters, not the candidate.
- **Batch, don't interrupt** (`references/sizing.md` § Batch): take the Recommended option on anything reversible, keep
  working, and end with one message: **Needs you** (on the best surface the host has, `references/decision-sheet.md`),
  **Decided for you** (one line each, with undo), **Not checked**. Then record the run (`session_report.py --record`).
- Every ask explains itself in plain words, anywhere: what it is and what to choose. An id (`Q2`, `AT-3`, `#87`) never stands alone.
- Verify before believing: a current-state claim carries `file:line` read this run. A negative claim ("can't",
  "only X has") is a premise: it gets a Load-bearing premises row, after reading the full field set the source returns
  and searching every repository this capability touches for a way it is already done (framework § Section rules).
- The feature tree is the person's: add, rename or delete an entry only when the person confirms that entry. With a
  tree, every new row names its sub-feature.
- `agreed` and `shipped` are typed by a human, never by this skill. `building` is the
  one exception: `arm` writes it, and only after the human has seen the red gate
  commit and said yes — the commit is the human act the status records.
- Change only what the ask needs. When Promise writes code, write the least code that does it: no option, layer or
  abstraction the ask does not name, and nothing nearby; put what you saw under **Decided for you** as a follow-up.
- A non-functional requirement (speed, uptime, load, accessibility, security, data residency) is a Rule when a test can
  show it, else a service policy with `requirementRefs` to its source line (`references/service-targets.md`).
- Every mode that writes a doc closes out by pasting §0 inline, verbatim, and says what it could not check.
