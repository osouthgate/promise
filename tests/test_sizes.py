"""One SIZE_ALIASES map.

lint_github_text.py and session_report.py each had a copy. 549ff61 added
``small`` and ``deferred`` to both by hand. The next alias would land in one.
"""

from __future__ import annotations

import re
import subprocess
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCAN = (REPO / "skills" / "promise" / "scripts", REPO / "skills" / "promise" / "templates")
ASSIGN = re.compile(r"^SIZE_ALIASES\s*=")


def size_alias_problems(files: list[tuple[str, str]]) -> list[str]:
    """Assignments of SIZE_ALIASES outside sizes.py.

    The message names the fix.
    """
    problems = []
    for path, source in files:
        if Path(path).name == "sizes.py":
            continue
        for number, line in enumerate(source.splitlines(), 1):
            if ASSIGN.match(line):
                problems.append(
                    f"{path}:{number}: SIZE_ALIASES is defined in sizes.py. Import it. "
                    "A second dict had to be edited by hand when small and deferred were added (549ff61)."
                )
    return problems


def tree_files() -> list[tuple[str, str]]:
    files = []
    for base in SCAN:
        for path in sorted(base.rglob("*.py")):
            files.append((str(path.relative_to(REPO)), path.read_text(encoding="utf-8")))
    return files


def _show(rev: str, path: str) -> str:
    return subprocess.check_output(["git", "show", f"{rev}:{path}"], cwd=REPO, text=True)


class OneSizeAliasMap(unittest.TestCase):
    def test_only_sizes_py_assigns_the_map(self) -> None:
        self.assertEqual(size_alias_problems(tree_files()), [])
        source = (REPO / "skills" / "promise" / "scripts" / "sizes.py").read_text(encoding="utf-8")
        self.assertIn('SIZE_ALIASES = {"feature": "capability", "small": "capability", "deferred": "build-first"}', source)

    def test_549ff61_still_has_two_maps(self) -> None:
        files = [
            ("skills/promise/scripts/lint_github_text.py", _show("549ff61", "skills/promise/scripts/lint_github_text.py")),
            ("skills/promise/scripts/session_report.py", _show("549ff61", "skills/promise/scripts/session_report.py")),
        ]
        problems = size_alias_problems(files)
        self.assertEqual(len(problems), 2)
        self.assertTrue(all("sizes.py" in item and "549ff61" in item for item in problems))

    def test_aliases_canonicalise(self) -> None:
        import sys
        scripts = str(REPO / "skills" / "promise" / "scripts")
        if scripts not in sys.path:
            sys.path.insert(0, scripts)
        import sizes
        self.assertEqual(sizes.canonical_size("small"), "capability")
        self.assertEqual(sizes.canonical_size("feature"), "capability")
        self.assertEqual(sizes.canonical_size("deferred"), "build-first")
        self.assertEqual(sizes.canonical_size("tiny"), "tiny")


if __name__ == "__main__":
    unittest.main()
