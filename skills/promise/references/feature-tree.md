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

Put `# Status: draft` on an indented line immediately below a tagged `Rule:`
heading, before its first scenario. The rule needs one stable `@CAP-…` tag.
After agreement, its marker reads `# Status: agreed`. The guard follows the rule
tag and protects its wording, scenarios, scenario tags, altitude and step data.
It also protects shared feature wording on which agreed rules depend. Adding
a draft rule leaves the neighbouring agreements in place.

A feature without status markers keeps its existing behaviour. A legacy
standalone status marker before `Feature:` applies to the file when it has
no rule markers. When any rule has a marker, the file marker supplies the default
for siblings that have no marker. To migrate without changing the agreement,
give each managed rule its own marker with the same status and remove the file
marker in the same commit.

Commit amended or new wording as draft. Then make a marker-only agreement
commit once the wording is ready for the reviewer. Keep both commits until CI
has checked them. The edit and staged hooks compare wording locally. For a
divergent branch, the local base check compares against the merge base. On
GitHub, the Action also checks the result of GitHub's test merge when that is
the checkout.

On GitHub, a person authorised by the base branch submits an **Approve** review
on the final PR head. Include a line reading `Promise agreement` in the review
body. The verifier reads GitHub's review API and checks the reviewer, review
state and exact commit. A push requires a fresh approval at the new head.
The repository owner opts in by committing `.promise-reviewers` on the
protected base branch, with one GitHub login per line. A trailing `#` comment
is allowed. Existing numeric user IDs still work. This repository lists
`osouthgate`. Open the PR from the bot account so Oliver can approve it
from his own account. GitHub requires the approving reviewer to be distinct
from the PR author.

### Installing the optional head status

The normal Promise CI template runs the project's checks without a review
token. For repositories opting in, install the
[base-side status workflow](../../../.github/workflows/feature-agreement.yml),
its [review signal](../../../.github/workflows/feature-agreement-review-signal.yml)
and the verifier on the protected default branch. Set the target branch in
the workflow. The verifier looks for the policy before fetching history or
calling GitHub. It checks open PRs and posts `promise/feature-agreement`
directly to each live head SHA. A review submission, edit or dismissal runs
the signal and agreement verifier only. Live API data lets the verifier
refresh a fork PR when GitHub supplies no PR metadata in the signal.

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

The protected verifier reads committed feature words and the
evidence ledger declared in `map.json`, including changes confined to the
ledger. It displays the words before and after the change and checks approval
for that head.
Locally, `--check` reports a proposed wording confirmation as requiring
review until it is part of the trusted baseline.

To use the status as an independent merge gate, require
`promise/feature-agreement` from a dedicated GitHub App with write access to
commit statuses. Run the verifier through that externally managed publisher
and restrict its credential to trusted code. The sample uses `GITHUB_TOKEN`
to try the workflow. This token shares the GitHub Actions identity with
other workflows in the repository.

Keep native review protection for feature words, reviewer policy and workflow
files. Require approval from the authorised code owner and dismiss stale
approvals. Review-triggered status refresh runs asynchronously and a PR can
alter the wake-up workflow. Native review protection handles a dismissal
while the status refresh is queued. A maintainer can rerun the latest
base-side status workflow if the signal was unavailable.

On other hosts, run `check.py --base <ref>` to verify the words and draft
sequence and use your protected review process to verify the person and final
revision. An offline check cannot authenticate a human agreement.

[GitHub review API](https://docs.github.com/en/rest/pulls/reviews) ·
[GitHub base-side workflow security](https://docs.github.com/en/actions/reference/security/securely-using-pull_request_target) ·
[GitHub protected branch reviews](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches)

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
