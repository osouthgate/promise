#!/usr/bin/env python3
"""Read the assignment feature and check its scenario-level evidence."""

import argparse
import ast
from datetime import date
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
FEATURE = Path("features/01-tasks/01-assignment.feature")
EVIDENCE = ROOT / "evidence.json"
CODE = "assignment.py"
TESTS = "assignment_tests.py"
SCOPE = "tasks.assignment"
ROW = "CAP-1"
SCENARIO_ID = re.compile(r"CAP-1\.[a-z]+")
ASSERTION_ARGS = {"assertEqual": 2, "assertIsNone": 1}
WATCHES = {
    "CAP-1.a": (
        "test_ben_sees_a_task_assigned_by_ana",
        (('self.assignments[title] = (assignee, actor)', 'pass',
          "Ben's task list must show the task and who assigned it"),
         ('f"{title} (from {actor})"', 'title',
          "Ben's task list must show the task and who assigned it")),
    ),
    "CAP-1.b": (
        "test_ana_is_told_why_an_outsider_cannot_be_assigned",
        (('return "Assignee must be a team member"', 'return "Assignment refused"',
          "Ana must see the reason"),
         ('return "Assignee must be a team member"',
          'self.assignments[title] = (assignee, actor)\n            return "Assignee must be a team member"',
          "The task must stay unassigned")),
    ),
}


def normalized(fields):
    return tuple(" ".join(field.split()).casefold() for field in fields)


def digest(data):
    return hashlib.sha256(data).hexdigest()[:16]


