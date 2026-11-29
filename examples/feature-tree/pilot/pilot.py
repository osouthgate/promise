#!/usr/bin/env python3
"""Read the assignment feature and check its scenario-level evidence."""

import argparse
import ast
from datetime import date
import hashlib
from importlib import util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from types import MethodType
import unittest

ROOT = Path(__file__).resolve().parent
FEATURE = Path("features/01-tasks/01-assignment.feature")
EVIDENCE = ROOT / "evidence.json"
CODE = "assignment.py"
TESTS = "assignment_tests.py"
SCOPE = "tasks.assignment"
ROW = "CAP-1"
RULE_ID = re.compile(r"CAP-[A-Za-z0-9-]+")
SCENARIO_ID = re.compile(r"CAP-[A-Za-z0-9-]+\.[a-z]+")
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


def feature_rules(path, source=None):
    rules = {}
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
        rules[rule]["scenarios"][current]["fields"] = tuple(cells[key] for key in headings)

    if source is None:
        source = path.read_text(encoding="utf-8")
    for line_number, line in enumerate(source.splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        if line.startswith("# Status:"):
            value = line.removeprefix("# Status:").strip()
            if value not in {"agreed", "draft"}:
                raise ValueError(f"invalid status at {path}:{line_number}")
            if rule is None and pending is None and status is None:
                status = value
            elif rule is not None and current is None and pending is None and "status" not in rules[rule]:
                rules[rule]["status"] = value
            else:
                raise ValueError(f"misplaced or duplicate status at {path}:{line_number}")
        elif line.startswith("Feature:") and not feature_seen and rule is None:
            feature_seen = True
        elif line.startswith("@"):
            if pending is not None or not (RULE_ID.fullmatch(line[1:]) or SCENARIO_ID.fullmatch(line[1:])):
                raise ValueError(f"invalid or repeated scenario tag at {path}:{line_number}")
            pending = line[1:]
        elif line.startswith("Rule:"):
            finish()
            title = line.split(":", 1)[1].strip()
            if not pending or not RULE_ID.fullmatch(pending) or not title:
                raise ValueError(f"Rule needs a capability ID and title at {path}:{line_number}")
            if pending in rules:
                raise ValueError(f"duplicate Rule ID {pending}")
            rule, pending, current = pending, None, None
            rules[rule] = {"title": title, "line": line_number, "scenarios": {}}
        elif line.startswith("Scenario:"):
            finish()
            if (not pending or not rule or not SCENARIO_ID.fullmatch(pending)
                    or pending.rsplit(".", 1)[0] != rule):
                raise ValueError(f"missing scenario ID for current Rule at {path}:{line_number}")
            result = rules[rule]["scenarios"]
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
                raise ValueError(f"unsupported feature syntax at {path}:{line_number}: {line}")
    finish()
    if pending is not None:
        raise ValueError(f"scenario tag {pending} has no scenario")
    if not rules:
        raise ValueError("the pilot needs a nonempty Rule title")
    for key, record in rules.items():
        record.setdefault("status", status)
        if record["status"] is None:
            raise ValueError(f"{key} needs an agreed or draft status marker")
    return status, rules


def scenarios(source=None):
    _, rules = feature_rules(ROOT / FEATURE, source)
    if ROW not in rules:
        raise ValueError("the assignment pilot needs Rule CAP-1")
    return rules[ROW]["title"], rules[ROW]["status"], rules[ROW]["scenarios"]


def valid_date(value):
    if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
        raise ValueError(f"expected a date in YYYY-MM-DD form, got {value!r}")
    return value


def load(feature_source=None, evidence_source=None, *, historical=False):
    title, status, current = scenarios(feature_source)
    if evidence_source is None:
        evidence_source = EVIDENCE.read_text(encoding="utf-8")
    evidence = json.loads(evidence_source, object_pairs_hook=unique_pairs)
    if evidence.get("version") != 1 or not isinstance(evidence.get("scenarios"), dict):
        raise ValueError("evidence.json needs version 1 and a scenarios object")
    ledger = evidence["scenarios"]
    if not historical and ledger.keys() != WATCHES.keys():
        raise ValueError("evidence.json must keep every pilot scenario ID, including retired IDs")
    if current.keys() - ledger.keys():
        raise ValueError("unknown scenario ID: " + ", ".join(sorted(current.keys() - ledger.keys())))
    for key, record in ledger.items():
        if not isinstance(record, dict):
            raise ValueError(f"{key}: evidence record must be an object")
        confirmations = record.get("confirmations", [])
        if not isinstance(confirmations, list):
            raise ValueError(f"{key}: wording confirmations must be a list")
        for confirmation in confirmations:
            validate_confirmation(confirmation)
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
                    "site": (node.lineno, node.col_offset),
                }
            return assertions
    raise ValueError(f"{key}: cited test is missing")


