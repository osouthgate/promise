"""The feature agreement follows the same rule in Claude, Git and the Action."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills/promise/scripts"
FEATURE = """# Status: agreed
Feature: Ticket lookup and assignment

  @CAP-1
  Rule: Only an owner can assign a ticket

    @CAP-1.a
    Scenario: Find a ticket by exact key
      # Altitude: perception
      When the owner looks up the key
      Then the matching ticket appears

    @CAP-1.b
    Scenario: Assign a ticket to a teammate
      When the owner assigns the ticket
      Then the teammate is recorded
"""


class FeatureAgreement(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name)
        self.path = "product features/ticket agreement.feature"
        self.feature = self.project / self.path
        self.feature.parent.mkdir()
        self.feature.write_text(FEATURE, encoding="utf-8")
        self.git("init", "-b", "main")
        self.git("config", "user.email", "tester@example.test")
        self.git("config", "user.name", "Test User")
        self.git("add", "--", self.path)
        self.git("commit", "-m", "agree capability")

    def run_command(self, *args, **kwargs):
        return subprocess.run(args, cwd=self.project, capture_output=True, text=True, **kwargs)

    def git(self, *args):
        return self.run_command("git", *args, check=True)

    def claude(self, tool, **tool_input):
        payload = json.dumps({"cwd": str(self.project), "tool_name": tool, "tool_input": tool_input})
        return self.run_command(sys.executable, ROOT / "hooks/guard_section0.py", input=payload)

    def install_hook(self):
        self.run_command(sys.executable, SCRIPTS / "install_skill.py",
                         "--project", str(self.project), "--git-hook", check=True)

    def commit_feature(self, text, message):
        self.feature.write_text(text, encoding="utf-8")
        self.git("add", "--", self.path)
        self.git("commit", "-m", message)

    def check(self, base):
        return self.run_command(sys.executable, SCRIPTS / "check.py", "--base", base, "--no-map")

    def action(self, project):
        body = (ROOT / "action.yml").read_text(encoding="utf-8").split("      run: |\n", 1)[1]
        script = project / "action-check.bash"
        script.write_text("\n".join(line[8:] for line in body.splitlines()), encoding="utf-8")
        env = dict(os.environ, DOCS_HOME="docs/missing", BASE_REF="", GITHUB_BASE_REF="main",
                   RUN_LINT="false", RUN_MAP_CHECKS="false", RUN_TINY_CHECK="false", SCRIPTS=str(SCRIPTS))
        return subprocess.run(["bash", script], cwd=project, env=env, capture_output=True, text=True)

    def test_edit_write_and_multiedit_guard_words_tags_and_marker(self):
        for old, new in (
            ("Only an owner", "Any user"),
            ("Then the matching ticket appears", "Then every ticket appears"),
            ("@CAP-1.a", "@CAP-1.c"),
            ("# Altitude: perception", "# Altitude: journey"),
            ("# Status: agreed", "# The status was agreed"),
        ):
            with self.subTest(old=old):
                edit = self.claude("Edit", file_path=self.path, old_string=old, new_string=new)
                self.assertEqual(edit.returncode, 2, edit.stderr)
                self.assertIn("# Status: draft", edit.stderr)
                replaced = FEATURE.replace(old, new)
                self.assertEqual(self.claude("Write", file_path=self.path, content=replaced).returncode, 2)
                self.assertEqual(self.claude("MultiEdit", file_edits=[
                    {"file_path": self.path, "file_text": replaced}
                ]).returncode, 2)
        reopened = self.claude("MultiEdit", file_path=self.path, edits=[
            {"old_string": "# Status: agreed", "new_string": "# Status: draft"},
            {"old_string": "Only an owner", "new_string": "Any user"},
        ])
        self.assertEqual(reopened.returncode, 0, reopened.stderr)

    def test_reordering_and_comment_edit_pass_but_retagging_the_same_words_fails(self):
        header, rest = FEATURE.split("    @CAP-1.a", 1)
        first, second = rest.split("    @CAP-1.b", 1)
        reordered = f"{header}    @CAP-1.b{second}\n    @CAP-1.a{first}"
        self.assertEqual(self.claude("Write", file_path=self.path, content=reordered).returncode, 0)
        retagged = reordered.replace("@CAP-1.b", "@CAP-1.c")
        self.assertEqual(self.claude("Write", file_path=self.path, content=retagged).returncode, 2)
        self.assertEqual(self.claude("Write", file_path=self.path, content=FEATURE + "# Comment\n").returncode, 0)

    def test_marker_inside_step_docstring_does_not_reopen(self):
        text = FEATURE.replace("# Status: agreed\n", "").replace(
            "Then the matching ticket appears",
            'Then the matching ticket appears\n        """\n        # Status: draft\n        """',
        )
        self.assertEqual(self.claude("Write", file_path=self.path, content=text).returncode, 2)
        self.feature.write_text(text, encoding="utf-8")
        unrelated = self.claude("Edit", file_path=self.path, old_string="Only an owner", new_string="Any user")
        self.assertEqual(unrelated.returncode, 0, unrelated.stderr)

    def test_real_commit_checks_index_and_allows_reopening_then_agreement(self):
        self.install_hook()
        rewritten = FEATURE.replace("Only an owner", "Any user")
        self.feature.write_text(rewritten, encoding="utf-8")
        self.git("add", "--", self.path)
        draft = rewritten.replace("# Status: agreed", "# Status: draft")
        self.feature.write_text(draft, encoding="utf-8")
        blocked = self.run_command("git", "commit", "-m", "change agreed rule")
        self.assertEqual(blocked.returncode, 1, blocked.stderr)
        self.assertIn(f"{self.path}:1: FEATURE_CHANGED", blocked.stderr)
        self.git("add", "--", self.path)
        self.git("commit", "-m", "reopen agreement")
        self.feature.write_text(rewritten, encoding="utf-8")
        self.git("add", "--", self.path)
        self.git("commit", "-m", "human agrees new words")

    def test_staged_and_ci_renames_and_deletions_keep_the_old_path(self):
        self.install_hook()
        for mutation in (("rm", self.path), ("mv", self.path, "renamed.feature")):
            with self.subTest(mutation=mutation):
                self.git(*mutation)
                # An unstaged recreation cannot hide the deletion from the commit hook.
                self.feature.parent.mkdir(exist_ok=True)
                self.feature.write_text(FEATURE, encoding="utf-8")
                staged = self.run_command("git", "commit", "-m", "remove agreement")
                self.assertEqual(staged.returncode, 1, staged.stderr)
                self.assertIn("Agreed feature removed or renamed", staged.stderr)
                self.feature.unlink()
                ci = self.run_command(sys.executable, SCRIPTS / "check.py", "--base", "HEAD", "--no-map")
                self.assertEqual(ci.returncode, 1, ci.stdout + ci.stderr)
                self.assertIn("Agreed feature removed or renamed", ci.stdout)
                self.git("reset", "--hard", "HEAD")

    def test_action_fetches_default_base_even_without_outcome_docs(self):
        self.git("remote", "add", "origin", str(self.project))
        self.git("checkout", "-b", "work")
        self.feature.write_text(FEATURE.replace("Only an owner", "Any user"), encoding="utf-8")
        self.git("add", "--", self.path)
        self.git("commit", "-m", "edit agreement without reopening")
        result = self.action(self.project)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("FEATURE_CHANGED", result.stdout)
        self.assertIn("feature agreement: failed (opted-in features against origin/main", result.stdout)

    def test_action_keeps_checkout_shallow_when_no_feature_changes(self):
        self.git("checkout", "-b", "work")
        (self.project / "unrelated.txt").write_text("This PR leaves the feature alone.\n", encoding="utf-8")
        self.git("add", "unrelated.txt")
        self.git("commit", "-m", "unrelated change")
        clone = self.project / "shallow-checkout"
        self.git("clone", "--depth=1", "--branch=work", self.project.as_uri(), str(clone))

        result = self.action(clone)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("feature agreement: ok", result.stdout)
        shallow = self.git("-C", str(clone), "rev-parse", "--is-shallow-repository")
        self.assertEqual(shallow.stdout.strip(), "true")

    def test_ci_allows_reopening_and_marker_only_reagreement_in_one_pr(self):
        self.git("checkout", "-b", "work")
        amended = FEATURE.replace("Only an owner", "Only the ticket owner")
        self.commit_feature(amended.replace("# Status: agreed", "# Status: draft"), "reopen and amend")
        self.commit_feature(amended, "re-agree")
        result = self.check("main")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("FEATURE_REAGREED", result.stdout)

        self.git("checkout", "main")
        (self.project / "unrelated.txt").write_text("Base branch advanced.\n", encoding="utf-8")
        self.git("add", "unrelated.txt")
        self.git("commit", "-m", "unrelated base change")
        self.git("checkout", "-b", "test-merge", "main")
        self.git("merge", "--no-ff", "work", "-m", "test merge")
        result = self.check("main")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("FEATURE_REAGREED", result.stdout)

        clone = self.project / "shallow-checkout"
        self.git("clone", "--depth=1", "--branch=test-merge", self.project.as_uri(), str(clone))
        action = self.action(clone)
        self.assertEqual(action.returncode, 0, action.stdout + action.stderr)
        self.assertIn("FEATURE_REAGREED", action.stdout)

        extra = amended.replace("Only the ticket owner", "Any user")
        self.feature.write_text(extra, encoding="utf-8")
        dirty = self.check("main")
        self.assertEqual(dirty.returncode, 1, dirty.stdout + dirty.stderr)
        self.git("checkout", "work")
        self.commit_feature(extra, "change words after re-agreement")
        changed = self.check("main")
        self.assertEqual(changed.returncode, 1, changed.stdout + changed.stderr)
        self.assertIn("FEATURE_CHANGED", changed.stdout)

    def test_ci_old_draft_in_base_history_does_not_authorise_rewrite(self):
        draft = FEATURE.replace("# Status: agreed", "# Status: draft")
        self.commit_feature(draft, "old draft")
        self.commit_feature(FEATURE, "old draft agreed")
        self.git("checkout", "-b", "work")
        self.commit_feature(FEATURE.replace("Only an owner", "Any user"), "direct rewrite")
        changed = self.check("main")
        self.assertEqual(changed.returncode, 1, changed.stdout + changed.stderr)
        self.assertIn("FEATURE_CHANGED", changed.stdout)

    def test_reagreement_cannot_add_words_to_the_draft(self):
        self.install_hook()
        self.git("checkout", "-b", "work")
        self.commit_feature(FEATURE.replace("# Status: agreed", "# Status: draft"), "reopen")
        extra = FEATURE.replace("Only an owner", "Any user")
        self.feature.write_text(extra, encoding="utf-8")
        self.git("add", "--", self.path)
        staged = self.run_command("git", "commit", "-m", "re-agree and add more words")
        self.assertEqual(staged.returncode, 1, staged.stderr)
        self.assertIn("reviewed draft wording", staged.stderr)
        self.git("-c", "core.hooksPath=/dev/null", "commit", "-m", "re-agree and add more words")
        changed = self.check("main")
        self.assertEqual(changed.returncode, 1, changed.stdout + changed.stderr)
        self.assertIn("FEATURE_CHANGED", changed.stdout)


if __name__ == "__main__":
    unittest.main()
