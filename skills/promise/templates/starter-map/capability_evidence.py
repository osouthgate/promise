"""Read scenario evidence and run isolated Python witnesses."""

import ast
from datetime import date
import hashlib
from importlib import import_module, machinery, util
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from types import MethodType
import unittest

if __name__ != "__main__":
    from capability_find import ALTITUDES, parse_feature_file

RULE_ID = re.compile(r"CAP-[A-Za-z0-9-]+")
SCENARIO_ID = re.compile(r"CAP-[A-Za-z0-9-]+\.[a-z]+")
ASSERTION_ARGS = {"assertEqual": 2, "assertIsNone": 1}


def normalized(fields):
    return tuple(" ".join(field.split()).casefold() for field in fields)


def digest(data):
    return hashlib.sha256(data).hexdigest()[:16]


def scenario_hash(fields):
    return digest(json.dumps(normalized(fields), ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def feature_rules(path, source=None, *, legacy_ids=()):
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
        fields = tuple(cells[key] for key in headings)
        if normalized(fields)[3] not in ALTITUDES:
            raise ValueError(f"{current}: altitude {fields[3]!r} is not one of {ALTITUDES}")
        rules[rule]["scenarios"][current]["fields"] = fields

    if source is None:
        source = path.read_text(encoding="utf-8")
    lines = source.splitlines()
    if legacy_ids:
        parsed = parse_feature_file(source)["rules"]
        starts = []
        for entry in parsed:
            start = entry["line"] - 1
            for index in range(start - 1, -1, -1):
                line = lines[index].strip()
                if line.startswith("@"):
                    start = index
                elif line and not line.startswith("#"):
                    break
            starts.append(start)
        for entry, start, end in zip(parsed, starts, starts[1:] + [len(lines)]):
            if any(tag[1:] in legacy_ids for tag in entry["tags"]):
                lines[start:end] = [""] * (end - start)
    for line_number, line in enumerate(lines, 1):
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
    if not rules and not legacy_ids:
        raise ValueError("the feature needs a nonempty Rule title")
    for key, record in rules.items():
        record.setdefault("status", status)
        if record["status"] is None:
            raise ValueError(f"{key} needs an agreed or draft status marker")
    return status, rules


def valid_date(value):
    if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
        raise ValueError(f"expected a date in YYYY-MM-DD form, got {value!r}")
    return value


def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate evidence key {key!r}")
        result[key] = value
    return result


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


def test_assertions(key, path, test):
    _, case, name = test.rsplit(".", 2)
    parsed = ast.parse(path.read_text(encoding="utf-8"))
    for cls in parsed.body:
        if not isinstance(cls, ast.ClassDef) or cls.name != case:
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


def module_origin(name, root):
    search = [str(root), *sys.path]
    parts = name.split(".")
    for index in range(len(parts)):
        module = ".".join(parts[:index + 1])
        spec = (machinery.BuiltinImporter.find_spec(module) or machinery.FrozenImporter.find_spec(module)
                or machinery.PathFinder.find_spec(module, search))
        if spec is None:
            return None
        if index == len(parts) - 1:
            return Path(spec.origin).resolve() if spec.has_location else None
        search = spec.submodule_search_locations
        if search is None:
            return None


def execute_test(name, path, sites, report):
    """Run the selected test with its watched calls instrumented in this process."""
    path = path.resolve()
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
                func=ast.Name(id="_promise_witness_mark", ctx=ast.Load()),
                args=[ast.Constant(marker), node.func, *node.args], keywords=node.keywords,
            ), node)

    class Result(unittest.TestResult):
        def addFailure(self, test, err):
            super().addFailure(test, err)
            result_failures.append(err[1])

    sys.path.insert(0, str(Path.cwd()))
    module_name, case, method_name = name.rsplit(".", 2)
    if module_origin(module_name, Path.cwd()) != path:
        raise ValueError(f"dotted unittest module {module_name} does not resolve to {path}")
    if "." in module_name:
        import_module(module_name.rsplit(".", 1)[0])
    resolved = util.find_spec(module_name)
    if resolved is None or not resolved.has_location or Path(resolved.origin).resolve() != path:
        raise ValueError(f"dotted unittest module {module_name} does not resolve to {path}")
    case_name = f"{case}.{method_name}"
    module = util.module_from_spec(util.spec_from_file_location(module_name, path))
    module._promise_witness_mark = mark
    sys.modules[module.__name__] = module
    exec(compile(ast.fix_missing_locations(Instrument().visit(parsed)), str(path), "exec"), module.__dict__)
    method = getattr(getattr(module, case), method_name)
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