def expected_witnesses(key, mutations, assertions):
    witnesses = []
    for before, after, message in mutations:
        if message not in assertions:
            raise ValueError(f"{key}: watched assertion is missing: {message}")
        witnesses.append({
            "mutation": digest(json.dumps([before, after]).encode("utf-8")),
            "assertion": assertions[message]["fingerprint"],
            "failure": message,
        })
    return witnesses


def execute_test(name, sites, report):
    """Run the selected test with its watched calls instrumented in this process."""
    path = Path(TESTS).resolve()
    parsed = ast.parse(path.read_text(encoding="utf-8"), str(path))
    executed = set()
    failures = []
    result_failures = []
    builtins = {getattr(unittest.TestCase, attr) for attr in ASSERTION_ARGS}

    def mark(marker, assertion, *args):
        if not isinstance(assertion, MethodType) or assertion.__func__ not in builtins:
            raise RuntimeError("watched call must use a standard unittest assertion")
        if sys._getframe(1).f_code is not method.__code__:
            raise RuntimeError("watched call must execute in the cited test body")
        try:
            result = assertion(*args)
        except AssertionError as exc:
            trace = exc.__traceback__.tb_next
            while trace is not None and trace.tb_frame.f_globals is vars(unittest.case):
                trace = trace.tb_next
            if trace is None:
                failures.append((marker, exc))
            raise
        executed.add(marker)
        return result

    class Instrument(ast.NodeTransformer):
        def visit_Call(self, node):
            self.generic_visit(node)
            marker = sites.get((node.lineno, node.col_offset))
            if marker is None:
                return node
            return ast.copy_location(ast.Call(
                func=ast.Name(id="_assignment_pilot_mark", ctx=ast.Load()),
                args=[ast.Constant(marker), node.func, *node.args], keywords=node.keywords,
            ), node)

    class Result(unittest.TestResult):
        def addFailure(self, test, err):
            super().addFailure(test, err)
            result_failures.append(err[1])

    sys.path.insert(0, str(path.parent))
    module_name, case_name = name.split(".", 1)
    module = util.module_from_spec(util.spec_from_file_location(module_name, path))
    module._assignment_pilot_mark = mark
    sys.modules[module.__name__] = module
    exec(compile(ast.fix_missing_locations(Instrument().visit(parsed)), str(path), "exec"), module.__dict__)
    method = getattr(module.AssignmentTest, name.rsplit(".", 1)[-1])
    result = Result()
    unittest.defaultTestLoader.loadTestsFromName(case_name, module).run(result)
    report.write_text(json.dumps({
        "tests": result.testsRun,
        "passed": result.wasSuccessful() and not result.skipped and not result.expectedFailures,
        "executed": sorted(executed),
        "failed": [marker for marker, exc in failures
                   if len(result_failures) == 1 and exc is result_failures[0]],
        "failureCount": len(result.failures),
        "errors": len(result.errors) + len(result.skipped) + len(result.expectedFailures)
        + len(result.unexpectedSuccesses),
    }), encoding="utf-8")


