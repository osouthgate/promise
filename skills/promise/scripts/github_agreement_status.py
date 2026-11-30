#!/usr/bin/env python3
"""Refresh feature agreement statuses from a trusted default-branch job."""

from __future__ import annotations

import argparse
import json
import os
import posixpath
import re
import subprocess
import sys
from collections import defaultdict
from functools import cache
from pathlib import Path, PurePosixPath
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import diff_outcome
import feature_agreement as guard
import lint_outcome

CONTEXT = "promise/feature-agreement"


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


def reviewers(root: Path, base: str):
    policy = guard.committed_feature(root, base, guard.REVIEW_POLICY)
    return {name.casefold() for raw in (policy or "").splitlines()
            if (name := raw.partition("#")[0].strip())}


def identity(user):
    return {str(user.get("id", "")), str(user.get("login", "")).casefold()} - {""}


def approved_review(root: Path, event):
    repo, pr = event
    base, head = pr["base"]["sha"], pr["head"]["sha"]
    allowed = reviewers(root, base) - identity(pr["user"])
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
        if (user.get("type") == "User" and identity(user) & allowed
                and user["id"] != pr["user"]["id"]
                and not (identity(user) & identity(pr["user"]))
                and review.get("state") in {"APPROVED", "CHANGES_REQUESTED", "DISMISSED"}):
            latest[user["id"]] = review
    return any(review["state"] == "APPROVED" and review["commit_id"] == head
               and "Promise agreement" in (review.get("body") or "").splitlines()
               for review in latest.values())


def review_instructions(root, event):
    _, pr = event
    base, head = pr["base"]["sha"], pr["head"]["sha"]
    allowed = reviewers(root, base)
    if allowed and not (allowed - identity(pr["user"])):
        return ("The authorised reviewer is the PR author. Open the PR from the bot account "
                "so the authorised human can approve it.")
    return (f"An authorised human listed in the base branch's {guard.REVIEW_POLICY} must submit "
            f"an Approve review on {head} with a line reading Promise agreement.")


def committed_evidence_scopes(root, ref):
    """Discover manifest paths from commits without importing project code."""
    paths = {os.fsdecode(path) for path in
             guard.git(root, "ls-tree", "-rz", "--name-only", ref).stdout.split(b"\0") if path}
    for path in sorted(paths):
        manifest = PurePosixPath(path)
        if manifest.name != "map.json":
            continue
        text = guard.committed_feature(root, ref, path)
        if text is None:
            continue
        try:
            value = json.loads(text)
        except ValueError:
            continue
        if not isinstance(value, dict) or "scenarioEvidence" not in value:
            continue
        config = value["scenarioEvidence"]

        def within_repo(*parts):
            location = posixpath.normpath(posixpath.join(str(manifest.parent), *parts))
            if location == ".." or location.startswith(("../", "/")):
                raise ValueError(f"{path}: evidence paths must stay inside the repository")
            return location

        tree = PurePosixPath(within_repo(value.get("docRoot", "."), value["tree"]))
        ledger = within_repo(value.get("docRoot", "."), config["ledger"])
        wanted = set(config["subfeatures"])
        selected = {}
        for feature in sorted(paths):
            file = PurePosixPath(feature)
            if not file.is_relative_to(tree) or file.suffix != ".feature":
                continue
            parts = file.relative_to(tree).parts
            if len(parts) != 2:
                continue
            key = ".".join(re.sub(r"^\d+-", "", part) for part in (parts[0], file.stem))
            if key not in wanted:
                continue
            if key in selected:
                raise ValueError(f"{path}: duplicate evidence sub-feature {key}")
            selected[key] = feature
        if wanted != selected.keys() or not wanted:
            raise ValueError(f"{path}: evidence scope needs its committed sub-feature files")
        legacy_ids = [row["id"] for row in value.get("rows", [])
                      if isinstance(row, dict) and isinstance(row.get("id"), str)]
        yield path, (ledger, list(selected.values()), legacy_ids)


