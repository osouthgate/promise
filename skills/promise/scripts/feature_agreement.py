#!/usr/bin/env python3
"""Compare opted-in Gherkin agreements in an edit, git index or work tree."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import diff_outcome
import lint_outcome

STATUS = re.compile(r"# Status: (agreed|draft)")
SCENARIO = re.compile(r"(?:Scenario(?: Outline| Template)?|Example):")
REOPEN = "Revert the change, or set # Status: draft in the same change and have a human re-agree it."


@dataclass
class Feature:
    markers: list[tuple[int, str]]
    # Structural text before each Rule's scenarios, and its scenario blocks.
    sections: list[tuple[list[str], list[list[str]]]]

    def fingerprint(self):
        return [(header, sorted(scenarios)) for header, scenarios in self.sections]

    def status(self):
        return self.markers[0][1] if len(self.markers) == 1 else None


def parse(text: str) -> Feature:
    """Keep tags, rule/scenario words and step data. Scenario order is presentation."""
    feature = Feature([], [])
    header: list[str] = []
    scenarios: list[list[str]] = []
    feature.sections.append((header, scenarios))
    block = header
    tags: list[str] = []
    delimiter = ""
    indent = 0
    for number, raw in enumerate(text.lstrip("\ufeff").splitlines(), 1):
        line = raw.strip()
        if delimiter:
            if line == delimiter:
                block.append(line)
                delimiter = ""
            else:
                # Gherkin strips the opening delimiter's indentation from its payload.
                margin = min(indent, len(raw) - len(raw.lstrip()))
                block.append(raw[margin:])
            continue
        if line.startswith(('"""', "```")):
            delimiter = line[:3]
            indent = len(raw) - len(raw.lstrip())
        if line.startswith("#"):
            match = STATUS.fullmatch(line)
            if match:
                feature.markers.append((number, match[1]))
            elif line.startswith("# Altitude:") or re.match(r"#\s*language\s*:", line):
                block.append(line)
            continue
        if not line:
            continue
        if line.startswith("@"):
            tags.extend(line.split())
            continue
        if line.startswith("Rule:"):
            header, scenarios = [], []
            feature.sections.append((header, scenarios))
            block = header
        elif SCENARIO.match(line):
            block = []
            scenarios.append(block)
        block.extend(sorted(tags))
        tags.clear()
        block.append(line)
    block.extend(sorted(tags))
    return feature


def compare(before: str | None, after: str | None):
    old = parse(before) if before is not None else None
    if old is None:
        return []
    new = parse(after) if after is not None else Feature([], [])
    if old.status() == "draft" and new.status() == "agreed" and old.fingerprint() != new.fingerprint():
        return [lint_outcome.finding("FEATURE_CHANGED", new.markers[0][0],
                                     "Re-agreement must keep the reviewed draft wording.", "error")]
    if not any(status == "agreed" for _, status in old.markers):
        return []
    if len(new.markers) == 1:
        line, status = new.markers[0]
        if status == "draft":
            return [lint_outcome.finding(
                "FEATURE_REOPENED", line, "Feature reopened. A human re-agrees it.", "warn"
            )]
        if old.fingerprint() == new.fingerprint():
            return []
    if after is None:
        message = "Agreed feature removed or renamed. Set # Status: draft at its original path before removing or renaming it."
    elif len(new.markers) != 1:
        message = f"Agreed feature must keep exactly one standalone status marker. {REOPEN}"
    else:
        message = f"Agreed feature wording or identity changed. {REOPEN}"
    line = new.markers[0][0] if new.markers else old.markers[0][0]
    return [lint_outcome.finding("FEATURE_CHANGED", line, message, "error")]


def git(cwd: Path, *args: str, check: bool = True):
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, check=check)


def blob(cwd: Path, name: str):
    result = git(cwd, "show", name, check=False)
    if result.returncode == 0:
        return result.stdout.decode("utf-8", errors="replace")
    return None


def committed_feature(root: Path, ref: str, path: str):
    mode = git(root, "--literal-pathspecs", "ls-tree", "-z", ref, "--", path, check=False).stdout
    if mode.startswith((b"100644 blob ", b"100755 blob ")):
        return blob(root, f"{ref}:{path}")
    return None


