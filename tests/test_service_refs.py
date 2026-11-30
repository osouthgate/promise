"""Service policy references in the map check and on the sub-feature page.

The starter reader's --check fails a row that names a service policy the map
does not define, so CI's map checks catch it. service_report.py exits 1 for the
same fault, with or without --strict."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
READER = REPO / "skills" / "promise" / "templates" / "starter-map" / "capability_find.py"
SERVICE = REPO / "skills" / "promise" / "scripts" / "service_report.py"
POLICY = json.loads((REPO / "examples" / "service-targets" / "map.json").read_text(encoding="utf-8"))[
    "servicePolicies"][0]


class ServiceRefs(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        shutil.copytree(REPO / "examples" / "feature-tree", self.root / "tree")
        self.map = self.root / "tree" / "map.json"

    def write(self, refs, policies=(POLICY,)) -> None:
        data = json.loads(self.map.read_text(encoding="utf-8"))
        data["servicePolicies"] = None if policies is None else list(policies)
        data["rows"][0]["servicePolicyRefs"] = refs
        self.map.write_text(json.dumps(data), encoding="utf-8")

    def run_py(self, script: Path, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(script), "--map", str(self.map), *args],
                              capture_output=True, text=True, encoding="utf-8")

    def test_a_known_reference_passes_and_shows_on_the_page(self) -> None:
        self.write([POLICY["id"]])
        self.assertEqual(self.run_py(READER, "--check").returncode, 0)
        page = self.run_py(READER, "--page", "tasks.assignment").stdout
        self.assertIn(f"Service policies: `{POLICY['id']}` ({POLICY['kind']})", page)
        command = f"service_report.py --map {self.map} --row CAP-1"
        self.assertIn(f"Evidence: `{command}`.", page)
        shown = subprocess.run([sys.executable, str(SERVICE), *command.split()[1:]], capture_output=True)
        self.assertEqual(shown.returncode, 0, shown.stderr)  # the command on the page runs as shown

    def test_a_malformed_policy_id_does_not_break_the_page(self) -> None:
        self.write([POLICY["id"]], (POLICY, {"id": ["not", "a", "string"], "kind": "assessment"}))
        page = self.run_py(READER, "--page", "tasks.assignment")
        self.assertEqual(page.returncode, 0, page.stderr)
        self.assertIn(f"`{POLICY['id']}` ({POLICY['kind']})", page.stdout)

    def test_an_unknown_reference_fails_the_map_check(self) -> None:
        self.write(["nope"])
        result = self.run_py(READER, "--check")
        self.assertEqual(result.returncode, 1)
        self.assertIn("SERVICE_REF: CAP-1 names service policy 'nope', which servicePolicies does not define",
                      result.stderr)
        self.assertEqual(self.run_py(SERVICE, "--policies-only").returncode, 1)  # no --strict needed

    def test_bad_shapes_fail_the_map_check(self) -> None:
        for refs, policies, code in (
            ("search", (POLICY,), "SERVICE_REF: CAP-1 servicePolicyRefs is not a list"),
            ([POLICY["id"], POLICY["id"]], (POLICY,), "names service policy 'interactive-search' twice"),
            ([POLICY["id"]], (POLICY, POLICY), "SERVICE_POLICIES: policy id 'interactive-search' is used twice"),
            ([POLICY["id"]], ({"kind": "quantitative"},), "SERVICE_POLICIES: each service policy needs a string id"),
            ([], None, "SERVICE_POLICIES: servicePolicies is not a list"),
        ):
            with self.subTest(code=code):
                self.write(refs, policies)
                result = self.run_py(READER, "--check")
                self.assertEqual(result.returncode, 1)
                self.assertIn(code, result.stderr)

    def test_a_map_without_service_policies_is_unchanged(self) -> None:
        self.assertEqual(self.run_py(READER, "--check").returncode, 0)
        self.assertNotIn("Service policies", self.run_py(READER, "--page", "tasks.assignment").stdout)


if __name__ == "__main__":
    unittest.main()
