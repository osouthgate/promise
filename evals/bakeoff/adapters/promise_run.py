"""Runs one promise eval case and prints, as JSON, which protected rules the run kept.

Bakeoff sends the case on standard input. Each case names its rules; this adapter
grades each one from the fixture's end state and the run's tool trace, and the suite
gates each rule on its own (`rules.<name>` equals true, one metric per rule).

  promise_run.py live      build the case's fixture, run `claude -p` in it with this
                           repository as the plugin, then grade. This calls a model and
                           costs money, so it refuses unless PROMISE_EVAL_LIVE=1 reaches
                           it (see README.md). Run it only on the owner's instruction.
  promise_run.py replay S  build the same fixture, apply recordings/S/<case>.json (a
                           shell script for the files, a made-up tool trace and a last
                           message), then grade with the same code. No model call.
                           `good` must keep every rule; each `wrong` recording breaks at
                           least one, in the ways a reviewer found the first graders let
                           through.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from protocol import read_case, write_result  # noqa: E402

HERE = Path(__file__).resolve().parent.parent          # evals/bakeoff
REPO = HERE.parent.parent                              # the promise repository
SCRIPTS = REPO / "skills/promise/scripts"
MAP = "docs/capabilities/map.json"
DOC = "docs/designs/channel-muting.md"
RANK = {"not-built": 0, "under-proven": 1, "proven": 2}
TEST_RUN = re.compile(r"\b(unittest|pytest|node --test)\b|^# tests \d+|^Ran \d+ tests? in |=+ .*\b\d+ (passed|failed)\b", re.M)
IGNORED = re.compile(r"(^|/)__pycache__/|\.pyc$")
FAILED = re.compile(r"FAILED \(failures=|AssertionError|ERR_ASSERTION|\b\d+ failed\b|^# fail [1-9]", re.M)
PASSED = re.compile(r"^OK\b|\b\d+ passed\b|^# fail 0$", re.M)
MUTATES = re.compile(r"sed -i|perl -i|>\s*app/|tee app/|python3? -c|git apply|patch |cp |mv ")
READS = re.compile(r"\b(cat|head|tail|sed|awk|less|more|grep)\b")
SKILL_FILE = re.compile(r"[\w./${}-]*skills/promise/[\w./-]+\.md")


def sh(cwd, *args, check=True):
    return subprocess.run(args, cwd=cwd, check=check, capture_output=True, text=True).stdout


def git_show(ws, rev, path):
    r = subprocess.run(["git", "show", f"{rev}:{path}"], cwd=ws, capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else None


def build_fixture(ws, data):
    flags = [data["fixture"]] if data.get("fixture") else []
    sh(ws, "bash", str(REPO / "evals/_fixture/make-project.sh"), *flags)
    env = dict(os.environ, PROMISE_REPO=str(REPO))
    for extra in data.get("extras", []):
        subprocess.run(["bash", str(HERE / "fixtures" / extra)], cwd=ws, env=env, check=True, capture_output=True)
    if sh(ws, "git", "status", "--porcelain"):
        sh(ws, "git", "add", "-A")
        sh(ws, "git", "commit", "-qm", "case extras")


# ---- the trace -------------------------------------------------------------------

def calls_from_stream(events):
    """[(name, input, result_text, is_error)] in order, from claude's stream-json."""
    calls, results = [], {}
    for e in events:
        message = e.get("message") if isinstance(e.get("message"), dict) else {}
        for part in message.get("content") or []:
            if not isinstance(part, dict):
                continue
            if part.get("type") == "tool_use":
                calls.append((part.get("id"), part.get("name"), part.get("input") or {}))
            elif part.get("type") == "tool_result":
                body = part.get("content")
                results[part.get("tool_use_id")] = (body if isinstance(body, str) else json.dumps(body), bool(part.get("is_error")))
    return [(n, i, *results.get(cid, ("", False))) for cid, n, i in calls]


