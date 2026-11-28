"""Tests for the feature tree: Gherkin files a person owns, checked against the map.

Run from the repo root:

    python3 -m unittest discover -s tests -v

Each test copies examples/feature-tree to a temporary folder, changes one
thing, and runs the starter map's capability_find.py on it.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
FIND = REPO / "skills" / "promise" / "templates" / "starter-map" / "capability_find.py"
EXAMPLE = REPO / "examples" / "feature-tree"
MINIMAP = REPO / "examples" / "minimap" / "map.json"


def run(map_path: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(FIND), "--map", str(map_path), *args],
                          capture_output=True, text=True, timeout=60)


class FeatureTreeTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "feature-tree"
        shutil.copytree(EXAMPLE, self.root)
        self.map = self.root / "map.json"
        self.features = self.root / "features" / "01-tasks"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def data(self) -> dict:
        return json.loads(self.map.read_text(encoding="utf-8"))

    def save(self, data: dict) -> None:
        self.map.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def edit(self, name: str, old: str, new: str) -> None:
        path = self.features / name
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text)
        path.write_text(text.replace(old, new), encoding="utf-8")

    def check(self) -> subprocess.CompletedProcess:
        return run(self.map, "--check")

    def test_example_checks_clean(self) -> None:
        proc = self.check()
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_flat_features_map_still_checks(self) -> None:
        proc = run(MINIMAP, "--check")
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_subfeature_without_feature_fails(self) -> None:
        data = self.data()
        del data["rows"][0]["feature"]
        self.save(data)
        proc = self.check()
        self.assertEqual(proc.returncode, 1)
        self.assertIn("SUBFEATURE_NO_FEATURE", proc.stderr)

    def test_subfeature_not_in_tree_fails(self) -> None:
        data = self.data()
        data["rows"][0]["subfeature"] = "tasks.nowhere"
        self.save(data)
        proc = self.check()
        self.assertEqual(proc.returncode, 1)
        self.assertIn("SUBFEATURE_UNKNOWN", proc.stderr)

    def test_subfeature_under_other_feature_fails(self) -> None:
        other = self.root / "features" / "02-search"
        other.mkdir()
        (other / "README.md").write_text("# Search\n\nFinding a task by its words.\n", encoding="utf-8")
        (other / "results.feature").write_text("Feature: Results\n  The list a search returns.\n", encoding="utf-8")
        data = self.data()
        data["rows"][0]["feature"] = "search"
        self.save(data)
        proc = self.check()
        self.assertEqual(proc.returncode, 1)
        self.assertIn("SUBFEATURE_WRONG_FEATURE", proc.stderr)

    def test_subfeature_with_no_tree_fails(self) -> None:
        data = self.data()
        del data["tree"]
        data["features"] = [{"id": "tasks", "name": "Tasks", "plain": "Things to do."}]
        self.save(data)
        proc = self.check()
        self.assertEqual(proc.returncode, 1)
        self.assertIn("SUBFEATURE_UNKNOWN", proc.stderr)

    def test_row_without_subfeature_is_legal_and_reported(self) -> None:
        data = self.data()
        del data["rows"][0]["subfeature"]
        self.save(data)
        self.edit("02-assignment.feature", "@CAP-1\n", "\n")
        proc = self.check()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        cov = run(self.map, "--coverage").stdout
        self.assertIn("## Rows with no sub-feature (1)", cov)
        self.assertIn("- CAP-1", cov)
        self.assertIn("## Rules not on the map yet (1)", cov)

    def test_hand_edited_list_fails(self) -> None:
        self.edit("README.md", "- [Task page]", "- [Task view]")
        proc = self.check()
        self.assertEqual(proc.returncode, 1)
        self.assertIn("TREE_LIST_DRIFT", proc.stderr)
        run(self.map, "--render")
        self.assertEqual(self.check().returncode, 0)

    def test_hand_written_list_without_markers_fails(self) -> None:
        readme = self.features / "README.md"
        readme.write_text("# Tasks\n\nThings to do.\n\n## Sub-features\n\n- Task page\n", encoding="utf-8")
        proc = self.check()
        self.assertEqual(proc.returncode, 1)
        self.assertIn("TREE_LIST_MISSING", proc.stderr)

    def test_words_that_differ_from_the_map_fail(self) -> None:
        self.edit("02-assignment.feature", "Then Ben sees the task", "Then Ben gets an email about the task")
        proc = self.check()
        self.assertEqual(proc.returncode, 1)
        self.assertIn("TREE_WORDS", proc.stderr)

    def test_rule_for_a_missing_row_fails(self) -> None:
        self.edit("02-assignment.feature", "@CAP-1\n", "@CAP-9\n")
        proc = self.check()
        self.assertEqual(proc.returncode, 1)
        self.assertIn("TREE_RULE_NO_ROW", proc.stderr)

    def test_verdict_tag_must_match_the_map(self) -> None:
        self.edit("02-assignment.feature", "@CAP-1\n", "@CAP-1 @proven\n")
        proc = self.check()
        self.assertEqual(proc.returncode, 1)
        self.assertIn("TREE_VERDICT", proc.stderr)

    def test_tree_and_features_list_both_fail(self) -> None:
        data = self.data()
        data["features"] = [{"id": "tasks", "name": "Tasks", "plain": "Things to do."}]
        self.save(data)
        proc = self.check()
        self.assertEqual(proc.returncode, 1)
        self.assertIn("TREE_AND_FEATURES", proc.stderr)

    def test_scenario_outside_a_rule_fails(self) -> None:
        path = self.features / "01-task-page.feature"
        path.write_text(path.read_text(encoding="utf-8")
                        + "\n  Scenario: Mark done\n    Given a task\n    When Ana marks it done\n"
                          "    Then it leaves her list\n", encoding="utf-8")
        proc = self.check()
        self.assertEqual(proc.returncode, 1)
        self.assertIn("TREE_LOOSE_SCENARIO", proc.stderr)

    def test_page_lists_scenarios_and_proof(self) -> None:
        proc = run(self.map, "--page", "tasks.assignment")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("# Tasks › Assignment", proc.stdout)
        self.assertIn("Verdict: **not-built**", proc.stdout)
        self.assertIn("| perception | no |", proc.stdout)
        data = self.data()
        data["rows"][0]["e2eTests"] = ["e2e/assign.spec.ts::assignee is told"]
        self.save(data)
        self.assertIn("| perception | yes |", run(self.map, "--page", "tasks.assignment").stdout)
        self.assertEqual(run(self.map, "--page", "tasks.nowhere").returncode, 2)

    def test_coverage_names_gaps(self) -> None:
        cov = run(self.map, "--coverage").stdout
        self.assertIn("## Sub-features with no row (1)\n\n- tasks.task-page", cov)
        self.assertIn("## Perception scenarios with no browser test (1)\n\n- CAP-1.1", cov)

    def test_not_a_user_job_leaves_the_gap_list(self) -> None:
        path = self.features / "01-task-page.feature"
        path.write_text(path.read_text(encoding="utf-8").replace(
            "# No capability yet.", "# not a user job: the page only hosts other sub-features\n  # No capability yet."),
            encoding="utf-8")
        self.assertIn("## Sub-features with no row (0)", run(self.map, "--coverage").stdout)

    def test_tree_ids_drop_the_order_prefix(self) -> None:
        tree = json.loads(run(self.map, "--tree").stdout)
        self.assertEqual(tree[0]["id"], "tasks")
        self.assertEqual([s["id"] for s in tree[0]["subfeatures"]], ["tasks.task-page", "tasks.assignment"])
        self.assertEqual(tree[0]["subfeatures"][1]["rows"], ["CAP-1"])

    def test_render_adds_a_missing_list(self) -> None:
        readme = self.features / "README.md"
        readme.write_text("# Tasks\n\nThings to do.\n", encoding="utf-8")
        self.assertIn("TREE_LIST_MISSING", self.check().stderr)
        self.assertEqual(run(self.map, "--render").returncode, 0)
        self.assertIn("- [Assignment](02-assignment.feature)", readme.read_text(encoding="utf-8"))
        self.assertEqual(self.check().returncode, 0, self.check().stderr)

    def test_a_lone_marker_fails(self) -> None:
        self.edit("README.md", "<!-- /promise:subfeatures -->\n", "")
        self.assertIn("TREE_LIST_MARKER", self.check().stderr)

    def test_a_malformed_row_is_a_problem_not_a_crash(self) -> None:
        data = self.data()
        data["rows"][0]["subfeature"] = ["tasks.assignment"]
        data["rows"].append({"id": ["x"]})
        self.save(data)
        proc = self.check()
        self.assertEqual(proc.returncode, 1)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertIn("SUBFEATURE_NOT_TEXT", proc.stderr)

    def test_an_unreadable_file_is_a_problem_and_search_still_works(self) -> None:
        (self.features / "03-bad.feature").write_bytes(b"Feature: Caf\xe9\n  Bad bytes.\n")
        (self.features / "04-folder.feature").mkdir()
        proc = self.check()
        self.assertEqual(proc.returncode, 1)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertIn("TREE_READ", proc.stderr)
        self.assertEqual(run(self.map, "assign").returncode, 0)

    def test_two_files_with_one_id_fail(self) -> None:
        shutil.copy(self.features / "01-task-page.feature", self.features / "03-task-page.feature")
        self.assertIn("TREE_ID_TWICE", self.check().stderr)

    def test_a_bom_is_read(self) -> None:
        path = self.features / "02-assignment.feature"
        path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes())
        self.assertEqual(self.check().returncode, 0, self.check().stderr)

    def test_not_a_user_job_is_on_neither_gap_list(self) -> None:
        path = self.features / "01-task-page.feature"
        path.write_text(path.read_text(encoding="utf-8") + "  # not a user job: hosts other pages\n",
                        encoding="utf-8")
        cov = run(self.map, "--coverage").stdout
        self.assertIn("## Sub-features with no proven row (1)\n\n- tasks.assignment\n", cov)

    def test_order_is_numeric(self) -> None:
        shutil.move(str(self.features / "01-task-page.feature"), str(self.features / "10-task-page.feature"))
        shutil.move(str(self.features / "02-assignment.feature"), str(self.features / "2-assignment.feature"))
        tree = json.loads(run(self.map, "--tree").stdout)
        self.assertEqual([s["id"] for s in tree[0]["subfeatures"]], ["tasks.assignment", "tasks.task-page"])

    def test_rule_title_must_match_the_row_title(self) -> None:
        self.edit("02-assignment.feature", "Rule: Assign a task to a teammate", "Rule: Delete everything")
        self.assertIn("TREE_TITLE", self.check().stderr)

    def test_row_tag_on_a_scenario_fails(self) -> None:
        self.edit("02-assignment.feature", "    Scenario: Only a member", "    @CAP-1\n    Scenario: Only a member")
        self.assertIn("belongs on the Rule", self.check().stderr)

    def test_page_lists_the_cited_tests(self) -> None:
        data = self.data()
        data["rows"][0]["tests"] = ["tests/assign.test.ts::rejects an outsider"]
        self.save(data)
        page = run(self.map, "--page", "tasks.assignment").stdout
        self.assertIn("- `tests`: tests/assign.test.ts::rejects an outsider", page)
        self.assertIn("no such sub-feature: tasks.02-assignment (the ids drop",
                      run(self.map, "--page", "tasks.02-assignment").stderr)

    def test_tree_commands_need_a_tree(self) -> None:
        self.assertEqual(run(MINIMAP, "--coverage").returncode, 2)


if __name__ == "__main__":
    unittest.main()
