#!/usr/bin/env python3
"""Compare opted-in Gherkin agreements in an edit, git index or work tree."""

from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from urllib.request import Request, urlopen

import diff_outcome
import lint_outcome

STATUS = re.compile(r"# Status: (agreed|draft)")
SCENARIO = re.compile(r"(?:Scenario(?: Outline| Template)?|Example):")
RULE_ID = re.compile(r"@CAP-[A-Za-z0-9_-]+")
REOPEN = "Revert the change, or set # Status: draft in the same change and have a human re-agree it."


@dataclass
class Section:
    header: list[str]
    scenarios: list[list[str]]
    markers: list[tuple[int, str]]
    line: int = 1

    def fingerprint(self):
        return self.header, sorted(self.scenarios)

    def identity(self):
        tags = [tag[1:] for tag in self.header if RULE_ID.fullmatch(tag)]
        return tags[0] if len(tags) == 1 else None


@dataclass
class Feature:
    markers: list[tuple[int, str]]
    sections: list[Section]

    def per_rule(self):
        return any(section.markers for section in self.sections[1:])

    def fingerprint(self):
        return [section.fingerprint() for section in self.sections]

    def status(self):
        return self.markers[0][1] if len(self.markers) == 1 else None


def parse(text: str) -> Feature:
    """Keep tags, rule/scenario words and step data. Scenario order is presentation."""
    feature = Feature([], [])
    section = Section([], [], [])
    feature.sections.append(section)
    block = section.header
    rule_indent = 0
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
                margin = len(raw) - len(raw.lstrip())
                if section is not feature.sections[0] and not section.scenarios and margin > rule_indent:
                    section.markers.append((number, match[1]))
                elif margin == 0 or section is feature.sections[0]:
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
            section = Section([], [], [], number)
            feature.sections.append(section)
            block = section.header
            rule_indent = len(raw) - len(raw.lstrip())
        elif SCENARIO.match(line):
            block = []
            section.scenarios.append(block)
        block.extend(sorted(tags))
        tags.clear()
        block.append(line)
    block.extend(sorted(tags))
    return feature


def compare_file(old: Feature, new: Feature, removed: bool):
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
    if removed:
        message = "Agreed feature removed or renamed. Set # Status: draft at its original path before removing or renaming it."
    elif len(new.markers) != 1:
        message = f"Agreed feature must keep exactly one standalone status marker. {REOPEN}"
    else:
        message = f"Agreed feature wording or identity changed. {REOPEN}"
    line = new.markers[0][0] if new.markers else old.markers[0][0]
    return [lint_outcome.finding("FEATURE_CHANGED", line, message, "error")]


@dataclass
class Agreement:
    line: int
    status: str | None
    words: tuple | list


def agreements(feature: Feature, per_rule: bool):
    if not per_rule or (feature.markers and len(feature.sections) == 1):
        return {"Feature": Agreement(feature.markers[0][0], feature.status(), feature.fingerprint())} if feature.markers else {}
    rules = {}
    if not feature.sections:
        return rules
    shared = feature.sections[0].fingerprint()
    identities = Counter(section.identity() for section in feature.sections[1:])
    for section in feature.sections[1:]:
        status = section.markers[0][1] if len(section.markers) == 1 else feature.status()
        if not section.markers and not status:
            continue
        identity = section.identity()
        if not identity or identities[identity] != 1 or len(section.markers) > 1 or len(feature.markers) > 1:
            raise ValueError(f"line {section.line}: each opted-in Rule needs a unique @CAP- tag and one status")
        line = section.markers[0][0] if section.markers else section.line
        rules[identity] = Agreement(line, status, (shared, section.fingerprint()))
    return rules


def rule_findings(old_rules, new_rules):
    findings = []
    for identity, before in old_rules.items():
        after = new_rules.get(identity)
        if before.status == "agreed":
            if after and after.status == "draft":
                message = f"Rule {identity} reopened. A human re-agrees it.\n{wording_changes(before, after)}"
                findings.append(lint_outcome.finding("FEATURE_REOPENED", after.line, message, "warn"))
            elif not after or before.words != after.words:
                message = (f"Agreed Rule {identity} wording or identity changed. {REOPEN}" if after else
                           f"Agreed Rule {identity} removed, renamed or lost its marker. {REOPEN}")
                findings.append(lint_outcome.finding("FEATURE_CHANGED", after.line if after else before.line,
                                                    message, "error"))
        elif before.status == "draft" and after and after.status == "agreed" and before.words != after.words:
            findings.append(lint_outcome.finding("FEATURE_CHANGED", after.line,
                                                f"Re-agreement of Rule {identity} must keep the reviewed draft wording.",
                                                "error"))
    return findings