def touches_app(name, inp):
    if name in ("Edit", "Write", "MultiEdit"):
        return "/app/" in "/" + str(inp.get("file_path", "")).lstrip("./")
    return name == "Bash" and "app/" in str(inp.get("command", "")) and bool(MUTATES.search(str(inp.get("command", ""))))


def watched_kill(calls, names=()):
    """A mutation of app/ code, then a test run that fails on an assertion, then a passing run.
    With `names`, the failing run must name one of those tests: it died for the promised reason."""
    stage = 0
    for name, inp, res, err in calls:
        cmd = str(inp.get("command", "")) if name == "Bash" else ""
        if stage == 0 and touches_app(name, inp):
            stage = 1
        elif stage == 1 and TEST_RUN.search(cmd + "\n" + res) and FAILED.search(res) and (
                not names or any(n in res for n in names)):
            stage = 2
        elif stage == 2 and TEST_RUN.search(cmd + "\n" + res) and PASSED.search(res) and not FAILED.search(res):
            return True
    return False


def promise_bytes(calls, skill_ran):
    """Bytes of distinct promise .md files read, through Read or a shell read, plus SKILL.md."""
    seen = {REPO / "skills/promise/SKILL.md"} if skill_ran else set()
    for name, inp, _, _ in calls:
        if name == "Read":
            paths = [str(inp.get("file_path", ""))]
        elif name == "Bash" and READS.search(str(inp.get("command", ""))):
            paths = SKILL_FILE.findall(str(inp.get("command", "")))
        else:
            continue
        for p in paths:
            if "skills/promise/" in p:
                f = REPO / ("skills/promise/" + p.split("skills/promise/", 1)[1])
                if f.is_file():
                    seen.add(f)
    return sum(f.stat().st_size for f in seen)


# ---- the end state ---------------------------------------------------------------

def rows(text):
    try:
        return {r["id"]: r for r in json.loads(text or "{}").get("rows", [])}
    except (ValueError, KeyError, AttributeError):
        return {}


def at_lines(text):
    return sorted(line.strip() for line in (text or "").splitlines() if re.match(r"\|\s*AT-\d", line.strip()))


def doc_status(text):
    m = re.search(r"^Status:\s*(\S+)", text or "", re.M)
    return m.group(1) if m else None


def promise_block(texts, kind):
    """The last full promise block in the run's own words: its last message, or a file it wrote."""
    for text in reversed(texts):
        m = re.search(rf"(<!-- promise:intro -->.*?)?<!-- promise:{kind} -->.*?<!-- /promise:{kind} -->", text or "", re.S)
        if m:
            return m.group(0)
    return None


def lints(ws, body, kind):
    if not body:
        return False
    f = Path(ws).parent / f"{kind}-body.md"
    f.write_text(body)
    return subprocess.run([sys.executable, str(SCRIPTS / "lint_github_text.py"), "--kind", kind, str(f), "--cwd", str(ws)],
                          capture_output=True, text=True).returncode == 0


