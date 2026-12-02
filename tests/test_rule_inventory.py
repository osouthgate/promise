"""No rule is lost when mode files move or merge.

tests/rule_inventory.json lists each rule line and each Writes: line of the
mode files, with the file that now holds it (its home). The check is word for
word, after whitespace is collapsed. A rule that leaves on purpose has home
"removed" and a reason. Each rule line in a mode file must be in the list, so a
new rule is added on purpose too. This check is for the time the files move;
after that, it can check ids and key phrases only."""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent / "skills" / "promise"
INVENTORY = json.loads((Path(__file__).resolve().parent / "rule_inventory.json").read_text(encoding="utf-8"))["rules"]
RULE = re.compile(r"\bnever\b|refuse|must not|\bonly\b.*human|invariant", re.IGNORECASE)


def flat(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


class RuleInventory(unittest.TestCase):
    def test_each_rule_is_word_for_word_in_its_home(self) -> None:
        homes = {}
        for rule in INVENTORY:
            with self.subTest(rule=rule["id"]):
                if rule["home"] == "removed":
                    self.assertTrue(rule.get("reason"), "a removed rule needs the reason the owner approved")
                    continue
                if rule["home"] not in homes:
                    homes[rule["home"]] = flat((SKILL / rule["home"]).read_text(encoding="utf-8"))
                self.assertIn(flat(rule["text"]), homes[rule["home"]], f"{rule['id']} is not in {rule['home']}")

    def test_each_rule_line_in_a_mode_file_is_listed(self) -> None:
        listed = {flat(r["text"]) for r in INVENTORY}
        for path in sorted([*(SKILL / "modes").glob("*.md"), *(SKILL / "verbs").glob("*.md")]):
            for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if line.startswith("Writes:") or RULE.search(line):
                    with self.subTest(line=f"{path.name}:{n}"):
                        self.assertIn(flat(line), listed, "a new rule or write boundary: add it to rule_inventory.json")

    def test_ids_are_unique(self) -> None:
        ids = [r["id"] for r in INVENTORY]
        self.assertEqual(len(ids), len(set(ids)))


if __name__ == "__main__":
    unittest.main()


MAP_WRITERS = re.compile(r"adapter\.py\"?\s+learn\b|`learn`\s+runs|\brefs sync\b")
READ_ONLY_FOR_MAP = re.compile(r"^Writes: (nothing|.*\bNever the map\b)", re.MULTILINE)


class WriteBoundary(unittest.TestCase):
    def test_a_mode_that_never_writes_the_map_runs_no_map_writer(self) -> None:
        checked = 0
        for path in sorted([*(SKILL / "modes").glob("*.md"), *(SKILL / "verbs").glob("*.md")]):
            text = path.read_text(encoding="utf-8")
            if not READ_ONLY_FOR_MAP.search(text):
                continue
            checked += 1
            with self.subTest(mode=path.name):
                self.assertIsNone(MAP_WRITERS.search(text), f"{path.name} promises no map write but runs a map writer")
        self.assertGreaterEqual(checked, 5)
