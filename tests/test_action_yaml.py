"""GitHub Actions rejects a plain scalar that contains ': '.

Unit tests used to read action.yml as text and never parsed it, so a description
that said "Size: tiny" stayed green while GitHub could not load the Action
(1.45.0 and 1.46.0, fixed in cb14d34 by folding the value with >-).
"""

from __future__ import annotations

import subprocess
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
BLOCK = {">", "|", ">-", "|-", ">+", "|+", ">|"}


def _strip_comment(value: str) -> str:
    if value[:1] in "'\"#":
        return "" if value.startswith("#") else value
    mark = value.find(" #")
    return value[:mark].rstrip() if mark != -1 else value


def plain_colon_problems(text: str, path: str) -> list[str]:
    """Lines whose unquoted YAML value contains ': '.

    The message names the fix. Fold with ``>-`` or wrap the value in quotes.
    """
    problems = []
    block_indent: int | None = None
    for number, line in enumerate(text.splitlines(), 1):
        if block_indent is not None:
            indent = len(line) - len(line.lstrip(" "))
            if line.strip() == "" or indent > block_indent:
                continue
            block_indent = None
        stripped = line.lstrip()
        if not stripped or stripped.startswith("#"):
            continue
        body = stripped[2:].lstrip() if stripped.startswith("- ") else stripped
        key, sep, value = body.partition(":")
        if sep != ":" or not key or not key.replace("-", "").replace("_", "").replace(".", "").isalnum():
            continue
        if key[:1] in "-?":
            continue
        indent = len(line) - len(stripped)
        value = _strip_comment(value.strip())
        if value in BLOCK:
            block_indent = indent
            continue
        if not value or value[0] in "'\"[{>*&!|>":
            continue
        if ": " in value:
            problems.append(
                f"{path}:{number}: plain YAML value contains ': ', which GitHub Actions rejects. "
                "Fold the value with >- or wrap it in quotes. "
                'This unloaded the Action at 1.45.0 and 1.46.0 (tiny-check description said "Size: tiny").'
            )
    return problems


def action_yaml_paths(root: Path = REPO) -> list[Path]:
    workflows = root / ".github" / "workflows"
    paths = [root / "action.yml", root / "skills" / "promise" / "templates" / "promise-ci.yml"]
    paths += sorted(workflows.glob("*.yml"))
    paths += sorted(workflows.glob("*.yaml"))
    return [path for path in paths if path.is_file()]


def _show(rev: str, path: str) -> str:
    return subprocess.check_output(["git", "show", f"{rev}:{path}"], cwd=REPO, text=True)


class ActionYamlPlainScalars(unittest.TestCase):
    def test_the_tree_github_parses_has_no_plain_colon(self) -> None:
        problems = []
        for path in action_yaml_paths():
            problems += plain_colon_problems(path.read_text(encoding="utf-8"), str(path.relative_to(REPO)))
        self.assertEqual(problems, [])

    def test_a_quoted_value_and_a_folded_block_may_contain_a_colon(self) -> None:
        text = 'description: "Size: tiny"\nother: >-\n  Size: tiny stays in the block\n'
        self.assertEqual(plain_colon_problems(text, "action.yml"), [])

    def test_the_1_46_0_description_is_rejected_and_the_fold_is_not(self) -> None:
        broken = plain_colon_problems(_show("cb14d34^", "action.yml"), "action.yml")
        self.assertEqual(len(broken), 1)
        self.assertIn("action.yml:26:", broken[0])
        self.assertIn(">-", broken[0])
        self.assertIn("Size: tiny", broken[0])
        self.assertEqual(plain_colon_problems(_show("cb14d34", "action.yml"), "action.yml"), [])


if __name__ == "__main__":
    unittest.main()
