# The feature tree

A product has features a person can name (Messaging, Tasks, Search). Each feature has
sub-features: the places inside it where a person meets a promise (Channels, Channel
settings, Task page). A capability stays one promise: one job, its scenarios, their
altitude and a verdict. Several capabilities hang off one sub-feature.

The tree comes first. Capabilities grow into it. A sub-feature with no capability is a
visible gap, not a missing doc.

## Where it lives

In Gherkin files the person owns, in the folder the map names in `tree`:

```
features/
  01-tasks/
    README.md                # "# Tasks", then one plain sentence
    01-task-page.feature     # Feature: Task page, then one plain sentence
    02-assignment.feature    # one Rule per capability
```

```gherkin
Feature: Assignment
  Giving a task to one person, so they know it is theirs.

  @CAP-i12a
  Rule: Assign a task to a teammate

    Scenario: The new assignee is told
      Given Ana owns a task
      When she assigns it to Ben
      Then Ben sees the task in his list with Ana's name on it
```

- The folder and file names are the ids. A leading `01-` sets the order and is not part
  of the id: `01-tasks/02-assignment.feature` is the sub-feature `tasks.assignment`.
- A `Rule:` is one capability. Its row tag (`@CAP-i12a`) links it to the map row. Its
  scenarios are the row's scenarios, in order, word for word. A `Rule:` with no row tag is
  a capability not on the map yet.
- Legacy map readers allow an optional verdict tag (`@proven`, `@under-proven`,
  `@not-built`). It must match the map's verdict. The opted-in pilot derives its
  verdict from the rule status and watched evidence.
- A scenario is always under a `Rule:`.
- The feature README holds the sub-feature list between `<!-- promise:subfeatures -->`
  and `<!-- /promise:subfeatures -->`. `capability_find.py --render` writes it, and adds
  it when a README has none. Never write that list by hand.
- A Rule's title is its row's `title`.

The map keeps `rows` with their tests and verdicts. A row names its place in
`feature` and `subfeature`. A map with a tree has no `features` list: the tree is the
feature list. A map with only a flat `features` list still works; the tree is additive.

## What --check enforces

`capability_find.py --check` fails on each of these:

| Code | What is wrong |
|---|---|
| `SUBFEATURE_NO_FEATURE` | a row's `subfeature` is set and its `feature` is not |
| `SUBFEATURE_UNKNOWN` | a row's `subfeature` is not in the tree, or the map has no tree |
| `SUBFEATURE_WRONG_FEATURE` | a row's `subfeature` is not under that `feature` |
| `SUBFEATURE_NO_RULE` | a row names a sub-feature whose file has no Rule tagged with the row id |
| `SUBFEATURE_NOT_TEXT` | a row's `subfeature` is not a text id |
| `TREE_RULE_NO_ROW` | a Rule names a row the map does not have |
| `TREE_RULE_ELSEWHERE` | a Rule sits in a file that is not its row's `subfeature` |
| `TREE_RULE_TWICE`, `TREE_RULE_TAGS` | one row has two Rules, or one Rule names two rows |
| `TREE_TITLE` | a Rule's title is not its row's `title` |
| `TREE_WORDS`, `TREE_SCENARIOS` | a scenario's Given, When or Then, or the number of scenarios, differs from the row |
| `TREE_VERDICT` | a verdict tag differs from the map's verdict |
| `TREE_LIST_MISSING`, `TREE_LIST_MARKER`, `TREE_LIST_DRIFT` | a feature README has no generated list, broken markers, or a list that is not the tree's |
| `TREE_LOOSE_SCENARIO` | a scenario is not under a Rule |
| `TREE_SYNTAX` | a step before any Given, When or Then; a row tag on a Scenario; a `Background:` |
| `TREE_ID`, `TREE_ID_TWICE` | a folder or file name is not a kebab-case id, or two names give one id |
| `TREE_FEATURE`, `TREE_SUBFEATURE` | a README or `.feature` file has no name or no plain sentence |
| `TREE_READ`, `TREE_MISSING`, `TREE_PATH` | a file is not UTF-8 text, or the tree folder is missing or not a relative path |
| `TREE_AND_FEATURES` | the map has a tree and a `features` list |

A row with no `subfeature` and no Rule stays legal while a map is being filled. The
coverage report lists it. Sub-features live only in the tree: a map with a flat
`features` list has features and no sub-features.

## What promise reads in a .feature file

`Feature:`, its first description line, tags, `Rule:`, `Scenario:` (also `Example:` and
`Scenario Outline:`), and `Given`, `When`, `Then`, `And`, `But` and `*` steps. An
`And` or `But` joins the step before it with "and". Comments, doc strings and tables
are skipped. Keywords are English and capitalised; `# language:` is not read.
`Background:` is refused, because its steps would not be on the row: write each
scenario's steps in full. A `# not a user job: <reason>` line in a file takes that
sub-feature off the "no row" list.

## Agreeing a Rule

Indent `# Status: draft` below the `Rule:` heading and before its first scenario.
Use one stable `@CAP-…` tag. Commit amended or new wording as draft. Then make a marker-only agreement
commit once the wording is ready for the reviewer. Keep both commits through review. An agreed rule
protects its words, scenarios, tags, altitude, step data and shared feature wording.
Draft siblings can change. The edit and staged hooks check wording locally.
The base check uses the merge base, including for GitHub's test merge.