def test_run(name, test, cwd, sites, report):
    report.unlink(missing_ok=True)
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-X", f"pycache_prefix={cwd / '.promise-pycache'}",
         str(Path(__file__).resolve()), name, str(test), str(report), json.dumps(sites)],
        cwd=cwd, capture_output=True, text=True, timeout=10, check=False,
    )
    if result.returncode or not report.is_file():
        raise ValueError(f"{name}: witness runner failed\n{result.stderr.strip()}")
    return json.loads(report.read_text(encoding="utf-8"))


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
        if (proof.get("scenarioId") != key or proof.get("altitude") != normalized(current["fields"])[3]
                or not proof.get("test") or not proof.get("watchedOn")):
            return "missing", "record does not cite the required watched test"
        spec = record.get("spec", {})
        if not historical and (proof["test"] != spec.get("test")
                               or proof.get("mutationsKilled") != len(spec.get("watches", []))):
            return "missing", "record does not cite the required watched test"
        valid_date(proof["watchedOn"])
        witnesses = proof.get("witnesses")
        if (not isinstance(witnesses, list) or not witnesses
                or len(witnesses) != proof.get("mutationsKilled") or not all(map(witness_record, witnesses))):
            return "missing", "record does not cite the required watched assertions"
    except (ValueError, OSError, SyntaxError, AttributeError, subprocess.TimeoutExpired) as exc:
        return "failed", str(exc).splitlines()[0]
    return "proven", "watched proof recorded"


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


def project_file(root, value, *, required=True):
    if not isinstance(value, str) or not value:
        raise ValueError("expected a project-relative regular file path")
    path = Path(value)
    candidate = root / path
    if (path.is_absolute() or not path.parts or ".." in path.parts
            or candidate.resolve() != candidate or ((required or candidate.exists()) and not candidate.is_file())):
        raise ValueError(f"expected a project-relative regular file path: {value}")
    return path


def python_spec(root, key, record):
    spec = record.get("spec")
    if not isinstance(spec, dict):
        raise ValueError(f"{key}: missing Python witness spec")
    code = project_file(root, spec.get("code"), required=False)
    test_file = project_file(root, spec.get("testFile"), required=False)
    test = spec.get("test")
    watches = spec.get("watches")
    if (code == test_file or code.suffix != ".py" or test_file.suffix != ".py" or not isinstance(test, str)
            or len(test.split(".")) < 3 or not all(part.isidentifier() for part in test.split("."))):
        raise ValueError(f"{key}: expected distinct Python source and test files and a dotted unittest id")
    module = test.rsplit(".", 2)[0]
    if (root / test_file).is_file() and module_origin(module, root) != root / test_file:
        raise ValueError(f"{key}: dotted unittest module {module} does not resolve to {test_file}")
    if (not isinstance(watches, list) or not watches or any(
            not isinstance(watch, list) or len(watch) != 3
            or not all(isinstance(part, str) for part in watch) or not watch[0] or not watch[2].strip()
            or watch[0] == watch[1] for watch in watches)):
        raise ValueError(f"{key}: each watch needs distinct before and after text and an assertion message")
    files = spec.get("files", [])
    if not isinstance(files, list):
        raise ValueError(f"{key}: files must be a list of paths")
    paths = {code, test_file, *(project_file(root, value, required=False) for value in files)}
    for path in list(paths):
        for parent in path.parents:
            init = parent / "__init__.py"
            if (root / init).is_file():
                paths.add(project_file(root, str(init)))
    return code, test_file, test, watches, paths


