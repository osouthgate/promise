"""Exercise the agent's default lookup path with a product-sized register."""

import ast
import json
import os
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class OutcomeSearchBudgetTests(unittest.TestCase):
    def search(self, docs, *args, encoding="utf-8"):
        script = ROOT / "skills/promise/scripts/outcome_rows.py"
        return subprocess.run(
            [sys.executable, script, "--search", "digest", "--dir", docs, *args],
            capture_output=True,
            check=True,
            env={**os.environ, "PYTHONIOENCODING": encoding},
        )

    def test_document_paths_round_trip_when_stdout_cannot_encode_them(self):
        with tempfile.TemporaryDirectory() as tmp:
            docs = Path(tmp)
            paths = [(docs / "café.md", "ascii")]
            if os.name == "posix" and "\udcff" in os.fsdecode(b"\xff"):
                paths.append((docs / os.fsdecode(b"bad-\xff.md"), "utf-8"))
            for path, encoding in paths:
                with self.subTest(path=repr(path), encoding=encoding):
                    path.write_text("## 0. TLDR\n\n**Rules:**\n- Daily digest. → AT-1\n", encoding="utf-8")
                    data = self.search(docs, "--json", encoding=encoding)
                    self.assertEqual(json.loads(data.stdout)[0]["doc"], str(path))
                    human = self.search(docs, encoding=encoding).stdout.decode(encoding)
                    quoted_path = human.split(" rule 1 ", 1)[0]
                    self.assertEqual(ast.literal_eval(quoted_path), str(path))
                    path.unlink()

    def test_search_measures_stdout_encoding(self):
        with tempfile.TemporaryDirectory() as tmp:
            docs = Path(tmp)
            for index in range(5):
                (docs / f"{index}.md").write_text(
                    "## 0. TLDR\n\n**Rules:**\n- Daily digest " + "a" * 1200 + ". → AT-1\n",
                    encoding="utf-8",
                )
            data = self.search(docs, "--json", encoding="utf-16")
            self.assertLess(len(data.stdout), 2000)
            self.assertEqual(len(json.loads(data.stdout)), 5)

    @unittest.skipUnless(os.name == "posix", "requires paths longer than Windows MAX_PATH")
    def test_reports_a_match_with_a_locator_longer_than_the_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            docs = Path(tmp).joinpath(*(["d" * 200] * 10))
            docs.mkdir(parents=True)
            (docs / "digest.md").write_text("## 0. TLDR\n\n**Rules:**\n- Daily digest. → AT-1\n", encoding="utf-8")
            data = self.search(docs, "--json")
            self.assertEqual(json.loads(data.stdout), [])
            self.assertIn(b"omitted 1 ranked search match", data.stderr)

    def test_inline_and_file_search_bound_ranked_unicode_results(self):
        script = Path(__file__).resolve().parents[1] / "skills/promise/scripts/outcome_rows.py"
        with tempfile.TemporaryDirectory() as tmp:
            docs = Path(tmp) / "docs"
            docs.mkdir()
            query_file = Path(tmp) / "query.txt"
            query_file.write_text("digest\n", encoding="utf-8")
            text = 'The daily digest keeps "quoted" previews with 🐈. ' + '🐈"\\' * 1500
            for number in reversed(range(300)):
                (docs / f"outcome-{number:03}.md").write_text(
                    "# Daily digest\n\n## 0. TLDR\n\n## 6. Acceptance\n\n"
                    "| # | Given | When | Then |\n"
                    "|---|-------|------|------|\n"
                    f"| AT-1 | A member | They sign in | {text} |\n",
                    encoding="utf-8",
                )
            expected = [str(docs / f"outcome-{number:03}.md") for number in range(5)]
            for output_flag in ((), ("--json",)):
                outputs = []
                for query_args in (("--search", "digest"), ("--search-file", query_file)):
                    with self.subTest(query_args=query_args, output_flag=output_flag):
                        result = subprocess.run(
                            [sys.executable, script, *query_args, "--dir", docs, *output_flag],
                            capture_output=True,
                            check=True,
                        )
                        self.assertLess(len(result.stdout), 2000)
                        output = result.stdout.decode("utf-8")
                        outputs.append(output)
                        if output_flag:
                            hits = json.loads(output)
                            self.assertEqual([hit["doc"] for hit in hits], expected)
                            for hit in hits:
                                self.assertEqual(set(hit), {"doc", "kind", "id", "score", "text"})
                                self.assertEqual((hit["kind"], hit["id"], hit["score"]), ("row", "AT-1", 1.0))
                                self.assertIn("🐈", hit["text"])
                                self.assertTrue(text.startswith(hit["text"]))
                        else:
                            lines = output.splitlines()
                            self.assertEqual(len(lines), 5)
                            for line, doc in zip(lines, expected):
                                self.assertTrue(line.startswith(f"{doc} AT-1 1.00 The daily digest"))
                self.assertEqual(outputs[0], outputs[1])


ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills/promise"
READER = SKILL / "templates/starter-map/capability_find.py"
ADAPTER = SKILL / "scripts/adapter.py"
ORIENT = SKILL / "scripts/orient.py"


class LookupBudgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.project = Path(cls.temp.name)
        docs = cls.project / "docs"
        docs.mkdir()
        rows = []
        for number in range(300):
            title = f"Archive task {number}"
            (docs / f"task-{number}.md").write_text(
                f"# {title}\n\nStatus: agreed\nDecision policy: auto\n\n## 0. TLDR\n", encoding="utf-8"
            )
            rows.append({"id": f"CAP-{number + 1}", "title": title, "story": "Archive a task",
                         "subfeature": "tasks.archive", "verdict": "under-proven",
                         "scenarios": [{"given": "A member owns a task", "when": "they archive it",
                                        "then": "they see it archived"}],
                         "tests": ["test_archive.py::test_archive_" + "a" * 4500]})
        cls.register = cls.project / "map.json"
        cls.register.write_text(json.dumps({"rows": rows}), encoding="utf-8")
        # An installed project can keep its old reader, including text results.
        (cls.project / "old_reader.py").write_text(
            "import json, pathlib, sys\n"
            "rows = json.loads(pathlib.Path('map.json').read_text())['rows']\n"
            "if sys.argv[1] == '--row':\n"
            "    print(json.dumps(next(r for r in rows if r['id'] == sys.argv[2])))\n"
            "elif sys.argv[1] == 'text':\n"
            "    print('custom reader: archive a task')\n"
            "elif sys.argv[1] == 'error':\n"
            "    print(json.dumps(rows[:1]))\n"
            "    sys.exit(2)\n"
            "else:\n"
            "    print(json.dumps(rows))\n", encoding="utf-8")
        (cls.project / "recipe.md").touch()
        config = {"version": 1, "docsHome": "docs", "map": {
            "recipe": "recipe.md", "find": "python3 old_reader.py", "row": "python3 old_reader.py --row",
            "nextId": "python3 old_reader.py --next-id", "rowIdPattern": "^CAP-[0-9]+$",
            "lanes": {"data": "tests[]"}, "checks": ["python3 old_reader.py --check"]}}
        (cls.project / "promise.config.json").write_text(json.dumps(config), encoding="utf-8")

    def cli(self, script, *args, expected=0, stdout_encoding=None):
        env = None if stdout_encoding is None else dict(os.environ, PYTHONIOENCODING=stdout_encoding)
        result = subprocess.run([sys.executable, script, *args], capture_output=True, cwd=self.project, env=env)
        self.assertEqual(result.returncode, expected, result.stderr)
        return result.stdout

    def test_startup_counts_and_bounds_matching_docs(self):
        for args in ((), ("--input", "revise Archive task 299")):
            data = self.cli(ORIENT, "--cwd", self.project, *args)
            self.assertLessEqual(len(data), 4000)
            state = json.loads(data)
            self.assertEqual(state["existingDocCounts"]["agreed"], 300)
            self.assertLessEqual(len(state["existingDocs"]), 5)
            if args:
                self.assertEqual(state["existingDocs"][0]["title"], "Archive task 299")
            else:
                self.assertEqual(state["existingDocs"], [])

    def test_startup_ranks_matches_before_taking_five(self):
        query = ", ".join(f"Archive task {number}" for number in (*range(6), 299))
        state = json.loads(self.cli(ORIENT, "--cwd", self.project, "--input", query))
        self.assertEqual(state["existingDocCounts"], {"agreed": 300})
        self.assertGreater(state["existingDocMatches"], 5)
        self.assertEqual(len(state["existingDocs"]), 5)
        self.assertEqual(state["existingDocs"][0]["title"], "Archive task 299")

    def test_starter_and_copied_reader_show_ranked_previews(self):
        outputs = [self.cli(READER, "--map", self.register, "archive a task"),
                   self.cli(ADAPTER, "find", "archive a task")]
        for output in outputs:
            self.assertLessEqual(len(output), 2000)
            hits = json.loads(output)
            self.assertEqual([hit["id"] for hit in hits], [f"CAP-{n}" for n in range(1, 6)])
            self.assertEqual(set(hits[0]), {"id", "title", "subfeature", "verdict", "score", "why"})
            self.assertEqual(hits[0]["title"], "Archive task 0")

    def test_bounded_json_stays_utf8_with_utf32_stdout(self):
        data = self.cli(ORIENT, "--cwd", self.project, "--input", "Archive task 299", stdout_encoding="utf-32")
        self.assertLessEqual(len(data), 4000)
        self.assertEqual(json.loads(data.decode("utf-8"))["existingDocs"][0]["title"], "Archive task 299")
        for script, args in ((READER, ("--map", self.register, "archive a task")),
                             (ADAPTER, ("find", "archive a task"))):
            with self.subTest(script=script):
                data = self.cli(script, *args, stdout_encoding="utf-32")
                self.assertLessEqual(len(data), 2000)
                self.assertEqual([hit["id"] for hit in json.loads(data.decode("utf-8"))],
                                 [f"CAP-{n}" for n in range(1, 6)])

    def test_large_matching_title_does_not_flood_startup(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "docs").mkdir()
            (project / "docs/needle.md").write_text(
                "# " + "🐈" * 2000 + "\nStatus: draft\n\n## 0. TLDR\n", encoding="utf-8")
            (project / "promise.config.json").write_text('{"version":1,"docsHome":"docs"}', encoding="utf-8")
            output = self.cli(ORIENT, "--cwd", project, "--input", "please revise needle")
            self.assertLessEqual(len(output), 4000)
            state = json.loads(output)
            self.assertEqual(state["existingDocCounts"], {"draft": 1})
            self.assertEqual(state["existingDocs"][0]["path"], "docs/needle.md")
            self.assertIn("existingDocs.title", state["outputOmissions"])

    def test_startup_budget_covers_large_commands_config_and_warnings(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "docs").mkdir()
            (project / "docs/needle.md").write_text("# Needle\nStatus: draft\n\n## 0. TLDR\n", encoding="utf-8")
            (project / "recipe.md").touch()
            command = "python3 check.py " + "🐈" * 2000
            config = {
                "version": 1, "docsHome": "docs", "$comment": "🦉" * 5000,
                "commands": {"test": command, "lint": "python3 lint.py"}, "run": command,
                "map": {"recipe": "recipe.md", "find": command, "row": command, "nextId": command},
            }
            config.update({f"unknown-{number}-" + "🚩" * 120: True for number in range(100)})
            (project / "promise.config.json").write_text(json.dumps(config), encoding="utf-8")
            args = ("--cwd", project, "--input", "review Needle")
            output = self.cli(ORIENT, *args)
            self.assertLessEqual(len(output), 4000)
            state = json.loads(output)
            full = json.loads(self.cli(ORIENT, *args, "--full"))
            self.assertEqual(set(state) - {"outputOmissions"}, set(full))
            self.assertEqual(state["config"]["path"], full["config"]["path"])
            self.assertEqual(state["existingDocs"][0]["path"], "docs/needle.md")
            self.assertEqual(state["commands"]["lint"], "python3 lint.py")
            self.assertIsNone(state["commands"]["test"])
            self.assertIsNone(state["run"])
            self.assertIsNone(state["map"])
            self.assertEqual(full["commands"]["test"], command)
            self.assertEqual(full["run"], command)
            self.assertEqual(full["map"]["find"], command)
            self.assertEqual(full["config"]["raw"], config)
            self.assertGreater(len(full["warnings"]), len(state["warnings"]))
            self.assertTrue({"commands.test", "run", "map", "config.raw", "warnings"}
                            <= set(state["outputOmissions"]))

    def test_startup_keeps_top_match_and_first_warning_under_pressure(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            docs_home = "/".join(word * 88 for word in ("do", "cu", "me", "nt", "ed"))
            docs = project / docs_home
            docs.mkdir(parents=True)
            title = "Archive team task history safely"
            for number in range(1, 6):
                heading = " ".join(title.split()[:number])
                status = "invalid" * 600 if heading == title else "draft"
                name = f"{number}-" + "long-filename-" * 14 + ".md"
                (docs / name).write_text(f"# {heading}\nStatus: {status}\n\n## 0. TLDR\n", encoding="utf-8")
            config = {"version": 1, "docsHome": docs_home,
                      "commands": {"test": "python3 tests.py " + "🚩" * 400}}
            config.update({f"unknown-{number:03}-" + "🚩" * 100: True for number in range(100)})
            (project / "promise.config.json").write_text(json.dumps(config), encoding="utf-8")
            args = ("--cwd", project, "--input", f"review {title}")
            data = self.cli(ORIENT, *args)
            preview = json.loads(data)
            full = json.loads(self.cli(ORIENT, *args, "--full"))
            self.assertLessEqual(len(data), 4000)
            self.assertEqual(preview["existingDocMatches"], 5)
            self.assertEqual(preview["existingDocs"][0]["path"], full["existingDocs"][0]["path"])
            self.assertEqual(preview["existingDocs"][0]["title"], title)
            self.assertEqual(preview["existingDocCounts"], {"draft": 4, "unknown": 1})
            self.assertEqual(preview["warningCount"], len(full["warnings"]))
            self.assertEqual(len(preview["warnings"]), 1)
            self.assertTrue(preview["warnings"][0].endswith("…"))
            self.assertTrue(full["warnings"][0].startswith(preview["warnings"][0][:-1]))
            self.assertIn("existingDocs", preview["outputOmissions"])

    def test_expansion_and_custom_reader_contracts(self):
        output = self.cli(ADAPTER, "row", "CAP-1")
        self.assertGreater(len(output), 4000)
        self.assertEqual(len(json.loads(output)["tests"]), 1)
        self.assertEqual(self.cli(ADAPTER, "find", "text"), b"custom reader: archive a task\n")
        self.assertIn("scenarios", json.loads(self.cli(ADAPTER, "find", "error", expected=2))[0])
        envelope = json.loads(self.cli(ADAPTER, "--json", "find", "archive a task"))
        self.assertEqual(len(json.loads(envelope["stdout"])), 5)
        self.assertEqual(envelope["argv"][-1], "archive a task")

    def test_long_unicode_search_results_remain_valid_and_expandable(self):
        with tempfile.TemporaryDirectory() as tmp:
            register = Path(tmp) / "map.json"
            rows = [{"id": f"CAP-{n}", "title": "archive " + "🐈" * 1500,
                     "subfeature": "area." + "z" * 450, "story": "archive this"} for n in range(1, 6)]
            register.write_text(json.dumps({"rows": rows}), encoding="utf-8")
            raw = self.cli(READER, "--map", register, "archive")
            self.assertLessEqual(len(raw), 2000)
            self.assertEqual([r["id"] for r in json.loads(raw)], [r["id"] for r in rows])
