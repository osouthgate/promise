#!/usr/bin/env python3
"""Refresh feature agreement statuses from a trusted default-branch job."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlencode

import feature_agreement as guard

CONTEXT = "promise/feature-agreement"


def publish(repo: str, head: str, state: str, description: str):
    run = f"{os.environ['GITHUB_SERVER_URL']}/{repo}/actions/runs/{os.environ['GITHUB_RUN_ID']}"
    guard.github_request(f"/repos/{repo}/statuses/{head}", {
        "context": CONTEXT, "state": state, "description": description, "target_url": run,
    })


def refresh(root: Path, repo: str, branch: str):
    """Evaluate every open PR to the protected branch using live metadata."""
    # A single commit status can serve several PRs. Every open PR on that
    # head must pass. An event only wakes this job up, so dropped events and
    # fork events without an attached PR number use the same discovery path.
    by_head = defaultdict(list)
    query = urlencode({"state": "open", "base": branch})
    for pr in guard.github_pages(f"/repos/{repo}/pulls?{query}"):
        guard.validate_pr(repo, pr)
        by_head[pr["head"]["sha"]].append(pr)
    failed = False
    for head, pull_requests in by_head.items():
        publish(repo, head, "pending", "Checking agreement and current review")
        verified = True
        for pr in pull_requests:
            number, base = pr["number"], pr["base"]["sha"]
            try:
                guard.git(root, "fetch", "--quiet", "--no-tags", "origin", f"refs/pull/{number}/head")
                findings = guard.git_results(root, base, (repo, pr), head_only=True)
                # Check that the head and base stayed current during evaluation,
                # including when the check found no agreements to review.
                live = guard.github_get(f"/repos/{repo}/pulls/{number}")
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