A legacy file marker applies to the file until rules gain their own markers,
then becomes the default for unmarked siblings. To migrate, give each managed
rule the same status and remove the file marker in one commit.

Opt in with `.promise-reviewers` on the protected base branch. Use one GitHub
login per line, with optional `#` comments. Existing numeric IDs still work.
Open the PR from the bot account so `osouthgate` can submit a distinct human
**Approve** review with a line reading `Promise agreement`. A push needs
fresh approval on the new head.

### Installing the optional head status

Install the [status workflow](../../../.github/workflows/feature-agreement.yml),
[review signal](../../../.github/workflows/feature-agreement-review-signal.yml)
and verifier on the protected default branch. Set the workflow's target branch.
The verifier checks for the policy before fetching history or calling GitHub.
Review submissions, edits and dismissals wake the agreement check. It reads live
open PRs, including forks, and posts `promise/feature-agreement` to each head.

For scenario evidence, require both the CI watch replay and
`promise/feature-agreement`. Run `--replay-watches` in the unprivileged
test job. In the adopted workflow, keep the Action's `map-checks` input set
to `"true"`. Add `map.ciChecks` to the Promise config. Copy the commands from
`map.checks` in order and change only the installed reader command from
`--check` to `--replay-watches`. For the default map location, that command
is `python3 docs/capabilities/capability_find.py --replay-watches`. The Action
uses `map.ciChecks` when the base contains `.promise-reviewers` and passes the
base SHA to the reader. Keep full checkout history so the reader can find the
baseline. Local checks continue to use `map.checks`.

The verifier displays wording before and after each confirmation, including
ledger-only changes. Local `--check` requires review until the confirmation
is in the trusted baseline.

For an independent merge gate, require the status from a dedicated GitHub App
and restrict its credential to trusted code. The sample uses the shared
`GITHUB_TOKEN` identity. Keep native code-owner review and stale-approval
dismissal for feature words, policy and workflows. This covers queued refreshes
and changes to the wake-up workflow. A maintainer can rerun the status workflow
if the signal is unavailable.

On other hosts, run `check.py --base <ref>` to verify the words and draft
sequence and use your protected review process to verify the person and final
revision. An offline check cannot authenticate a human agreement.

[GitHub review API](https://docs.github.com/en/rest/pulls/reviews) ·
[GitHub base-side workflow security](https://docs.github.com/en/actions/reference/security/securely-using-pull_request_target) ·
[GitHub protected branch reviews](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches)

## Python scenario evidence

For a fresh map, run `python3 "${CLAUDE_SKILL_DIR}/scripts/start_map.py" --scenario-evidence`
from the project root. For an existing map, leave its files in place and use the
pinned skill reader in the project's map commands. Substitute the project's
installed skill path for `${CLAUDE_SKILL_DIR}` outside Claude Code.

```sh
python3 "${CLAUDE_SKILL_DIR}/templates/starter-map/capability_find.py" --map docs/capabilities/map.json --check
```

Set `tree` in the map and add `"scenarioEvidence": {"ledger": "evidence.json",
"subfeatures": ["tasks.assignment"]}`. Paths start at `docRoot`. A sub-feature
can mix Rules backed by the ledger with legacy Rules backed by `rows`.

Tag each Rule with its capability ID and each scenario with a stable suffix such
as `@CAP-1.a`. Give each scenario one Given, When, Then and `# Altitude: …`.
The ledger has `"version": 1` and a `scenarios` object keyed by scenario ID.
For each test, set `spec.code`, `spec.testFile`, the dotted unittest `spec.test`,
and `spec.watches`. Each watch is an array of source text to replace once, its
replacement, and the expected assertion message. Decorate the test with
`@covers("CAP-1.a")`. Set `spec.files` for any extra project-relative dependencies.

Open `--row <id>` or `--page <sub-feature>` to see the cited test. Use
`--renew <scenario-id>` to record proof and `--check` to replay it against
the merge base with `origin/main` or the reviewed ref passed to `--base`.
Recheck proof before agreeing the Rule. For a wording-only proposal, use
`--confirm-wording <scenario-id> --owner <name> --date YYYY-MM-DD` and follow
[Agreeing a Rule](#agreeing-a-rule). To retire a scenario, remove it from the
feature and keep its ledger ID with `"retired": "YYYY-MM-DD"`.

## The reading surface

- `capability_find.py --page <sub-feature>`: each capability on that sub-feature, its
  scenarios, its verdict, and whether proof reaches each scenario's altitude (a
  perception `Then` with no browser test says `no`).
- `capability_find.py --coverage`: sub-features with no row, sub-features with no
  proven row, perception scenarios with no browser test, Rules not on the map yet, and
  rows with no sub-feature.
- `capability_find.py --tree`: the whole tree as JSON, with the rows under each
  sub-feature.

## Who changes what

- The person owns the features and sub-features: names, order and the plain sentences.
  An agent adds, renames or deletes an entry only when the person confirms that entry.
  An agent may add a `#` comment line under an entry as a note.
- A feature sentence is not a §0 rule. §0 is still the person's words, in the outcome doc.
- A new behaviour that fits no sub-feature is a question to the person (one new
  sub-feature, **(Recommended)**, with one reason), never a new doc the agent opens.
- A tiny change never edits the tree.
- A row's `parent` keeps its meaning (a story that outgrew five scenarios). It is not
  the tree.