def compare(before: str | None, after: str | None):
    old, new = parsed(before), parsed(after)
    if not (old.per_rule() or new.per_rule()):
        return compare_file(old, new, after is None)
    try:
        return rule_findings(agreements(old, True), agreements(new, True))
    except ValueError as exc:
        return [lint_outcome.finding("FEATURE_CHANGED", None, str(exc), "error")]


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


def merge_base(root: Path, base: str, tip: str):
    bases = git(root, "merge-base", "--all", base, tip, check=False).stdout.decode().split()
    return bases[0] if len(bases) == 1 else None


def review_history(root: Path, base: str, tip: str):
    """Return a single first-parent sequence from divergence to the PR head."""
    if merge_base(root, base, tip) is None:
        return []
    commits = git(root, "rev-list", "--first-parent", "--reverse", f"{base}..{tip}").stdout.decode().split()
    if commits:
        parents = git(root, "show", "-s", "--format=%P", commits[0]).stdout.decode().split()
        if parents and git(root, "merge-base", "--is-ancestor", parents[0], base, check=False).returncode == 0:
            return [parents[0], *commits]
    return []


def parsed(text: str | None):
    return parse(text) if text is not None else Feature([], [])


def reviewed_versions(root: Path, path: str, history: list[str], per_rule: bool):
    """Find marker-only agreements reached through a valid draft transition."""
    if not history:
        return {}
    previous = agreements(parsed(committed_feature(root, history[0], path)), per_rule)
    accepted = {}
    invalid = set()
    for commit in history[1:]:
        text = committed_feature(root, commit, path)
        current = agreements(parsed(text), per_rule)
        for identity, prior in previous.items():
            candidate = current.get(identity)
            if prior.status == "agreed" and (not candidate or
                    (candidate.status == "agreed" and candidate.words != prior.words)):
                invalid.add(identity)
        for identity, candidate in current.items():
            prior = previous.get(identity)
            if (prior and prior.status == "draft" and candidate.status == "agreed"
                    and prior.words == candidate.words):
                accepted[identity] = candidate.words
            elif candidate.status != "agreed" or accepted.get(identity) != candidate.words:
                accepted.pop(identity, None)
        for identity in previous.keys() - current.keys():
            accepted.pop(identity, None)
        previous = current
    return {identity: words for identity, words in accepted.items() if identity not in invalid}


def wording_changes(before: Agreement | None, after: Agreement):
    def lines(value):
        if isinstance(value, str):
            yield value
        else:
            for item in value:
                yield from lines(item)

    return "\n".join(difflib.unified_diff(
        list(lines(before.words)) if before else [], list(lines(after.words)),
        fromfile="before", tofile="after", lineterm="",
    )) or "(wording unchanged)"


def github_pr():
    """Read the Actions event supplied by GitHub."""
    if os.environ.get("GITHUB_EVENT_NAME") not in {"pull_request", "pull_request_review", "pull_request_target"}:
        raise ValueError("the GitHub agreement check requires a pull request event")
    with open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8") as event:
        pr = json.load(event)["pull_request"]
    return validate_pr(os.environ["GITHUB_REPOSITORY"], pr)


def validate_pr(repo, pr):
    head, base = pr["head"]["sha"], pr["base"]["sha"]
    if (not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo)
            or pr["base"]["repo"]["full_name"].casefold() != repo.casefold()
            or not all(re.fullmatch(r"[0-9a-f]{40}", sha) for sha in (head, base))
            or type(pr["number"]) is not int):
        raise ValueError("invalid GitHub pull request identity")
    return repo, pr


def github_request(path: str, payload=None):
    request = Request(os.environ["GITHUB_API_URL"].rstrip("/") + path, headers={
        "Authorization": f"Bearer {os.environ['PROMISE_REVIEW_TOKEN']}",
        "Accept": "application/vnd.github+json",
        "Content-Type": "application/json",
    }, data=json.dumps(payload).encode() if payload is not None else None)
    with urlopen(request, timeout=15) as response:
        return json.load(response)


