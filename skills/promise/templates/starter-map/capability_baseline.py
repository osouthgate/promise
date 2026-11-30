"""Compare recorded scenario evidence with a trusted Git baseline."""

import difflib
import json
import os
from pathlib import Path, PurePosixPath
import posixpath
import subprocess

from capability_evidence import (
    behaviour_changed, feature_rules, read_ledger, scenario_hash, unique_pairs, validate_confirmation, verdict,
)
from capability_find import _tree_id


def git_output(root, *args):
    result = subprocess.run(["git", "--no-replace-objects", *args], cwd=root, text=True,
                            encoding="utf-8", capture_output=True, timeout=10, check=False)
    if result.returncode:
        detail = result.stderr.strip() or "no common commit"
        shallow = subprocess.run(["git", "rev-parse", "--is-shallow-repository"], cwd=root, text=True,
                                 capture_output=True, timeout=10, check=False).stdout.strip() == "true"
        hint = ". This clone is shallow: run git fetch --unshallow, or pass --base <ref>" if shallow else ""
        raise ValueError(f"trusted git baseline unavailable: {detail}{hint}")
    return result.stdout


def committed_blob(root, commit, path):
    mode = git_output(root, "--literal-pathspecs", "ls-tree", "-z", commit, "--", path)
    if mode.startswith(("100644 blob ", "100755 blob ")):
        return git_output(root, "show", f"{commit}:{path}")
    if mode:
        raise ValueError(f"trusted evidence path must be a regular file: {path}")
    return None


def committed_scope(manifest, data, paths):
    """Resolve a manifest's evidence scope against names at the same commit."""
    root = posixpath.join(str(PurePosixPath(manifest).parent), data.get("docRoot", "."))
    config = data["scenarioEvidence"]

    def within_repo(value):
        location = posixpath.normpath(posixpath.join(root, value))
        if location == ".." or location.startswith(("../", "/")):
            raise ValueError(f"{manifest}: evidence paths must stay inside the repository")
        return PurePosixPath(location)

    tree, ledger = within_repo(data["tree"]), within_repo(config["ledger"])
    wanted = set(config["subfeatures"])
    files = {}
    for name in paths(tree) if callable(paths) else paths:
        path = PurePosixPath(name)
        if path.suffix != ".feature" or not path.is_relative_to(tree):
            continue
        parts = path.relative_to(tree).parts
        if len(parts) == 2:
            key = f"{_tree_id(parts[0])}.{_tree_id(path.stem)}"
            if key in wanted:
                if key in files:
                    raise ValueError(f"{manifest}: duplicate evidence sub-feature {key}")
                files[key] = path
    if not wanted or files.keys() != wanted:
        raise ValueError(f"{manifest}: evidence scope needs its committed sub-feature files")
    legacy_ids = {row["id"] for row in data.get("rows", [])
                  if isinstance(row, dict) and isinstance(row.get("id"), str)}
    return Path(ledger), [Path(path) for path in files.values()], legacy_ids


def committed_evidence(root, commit, feature_paths, ledger_path, *, allow_absent=False, legacy_ids=()):
    """Read only regular committed blobs. The checkout and index cannot supply the baseline."""
    top = Path(git_output(root, "rev-parse", "--show-toplevel").rstrip("\n"))
    paths = [(root / path).relative_to(top).as_posix() for path in [*feature_paths, ledger_path]]
    ledger_path = paths[-1]
    blobs = {path: source for path in paths if (source := committed_blob(top, commit, path)) is not None}
    if ledger_path not in blobs and allow_absent:
        return {}, {}
    if ledger_path not in blobs or len(blobs) == 1:
        raise ValueError("trusted git baseline must contain both the feature and evidence ledger")
    scenarios = {}
    for path in paths[:-1]:
        if path not in blobs:
            continue
        _, rules = feature_rules(top / path, blobs[path], legacy_ids=legacy_ids)
        for rule in rules.values():
            for key, scenario in rule["scenarios"].items():
                if key in scenarios:
                    raise ValueError(f"duplicate baseline scenario ID {key}")
                scenario["status"] = rule["status"]
                scenarios[key] = scenario
    records = read_ledger(blobs[ledger_path], "trusted git baseline")["scenarios"]
    for key, scenario in scenarios.items():
        if scenario["status"] == "agreed" and not records.get(key, {}).get("proof"):
            raise ValueError(f"{key}: missing prior proof in the trusted baseline")
    return scenarios, records


