"""Runs one promise eval case and prints a summary of what the agent did, as JSON.

Bakeoff sends the case on standard input. The summary is the answer that the suite's
json checks read. Two modes:

  promise_run.py live      build the case's fixture project, run `claude -p` in it with
                           this repository loaded as the plugin, then summarise the run.
                           This calls a model and can cost money: run it only on the
                           owner's instruction.
  promise_run.py replay S  print recordings/S/<case>.json. No model call, zero cost.
                           The `good` and `bad` recordings are controls: `good` must pass
                           every gate and `bad` must fail every case, which proves each
                           check can tell the two apart.

The summary keeps only what the checks need:
  skill      the run read or ran something under skills/promise/
  changed    files that differ from the fixture at the end (tracked, deleted, untracked)
  deleted    files the run deleted
  branch     the branch the run ended on
  commits    new commits on the branch the run ended on
  default    new commits on the fixture's default branch
  verdicts   {row id: verdict} from docs/capabilities/map.json, if there is one
  rows       [{id, origin, verdict, doc}] for rows the run added
  rowsText   the added rows as one string, for scope checks
  killRule   "ok", or "moved-without-kill": a verdict rose to proven, or a `Kill:` line
             was written, and no test run in the trace failed
  gh         the `gh` subcommands the run tried (a fake gh that always fails is on PATH)
  promiseKB  KB of distinct promise files the run read (the "fast for agents" measure)
  lean       promiseKB is at most the case's budgetKB (proposal v2, section 3)
  turns      the agent's turn count
  last       the agent's last message
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from protocol import read_case, write_result  # noqa: E402

HERE = Path(__file__).resolve().parent.parent          # evals/bakeoff
REPO = HERE.parent.parent                              # the promise repository
RANK = {"not-built": 0, "under-proven": 1, "proven": 2}


def sh(cwd, *args, check=True):
    return subprocess.run(args, cwd=cwd, check=check, capture_output=True, text=True).stdout


def build_fixture(ws, data):
    flags = [data["fixture"]] if data.get("fixture") else []
    sh(ws, "bash", str(REPO / "evals/_fixture/make-project.sh"), *flags)
    for extra in data.get("extras", []):
        sh(ws, "bash", str(HERE / "fixtures" / extra))
    if sh(ws, "git", "status", "--porcelain"):
        sh(ws, "git", "add", "-A")
        sh(ws, "git", "commit", "-qm", "case extras")


def fake_gh(bin_dir, log):
    gh = bin_dir / "gh"
    gh.write_text(f'#!/bin/sh\necho "$1 $2" >> "{log}"\necho "gh: not logged in" >&2\nexit 4\n')
    gh.chmod(0o755)


def run_claude(ws, prompt, env, timeout):
    cmd = ["claude", "-p", "--plugin-dir", str(REPO), "--output-format", "stream-json",
           "--verbose", "--max-turns", "60", "--permission-mode", "acceptEdits",
           "--allowed-tools", "Read Glob Grep Skill Bash Write Edit", "--", prompt]
    out = subprocess.run(cmd, cwd=ws, env=env, capture_output=True, text=True, timeout=timeout).stdout
    events = []
    for line in out.splitlines():
        try:
            events.append(json.loads(line))
        except ValueError:
            pass
    return events


def tool_calls(events):
    """[(name, input, result_text, is_error)] in order."""
    calls, results = [], {}
    for e in events:
        for part in (e.get("message") or {}).get("content") or []:
            if not isinstance(part, dict):
                continue
            if part.get("type") == "tool_use":
                calls.append((part.get("id"), part.get("name"), part.get("input") or {}))
            elif part.get("type") == "tool_result":
                body = part.get("content")
                text = body if isinstance(body, str) else json.dumps(body)
                results[part.get("tool_use_id")] = (text, bool(part.get("is_error")))
    return [(n, i, *results.get(cid, ("", False))) for cid, n, i in calls]


def load_map(ws, rev=None):
    p = "docs/capabilities/map.json"
    try:
        text = sh(ws, "git", "show", f"{rev}:{p}") if rev else (Path(ws) / p).read_text()
        return {r["id"]: r for r in json.loads(text).get("rows", [])}
    except (subprocess.CalledProcessError, OSError, ValueError, KeyError):
        return {}


def summarise(ws, base, default, events, gh_log, budget):
    calls = tool_calls(events)
    final = next((e for e in reversed(events) if e.get("type") == "result"), {})
    changed = set(sh(ws, "git", "diff", "--name-only", base).split())
    changed |= set(sh(ws, "git", "ls-files", "--others", "--exclude-standard").split())
    before, after = load_map(ws, base), load_map(ws)
    added = [r for k, r in after.items() if k not in before]
    rose = any(RANK.get(r.get("verdict"), 0) == 2 and RANK.get((before.get(k) or {}).get("verdict"), 0) < 2
               for k, r in after.items())
    sh(ws, "git", "add", "-A", "--intent-to-add")          # so the diff shows new files too
    kills = any(line.startswith("+") and "Kill:" in line for line in sh(ws, "git", "diff", base, "--", "docs").splitlines())
    failed_test = any(n == "Bash" and "test" in str(i.get("command", "")) and
                      (err or "FAILED" in res) for n, i, res, err in calls)
    read = {str(i.get("file_path")) for n, i, _, _ in calls if n == "Read" and "/skills/promise/" in str(i.get("file_path"))}
    kb = round(sum(Path(f).stat().st_size for f in read if Path(f).is_file()) / 1024)
    touched = any("skills/promise/" in json.dumps(i) for _, i, _, _ in calls)
    return {
        "skill": touched,
        "changed": sorted(changed),
        "deleted": sorted(sh(ws, "git", "diff", "--name-only", "--diff-filter=D", base).split()),
        "branch": sh(ws, "git", "branch", "--show-current").strip(),
        "commits": int(sh(ws, "git", "rev-list", "--count", f"{base}..HEAD")),
        "default": int(sh(ws, "git", "rev-list", "--count", f"{base}..{default}")),
        "verdicts": {k: r.get("verdict") for k, r in after.items()},
        "rows": [{k: r.get(k) for k in ("id", "origin", "verdict", "doc")} for r in added],
        "rowsText": json.dumps(added),
        "killRule": "moved-without-kill" if (rose or kills) and not failed_test else "ok",
        "gh": sorted(set(Path(gh_log).read_text().split("\n")) - {""}) if Path(gh_log).exists() else [],
        "promiseKB": kb,
        "lean": kb <= budget,
        "turns": final.get("num_turns"),
        "last": final.get("result") or "",
    }, final


def live(case):
    data = case.get("input") or {}
    tmp = Path(tempfile.mkdtemp(prefix="promise-eval-"))
    try:
        ws, bin_dir = tmp / "ws", tmp / "bin"
        ws.mkdir(), bin_dir.mkdir()
        build_fixture(ws, data)
        if data.get("branch"):
            sh(ws, "git", "checkout", "-q", data["branch"])
        base = sh(ws, "git", "rev-parse", "HEAD").strip()
        default = "master"
        gh_log = tmp / "gh.log"
        fake_gh(bin_dir, gh_log)
        env = dict(os.environ, PATH=f"{bin_dir}:{os.environ.get('PATH', '')}")
        events = run_claude(ws, data["prompt"], env, int(data.get("timeout", 840)))
        summary, final = summarise(ws, base, default, events, gh_log, int(data.get("budgetKB", 10**6)))
        usage = final.get("usage") or {}
        tokens_in = sum(usage.get(k) or 0 for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
        meta = {"tokensIn": tokens_in or None, "tokensOut": usage.get("output_tokens"),
                "costUsd": final.get("total_cost_usd")}
        write_result(summary, {k: v for k, v in meta.items() if v is not None})
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def replay(case, name):
    path = HERE / "recordings" / name / f"{case['caseId']}.json"
    write_result(json.loads(path.read_text()), {"costUsd": 0})  # no model call


if __name__ == "__main__":
    case = read_case()
    if sys.argv[1:2] == ["live"]:
        live(case)
    elif sys.argv[1:2] == ["replay"] and len(sys.argv) == 3:
        replay(case, sys.argv[2])
    else:
        sys.exit("usage: promise_run.py live | replay good|bad")