class Evidence:
    def __init__(self, root, config, tree, tree_path, *, manifest=None, legacy_rows=(),
                 defer_confirmation_validation=False):
        self.root = root.resolve()
        self.manifest = manifest
        self.config = config
        if not isinstance(config, dict):
            raise ValueError("scenarioEvidence must be an object")
        self.ledger_path = self.root / project_file(self.root, config.get("ledger"))
        scopes = config.get("subfeatures")
        if (not isinstance(scopes, list) or not scopes or not all(isinstance(s, str) for s in scopes)
                or len(set(scopes)) != len(scopes)):
            raise ValueError("scenarioEvidence.subfeatures needs distinct sub-feature ids")
        entries = {s["id"]: (f["id"], s) for f in (tree or {}).get("features", [])
                   for s in f["subfeatures"]}
        self.feature_paths = []
        self.rules = {}
        self.current = {}
        self.legacy_ids = {row["id"] for row in legacy_rows
                           if isinstance(row, dict) and isinstance(row.get("id"), str)}
        for scope in scopes:
            if scope not in entries:
                raise ValueError(f"unknown scenarioEvidence sub-feature {scope}")
            feature, entry = entries[scope]
            path = (Path(tree_path) / entry["file"]).relative_to(self.root)
            path = project_file(self.root, path.as_posix())
            self.feature_paths.append(path)
            legacy_ids = {row["id"] for row in legacy_rows
                          if isinstance(row, dict) and isinstance(row.get("id"), str)
                          and row.get("subfeature") == scope}
            _, rules = feature_rules(self.root / path, legacy_ids=legacy_ids)
            for key, rule in rules.items():
                if key in self.rules:
                    raise ValueError(f"duplicate Rule ID {key}")
                rule.update(doc=path.as_posix(), feature=feature, subfeature=scope)
                self.rules[key] = rule
                for sid, scenario in rule["scenarios"].items():
                    if sid in self.current:
                        raise ValueError(f"duplicate scenario ID {sid}")
                    scenario["path"] = path.as_posix()
                    scenario["status"] = rule["status"]
                    self.current[sid] = scenario
        self.evidence = json.loads(self.ledger_path.read_text(encoding="utf-8"), object_pairs_hook=unique_pairs)
        if (not isinstance(self.evidence, dict) or self.evidence.get("version") != 1
                or not isinstance(self.evidence.get("scenarios"), dict)):
            raise ValueError("evidence.json needs version 1 and a scenarios object")
        self.records = self.evidence["scenarios"]
        self.specs = {}
        for key, record in self.records.items():
            if not SCENARIO_ID.fullmatch(key) or not isinstance(record, dict):
                raise ValueError(f"{key}: invalid scenario evidence record")
            confirmations = record.get("confirmations", [])
            if not isinstance(confirmations, list):
                raise ValueError(f"{key}: wording confirmations must be a list")
            if not defer_confirmation_validation:
                for confirmation in confirmations:
                    validate_confirmation(confirmation)
            if "retired" in record:
                valid_date(record["retired"])
                if key in self.current:
                    raise ValueError(f"retired scenario ID {key} cannot be reused")
            elif key not in self.current:
                raise ValueError(f"missing scenario ID {key}; record its retirement explicitly")
            elif isinstance(record.get("spec"), dict) and (record.get("proof") or record["spec"].get("watches")):
                self.specs[key] = python_spec(self.root, key, record)
            elif record.get("proof"):
                raise ValueError(f"{key}: missing Python witness spec")

    def artifacts(self):
        paths = set(self.feature_paths)
        for _, _, _, _, files in self.specs.values():
            paths.update(files)
        return {path: digest((self.root / path).read_bytes()) for path in paths}

    def witnesses(self, key):
        _, test_file, name, mutations, _ = self.specs[key]
        assertions = test_assertions(key, self.root / test_file, name)
        return expected_witnesses(key, mutations, assertions), assertions

    def run_watches(self, key):
        code, test_file, name, mutations, paths = self.specs[key]
        witnesses, assertions = self.witnesses(key)
        messages = {witness["failure"] for witness in witnesses}
        sites = [[*assertions[message]["site"], message] for message in sorted(messages)]
        with tempfile.TemporaryDirectory(prefix="promise-watch-") as directory:
            work = Path(directory)
            report = work / ".promise-report.json"
            for path in paths:
                (work / path).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(self.root / path, work / path)
            original = (work / code).read_text(encoding="utf-8")

            def green():
                result = test_run(name, test_file, work, sites, report)
                return (result["tests"] == 1 and result["passed"]
                        and messages <= set(result["executed"]))

            if not green():
                raise ValueError(f"{key}: cited test failed or did not execute every watched assertion")
            for before, after, expected in mutations:
                if original.count(before) != 1:
                    raise ValueError(f"{key}: watched mutation must match the implementation exactly once")
                (work / code).write_text(original.replace(before, after, 1), encoding="utf-8")
                result = test_run(name, test_file, work, sites, report)
                if (result["tests"] != 1 or result["errors"] or result["failureCount"] != 1
                        or result["failed"] != [expected]):
                    raise ValueError(f"{key}: watched mutation did not fail the expected assertion: {expected}")
            (work / code).write_text(original, encoding="utf-8")
            if not green():
                raise ValueError(f"{key}: restored test failed in the isolated copy")
        return witnesses

    def rows(self, ref=None):
        from capability_baseline import local_baseline, lookup_status, trusted_confirmations

        try:
            baseline = local_baseline(self, ref)
        except ValueError:
            baseline = None
        if baseline is not None:
            old_scenarios, old_records = baseline
            if self.legacy_ids & {sid.rsplit(".", 1)[0] for sid in old_scenarios.keys() | old_records.keys()}:
                raise ValueError("a trusted scenario-evidence Rule cannot be replaced by a legacy row")
        for key, rule in self.rules.items():
            scenarios = []
            for sid, scenario in rule["scenarios"].items():
                record = self.records.get(sid, {})
                proof_status, why = verdict(sid, scenario, record)
                if proof_status == "missing":
                    why = f"proof owed; {why}"
                proof_status, why = lookup_status(self, sid, proof_status, why, baseline)
                given, when, then, altitude = scenario["fields"]
                code, test_file, test, _, _ = self.specs.get(sid, (None, None, None, None, None))
                hash_now = scenario_hash(scenario["fields"])
                scenarios.append({
                    "id": sid, "title": scenario["title"], "given": given, "when": when, "then": then,
                    "altitude": altitude, "wordsHash": hash_now, "at": f"{rule['doc']}:{scenario['line']}",
                    "test": test, "testFile": str(test_file) if test_file else None,
                    "code": str(code) if code else None,
                    "verdict": proof_status, "why": why, "watchedOn": (record.get("proof") or {}).get("watchedOn"),
                    "witnesses": (record.get("proof") or {}).get("witnesses", []),
                    "wordingConfirmations": [c for c in trusted_confirmations(self, sid, baseline)
                                             if c["to"] == hash_now],
                })
            all_proven = scenarios and all(s["verdict"] == "proven" for s in scenarios)
            verdict_now = "draft" if rule["status"] == "draft" else "proven" if all_proven else "unproven"
            yield {
                "id": key, **{field: rule[field] for field in ("title", "status", "doc", "feature", "subfeature")},
                "page": rule["subfeature"], "scenarios": scenarios,
                "code": list(dict.fromkeys(s["code"] for s in scenarios if s["code"])),
                "tests": list(dict.fromkeys(s["testFile"] for s in scenarios if s["testFile"])),
                "verdict": verdict_now, "evidenceMode": "recorded",
            }

    def renew(self, key, *, wording=False, owner=None, when=None, ref=None, reload):
        from capability_baseline import renewal_record

        if key not in self.current:
            raise ValueError(f"no active scenario {key}")
        if key not in self.specs:
            raise ValueError(f"{key}: proof owed; add the Python witness spec to the evidence ledger")
        record = self.records[key]
        fields = self.current[key]["fields"]
        hash_now = scenario_hash(fields)
        prior_record = renewal_record(self, key, ref)
        prior = prior_record.get("proof")
        if prior and not record.get("proof"):
            raise ValueError(f"{key}: missing prior proof; restore the reviewed ledger before renewal")
        before = self.artifacts()
        witnesses, _ = self.witnesses(key)
        confirmation = None
        if wording:
            if not owner or not owner.strip() or not when:
                raise ValueError("wording confirmation requires the owner's name and date")
            if any(entry["to"] == hash_now for entry in record.get("confirmations", [])):
                raise ValueError("a wording confirmation already exists for this wording")
            if not prior or prior["wordsHash"] == hash_now:
                raise ValueError("wording confirmation requires changed wording with a prior proof")
            if prior["witnesses"] != witnesses or prior["altitude"] != normalized(fields)[3]:
                raise ValueError("wording-only confirmation requires unchanged watches and altitude")
            confirmation = {"owner": owner.strip(), "date": valid_date(when), "from": prior["wordsHash"],
                            "to": hash_now}
        elif prior and prior["wordsHash"] != hash_now and not behaviour_changed(prior["witnesses"], witnesses):
            raise ValueError(f"{key}: changed scenario needs a new watched mutation that fails a changed "
                             "behavioural assertion, or dated wording-only confirmation")
        if self.run_watches(key) != witnesses:
            raise ValueError(f"{key}: watches changed while the test was running")
        after = reload()
        if before != after.artifacts() or self.config != after.config:
            raise ValueError(f"{key}: files changed while the watched test was running")
        if after.evidence != self.evidence:
            raise ValueError("the evidence changed while the watched test was running")
        count = len(witnesses)
        record["proof"] = {
            "scenarioId": key, "wordsHash": hash_now, "altitude": normalized(fields)[3],
            "test": self.specs[key][2], "watchedOn": date.today().isoformat(), "mutationsKilled": count,
            "witnesses": witnesses,
        }
        if confirmation:
            record.setdefault("confirmations", []).append(confirmation)
        with tempfile.TemporaryDirectory(prefix=".promise-evidence-", dir=self.ledger_path.parent) as directory:
            staged = Path(directory) / self.ledger_path.name
            staged.write_text(json.dumps(self.evidence, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            staged.replace(self.ledger_path)
        if confirmation:
            print(f"{key}: proposed dated wording-only confirmation")
        print(f"{key}: live test passed, {count} watched mutation(s) failed as expected, restored test passed")


if __name__ == "__main__":
    _, name, path, report, sites = sys.argv
    execute_test(name, Path(path), {(line, column): marker for line, column, marker in json.loads(sites)},
                 Path(report))
