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

  @CAP-i12a @not-built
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
- A verdict tag (`@proven`, `@under-proven`, `@not-built`) is optional. When present it
  must be the map's verdict. The map holds the proof.
- A scenario is always under a `Rule:`.
- The feature README holds the sub-feature list between `<!-- promise:subfeatures -->`
  and `<!-- /promise:subfeatures -->`. `capability_find.py --render` writes it. Never
  write that list by hand.

The map keeps `rows` with their tests and verdicts. A row names its place in
`feature` and `subfeature`. A map with a tree has no `features` list: the tree is the
feature list. A map with only a flat `features` list still works; the tree is additive.

## What --check enforces

`capability_find.py --check` fails when:

- a row's `subfeature` is set and its `feature` is not (`SUBFEATURE_NO_FEATURE`)
- a row's `subfeature` is not in the tree (`SUBFEATURE_UNKNOWN`)
- a row's `subfeature` is not under that `feature` (`SUBFEATURE_WRONG_FEATURE`)
- a row names a sub-feature whose file has no Rule for it, or a Rule names a row the map
  does not have, or the Rule sits in another sub-feature
- a Rule's Given, When or Then differs from the row's (`TREE_WORDS`)
- a feature README's sub-feature list is not the tree's (`TREE_LIST_DRIFT`), or a
  hand-written list has no markers (`TREE_LIST_UNCHECKED`)

A row with no `subfeature` stays legal while a map is being filled. The coverage
report lists it.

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
