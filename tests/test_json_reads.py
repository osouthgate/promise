"""JSON opened as UTF-8 drops a file that starts with a BOM, or skips the check.

check.py caught ValueError from json.load and reported "service policies not
checked", so a PowerShell BOM made the policy check pass by not running
(a51cf27). utf-8-sig drops one leading BOM and leaves the rest of the file.
upgrade.py keeps the BOM bytes and strips it in the same function; that stays.
"""

from __future__ import annotations

import ast
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "skills" / "promise" / "scripts"
ROOTS = (REPO / "skills", REPO / "hooks", REPO / ".github" / "scripts")


def _encoding(call: ast.Call):
    for keyword in call.keywords:
        if keyword.arg == "encoding" and isinstance(keyword.value, ast.Constant):
            return keyword.value.value
    return None


def _is_open(call: ast.Call) -> bool:
    return isinstance(call.func, ast.Name) and call.func.id == "open"


def _is_read_text(call: ast.Call) -> bool:
    return isinstance(call.func, ast.Attribute) and call.func.attr == "read_text"


def _is_json_read(call: ast.Call) -> bool:
    func = call.func
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id == "json":
        return func.attr in ("load", "loads")
    return isinstance(func, ast.Name) and func.id == "read_ledger"


def _reads_utf8(node: ast.AST) -> bool:
    for child in ast.walk(node):
        if isinstance(child, ast.Call) and (_is_open(child) or _is_read_text(child)) and _encoding(child) == "utf-8":
            return True
    return False


def _strips_bom(fn: ast.AST) -> bool:
    for child in ast.walk(fn):
        if not isinstance(child, ast.Call) or not isinstance(child.func, ast.Attribute):
            continue
        if child.func.attr != "lstrip":
            continue
        for arg in child.args:
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and "\ufeff" in arg.value:
                return True
    return False


def json_bom_problems(source: str, path: str) -> list[str]:
    """Functions that parse JSON from a UTF-8 read and do not drop a BOM.

    The message names the fix.
    """
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return [f"{path}: cannot parse: {exc}"]
    problems = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) or _strips_bom(node):
            continue
        hit = False
        for child in ast.walk(node):
            if not isinstance(child, ast.Call):
                continue
            if _is_json_read(child) and any(_reads_utf8(arg) for arg in child.args):
                hit = True
                break
            if _is_open(child) and _encoding(child) == "utf-8":
                if any(isinstance(later, ast.Call) and _is_json_read(later) for later in ast.walk(node)):
                    hit = True
                    break
        if hit:
            problems.append(
                f"{path}:{node.lineno}: {node.name} reads JSON with encoding \"utf-8\". "
                'Open it with encoding "utf-8-sig" so a leading BOM is dropped. '
                "check.py skipped service-policy validation when the map had a BOM (a51cf27)."
            )
    return problems


def scan_tree(root: Path = REPO) -> list[str]:
    problems = []
    for base in ROOTS:
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*.py")):
            problems.extend(json_bom_problems(path.read_text(encoding="utf-8"), str(path.relative_to(root))))
    return problems


def _show(rev: str, path: str) -> str:
    return subprocess.check_output(["git", "show", f"{rev}:{path}"], cwd=REPO, text=True)


class JsonReadsDropBom(unittest.TestCase):
    def test_the_tree_drops_a_bom_before_json(self) -> None:
        self.assertEqual(scan_tree(), [])

    def test_the_map_reader_before_a51cf27_is_rejected_and_the_fix_is_not(self) -> None:
        path = "skills/promise/scripts/check.py"
        broken = json_bom_problems(_show("a51cf27^", path), path)
        self.assertTrue(any("service_policies_run" in item and "utf-8-sig" in item for item in broken), broken)
        self.assertEqual(json_bom_problems(_show("a51cf27", path), path), [])

    def test_a_transcript_line_with_a_bom_is_still_a_record(self) -> None:
        if str(SCRIPTS) not in sys.path:
            sys.path.insert(0, str(SCRIPTS))
        import session_report

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "session.jsonl"
            path.write_bytes(b"\xef\xbb\xbf" + b'{"type": "user", "origin": {"kind": "human"}}\n')
            records = list(session_report.records(str(path)))
        self.assertEqual(records, [{"type": "user", "origin": {"kind": "human"}}])


if __name__ == "__main__":
    unittest.main()