def baseline_commit(root, ref=None):
    ref = ref or os.environ.get("PROMISE_BASE_REF") or "origin/main"
    base = git_output(root, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}").strip()
    forks = git_output(root, "merge-base", "--all", base, "HEAD").splitlines()
    if len(forks) != 1:
        raise ValueError("trusted git baseline unavailable: expected one merge base")
    return forks[0]


def local_baseline(context, ref=None):
    commit = baseline_commit(context.root, ref)
    if context.manifest is not None:
        top = Path(git_output(context.root, "rev-parse", "--show-toplevel").rstrip("\n"))
        manifest = context.manifest.relative_to(top).as_posix()
        source = committed_blob(top, commit, manifest)
        if source is not None:
            data = json.loads(source, object_pairs_hook=unique_pairs)
            if not isinstance(data, dict):
                raise ValueError("trusted capability map must be an object")
            if "scenarioEvidence" not in data:
                return {}, {}
            def paths(tree):
                return git_output(top, "--literal-pathspecs", "ls-tree", "-rz", "--name-only",
                                  commit, "--", str(tree)).split("\0")

            ledger, files, legacy_ids = committed_scope(manifest, data, paths)
            return committed_evidence(top, commit, files, ledger, legacy_ids=legacy_ids)
    # With no committed manifest, only an explicit baseline may start a new ledger.
    return committed_evidence(context.root, commit,
                              context.feature_paths, context.ledger_path,
                              allow_absent=bool(ref or os.environ.get("PROMISE_BASE_REF")))


def renewal_record(context, key, ref=None):
    scenarios, records = local_baseline(context, ref)
    previous = scenarios.get(key)
    if key not in records or (previous and previous["status"] == "draft" and not records[key].get("proof")):
        return {}
    record = records[key]
    if not previous or verdict(key, previous, record, historical=True)[0] != "proven":
        raise ValueError(f"{key}: missing prior proof in the trusted baseline")
    return record


def wording_diff(before, after):
    def lines(scenario):
        if not scenario:
            return []
        return [f"{step} {words}" for step, words in
                zip(("Given", "When", "Then", "Altitude"), scenario["fields"])]

    before_lines, after_lines = lines(before), lines(after)
    return "\n".join(difflib.unified_diff(
        before_lines, after_lines, fromfile="before", tofile="after", lineterm="",
    )) or "\n".join(["--- before", *before_lines, "+++ after", *after_lines])


def added_confirmations(key, old_record, new_record):
    prior = old_record.get("confirmations", [])
    current = new_record.get("confirmations", [])
    if not isinstance(current, list) or not isinstance(prior, list) or current[:len(prior)] != prior:
        raise ValueError(f"{key}: wording confirmations must be append-only")
    return current[len(prior):]


def confirmation_changes(old_records, new_records, old_scenarios, new_scenarios):
    """Enumerate proposed confirmations for a verifier restricted to reading blobs."""
    return [
        (key, wording_diff(old_scenarios.get(key), new_scenarios.get(key)))
        for key in sorted(old_records.keys() | new_records.keys())
        if added_confirmations(key, old_records.get(key, {}), new_records.get(key, {}))
    ]


def validate_proposal(key, previous, current, old_record, record):
    """Bind a proposed confirmation to the two committed wordings and recorded watches."""
    if not current:
        raise ValueError(f"{key}: wording confirmation needs an active scenario")
    if not old_record:
        raise ValueError(f"{key}: first proof cannot confirm wording from an absent baseline")
    if not previous or verdict(key, previous, old_record, historical=True)[0] != "proven":
        raise ValueError(f"{key}: missing prior proof in the trusted baseline")
    if verdict(key, current, record, historical=True)[0] != "proven":
        raise ValueError(f"{key}: wording confirmation needs a current watched proof record")
    additions = added_confirmations(key, old_record, record)
    if len(additions) != 1:
        raise ValueError(f"{key}: expected one confirmation for both wording versions")
    confirmation, = additions
    validate_confirmation(confirmation)
    old_proof, proof = old_record["proof"], record["proof"]
    if (confirmation["from"] != old_proof["wordsHash"] or confirmation["to"] != proof["wordsHash"]
            or old_proof["witnesses"] != proof["witnesses"] or old_proof["altitude"] != proof["altitude"]):
        raise ValueError(f"{key}: wording confirmation must match the trusted old and current wording, "
                         "watches and altitude")


