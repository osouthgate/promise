"""The five verbs (SKILL.md § Verbs): orient.py routes a verb to one of its modes.

Run from the repo root:

    python3 -m unittest discover -s tests -v
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SKILL = REPO / "skills" / "promise"
sys.path.insert(0, str(SKILL / "scripts"))
import orient  # noqa: E402


def route(text: str):
    verb, mode, _signals, _warnings, ambiguous = orient.suggest_verb_and_mode(text, [], None)
    return verb, mode, ambiguous


class Verbs(unittest.TestCase):
    def test_every_mode_has_one_verb(self) -> None:
        self.assertEqual(sorted(orient.MODE_VERB), sorted(orient.RECOGNISED_MODES))

    def test_a_verb_alone_runs_its_default(self) -> None:
        for verb, mode in (("map", "onboard"), ("plan", "new"), ("build", "arm"), ("prove", "reconcile"),
                           ("setup", "doctor")):
            with self.subTest(verb=verb):
                self.assertEqual(route(verb), (verb, mode, False))

    def test_the_rest_picks_a_mode_inside_the_verb(self) -> None:
        self.assertEqual(route("prove we shipped PR 12")[:2], ("prove", "reconcile"))
        self.assertEqual(route("map backfill the map")[:2], ("map", "backfill"))
        self.assertEqual(route("setup upgrade promise")[:2], ("setup", "upgrade"))

    def test_a_rest_outside_the_verb_is_ambiguous(self) -> None:
        self.assertEqual(route("map the product"), ("map", "onboard", True))

    def test_build_is_also_a_product_word(self) -> None:
        self.assertEqual(route("build a search page")[:2], ("plan", "new"))

    def test_a_mode_word_still_works_and_names_its_verb(self) -> None:
        self.assertEqual(route("reconcile")[:2], ("prove", "reconcile"))
        self.assertEqual(route("intake these bugs")[:2], ("prove", "intake"))

    def test_a_named_scenario_is_prove_reconcile(self) -> None:
        cap = {"rowIdPattern": "^CAP-[0-9]+$"}
        for text in ("scenario CAP-1.a", "is CAP-1.a proven?", "renew the proof for CAP-1.a", "prove CAP-1.a"):
            with self.subTest(text=text):
                verb, mode, _s, _w, ambiguous = orient.suggest_verb_and_mode(text, [], cap)
                self.assertEqual((verb, mode, ambiguous), ("prove", "reconcile", False))
        self.assertEqual(orient.suggest_verb_and_mode("CAP-1", [], cap)[1], "intake")
        self.assertEqual(orient.suggest_verb_and_mode("write the PR description for CAP-1.a", [], cap)[1], "pr")
        self.assertEqual(orient.suggest_verb_and_mode("version 1.2 of CAP-1x.a", [], cap)[1], "new")

    def test_every_mode_names_its_file(self) -> None:
        self.assertEqual(orient.MODE_FILE["arm"], "verbs/build.md")
        for mode, path in orient.MODE_FILE.items():
            with self.subTest(mode=mode):
                self.assertTrue((SKILL / path).is_file(), path)

    def test_the_router_shows_five_verbs_and_three_sizes(self) -> None:
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        for verb in orient.VERBS:
            self.assertIn(f"| **{verb}** |", text)
        self.assertNotIn("| **small** |", text)
        self.assertNotIn("| **deferred** |", text)


if __name__ == "__main__":
    unittest.main()