def evidence_results(root, event, approved):
    """Find typed ledger confirmations even when the wording files did not change."""
    _, pr = event
    head, base = pr["head"]["sha"], pr["base"]["sha"]
    fork = guard.merge_base(root, base, head)
    if not fork:
        raise ValueError("scenario evidence needs an unambiguous merge base")
    previous = dict(committed_evidence_scopes(root, fork))
    current = dict(committed_evidence_scopes(root, head))
    if not (previous or current):
        return []
    # This code comes from the protected verifier checkout, not the PR.
    scripts = Path(__file__).resolve().parents[1] / "templates" / "starter-map"
    sys.path.insert(0, str(scripts))
    try:
        from capability_baseline import committed_evidence, confirmation_changes, validate_proposal
    finally:
        sys.path.remove(str(scripts))
    results = []
    for manifest in sorted(previous.keys() | current.keys()):
        if manifest not in current:
            raise ValueError(f"{manifest}: existing scenario evidence scope cannot be removed")
        ledger, features, legacy_ids = current[manifest]
        if manifest in previous:
            prior_ledger, prior_features, prior_ids = previous[manifest]
            old_words, old_records = committed_evidence(root, fork, prior_features, prior_ledger,
                                                       legacy_ids=prior_ids)
        else:
            old_words, old_records = {}, {}
        new_words, new_records = committed_evidence(root, head, features, ledger, legacy_ids=legacy_ids)
        changes = confirmation_changes(old_records, new_records, old_words, new_words)
        if not changes:
            continue
        findings = []
        for key, difference in changes:
            try:
                validate_proposal(key, old_words.get(key), new_words.get(key),
                                  old_records.get(key, {}), new_records.get(key, {}))
            except ValueError as exc:
                findings.append(lint_outcome.finding("INVALID_EVIDENCE_CONFIRMATION", None,
                                                     f"{exc}\n{difference}", "error"))
                continue
            accepted = approved()
            findings.append(lint_outcome.finding(
                "EVIDENCE_WORDING_CONFIRMED" if accepted else "EVIDENCE_REVIEW_REQUIRED",
                None,
                f"{key}: wording confirmation changes the agreement. "
                f"{'Approved on this PR head.' if accepted else review_instructions(root, event)}\n{difference}",
                "warn" if accepted else "error",
            ))
        results.append(diff_outcome.result(ledger, findings))
    return results


def publish(repo: str, head: str, state: str, description: str):
    run = f"{os.environ['GITHUB_SERVER_URL']}/{repo}/actions/runs/{os.environ['GITHUB_RUN_ID']}"
    github_request(f"/repos/{repo}/statuses/{head}", {
        "context": CONTEXT, "state": state, "description": description, "target_url": run,
    })


def inspect_pr(root: Path, event):
    _, pr = event
    approved = cache(lambda: approved_review(root, event))
    findings = guard.git_results(root, pr["base"]["sha"], head=pr["head"]["sha"], review=approved,
                                 review_message=review_instructions(root, event))
    return findings + evidence_results(root, event, approved)


def refresh(root: Path, repo: str, branch: str):
    """Evaluate every open PR to the protected branch using live metadata."""
    if guard.committed_feature(root, "HEAD", guard.REVIEW_POLICY) is None:
        return 0
    # A single commit status can serve several PRs. Every open PR on that
    # head must pass. An event only wakes this job up, so dropped events and
    # fork events without an attached PR number use the same discovery path.
    by_head = defaultdict(list)
    query = urlencode({"state": "open", "base": branch})
    for pr in github_pages(f"/repos/{repo}/pulls?{query}"):
        validate_pr(repo, pr)
        by_head[pr["head"]["sha"]].append(pr)
    failed = False
    if by_head and guard.git(root, "rev-parse", "--is-shallow-repository").stdout.strip() == b"true":
        guard.git(root, "fetch", "--quiet", "--no-tags", "--unshallow", "origin", branch)
    for head, pull_requests in by_head.items():
        publish(repo, head, "pending", "Checking agreement and current review")
        verified = True
        for pr in pull_requests:
            number, base = pr["number"], pr["base"]["sha"]
            try:
                guard.git(root, "fetch", "--quiet", "--no-tags", "origin", f"refs/pull/{number}/head")
                findings = inspect_pr(root, (repo, pr))
                # Check that the head and base stayed current during evaluation,
                # including when the check found no agreements to review.
                live = github_get(f"/repos/{repo}/pulls/{number}")
                current = live.get("state") == "open" and live["head"]["sha"] == head and live["base"]["sha"] == base
                verified &= current and not any(result["stats"]["errors"] for result in findings)
                print(f"PR #{number} at {head}: {guard.format_results(findings) or 'No agreement changes.'}")
            except (subprocess.CalledProcessError, OSError, KeyError, TypeError, ValueError) as exc:
                verified = False
                print(f"PR #{number} at {head}: agreement verification failed ({type(exc).__name__}).", file=sys.stderr)
        if verified:
            publish(repo, head, "success", "Feature agreement verified")
        else:
            failed = True
            publish(repo, head, "failure", "Feature agreement or current review needs attention")
    return int(failed)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args(argv)
    required = ("GITHUB_REPOSITORY", "PROMISE_BASE_BRANCH", "GITHUB_API_URL",
                "PROMISE_REVIEW_TOKEN", "GITHUB_SERVER_URL", "GITHUB_RUN_ID")
    missing = [name for name in required if not os.environ.get(name)]
    if missing:
        parser.error(f"run this script in the trusted GitHub Actions job. Missing {', '.join(missing)}")
    return refresh(Path.cwd(), os.environ["GITHUB_REPOSITORY"], os.environ["PROMISE_BASE_BRANCH"])


if __name__ == "__main__":
    sys.exit(main())
