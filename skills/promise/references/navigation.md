# Navigation — keep docs few, let agents find the code

*Read by `adopt` and `doctor`, and by any mode that has to find code for a capability.
Language-neutral: the names below are examples, not rules.*

## Docs are few; the features and the code explain

The code is the truth, and an agent that finds the code fast does good work. So keep
written docs to a minimum:

- **The feature tree says what the product does** (`references/feature-tree.md`): one
  `Rule:` per capability, its scenarios in plain words.
- **The tests prove it**, and name their row.
- **The code does it**, in files an agent can find from the tree.
- **An outcome doc is a working doc** for a new or risky capability. Once its rows are
  in the tree and the map, the tree and the tests carry it. Do not write a second doc
  that says what the tree or the code already says: it drifts.

A README, a comment or a doc earns its place only when it helps someone find code or
says why the code is the way it is. Write nothing that repeats the code.

## Navigation aids, most value first

Suggest these; never force them on existing code. Each is a review prompt in `doctor`,
never a finding.

1. **Code follows the feature tree.** Each feature folder in the tree has one code home.
   That home's README names the feature folder (`features/01-tasks`), so a search for
   the folder finds the code.
2. **One short README per module**, under 40 lines: purpose, entry points, the rows it
   serves, and the rules that apply there. Nothing the code already says.
3. **Tests name their row** (`CAP-…`) in the test title, so `adapter.py code <id>`
   (`--code`) finds the files from the first test.
4. **A `surfaces` command** prints every entry point, one per line (`map.surfaces`,
   `references/config.md`), so `map_report.py --surfaces` shows entry points no row names.
5. **One shape for repeated modules**: every connector, plugin or handler has the same
   file names, so an agent that knows one knows all.
6. **Small files, plain names, no barrel files** that re-export everything.
7. **Boundaries checked by a lint rule**, so imports across modules stay as the READMEs say.
8. **Start at the map.** The agent section says it: `find "<plain words>"`, then
   `--code <row>`, then search the tree. A search of the whole repository comes last.

## A light layout, only for a repository with none

Offer this only when the repository has no `src/` (or the language's equivalent) and
the person agrees. Never move existing code to fit it.

```
features/            what the product does (the feature tree)
docs/promises/       outcome docs, while a capability is new or risky
docs/capabilities/   the map and its reader
src/<feature>/       one home per feature folder, each with a short README.md
src/shared/          code that two or more features use
bin/surfaces.*       prints the entry points
```

## Install it where agents look

Promise works only when every agent in the repository is sent to it:

- **The agent section** (`adopt`): in `AGENTS.md`, with `CLAUDE.md` importing it
  (`@AGENTS.md`), so Claude Code, Codex, Cursor and other agents read one copy. Refresh
  it with `adopt` when `doctor` or orient says it is from an older template.
- **One README line**, on the person's yes: this repository uses promise; the feature
  tree is in `features/`; run `/promise` before any design or plan doc.
- **The hook or the git hook**, so §0 of an agreed doc is checked in every session
  (`install_skill.py --git-hook` for agents with no hook before an edit).