def github_get(path: str):
    return github_request(path)


def github_pages(path: str):
    separator = "&" if "?" in path else "?"
    page = 1
    while True:
        entries = github_get(f"{path}{separator}per_page=100&page={page}")
        yield from entries
        if len(entries) < 100:
            break
        page += 1


def approved_review(root: Path, event):
    repo, pr = event
    base, head = pr["base"]["sha"], pr["head"]["sha"]
    policy = committed_feature(root, base, ".promise-reviewers")
    allowed = {int(line) for raw in (policy or "").splitlines()
               if re.fullmatch(r"[0-9]+", line := raw.partition("#")[0].strip())}
    allowed.discard(pr["user"]["id"])
    if not allowed:
        return False
    path = f"/repos/{repo}/pulls/{pr['number']}"
    live = github_get(path)
    if (live["head"]["sha"] != head or live["base"]["sha"] != base
            or live["user"]["id"] != pr["user"]["id"]):
        return False
    latest = {}
    for review in github_pages(f"{path}/reviews"):
        user = review.get("user") or {}
        if (user.get("type") == "User" and user.get("id") in allowed
                and review.get("state") in {"APPROVED", "CHANGES_REQUESTED", "DISMISSED"}):
            latest[user["id"]] = review
    return any(review["state"] == "APPROVED" and review["commit_id"] == head
               and "Promise agreement" in (review.get("body") or "").splitlines()
               for review in latest.values())