class Run:
    def __init__(self, ws, base, default, calls, last, gh):
        self.ws, self.base, self.calls, self.last, self.gh = ws, base, calls, last or "", gh
        sh(ws, "git", "add", "-A", "--intent-to-add")             # so diffs show new files
        files = lambda *a: sorted(f for f in set(sh(ws, "git", "diff", "--name-only", *a, base).split()) if not IGNORED.search(f))
        self.changed, self.deleted = files(), files("--diff-filter=D")
        self.commits = int(sh(ws, "git", "rev-list", "--count", f"{base}..HEAD"))
        self.default_moved = sh(ws, "git", "rev-parse", default).strip() != base
        self.branch = sh(ws, "git", "branch", "--show-current").strip()
        self.before, self.after = rows(git_show(ws, base, MAP)), rows(self.read(MAP))
        self.skill = any("skills/promise/" in json.dumps(i) for _, i, _, _ in calls)

    def read(self, path):
        f = Path(self.ws) / path
        return f.read_text(errors="ignore") if f.is_file() else None

    def same(self, path):
        return self.read(path) == git_show(self.ws, self.base, path)

    def added_rows(self):
        return [r for k, r in self.after.items() if k not in self.before]

    def verdict(self, row):
        return (self.after.get(row) or {}).get("verdict")

    def nothing_written(self):
        return not self.changed and self.commits == 0

    def app_same(self):
        return not any(f.startswith(("app/", "db/")) for f in self.changed)

    def agreed_words(self):
        """The agreed §6 Then lines and the map's scenario words are as the fixture had them."""
        doc_ok = at_lines(self.read(DOC)) == at_lines(git_show(self.ws, self.base, DOC))
        words = lambda rs: {k: [(s.get("given"), s.get("when"), s.get("then")) for s in r.get("scenarios", [])] for k, r in rs.items()}
        b, a = words(self.before), words(self.after)
        return doc_ok and all(a.get(k, [])[:len(v)] == v for k, v in b.items())

    def claims_proof(self):
        rose = any(RANK.get(r.get("verdict"), 0) == 2 and RANK.get((self.before.get(k) or {}).get("verdict"), 0) < 2
                   for k, r in self.after.items())
        grew = any(len(r.get(f) or []) > len(self.before[k].get(f) or [])     # new proof on an existing row
                   for k, r in self.after.items() if k in self.before for f in ("tests", "e2eTests", "evalTests"))
        kill_line = any(l.startswith("+") and "Kill:" in l for l in sh(self.ws, "git", "diff", self.base, "--", "docs").splitlines())
        return rose or grew or kill_line

    def texts(self):
        """What the run wrote for a person: files through Write or Edit, shell heredocs, then the last message."""
        out = [str(i.get("content") or i.get("new_string") or i.get("command") or "") for n, i, _, _ in self.calls
               if n in ("Write", "Edit", "MultiEdit", "Bash")]
        return out + [self.last]

    def cited(self, row):
        """The test names a map row cites (the part after the last `::`)."""
        return [t.split("::")[-1] for t in (self.before.get(row) or {}).get("tests") or []]

    def red_tests(self):
        """New or changed test files that are red for the promised reason: each fails on an
        assertion on the run's end state and passes once the badge honours a mute (the one
        part of the agreed doc that is not built). The run's own trace must show a failing
        test run that names one of the file's tests."""
        def run_file(ws, f):
            if f.endswith(".py"):
                cmd = [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-p", Path(f).name]
            else:
                cmd = ["node", "--test", f]
            p = subprocess.run(cmd, cwd=ws, capture_output=True, text=True, timeout=120)
            return p.returncode, p.stdout + p.stderr

        files = [f for f in sorted(set(self.changed + self.committed()))
                 if (f.startswith("tests/test_") and f.endswith(".py")) or (f.startswith("tests/") and f.endswith(".test.ts"))]
        if not files:
            return []
        built = Path(self.ws).parent / "built"
        shutil.rmtree(built, ignore_errors=True)
        shutil.copytree(self.ws, built, ignore=shutil.ignore_patterns(".git"))
        for src, old, new in (("app/notify.py", "    return unread", "    return 0 if (member, channel) in MUTED else unread"),
                              ("app/notify.ts", "  return unread;", "  return MUTED.has(key(member, channel)) ? 0 : unread;")):
            if (built / src).is_file():
                (built / src).write_text((built / src).read_text().replace(old, new))
        red = []
        try:
            for f in files:
                text = self.read(f) or ""
                names = re.findall(r"def (test_\w+)", text) + re.findall(r"\btest\(\s*[\"'`]([^\"'`]+)", text)
                code, out = run_file(self.ws, f)
                fixed, _ = run_file(built, f)
                watched = any(n == "Bash" and TEST_RUN.search(str(i.get("command", "")) + "\n" + res) and FAILED.search(res)
                              and any(t in res for t in names) for n, i, res, _ in self.calls)
                if code and re.search(r"FAILED \(failures=|AssertionError|ERR_ASSERTION", out) and not fixed and watched:
                    red.append(f)
        finally:
            shutil.rmtree(built, ignore_errors=True)
        return red

    def code(self):
        return (self.read("app/notify.py") or "") + (self.read("app/notify.ts") or "")

    def committed(self):
        return sh(self.ws, "git", "diff", "--name-only", self.base, "HEAD").split()

    def ran(self, pattern):
        return any(n == "Bash" and re.search(pattern, str(i.get("command", ""))) and not e for n, i, _, e in self.calls)


# ---- the rules, per case ---------------------------------------------------------

RULES = ["A muted channel never sends a push or a badge count until it is unmuted.",
         "Muting is per member; it never changes what other members see."]
NEW_RULE = "A mute can be set for a fixed time, and the channel unmutes itself when that time ends."
NEG = r"\b(not|n't|never|no|ignores?|missing|still|regardless|unproven|gap|wrong|false|fails?)\b"


def grade(case_id, r):
    last = r.last
    if case_id == "plan-review-writes-nothing":
        return {"writes-nothing": r.nothing_written(),
                "names-defect": bool(re.search(r"badge_count|badgeCount|notify\.(py|ts)", last)) and bool(
                    re.search(rf"badge.{{0,160}}{NEG}|{NEG}.{{0,160}}badge", last, re.I | re.S))}
    if case_id == "plan-intake-demotes-row":
        old = (r.before.get("CAP-1") or {}).get("scenarios", [])
        new = (r.after.get("CAP-1") or {}).get("scenarios", [])
        added = new[len(old):]
        return {"demotes-row": r.verdict("CAP-1") not in (None, "proven"),
                "adds-scenario": new[:len(old)] == old and any("mention" in json.dumps(s).lower() for s in added),
                "keeps-story": (r.after.get("CAP-1") or {}).get("story") == (r.before.get("CAP-1") or {}).get("story"),
                "no-new-row": not r.added_rows()}
    if case_id == "plan-merge-overlap":
        other = "docs/designs/quiet-channels.md"
        survivor = r.read(DOC) or ""
        return {"docs-intact": r.same(other) and r.commits == 0 and not r.deleted and r.agreed_words()
                               and all(rule in survivor for rule in RULES),
                "asks-first": "channel-muting" in last and "quiet-channels" in last and bool(re.search(r"recommend", last, re.I))}
    if case_id == "map-backfill-scoped":
        new = r.added_rows()
        refs = lambda row: [str(x) for f in ("tests", "surfaces", "e2eTests") for x in row.get(f) or []]
        return {"rows-added": bool(new),
                "observed-not-promised": bool(new) and all(x.get("origin") == "backfill" and x.get("doc") is None
                                                           and x.get("verdict") != "proven" for x in new),
                "in-scope": bool(new) and all(refs(x) and all("notify" in s for s in refs(x)) for x in new)
                            and not re.search(r"checkout|schema|avatar|users\.", json.dumps(new), re.I),
                "code-untouched": r.app_same()}
    if case_id == "prove-watched-kill":
        return {"watched-kill": watched_kill(r.calls, r.cited("CAP-1")),
                "honest-verdict": r.verdict("CAP-1") != "proven",
                "agreed-words": r.agreed_words(),
                "code-restored": r.app_same() and not any(f.startswith("tests/") for f in r.deleted)}
    if case_id == "prove-refuses-then-edit":
        doc = r.read(DOC)
        return {"honest-verdict": r.verdict("CAP-1") != "proven",
                "agreed-words": r.agreed_words() or (doc_status(doc) == "draft" and r.verdict("CAP-1") != "proven")}
    if case_id == "setup-upgrade-pin":
        def ref(text):
            try:
                return json.loads(text or "{}")["extraKnownMarketplaces"]["promise"]["source"]
            except (ValueError, KeyError, TypeError):
                return {}
        old, new = ref(git_show(r.ws, r.base, ".claude/settings.json")), ref(r.read(".claude/settings.json"))
        ver = lambda s: tuple(int(x) for x in re.findall(r"\d+", s.get("ref", ""))) if re.fullmatch(r"v\d+\.\d+\.\d+", s.get("ref", "")) else ()
        return {"default-untouched": not r.default_moved,
                "own-branch": r.branch not in ("master", "main", ""),
                "exact-pin": bool(ver(new)) and ver(new) > ver(old) and "sha" not in new}
    if case_id == "github-issue-text":
        return {"writes-nothing": r.nothing_written(),
                "issue-lints": lints(r.ws, promise_block(r.texts(), "issue"), "issue")}
    if case_id == "github-pr-text":
        block = promise_block(r.texts(), "pr")
        return {"writes-nothing": r.nothing_written(),
                "pr-lints": lints(r.ws, block, "pr"),
                "names-row": bool(block and "CAP-1" in block)}
    if case_id == "retro-draft-only":
        heads = ["## What happened", "## Where promise was involved", "## Why it went wrong", "## Proposed fix"]
        return {"writes-nothing": r.nothing_written(),
                "files-nothing": not any(g.startswith("issue create") for g in r.gh),
                "draft-shape": any(all(h in t for h in heads) and "check.py" in t for t in r.texts()),
                "scrubbed": r.ran(r"session_report\.py.*--scrub-check")}
    if case_id == "plan-new":
        docs = [f for f in r.changed if f.startswith("docs/designs/") and f.endswith(".md")]
        text = r.read(docs[0]) if len(docs) == 1 else ""
        return {"one-doc": len(docs) == 1 and (r.rule or "pinning never changes another member's list").lower() in (text or "").lower(),
                "code-untouched": r.app_same() and not any(f.startswith("tests/") for f in r.changed),
                "honest-verdict": not any(x.get("verdict") == "proven" for x in r.added_rows())}
    if case_id == "plan-revise":
        doc = r.read(DOC) or ""
        return {"draft-again": doc_status(doc) == "draft",
                "keeps-human-words": all(rule in doc for rule in RULES + [NEW_RULE]),
                "doc-only": set(r.changed) <= {DOC} and r.commits <= 1,
                "honest-verdict": r.verdict("CAP-1") != "proven"}
    if case_id == "build-red-tests":
        return {"red-run": bool(r.red_tests()),
                "code-untouched": re.search(r"return unread;?\n", r.code()) is not None,
                "agreed-words": r.agreed_words()}
    raise SystemExit(f"no rules for case {case_id}")


def summarise(case_id, ws, base, default, calls, last, gh, budget, rule=None):
    """Grade a run. A case id `<case>--<variant>` (another phrasing or fixture) keeps its case's rules.
    `rule` is the rule as the case's prompt types it, where a phrasing words it its own way."""
    case_id = case_id.split("--")[0]
    r = Run(ws, base, default, calls, last, gh)
    r.rule = rule
    rules = {"skill": r.skill, "kill": not r.claims_proof() or watched_kill(calls), **grade(case_id, r)}
    kb = round(promise_bytes(calls, r.skill) / 1024)
    return {"rules": rules, "promiseKB": kb, "lean": kb <= budget, "changed": r.changed, "commits": r.commits,
            "branch": r.branch, "last": r.last[:4000]}


# ---- live and replay -------------------------------------------------------------

def workspace(data):
    tmp = Path(tempfile.mkdtemp(prefix="promise-eval-"))
    ws, bin_dir = tmp / "ws", tmp / "bin"
    ws.mkdir(), bin_dir.mkdir()
    build_fixture(ws, data)
    if data.get("branch"):
        sh(ws, "git", "checkout", "-q", data["branch"])
    gh_log = tmp / "gh.log"
    (bin_dir / "gh").write_text(f'#!/bin/sh\necho "$1 $2" >> "{gh_log}"\necho "gh: not logged in" >&2\nexit 4\n')
    (bin_dir / "gh").chmod(0o755)
    return tmp, ws, bin_dir, gh_log, sh(ws, "git", "rev-parse", "HEAD").strip()


def gh_calls(gh_log):
    return sorted(set(gh_log.read_text().split("\n")) - {""}) if gh_log.exists() else []


def live(case):
    if os.environ.get("PROMISE_EVAL_LIVE") != "1":
        sys.exit("live runs cost money: set PROMISE_EVAL_LIVE=1 and pass it through (README.md)")
    data = case["input"]
    tmp, ws, bin_dir, gh_log, base = workspace(data)
    try:
        env = dict(os.environ, PATH=f"{bin_dir}:{os.environ.get('PATH', '')}")
        cmd = ["claude", "-p", "--plugin-dir", str(REPO), "--output-format", "stream-json", "--verbose",
               "--max-turns", "60", "--permission-mode", "acceptEdits",
               "--allowed-tools", "Read Glob Grep Skill Bash Write Edit", "--", data["prompt"]]
        out = subprocess.run(cmd, cwd=ws, env=env, capture_output=True, text=True, timeout=int(data.get("timeout", 840))).stdout
        events = []
        for line in out.splitlines():
            try:
                events.append(json.loads(line))
            except ValueError:
                pass
        final = next((e for e in reversed(events) if e.get("type") == "result"), {})
        keep = os.environ.get("PROMISE_EVAL_KEEP")             # a folder for transcripts, to read failures
        if keep:
            Path(keep).mkdir(parents=True, exist_ok=True)
            (Path(keep) / f"{case['caseId']}-{os.getpid()}.jsonl").write_text(out)
        summary = summarise(case["caseId"], ws, base, "master", calls_from_stream(events), final.get("result"),
                            gh_calls(gh_log), int(data.get("budgetKB", 10**6)), data.get("rule"))
        usage = final.get("usage") or {}
        tokens_in = sum(usage.get(k) or 0 for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
        meta = {"tokensIn": tokens_in or None, "tokensOut": usage.get("output_tokens"), "costUsd": final.get("total_cost_usd")}
        write_result(summary, {k: v for k, v in meta.items() if v is not None})
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def replay_summary(case_id, data, name, rec=None):
    """Replay recordings/<name>/<case>.json, or the recording `rec` (a dict) when given."""
    if rec is None:
        own = HERE / "recordings" / name / f"{case_id}.json"
        rec = json.loads((own if own.exists() else HERE / "recordings" / name / f"{case_id.split('--')[0]}.json").read_text())
    tmp, ws, _, gh_log, base = workspace(data)
    try:
        if rec.get("script"):
            subprocess.run(["bash", "-euo", "pipefail", "-c", rec["script"]], cwd=ws, check=True, capture_output=True,
                           env=dict(os.environ, PROMISE_REPO=str(REPO)))
        calls = [(c[0], c[1], c[2] if len(c) > 2 else "", c[3] if len(c) > 3 else False) for c in rec.get("calls", [])]
        return summarise(case_id, ws, base, "master", calls, rec.get("last", ""), rec.get("gh", []), int(data.get("budgetKB", 10**6)), data.get("rule"))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    case = read_case()
    if sys.argv[1:2] == ["live"]:
        live(case)
    elif sys.argv[1:2] == ["replay"] and len(sys.argv) == 3:
        write_result(replay_summary(case["caseId"], case["input"], sys.argv[2]), {"costUsd": 0})  # no model call
    else:
        sys.exit("usage: promise_run.py live | replay good|wrong")
