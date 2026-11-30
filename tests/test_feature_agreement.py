"""The feature agreement follows the same rule in Claude, Git and the Action."""

import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills/promise/scripts"
sys.path.insert(0, str(SCRIPTS))
import feature_agreement
import github_agreement_status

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
RULE_FEATURE = FEATURE.removeprefix("# Status: agreed\n").replace(
    "Rule: Only an owner can assign a ticket\n",
    "Rule: Only an owner can assign a ticket\n    # Status: agreed\n",
)
DRAFT_RULE = """
  @CAP-2
  Rule: Copy a ticket link
    # Status: draft

    @CAP-2.a
    Scenario: Copy the link
      When the owner copies the link
      Then the link is on the clipboard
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

    def action(self, project, **options):
        action = (ROOT / "action.yml").read_text(encoding="utf-8")
        body = action.split("    - name: promise checks\n", 1)[1].split("      run: |\n", 1)[1]
        script = project / "action-check.bash"
        script.write_text("\n".join(line[8:] for line in body.splitlines()), encoding="utf-8")
        env = dict(os.environ, DOCS_HOME="docs/missing", BASE_REF="", GITHUB_BASE_REF="main", GITHUB_EVENT_NAME="",
                   RUN_LINT="false", RUN_MAP_CHECKS="false", RUN_TINY_CHECK="false", SCRIPTS=str(SCRIPTS))
        env.update(options)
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
        self.assertNotIn("feature agreement:", result.stdout)
        shallow = self.git("-C", str(clone), "rev-parse", "--is-shallow-repository")
        self.assertEqual(shallow.stdout.strip(), "true")

    def test_ci_allows_reopening_and_marker_only_reagreement_in_one_pr(self):
        (self.project / ".promise-reviewers").write_text("osouthgate\n", encoding="utf-8")
        self.git("add", ".promise-reviewers")
        self.git("commit", "-m", "Enable the protected agreement check")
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

    def test_migrate_legacy_and_add_a_draft_without_reopening_its_neighbour(self):
        self.git("checkout", "-b", "work")
        self.install_hook()
        self.commit_feature(RULE_FEATURE + DRAFT_RULE, "move agreement to its rule and add a draft")
        checked = self.check("main")
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
        self.assertNotIn("FEATURE_REOPENED", checked.stdout)
        result = self.claude("Edit", file_path=self.path, old_string="Only an owner", new_string="Any user")
        self.assertEqual(result.returncode, 2, result.stderr)
        edit = self.claude("Edit", file_path=self.path, old_string="Copy the link", new_string="Copy the ticket link")
        self.assertEqual(edit.returncode, 0, edit.stderr)

    def test_divergent_topic_does_not_revert_base_branch_wording(self):
        self.git("branch", "work")
        updated = RULE_FEATURE.replace("Only an owner", "Only the original owner")
        self.commit_feature(updated.replace("# Status: agreed", "# Status: draft"), "reopen on main")
        self.commit_feature(updated, "re-agree on main")
        self.git("checkout", "work")
        self.commit_feature(FEATURE + "# Unrelated comment\n", "comment on the old branch")
        checked = self.check("main")
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
        self.assertNotIn("FEATURE_CHANGED", checked.stdout)

    def test_updating_topic_with_base_as_second_parent_preserves_review_history(self):
        self.git("checkout", "-b", "work")
        amended = RULE_FEATURE.replace("Only an owner", "Only the original owner")
        self.commit_feature(amended.replace("# Status: agreed", "# Status: draft"), "open the rule")
        self.commit_feature(amended, "agree to the reviewed words")
        self.git("checkout", "main")
        self.git("commit", "--allow-empty", "-m", "advance base")
        self.git("checkout", "work")
        self.git("merge", "--no-ff", "main", "-m", "update branch")
        checked = self.check("main")
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
        self.assertIn("FEATURE_REAGREED", checked.stdout)

    def test_exact_head_review_from_base_policy_required_for_new_rule(self):
        policy = self.project / ".promise-reviewers"
        policy.write_text("osouthgate # Product owner\n", encoding="utf-8")
        self.git("add", ".promise-reviewers")
        self.git("commit", "-m", "authorise the product owner on base")
        self.git("checkout", "-b", "work")
        self.commit_feature(RULE_FEATURE + DRAFT_RULE, "propose a new rule")
        self.commit_feature(RULE_FEATURE + DRAFT_RULE.replace("draft", "agreed"), "accept its words")
        head = self.git("rev-parse", "HEAD").stdout.strip()
        base = self.git("rev-parse", "main").stdout.strip()
        pr = {"base": {"sha": base}, "head": {"sha": head},
              "user": {"id": 9, "login": "worker-bot"}, "number": 1}
        review = {"state": "APPROVED", "commit_id": head, "body": "Promise agreement",
                  "user": {"type": "User", "id": 314, "login": "OSouthgate"}}
        for reviews, allowed in (
            ([], False),
            ([dict(review, commit_id=base)], False),
            ([dict(review, user={"type": "User", "id": 9})], False),
            ([dict(review, user={"type": "User", "id": 271})], False),
            ([dict(review, user={"type": "Bot", "id": 314, "login": "osouthgate"})], False),
            ([dict(review, body="Looks good")], False),
            ([review, dict(review, state="DISMISSED")], False),
            ([review], True),
        ):
            with self.subTest(reviews=reviews):
                with patch.object(github_agreement_status, "github_get", side_effect=[pr, reviews]) as api:
                    results = github_agreement_status.inspect_pr(self.project, ("example/repo", pr))
                self.assertEqual(api.call_count, 2)
                self.assertEqual(not any(result["stats"]["errors"] for result in results), allowed)
                messages = "\n".join(finding["message"] for result in results for finding in result["findings"])
                self.assertIn("Copy a ticket link", messages)
                self.assertIn("+++ after", messages)

        self_authored = dict(pr, user=review["user"])
        with patch.object(github_agreement_status, "github_get") as api:
            self.assertFalse(github_agreement_status.approved_review(self.project, ("example/repo", self_authored)))
            self.assertIn("Open the PR from the bot account",
                          github_agreement_status.review_instructions(self.project, ("example/repo", self_authored)))
        api.assert_not_called()

    def test_unmanaged_feature_stays_shallow_in_basic_action(self):
        self.commit_feature("Feature: Old unmanaged ticket feature\n", "remove fixture marker on base")
        self.git("checkout", "-b", "work")
        self.commit_feature("Feature: New unmanaged ticket feature\n", "edit unmanaged words")
        clone = self.project / "shallow-checkout"
        self.git("clone", "--depth=1", "--branch=work", self.project.as_uri(), str(clone))
        action = self.action(clone)
        self.assertEqual(action.returncode, 0, action.stdout + action.stderr)
        self.assertEqual(subprocess.check_output(["git", "-C", str(clone), "rev-parse",
                                                 "--is-shallow-repository"], text=True).strip(), "true")
        with patch.object(github_agreement_status, "github_get") as api:
            self.assertEqual(github_agreement_status.refresh(self.project, "example/repo", "main"), 0)
        api.assert_not_called()

    def test_pr_policy_edit_does_not_authorise_same_pr(self):
        self.git("checkout", "-b", "work")
        (self.project / ".promise-reviewers").write_text("314\n", encoding="utf-8")
        self.git("add", ".promise-reviewers")
        self.commit_feature(RULE_FEATURE + DRAFT_RULE, "propose policy and draft rule")
        self.commit_feature(RULE_FEATURE + DRAFT_RULE.replace("draft", "agreed"), "agree")
        head = self.git("rev-parse", "HEAD").stdout.strip()
        base = self.git("rev-parse", "main").stdout.strip()
        pr = {"base": {"sha": base}, "head": {"sha": head}, "user": {"id": 9}, "number": 1}
        with patch.object(github_agreement_status, "github_get") as api:
            results = github_agreement_status.inspect_pr(self.project, ("example/repo", pr))
        api.assert_not_called()
        self.assertEqual(results[0]["findings"][0]["rule"], "FEATURE_REVIEW_REQUIRED")

    def test_trusted_status_refreshes_after_approval_and_dismissal_on_same_head(self):
        (self.project / ".promise-reviewers").write_text("314\n", encoding="utf-8")
        self.git("add", ".promise-reviewers")
        self.git("commit", "-m", "authorise reviewer on base")
        self.git("checkout", "-b", "work")
        self.commit_feature(RULE_FEATURE + DRAFT_RULE, "propose")
        self.commit_feature(RULE_FEATURE + DRAFT_RULE.replace("draft", "agreed"), "advance agreement")
        head = self.git("rev-parse", "HEAD").stdout.strip()
        base = self.git("rev-parse", "main").stdout.strip()
        self.git("update-ref", "refs/pull/1/head", head)
        self.git("remote", "add", "origin", str(self.project))
        self.git("checkout", "main")
        repo = "example/repo"
        pr = {"state": "open", "base": {"sha": base, "repo": {"full_name": repo}},
              "head": {"sha": head}, "user": {"id": 9}, "number": 1}
        approval = {"state": "APPROVED", "commit_id": head, "body": "Promise agreement",
                    "user": {"type": "User", "id": 314}}

        def verify(reviews):
            def get(path):
                if "/pulls?" in path:
                    return [pr]
                return reviews if "/reviews?" in path else pr

            with patch.object(github_agreement_status, "github_get", side_effect=get), \
                 patch.object(github_agreement_status, "github_request") as status, \
                 patch.dict(os.environ, GITHUB_SERVER_URL="https://github.com", GITHUB_RUN_ID="42"), \
                 patch("builtins.print"):
                result = github_agreement_status.refresh(self.project, repo, "main")
            return result, [(call.args[0], call.args[1]["state"], call.args[1]["context"])
                            for call in status.call_args_list]

        for reviews, expected in (([], "failure"), ([approval], "success"),
                                  ([dict(approval, state="DISMISSED")], "failure")):
            with self.subTest(expected=expected):
                result, statuses = verify(reviews)
                endpoint = f"/repos/{repo}/statuses/{head}"
                self.assertEqual(result, int(expected != "success"))
                self.assertEqual(statuses, [(endpoint, "pending", github_agreement_status.CONTEXT),
                                            (endpoint, expected, github_agreement_status.CONTEXT)])
                self.assertEqual(self.git("rev-parse", "HEAD").stdout.strip(), base)

    def test_public_wording_proposal_and_protected_review_event(self):
        location = Path("examples/feature-tree/pilot")
        pilot = self.project / location
        shutil.copytree(ROOT / location, pilot)
        templates = Path("skills/promise/templates/starter-map")
        shutil.copytree(ROOT / templates, self.project / templates)
        shutil.copyfile(SCRIPTS / "lookup_preview.py", self.project / templates / "lookup_preview.py")
        manifest = pilot / "docs/capabilities/map.json"
        manifest.parent.mkdir(parents=True)
        installed = json.loads((pilot / "map.json").read_text())
        installed["docRoot"] = "../.."
        (pilot / "map.json").unlink()
        manifest.write_text(json.dumps(installed), encoding="utf-8")
        (self.project / ".promise-reviewers").write_text("osouthgate\n", encoding="utf-8")
        self.git("add", ".promise-reviewers", str(location))
        self.git("commit", "-m", "Protect the evidence baseline")
        base = self.git("rev-parse", "HEAD").stdout.strip()
        self.git("checkout", "-b", "work")
        feature = pilot / "features/01-tasks/01-assignment.feature"
        old_words = "Ben sees the task in his list with Ana's name on it"
        new_words = old_words.replace("his list", "his own list")
        original = feature.read_text()
        self.assertIn(old_words, original)
        feature.write_text(original.replace(old_words, new_words), encoding="utf-8")
        command = [sys.executable, str(self.project / templates / "capability_find.py"), "--map", str(manifest)]
        proposed = self.run_command(*command, "--base", base, "--confirm-wording", "CAP-1.a",
                                    "--owner", "Oliver", "--date", "2026-11-29")
        self.assertEqual(proposed.returncode, 0, proposed.stderr)
        self.git("add", str(location))
        self.git("commit", "-m", "Propose the wording confirmation")
        strict = self.run_command(*command, "--base", base, "--check")
        self.assertEqual(strict.returncode, 1, strict.stdout + strict.stderr)
        self.assertIn("authorised GitHub Approve review", strict.stderr)
        self.assertIn(f"-Then {old_words}", strict.stdout)
        self.assertIn(f"+Then {new_words}", strict.stdout)
        replay = self.run_command(*command, "--base", base, "--replay-watches")
        self.assertEqual(replay.returncode, 0, replay.stdout + replay.stderr)
        extra_check = shlex.join([sys.executable, "-c", "print('unrelated map check ran')"])
        (self.project / "promise.config.json").write_text(json.dumps({
            "version": 1,
            "map": {
                "recipe": str((pilot / "README.md").relative_to(self.project)),
                "find": shlex.join(command),
                "row": shlex.join([*command, "--row"]),
                "lanes": {"perception": "tests[]", "response": "tests[]"},
                "checks": [extra_check, shlex.join([*command, "--check"])],
                "ciChecks": [extra_check, shlex.join([*command, "--replay-watches"])],
            },
        }), encoding="utf-8")
        basic = self.action(self.project, BASE_REF=base, RUN_MAP_CHECKS="true")
        self.assertEqual(basic.returncode, 0, basic.stdout + basic.stderr)
        self.assertIn("2 commands from map.ciChecks", basic.stdout)
        self.assertIn("unrelated map check ran", basic.stdout)
        no_policy = self.git("rev-parse", "main^").stdout.strip()
        unopted = self.action(self.project, BASE_REF=no_policy, RUN_MAP_CHECKS="true")
        self.assertEqual(unopted.returncode, 1, unopted.stdout + unopted.stderr)
        self.assertIn("map.checks[1] exited 1", unopted.stdout)
        repo = "example/repo"

        def fixture():
            head = self.git("rev-parse", "HEAD").stdout.strip()
            pr = {"state": "open", "base": {"sha": base, "repo": {"full_name": repo}},
                  "head": {"sha": head}, "user": {"id": 9, "login": "worker-bot"}, "number": 1}
            approval = {"state": "APPROVED", "commit_id": head, "body": "Promise agreement",
                        "user": {"type": "User", "id": 314, "login": "osouthgate"}}
            event_path = self.project / "review-event.json"
            event_path.write_text(json.dumps({"pull_request": pr, "review": approval}), encoding="utf-8")
            with patch.dict(os.environ, GITHUB_EVENT_NAME="pull_request_review",
                            GITHUB_REPOSITORY=repo, GITHUB_EVENT_PATH=str(event_path)):
                return github_agreement_status.github_pr(), approval

        event, approval = fixture()
        for reviews, verified in (
            ([], False),
            ([dict(approval, commit_id=base)], False),
            ([dict(approval, user=dict(approval["user"], login="other"))], False),
            ([dict(approval, state="DISMISSED")], False),
            ([approval], True),
        ):
            with self.subTest(reviews=reviews), patch.object(
                github_agreement_status, "github_get", side_effect=[event[1], reviews]
            ):
                findings = github_agreement_status.evidence_results(
                    self.project, event, lambda: github_agreement_status.approved_review(self.project, event),
                )
                self.assertEqual(not findings[0]["stats"]["errors"], verified)
                report = feature_agreement.format_results(findings)
                self.assertIn(f"-Then {old_words}", report)
                self.assertIn(f"+Then {new_words}", report)

        ledger = pilot / "evidence.json"
        proposed_ledger = ledger.read_text(encoding="utf-8")
        malformed = json.loads(proposed_ledger)
        entry, = malformed["scenarios"]["CAP-1.a"]["confirmations"]
        entry["owner"] = "Ollie"
        del entry["date"]
        ledger.write_text(json.dumps(malformed), encoding="utf-8")
        for operation in ("--check", "--replay-watches"):
            with self.subTest(operation=operation):
                result = self.run_command(*command, "--base", base, operation)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn("invalid dated wording confirmation", result.stdout + result.stderr)
                self.assertIn(f"-Then {old_words}", result.stdout)
                self.assertIn(f"+Then {new_words}", result.stdout)
        self.git("add", str(ledger.relative_to(self.project)))
        self.git("commit", "-m", "Try a hand-written confirmation without a date")
        malformed_event, _ = fixture()
        findings = github_agreement_status.evidence_results(self.project, malformed_event, self.fail)
        report = feature_agreement.format_results(findings)
        self.assertIn("INVALID_EVIDENCE_CONFIRMATION", report)
        self.assertIn(f"-Then {old_words}", report)
        self.assertIn(f"+Then {new_words}", report)

        ledger.write_text(proposed_ledger, encoding="utf-8")
        self.git("add", str(ledger.relative_to(self.project)))
        self.git("restore", "--source", base, "--", str(feature.relative_to(self.project)))
        self.git("add", str(feature.relative_to(self.project)))
        self.git("commit", "-m", "Leave only the ledger change against base")
        event, _ = fixture()
        findings = github_agreement_status.evidence_results(self.project, event, self.fail)
        report = feature_agreement.format_results(findings)
        self.assertIn("INVALID_EVIDENCE_CONFIRMATION", report)
        self.assertEqual(report.count(f"Then {old_words}"), 2)


if __name__ == "__main__":
    unittest.main()