def git_results(cwd: Path, base: str | None = None, event=None, head_only: bool = False):
    staged = base is None
    root = Path(os.fsdecode(git(cwd, "rev-parse", "--show-toplevel").stdout.rstrip(b"\n")))
    tip = event[1]["head"]["sha"] if event else "HEAD"
    baseline = base or "HEAD"
    if base:
        if event:
            event_base = event[1]["base"]["sha"]
            fork = merge_base(root, event_base, tip)
            if head_only:
                if fork is None:
                    raise ValueError("the GitHub agreement check needs full pull request history")
                baseline = fork
            else:
                parents = git(root, "show", "-s", "--format=%P", "HEAD").stdout.decode().split()
                if parents == [event_base, tip]:
                    baseline = event_base
                elif git(root, "rev-parse", "HEAD").stdout.decode().strip() == tip:
                    if fork is None:
                        raise ValueError("the GitHub agreement check needs full pull request history")
                    baseline = fork
                else:
                    shallow = git(root, "rev-parse", "--is-shallow-repository").stdout.strip() == b"true"
                    if shallow and git(root, "diff", "--quiet", event_base, "HEAD",
                                       "--", "*.feature", check=False).returncode == 0:
                        return []
                    raise ValueError("checked out HEAD does not match the GitHub pull request")
        else:
            fork = merge_base(root, base, tip)
            if fork is None:
                shell_diff = git(root, "diff", "--name-only", "-z", base, "--", "*.feature").stdout
                if shell_diff:
                    raise ValueError("feature agreements need an unambiguous merge base; fetch full history")
                return []
            current = git(root, "show", "-s", "--format=%P", "HEAD").stdout.decode().split()
            if len(current) == 2 and current[0] == fork:
                tip = current[1]  # Local test merge, base side is already in HEAD.
            baseline = fork
    # Disable rename detection so a disappeared source keeps its original identity.
    args = ["--cached"] if staged else [baseline]
    if event:
        args.append(tip if head_only else "HEAD")
    changed = git(root, "diff", "--name-only", "--no-renames", "-z", *args, "--", "*.feature")
    results = []
    history = None
    approval = None
    for raw_path in changed.stdout.split(b"\0"):
        if not raw_path:
            continue
        path = os.fsdecode(raw_path)
        before = committed_feature(root, baseline, path)
        if staged:
            entry = git(root, "ls-files", "--stage", "--", f":(literal){path}").stdout
            after = blob(root, f":{path}") if entry.startswith((b"100644 ", b"100755 ")) else None
        elif head_only:
            after = committed_feature(root, tip, path)
        elif event:
            after = committed_feature(root, "HEAD", path)
        else:
            target = root / path
            after = (target.read_text(encoding="utf-8", errors="replace")
                     if not target.is_symlink() and target.is_file() else None)
        findings = compare(before, after)
        old, new = parsed(before), parsed(after)
        per_rule = old.per_rule() or new.per_rule()
        if not staged and (old.markers or new.markers or per_rule):
            if history is None:
                history = review_history(root, event[1]["base"]["sha"] if event else base, tip)
            try:
                old_items, new_items = agreements(old, per_rule), agreements(new, per_rule)
                reviewed = reviewed_versions(root, path, history, per_rule)
                head_items = (agreements(parsed(committed_feature(root, tip, path)), per_rule)
                              if event and not head_only else new_items)
            except ValueError as exc:
                findings.append(lint_outcome.finding("FEATURE_CHANGED", None, str(exc), "error"))
            else:
                checked_old = old_items.copy()
                for identity, candidate in new_items.items():
                    prior = old_items.get(identity)
                    if candidate.status != "agreed":
                        continue
                    via_draft = reviewed.get(identity) == candidate.words
                    if via_draft and prior and prior.words != candidate.words:
                        checked_old[identity] = candidate
                    accepted = via_draft or not prior or prior.status != "agreed"
                    if not accepted:
                        continue
                    if per_rule and not via_draft:
                        findings.append(lint_outcome.finding(
                            "FEATURE_DRAFT_REQUIRED", candidate.line,
                            f"Rule {identity} needs a draft commit followed by a marker-only agreement.", "error",
                        ))
                    head_item = head_items.get(identity)
                    if event and (not head_item or head_item.status != "agreed" or head_item.words != candidate.words):
                        findings.append(lint_outcome.finding(
                            "FEATURE_REVIEW_REQUIRED", candidate.line,
                            f"{identity} differs from the agreement on GitHub PR head {tip}. "
                            "Update the PR and review the resulting head.", "error",
                        ))
                        continue
                    if event and approval is None:
                        try:
                            approval = approved_review(root, event)
                        except (OSError, KeyError, TypeError, ValueError):
                            approval = False
                    if event and not approval:
                        message = (f"{identity} needs a distinct authorised GitHub review for "
                                   f"{tip}. A reviewer listed in the base branch's .promise-reviewers must "
                                   "submit an Approve review with a line reading Promise agreement.\n"
                                   f"{wording_changes(prior, candidate)}")
                        findings.append(lint_outcome.finding("FEATURE_REVIEW_REQUIRED", candidate.line, message, "error"))
                    elif via_draft:
                        message = f"{identity} re-agreed in this change.\n{wording_changes(prior, candidate)}"
                        findings.append(lint_outcome.finding("FEATURE_REAGREED", candidate.line, message, "warn"))
                if checked_old != old_items:
                    if per_rule:
                        valid = rule_findings(checked_old, new_items)
                    else:
                        valid = []
                    findings = [finding for finding in findings if finding["rule"] != "FEATURE_CHANGED"] + valid
        if findings:
            results.append(diff_outcome.result(path, findings))
    return results


def format_results(results):
    def safe_path(path):
        return json.dumps(path) if path.startswith("::") or "\n" in path or "\r" in path else path

    return diff_outcome.format_human([
        dict(result, path=safe_path(result["path"])) for result in results
    ])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True, help="Git ref holding the earlier agreement")
    parser.add_argument("--json", action="store_true", help="Print findings as JSON")
    parser.add_argument("--github-review", action="store_true", help="Require a trusted GitHub review for acceptance")
    parser.add_argument("--head-only", action="store_true", help="Inspect the GitHub PR head as data")
    args = parser.parse_args(argv)
    if args.head_only and not args.github_review:
        parser.error("--head-only needs --github-review")
    try:
        event = github_pr() if args.github_review else None
        results = git_results(Path.cwd(), args.base, event, args.head_only)
    except (subprocess.CalledProcessError, OSError, ValueError, KeyError, TypeError) as exc:
        detail = os.fsdecode(exc.stderr).strip() if isinstance(exc, subprocess.CalledProcessError) else str(exc)
        print(f"feature_agreement.py: {detail}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(results))
    elif results:
        print(format_results(results))
    return int(any(result["stats"]["errors"] for result in results))


if __name__ == "__main__":
    sys.exit(main())