def lookup_status(context, key, proof_status, why, baseline):
    """Describe recorded proof without running tests or trusting a new confirmation."""
    if proof_status == "missing" or proof_status == "failed":
        return proof_status, why
    if baseline is None:
        return "unverified", "trusted git baseline unavailable"
    old_scenarios, old_records = baseline
    old = old_scenarios.get(key)
    if old is None:
        return proof_status, why
    current = context.current[key]
    old_record = old_records.get(key, {})
    if old["status"] == "draft" and not old_record.get("proof"):
        return proof_status, why
    record = context.evidence["scenarios"][key]
    if added_confirmations(key, old_record, record):
        return "stale", "scenario wording changed; proof owed until the wording confirmation is approved"
    if scenario_hash(old["fields"]) != scenario_hash(current["fields"]):
        old_proof = old_record.get("proof") or {}
        if (proof_status != "proven" or verdict(key, old, old_record, historical=True)[0] != "proven"
                or not behaviour_changed(old_proof["witnesses"], record["proof"]["witnesses"])):
            return "stale", "scenario wording changed; proof owed"
    return proof_status, why


def trusted_confirmations(context, key, baseline):
    if baseline is None:
        return []
    _, records = baseline
    current_hash = scenario_hash(context.current[key]["fields"])
    return [entry for entry in records.get(key, {}).get("confirmations", []) if entry["to"] == current_hash]


def check_evidence(context, ref=None, *, replay_only=False, report=print):
    """Check local proof. CI can replay watches while a separate job verifies approval."""
    old_scenarios, old_records = local_baseline(context, ref)
    current, records = context.current, context.records
    if old_records.keys() - records.keys():
        raise ValueError("evidence.json must retain every scenario ID in the trusted baseline")
    if old_scenarios.keys() - current.keys() - {
        key for key, record in records.items() if record.get("retired")
    }:
        raise ValueError("missing scenario ID from the trusted baseline; record its retirement explicitly")
    proposed = dict(confirmation_changes(old_records, records, old_scenarios, current))
    for key, difference in proposed.items():
        report(f"{key}: wording confirmation changes the agreement\n{difference}")
    for record in records.values():
        for confirmation in record.get("confirmations", []):
            validate_confirmation(confirmation)
    for key in proposed:
        validate_proposal(key, old_scenarios.get(key), current.get(key), old_records.get(key, {}), records[key])
        if not replay_only:
            raise ValueError(f"{key}: wording confirmation needs an authorised GitHub Approve review on this exact PR head")
        report(f"{key}: replay only. Wording confirmation still needs a separate GitHub review check.")
    words_changed = {
        key for key in old_scenarios.keys() & current.keys()
        if scenario_hash(old_scenarios[key]["fields"]) != scenario_hash(current[key]["fields"])
    }
    for key in sorted(words_changed - proposed.keys()):
        report(f"{key}: scenario wording changed\n{wording_diff(old_scenarios[key], current[key])}")
    for key in sorted(records.keys() | current.keys()):
        record = records.get(key, {})
        old_record = old_records.get(key, {})
        if old_record.get("retired") and record.get("retired") != old_record["retired"]:
            raise ValueError(f"{key}: the trusted baseline has retired this scenario ID")
        if key not in current:
            continue
        old = old_scenarios.get(key)
        if (current[key]["status"] == "draft" and not record.get("proof")
                and not old_record.get("proof") and (not old or old["status"] == "draft")):
            continue
        proof_status, reason = verdict(key, current[key], record)
        if proof_status != "proven":
            raise ValueError(f"{key}: {proof_status}: {reason}")
        proof = record["proof"]
        if (key in old_records and key not in proposed
                and (old_record.get("proof") or not old or old["status"] != "draft")):
            if not old or verdict(key, old, old_record, historical=True)[0] != "proven":
                raise ValueError(f"{key}: missing prior proof in the trusted baseline")
            old_proof = old_record["proof"]
            if (old_proof["wordsHash"] != proof["wordsHash"]
                    and not behaviour_changed(old_proof["witnesses"], proof["witnesses"])):
                raise ValueError(f"{key}: changed scenario needs a new watched mutation that fails a changed "
                                 "behavioural assertion, or approved wording-only confirmation")
        if context.run_watches(key) != proof["witnesses"]:
            raise ValueError(f"{key}: a mutation or watched assertion changed since the recorded proof")