def test_run(name, cwd, sites, report):
    report.unlink(missing_ok=True)
    result = subprocess.run(
        [sys.executable, "-B", "-X", f"pycache_prefix={cwd / '.pilot-pycache'}",
         str(Path(__file__).resolve()), "--_witness", name, str(report), json.dumps(sites)],
        cwd=cwd, capture_output=True, text=True, timeout=10, check=False,
    )
    if result.returncode or not report.is_file():
        raise ValueError(f"{name}: witness runner failed\n{result.stderr.strip()}")
    return json.loads(report.read_text(encoding="utf-8"))


def run_watches(key):
    name, mutations = test_spec(key)
    method = name.rsplit(".", 1)[-1]
    assertions = test_assertions(key, method)
    witnesses = expected_witnesses(key, mutations, assertions)
    messages = {witness["failure"] for witness in witnesses}
    sites = [[*assertions[message]["site"], message] for message in sorted(messages)]
    with tempfile.TemporaryDirectory(prefix="assignment-watch-") as directory:
        work = Path(directory)
        report = work / "report.json"
        for path in (CODE, TESTS):
            shutil.copyfile(ROOT / path, work / path)
        original = (work / CODE).read_text(encoding="utf-8")

        def green():
            result = test_run(name, work, sites, report)
            return (result["tests"] == 1 and result["passed"]
                    and messages <= set(result["executed"]))

        if not green():
            raise ValueError(f"{key}: cited test failed or did not execute every watched assertion")
        for before, after, expected in mutations:
            if original.count(before) != 1:
                raise ValueError(f"{key}: watched mutation must match the implementation exactly once")
            (work / CODE).write_text(original.replace(before, after, 1), encoding="utf-8")
            result = test_run(name, work, sites, report)
            if (result["tests"] != 1 or result["errors"] or result["failureCount"] != 1
                    or result["failed"] != [expected]):
                raise ValueError(f"{key}: watched mutation did not fail the expected assertion: {expected}")
        (work / CODE).write_text(original, encoding="utf-8")
        if not green():
            raise ValueError(f"{key}: restored test failed in the isolated copy")
    return witnesses