def review_history(root: Path, base: str):
    """Return a single first-parent sequence from divergence to the PR head."""
    bases = git(root, "merge-base", "--all", base, "HEAD", check=False).stdout.decode().split()
    if len(bases) != 1:
        return []
    fork = bases[0]
    parents = git(root, "show", "-s", "--format=%P", "HEAD").stdout.decode().split()
    # A pull_request checkout is commonly GitHub's two-parent test merge.
    # Use the PR side for review history and compare the actual merge separately.
    tip = parents[1] if len(parents) == 2 and parents[0] == fork else "HEAD"
    if tip != "HEAD":
        bases = git(root, "merge-base", "--all", base, tip, check=False).stdout.decode().split()
        if len(bases) != 1:
            return []
        fork = bases[0]
    commits = git(root, "rev-list", "--first-parent", "--reverse", f"{fork}..{tip}").stdout.decode().split()
    if commits and git(root, "show", "-s", "--format=%P", commits[0]).stdout.decode().split()[:1] == [fork]:
        return [fork, *commits]
    return []


def reviewed_version(root: Path, path: str, history: list[str], before: str, after: str | None):
    """Allow the new agreement only when every transition is visible in order."""
    if not history or after is None:
        return False
    baseline, final = parse(before), parse(after)
    if baseline.status() != "agreed" or final.status() != "agreed":
        return False
    previous = before
    reopened = False
    for index, commit in enumerate(history):
        text = committed_feature(root, commit, path)
        if text is None:
            return False
        current = parse(text)
        if current.status() is None or (index == 0 and current.status() != "agreed"):
            return False
        findings = compare(previous, text)
        if any(finding["severity"] == "error" for finding in findings):
            return False
        reopened |= any(finding["rule"] == "FEATURE_REOPENED" for finding in findings)
        previous = text
    return (reopened and current.status() == "agreed" and current.fingerprint() == final.fingerprint())


def git_results(cwd: Path, base: str | None = None):
    staged = base is None
    root = Path(os.fsdecode(git(cwd, "rev-parse", "--show-toplevel").stdout.rstrip(b"\n")))
    # Disable rename detection so a disappeared source keeps its original identity.
    args = ["--cached"] if staged else [base]
    changed = git(root, "diff", "--name-only", "--no-renames", "-z", *args, "--", "*.feature")
    results = []
    history = None
    for raw_path in changed.stdout.split(b"\0"):
        if not raw_path:
            continue
        path = os.fsdecode(raw_path)
        before = committed_feature(root, base or "HEAD", path)
        if before is None:
            continue
        if staged:
            entry = git(root, "ls-files", "--stage", "--", f":(literal){path}").stdout
            after = blob(root, f":{path}") if entry.startswith((b"100644 ", b"100755 ")) else None
        else:
            target = root / path
            after = (target.read_text(encoding="utf-8", errors="replace")
                     if not target.is_symlink() and target.is_file() else None)
        findings = compare(before, after)
        if not staged and any(finding["severity"] == "error" for finding in findings):
            if history is None:
                history = review_history(root, base)
            if reviewed_version(root, path, history, before, after):
                findings = [lint_outcome.finding("FEATURE_REAGREED", None,
                                                 "Feature reopened and re-agreed in this change.", "warn")]
        if findings:
            results.append(diff_outcome.result(path, findings))
    return results


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True, help="Git ref holding the earlier agreement")
    parser.add_argument("--json", action="store_true", help="Print findings as JSON")
    args = parser.parse_args(argv)
    try:
        results = git_results(Path.cwd(), args.base)
    except (subprocess.CalledProcessError, OSError) as exc:
        detail = os.fsdecode(exc.stderr).strip() if isinstance(exc, subprocess.CalledProcessError) else str(exc)
        print(f"feature_agreement.py: {detail}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(results))
    elif results:
        print(diff_outcome.format_human(results))
    return int(any(result["stats"]["errors"] for result in results))


if __name__ == "__main__":
    sys.exit(main())