def scenario_hash(fields):
    return digest(json.dumps(normalized(fields), ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def scenarios():
    result = {}
    rule = None
    status = None
    current = None
    pending = None
    cells = {}
    headings = ("Given", "When", "Then", "# Altitude:")
    feature_seen = False

    def finish():
        if current is None:
            return
        if cells.keys() != set(headings):
            raise ValueError(f"{current} needs one Given, When, Then and Altitude")
        result[current]["fields"] = tuple(cells[key] for key in headings)

    for line_number, line in enumerate((ROOT / FEATURE).read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        if line in {"# Status: agreed", "# Status: draft"}:
            if status is not None:
                raise ValueError("the pilot needs exactly one status marker")
            status = line.split()[-1]
        elif line.startswith("Feature:") and not feature_seen and rule is None:
            feature_seen = True
        elif line.startswith("@"):
            if line == "@CAP-1":
                continue
            if pending is not None or not SCENARIO_ID.fullmatch(line[1:]):
                raise ValueError(f"invalid or repeated scenario tag at {FEATURE}:{line_number}")
            pending = line[1:]
        elif line.startswith("Rule:"):
            if rule is not None:
                raise ValueError("the pilot needs one Rule")
            rule = line.split(":", 1)[1].strip()
        elif line.startswith("Scenario:"):
            finish()
            if pending is None:
                raise ValueError(f"missing scenario ID at {FEATURE}:{line_number}")
            if pending in result:
                raise ValueError(f"duplicate scenario ID {pending}")
            current, pending = pending, None
            result[current] = {"line": line_number, "title": line.split(":", 1)[1].strip()}
            cells = {}
        else:
            step = next((key for key in headings if line == key or line.startswith(key + " ")), None)
            if current is not None and step:
                key, value = step, line[len(step):].strip()
                if key in cells or not value.strip():
                    raise ValueError(f"{current} needs exactly one nonempty {key}")
                cells[key] = value
            elif line.startswith("#"):
                continue
            elif current is not None or rule is not None or step or ":" in line or line.startswith(("And ", "But ")):
                raise ValueError(f"unsupported feature syntax at {FEATURE}:{line_number}: {line}")
    finish()
    if pending is not None:
        raise ValueError(f"scenario tag {pending} has no scenario")
    if not rule:
        raise ValueError("the pilot needs a nonempty Rule title")
    if status is None:
        raise ValueError("the pilot needs a standalone agreed or draft status marker")
    return rule, status, result


def valid_date(value):
    if date.fromisoformat(value).isoformat() != value:
        raise ValueError(f"expected a date in YYYY-MM-DD form, got {value!r}")
    return value


def load():
    title, status, current = scenarios()
    evidence = json.loads(EVIDENCE.read_text(encoding="utf-8"), object_pairs_hook=unique_pairs)
    if evidence.get("version") != 1 or not isinstance(evidence.get("scenarios"), dict):
        raise ValueError("evidence.json needs version 1 and a scenarios object")
    ledger = evidence["scenarios"]
    if ledger.keys() != WATCHES.keys():
        raise ValueError("evidence.json must keep every pilot scenario ID, including retired IDs")
    if current.keys() - ledger.keys():
        raise ValueError("unknown scenario ID: " + ", ".join(sorted(current.keys() - ledger.keys())))
    for key, record in ledger.items():
        if "retired" in record:
            valid_date(record["retired"])
            if key in current:
                raise ValueError(f"retired scenario ID {key} cannot be reused")
        elif key not in current:
            raise ValueError(f"missing scenario ID {key}; record its retirement explicitly")
    return title, status, current, evidence


def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate evidence key {key!r}")
        result[key] = value
    return result


def artifacts():
    return {path: digest((ROOT / path).read_bytes()) for path in (CODE, TESTS)}


def test_spec(key):
    name, mutations = WATCHES[key]
    return f"assignment_tests.AssignmentTest.{name}", mutations


def expression_signature(value):
    # Keep the ledger's compact AST representation independent of ast.dump defaults.
    # Omit empty collections, absent optional fields and the default read context.
    if isinstance(value, ast.AST):
        fields = [
            f"{name}={expression_signature(field)}" for name, field in ast.iter_fields(value)
            if field != [] and not isinstance(field, ast.Load)
            and not (field is None and getattr(type(value), name, ...) is None)
        ]
        return f"{type(value).__name__}({', '.join(fields)})"
    if isinstance(value, list):
        return f"[{', '.join(expression_signature(item) for item in value)}]"
    return repr(value)


def test_assertions(key, name):
    parsed = ast.parse((ROOT / TESTS).read_text(encoding="utf-8"))
    for cls in parsed.body:
        if not isinstance(cls, ast.ClassDef) or cls.name != "AssignmentTest":
            continue
        for method in cls.body:
            if not isinstance(method, ast.FunctionDef) or method.name != name:
                continue
            tags = [
                ast.literal_eval(decorator.args[0]) for decorator in method.decorator_list
                if isinstance(decorator, ast.Call) and isinstance(decorator.func, ast.Name)
                and decorator.func.id == "covers" and len(decorator.args) == 1
            ]
            if tags != [key]:
                raise ValueError(f"{key}: cited test needs exactly one matching scenario ID")
            assertions = {}
            for node in ast.walk(method):
                if (not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute)
                        or not isinstance(node.func.value, ast.Name) or node.func.value.id != "self"):
                    continue
                count = ASSERTION_ARGS.get(node.func.attr)
                if not count or len(node.args) != count + 1:
                    continue
                message = node.args[-1]
                if not isinstance(message, ast.Constant) or not isinstance(message.value, str):
                    continue
                if message.value in assertions:
                    raise ValueError(f"{key}: assertion messages must be unique in the cited test")
                behaviour = [node.func.attr, *(expression_signature(argument) for argument in node.args[:count])]
                assertions[message.value] = {
                    "fingerprint": digest(json.dumps(behaviour).encode("utf-8")),
                    "line": node.lineno,
                }
            return assertions
    raise ValueError(f"{key}: cited test is missing")


def test_run(name, cwd):
    return subprocess.run(
        [sys.executable, "-B", "-X", f"pycache_prefix={cwd / '.pilot-pycache'}", "-m", "unittest", name],
        cwd=cwd, capture_output=True, text=True, timeout=10, check=False,
    )


def live_check(key):
    name, mutations = test_spec(key)
    assertions = test_assertions(key, name.rsplit(".", 1)[-1])
    witnesses = []
    for before, after, message in mutations:
        if message not in assertions:
            raise ValueError(f"{key}: watched assertion is missing: {message}")
        witnesses.append({
            "mutation": digest(json.dumps([before, after]).encode("utf-8")),
            "assertion": assertions[message]["fingerprint"],
            "failure": message,
        })
    result = test_run(name, ROOT)
    if result.returncode:
        raise ValueError(f"{key}: cited test failed\n{result.stderr.strip()}")
    return witnesses


def run_watches(key):
    name, mutations = test_spec(key)
    method = name.rsplit(".", 1)[-1]
    assertions = test_assertions(key, method)
    with tempfile.TemporaryDirectory(prefix="assignment-watch-") as directory:
        work = Path(directory)
        for path in (CODE, TESTS):
            shutil.copyfile(ROOT / path, work / path)
        original = (work / CODE).read_text(encoding="utf-8")
        for before, after, expected in mutations:
            if original.count(before) != 1:
                raise ValueError(f"{key}: watched mutation must match the implementation exactly once")
            (work / CODE).write_text(original.replace(before, after, 1), encoding="utf-8")
            result = test_run(name, work)
            lines = result.stderr.splitlines()
            location = f'{TESTS}", line {assertions[expected]["line"]}, in {method}'
            if (result.returncode != 1
                    or not any(line.startswith("AssertionError:") for line in lines)
                    or not any(line.endswith(expected) for line in lines)
                    or not any(line.strip().endswith(location) for line in lines)):
                raise ValueError(f"{key}: watched mutation did not fail the expected assertion: {expected}")
        (work / CODE).write_text(original, encoding="utf-8")
        if test_run(name, work).returncode:
            raise ValueError(f"{key}: restored test failed in the isolated copy")


def verdict(key, current, record):
    proof = record.get("proof")
    if not proof:
        return "missing", "no watched proof recorded"
    if proof.get("wordsHash") != scenario_hash(current["fields"]):
        return "stale", "scenario wording changed"
    try:
        name, mutations = test_spec(key)
        if (proof.get("scenarioId") != key or proof.get("altitude") != normalized(current["fields"])[3]
                or proof.get("test") != name
                or proof.get("mutationsKilled") != len(mutations) or not proof.get("watchedOn")):
            return "missing", "record does not cite the required watched test"
        valid_date(proof["watchedOn"])
        if proof.get("witnesses") != live_check(key):
            return "stale", "a mutation or watched assertion changed since the recorded proof"
        if proof.get("artifacts") != artifacts():
            return "stale", "code or test changed since the watched proof"
    except (ValueError, OSError, SyntaxError, AttributeError, subprocess.TimeoutExpired) as exc:
        return "failed", str(exc).splitlines()[0]
    return "proven", "live test passed"


def row(title, status, current, evidence):
    ledger = evidence["scenarios"]
    rows = []
    for key, scenario in current.items():
        proof_status, why = verdict(key, scenario, ledger[key])
        given, when, then, altitude = scenario["fields"]
        confirmations = ledger[key].get("confirmations", [])
        current_hash = scenario_hash(scenario["fields"])
        rows.append({
            "id": key, "given": given, "when": when, "then": then, "altitude": altitude,
            "wordsHash": current_hash, "at": f"{FEATURE}:{scenario['line']}",
            "test": test_spec(key)[0], "verdict": proof_status, "why": why,
            "watchedOn": ledger[key].get("proof", {}).get("watchedOn"),
            "wordingConfirmations": [c for c in confirmations if c["to"] == current_hash],
        })
    all_proven = rows and all(r["verdict"] == "proven" for r in rows)
    return {
        "id": ROW, "title": title, "feature": "tasks",
        "subfeature": SCOPE, "page": SCOPE, "doc": str(FEATURE), "scenarios": rows,
        "code": [CODE], "tests": [TESTS], "status": status,
        "verdict": "draft" if status == "draft" else "proven" if all_proven else "unproven",
    }


def output_page(result):
    print(f"# Assignment ({SCOPE})\n")
    print(f"{result['id']} · {result['title']} · {result['status']}\n")
    print(f"Promise verdict: {result['verdict']}\n")
    for scenario in result["scenarios"]:
        print(f"- @{scenario['id']} · {scenario['altitude']} · Evidence: {scenario['verdict']} ({scenario['why']})")
        for step in ("given", "when", "then"):
            print(f"  {step.title()} {scenario[step]}")
        print(f"  Feature: {scenario['at']} · Test: {TESTS} · Code: {CODE}")
        print(f"  Run from pilot folder: python3 -m unittest {scenario['test']}")
        if scenario["watchedOn"]:
            print(f"  Watched proof recorded on {scenario['watchedOn']}")
        for entry in scenario["wordingConfirmations"]:
            print(f"  Wording only confirmed by {entry['owner']} on {entry['date']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query", nargs="?")
    parser.add_argument("--scope", default=SCOPE)
    ops = parser.add_mutually_exclusive_group()
    ops.add_argument("--page", metavar="SUBFEATURE")
    ops.add_argument("--row", metavar="ID")
    ops.add_argument("--code", metavar="ID")
    ops.add_argument("--check", action="store_true")
    ops.add_argument("--renew", metavar="ID")
    ops.add_argument("--confirm-wording", metavar="ID")
    parser.add_argument("--owner")
    parser.add_argument("--date")
    args = parser.parse_args()
    try:
        title, status, current, evidence = load()
        if args.renew or args.confirm_wording:
            key = args.renew or args.confirm_wording
            if key not in current:
                raise ValueError(f"no active scenario {key}")
            record = evidence["scenarios"][key]
            hash_now = scenario_hash(current[key]["fields"])
            prior = record.get("proof", {})
            prior_hash = prior.get("wordsHash")
            if not prior_hash:
                raise ValueError(f"{key}: missing prior proof; restore the reviewed ledger before renewal")
            before = artifacts()
            witnesses = live_check(key)
            confirmation = None
            if args.confirm_wording:
                if not args.owner or not args.owner.strip() or not args.date:
                    raise ValueError("wording confirmation requires the owner's name and date")
                entries = record.get("confirmations", [])
                if any(entry["to"] == hash_now for entry in entries):
                    raise ValueError("a wording confirmation already exists for this wording")
                if prior_hash == hash_now:
                    raise ValueError("wording confirmation requires changed wording with a prior proof")
                if (prior["artifacts"] != before or prior["witnesses"] != witnesses
                        or prior["altitude"] != normalized(current[key]["fields"])[3]):
                    raise ValueError("wording-only confirmation requires unchanged code, tests, watches and altitude")
                confirmation = {"owner": args.owner.strip(), "date": valid_date(args.date),
                                "from": prior_hash, "to": hash_now}
            elif prior_hash != hash_now:
                old_mutations = {witness["mutation"] for witness in prior["witnesses"]}
                old_assertions = {witness["assertion"] for witness in prior["witnesses"]}
                if not any(witness["mutation"] not in old_mutations and witness["assertion"] not in old_assertions
                           for witness in witnesses):
                    raise ValueError(f"{key}: changed scenario needs a new watched mutation that fails a changed "
                                     "behavioural assertion, or dated wording-only confirmation")
            run_watches(key)
            _, _, after, after_evidence = load()
            if before != artifacts() or scenario_hash(after[key]["fields"]) != hash_now:
                raise ValueError(f"{key}: files changed while the watched test was running")
            if after_evidence != evidence:
                raise ValueError("the evidence changed while the watched test was running")
            count = len(witnesses)
            record["proof"] = {
                "scenarioId": key, "wordsHash": hash_now, "altitude": normalized(current[key]["fields"])[3],
                "test": test_spec(key)[0], "watchedOn": date.today().isoformat(), "mutationsKilled": count,
                "artifacts": before, "witnesses": witnesses,
            }
            if confirmation:
                record.setdefault("confirmations", []).append(confirmation)
            message = f"{key}: live test passed, {count} watched mutation(s) failed as expected, restored test passed"
            with tempfile.TemporaryDirectory(prefix=".assignment-evidence-", dir=ROOT) as directory:
                staged = Path(directory) / EVIDENCE.name
                staged.write_text(json.dumps(evidence, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                staged.replace(EVIDENCE)
            if confirmation:
                print(f"{key}: appended dated wording-only confirmation")
            print(message)
            return 0

        result = row(title, status, current, evidence)
        if args.page:
            if args.page != SCOPE:
                raise ValueError(f"no such page {args.page}")
            output_page(result)
        elif args.row or args.code:
            if (args.row or args.code) != ROW:
                raise ValueError(f"only {ROW} is in this pilot")
            print(json.dumps(result if args.row else {"code": result["code"], "tests": result["tests"]}, indent=2))
        elif args.check:
            output_page(result)
            return 0 if result["verdict"] == "proven" else 1
        elif args.query:
            repo = ROOT.parents[2]
            sys.path.insert(0, str(repo / "skills/promise/templates/starter-map"))
            from capability_find import find

            hits = find([result], args.query, {"tasks": "Tasks"}) if args.scope == SCOPE else []
            print(json.dumps(hits, indent=2))
        else:
            parser.error("provide a query or an operation")
        return 0
    except (OSError, ValueError, SyntaxError, KeyError, AttributeError, subprocess.TimeoutExpired) as exc:
        print(f"pilot: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