def fingerprint(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{16}", value) is not None


def witness_record(value):
    return (isinstance(value, dict) and set(value) == {"mutation", "assertion", "failure"}
            and fingerprint(value["mutation"]) and fingerprint(value["assertion"])
            and isinstance(value["failure"], str) and bool(value["failure"].strip()))


def verdict(key, current, record, *, historical=False):
    proof = record.get("proof")
    if not proof:
        return "missing", "no watched proof recorded"
    if proof.get("wordsHash") != scenario_hash(current["fields"]):
        return "stale", "scenario wording changed"
    try:
        name, mutations = test_spec(key)
        if (proof.get("scenarioId") != key or proof.get("altitude") != normalized(current["fields"])[3]
                or not proof.get("test") or not proof.get("watchedOn")):
            return "missing", "record does not cite the required watched test"
        if not historical and (proof["test"] != name or proof.get("mutationsKilled") != len(mutations)):
            return "missing", "record does not cite the required watched test"
        valid_date(proof["watchedOn"])
        witnesses = proof.get("witnesses")
        if (not isinstance(witnesses, list) or not witnesses
                or len(witnesses) != proof.get("mutationsKilled") or not all(map(witness_record, witnesses))):
            return "missing", "record does not cite the required watched assertions"
    except (ValueError, OSError, SyntaxError, AttributeError, subprocess.TimeoutExpired) as exc:
        return "failed", str(exc).splitlines()[0]
    return "proven", "watched proof recorded"


def git_output(*args):
    result = subprocess.run(["git", *args], cwd=ROOT, text=True, encoding="utf-8",
                            capture_output=True, timeout=10, check=False)
    if result.returncode:
        raise ValueError(f"trusted git baseline unavailable: {result.stderr.strip()}")
    return result.stdout


def baseline(ref, *, allow_first_adoption):
    prefix = git_output("rev-parse", "--show-prefix").strip("\n")
    commit = git_output("rev-parse", "--verify", "--end-of-options", ref + "^{commit}").strip()
    paths = [prefix + FEATURE.as_posix(), prefix + EVIDENCE.name]
    present = [path for path in paths if git_output("ls-tree", commit, "--", f":(top,literal){path}")]
    if not present and allow_first_adoption:
        return {}, {}
    if len(present) != len(paths):
        raise ValueError("trusted git baseline must contain both the feature and evidence ledger")
    _, _, current, evidence = load(*(git_output("show", f"{commit}:{path}") for path in paths), historical=True)
    return current, evidence["scenarios"]


def behaviour_changed(previous, witnesses):
    old_mutations = {witness["mutation"] for witness in previous}
    old_assertions = {witness["assertion"] for witness in previous}
    return any(witness["mutation"] not in old_mutations and witness["assertion"] not in old_assertions
               for witness in witnesses)


def validate_confirmation(entry):
    if (not isinstance(entry, dict) or set(entry) != {"from", "to", "owner", "date"}
            or not isinstance(entry["owner"], str) or not entry["owner"].strip()
            or entry["from"] == entry["to"]
            or not all(fingerprint(entry[field]) for field in ("from", "to"))):
        raise ValueError("invalid dated wording confirmation")
    valid_date(entry["date"])


def check_evidence(current, evidence, ref):
    old_scenarios, old_records = baseline(ref or "HEAD", allow_first_adoption=ref is not None)
    if old_records.keys() - evidence["scenarios"].keys():
        raise ValueError("evidence.json must retain every scenario ID in the trusted baseline")
    for key, record in evidence["scenarios"].items():
        old_record = old_records.get(key, {})
        if old_record.get("retired") and record.get("retired") != old_record["retired"]:
            raise ValueError(f"{key}: the trusted baseline has retired this scenario ID")
        confirmations = record.get("confirmations", [])
        old_confirmations = old_record.get("confirmations", [])
        if confirmations[:len(old_confirmations)] != old_confirmations:
            raise ValueError(f"{key}: wording confirmations must be append-only")
        additions = confirmations[len(old_confirmations):]
        if key not in current:
            if additions:
                raise ValueError(f"{key}: wording confirmation needs an active scenario")
            continue
        proof_status, reason = verdict(key, current[key], record)
        if proof_status != "proven":
            raise ValueError(f"{key}: {proof_status}: {reason}")
        proof = record["proof"]
        witnesses = run_watches(key)
        if witnesses != proof["witnesses"]:
            raise ValueError(f"{key}: a mutation or watched assertion changed since the recorded proof")
        if key not in old_records:
            if additions:
                raise ValueError(f"{key}: first proof cannot confirm wording from an absent baseline")
            continue
        old_proof = old_record.get("proof", {})
        if key not in old_scenarios or verdict(key, old_scenarios[key], old_record, historical=True)[0] != "proven":
            raise ValueError(f"{key}: missing prior proof in the trusted baseline")
        if additions:
            if len(additions) != 1:
                raise ValueError(f"{key}: expected one confirmation of the old and new wording")
            confirmation, = additions
            validate_confirmation(confirmation)
            if (confirmation["from"] != old_proof["wordsHash"] or confirmation["to"] != proof["wordsHash"]
                    or old_proof["witnesses"] != witnesses or old_proof["altitude"] != proof["altitude"]):
                raise ValueError(f"{key}: wording confirmation must match the trusted old and current wording, "
                                 "watches and altitude")
        elif old_proof["wordsHash"] != proof["wordsHash"] and not behaviour_changed(old_proof["witnesses"], witnesses):
            raise ValueError(f"{key}: changed scenario needs a new watched mutation that fails a changed "
                             "behavioural assertion, or dated wording-only confirmation")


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
            "watchedOn": (ledger[key].get("proof") or {}).get("watchedOn"),
            "wordingConfirmations": [c for c in confirmations if c["to"] == current_hash],
        })
    all_proven = rows and all(r["verdict"] == "proven" for r in rows)
    return {
        "id": ROW, "title": title, "feature": "tasks",
        "subfeature": SCOPE, "page": SCOPE, "doc": str(FEATURE), "scenarios": rows,
        "code": [CODE], "tests": [TESTS], "status": status, "evidenceMode": "recorded",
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
    parser.add_argument("--base", help="trusted git ref for --check (defaults to HEAD)")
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
            name, mutations = test_spec(key)
            assertions = test_assertions(key, name.rsplit(".", 1)[-1])
            witnesses = expected_witnesses(key, mutations, assertions)
            confirmation = None
            if args.confirm_wording:
                if not args.owner or not args.owner.strip() or not args.date:
                    raise ValueError("wording confirmation requires the owner's name and date")
                entries = record.get("confirmations", [])
                if any(entry["to"] == hash_now for entry in entries):
                    raise ValueError("a wording confirmation already exists for this wording")
                if prior_hash == hash_now:
                    raise ValueError("wording confirmation requires changed wording with a prior proof")
                if (prior["witnesses"] != witnesses or prior["altitude"] != normalized(current[key]["fields"])[3]):
                    raise ValueError("wording-only confirmation requires unchanged watches and altitude")
                confirmation = {"owner": args.owner.strip(), "date": valid_date(args.date),
                                "from": prior_hash, "to": hash_now}
            elif prior_hash != hash_now:
                if not behaviour_changed(prior["witnesses"], witnesses):
                    raise ValueError(f"{key}: changed scenario needs a new watched mutation that fails a changed "
                                     "behavioural assertion, or dated wording-only confirmation")
            if run_watches(key) != witnesses:
                raise ValueError(f"{key}: watches changed while the test was running")
            _, _, after, after_evidence = load()
            if before != artifacts() or scenario_hash(after[key]["fields"]) != hash_now:
                raise ValueError(f"{key}: files changed while the watched test was running")
            if after_evidence != evidence:
                raise ValueError("the evidence changed while the watched test was running")
            count = len(witnesses)
            record["proof"] = {
                "scenarioId": key, "wordsHash": hash_now, "altitude": normalized(current[key]["fields"])[3],
                "test": test_spec(key)[0], "watchedOn": date.today().isoformat(), "mutationsKilled": count,
                "witnesses": witnesses,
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
            if not current:
                raise ValueError("no active assignment scenario to check")
            before = artifacts()
            check_evidence(current, evidence, args.base or os.environ.get("PROMISE_BASE_REF"))
            if before != artifacts() or load() != (title, status, current, evidence):
                raise ValueError("files changed while checking the ledger")
            output_page(result)
            print("\nEvidence check: active scenario watches passed")
        elif args.query:
            repo = ROOT.parents[2]
            sys.path.insert(0, str(repo / "skills/promise/templates/starter-map"))
            sys.dont_write_bytecode = True
            from capability_find import find

            hits = find([result], args.query, {"tasks": "Tasks"}) if args.scope == SCOPE else []
            for hit in hits:
                hit["evidenceMode"] = result["evidenceMode"]
            print(json.dumps(hits, indent=2))
        else:
            parser.error("provide a query or an operation")
        return 0
    except (OSError, ValueError, SyntaxError, KeyError, AttributeError, subprocess.TimeoutExpired) as exc:
        print(f"pilot: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    if sys.argv[1:2] == ["--_witness"]:
        _, _, name, report, sites = sys.argv
        execute_test(name, {(line, column): marker for line, column, marker in json.loads(sites)}, Path(report))
    else:
        sys.exit(main())
