#!/usr/bin/env python3
"""Git pre-commit checks for promise, for any agent or person that commits.

    precommit.py section0 --staged       # compare staged changes with HEAD
    precommit.py section0 <file.md> ...   # compare the named docs and scan staged feature changes
    precommit.py lint <file.md> ...       # the outcome-doc shape lint, on the outcome docs among the files

Claude Code runs the §0 check before each edit (hooks/guard_section0.py);
other agents do not, so this runs it before each commit instead. It is what
``install_skill.py --git-hook`` installs, and what the ``promise-section0`` and
``promise-lint`` entries of ``.pre-commit-hooks.yaml`` run.

``section0`` compares each file as staged with its version at ``HEAD``, using
``diff_outcome.compare``: on an ``agreed``, ``building`` or ``shipped`` doc,
only the rule tags and the ``Scenarios:`` count may change, unless the same
change sets ``Status: draft``. Files that are not outcome docs, new files and
drafts pass. ``lint`` runs ``lint_outcome.py`` on the files that hold a
``## 0. TLDR`` heading. Exit 0 when every file passes, 1 when one does not,
2 on a usage error. Opted-in Gherkin agreements are checked directly against
the index on every commit, including deletions and renames. Stdlib only.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.normpath(os.path.join(HERE, "..", "skills", "promise", "scripts"))
sys.path.insert(0, SCRIPTS)

import diff_outcome  # noqa: E402
import feature_agreement  # noqa: E402
import lint_outcome  # noqa: E402


def staged_text(path: str):
    """The file as staged, or as on disk when it is not staged."""
    shown = subprocess.run(["git", "show", f":{path}"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
    if shown.returncode == 0:
        return shown.stdout
    return diff_outcome.read_file(path)


def head_text(path: str):
    shown = subprocess.run(["git", "show", f"HEAD:{path}"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
    return shown.stdout if shown.returncode == 0 else None


def section0(paths) -> int:
    failed = 0
    for path in paths:
        if not path.lower().endswith(".md"):
            continue
        for f in diff_outcome.compare(head_text(path), staged_text(path)):
            line = f["line"] if f["line"] is not None else 1
            print(f"{path}:{line}: {f['rule']} {f['message']}", file=sys.stderr)
            if f["severity"] == "error":
                failed = 1
    if failed:
        print("promise: commit blocked. §0 is the human's block; put the change to them as a note, "
              "or set Status: draft in the same change so they agree it again.", file=sys.stderr)
    return failed


def agreements(paths) -> int:
    cwd = Path.cwd()
    try:
        if paths == ["--staged"]:
            changed = feature_agreement.git(
                cwd, "diff", "--cached", "--name-only", "--diff-filter=M", "-z", "--", "*.md"
            )
            paths = [os.fsdecode(path) for path in changed.stdout.split(b"\0") if path]
        results = feature_agreement.git_results(cwd)
    except (subprocess.CalledProcessError, OSError) as exc:
        detail = os.fsdecode(exc.stderr).strip() if isinstance(exc, subprocess.CalledProcessError) else str(exc)
        print(f"promise: cannot check staged agreements: {detail}", file=sys.stderr)
        return 2
    if results:
        print(diff_outcome.format_human(results), file=sys.stderr)
    docs_failed = section0(paths)
    return int(docs_failed or any(result["stats"]["errors"] for result in results))


def lint(paths) -> int:
    failed = 0
    for path in paths:
        if not path.lower().endswith(".md") or not lint_outcome.contains_tldr(path):
            continue
        result = lint_outcome.lint_file(path, strict=False)
        for f in result["findings"]:
            line = f["line"] if f["line"] is not None else 1
            print(f"{path}:{line}: {f['rule']} {f['message']}", file=sys.stderr)
        if result["stats"]["errors"]:
            failed = 1
    return failed


def main(argv) -> int:
    if not argv or argv[0] not in ("section0", "lint"):
        print("usage: precommit.py section0 --staged | section0 <file.md> ... | lint <file.md> ...", file=sys.stderr)
        return 2
    command, paths = argv[0], argv[1:]
    return agreements(paths) if command == "section0" else lint(paths)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
