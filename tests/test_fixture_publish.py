import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from issue_loop import fixture_publish as publisher
from issue_loop.fixture_review import prepare


class FixturePublisherTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.run_git("init", "-q")
        self.run_git("config", "user.name", "Fixture Test")
        self.run_git("config", "user.email", "fixture@example.invalid")
        self.run_git("config", "core.autocrlf", "true")
        (self.repo / ".gitattributes").write_bytes(b"solution/slug.py text eol=lf\n")
        self.run_git("add", ".gitattributes")
        self.run_git("commit", "-qm", "Base")
        self.base = self.run_git("rev-parse", "HEAD").decode().strip()

    def run_git(self, *args):
        return publisher.git(self.repo, *args)

    def prepare(self):
        return publisher.prepare_change(self.repo, self.base, self.root / "packet")

    def test_prepares_exact_tree_from_trusted_fixture(self):
        change = self.prepare()
        self.assertEqual((change.base, change.cases, change.attempts), (self.base, 9, 1))
        self.assertEqual(self.run_git("diff", "--cached", "--name-only").strip(), b"solution/slug.py")
        self.assertEqual(change.tree, self.run_git("write-tree").decode().strip())

    def test_failed_fixture_stops_before_staging(self):
        with patch.object(publisher, "prepare", side_effect=lambda _, path: prepare("failure", path)):
            with self.assertRaisesRegex(publisher.PublishError, "fixture checks failed"):
                self.prepare()
        self.assertEqual(self.run_git("diff", "--cached", "--name-only"), b"")

    def test_existing_target_is_rejected(self):
        path = self.repo / publisher.TARGET
        path.parent.mkdir()
        path.write_bytes(b"existing\n")
        self.run_git("add", publisher.TARGET)
        self.run_git("commit", "-qm", "Existing target")
        self.base = self.run_git("rev-parse", "HEAD").decode().strip()
        with self.assertRaisesRegex(publisher.PublishError, "already exists"):
            self.prepare()

    def test_changed_staged_bytes_are_rejected(self):
        change = self.prepare()
        (self.repo / publisher.TARGET).write_bytes(b"changed\n")
        self.run_git("add", publisher.TARGET)
        with self.assertRaisesRegex(publisher.PublishError, "differs"):
            publisher.verify_index(self.repo, self.base, change.candidate_sha256)

    def test_extra_staged_files_are_rejected(self):
        change = self.prepare()
        (self.repo / "extra.txt").write_bytes(b"extra\n")
        self.run_git("add", "extra.txt")
        with self.assertRaisesRegex(publisher.PublishError, "exactly one"):
            publisher.verify_index(self.repo, self.base, change.candidate_sha256)

    def make_commit(self, change, parent=None):
        return self.run_git("commit-tree", change.tree, "-p", parent or self.base,
                            "-m", "Fixture").decode().strip()

    def test_publish_creates_one_draft_with_verified_commit(self):
        change = self.prepare()
        body = self.root / "body.md"
        remote_branch = None
        commands = []

        def remote_tip(_, ref):
            return self.base if ref == "refs/heads/main" else remote_branch

        commit = self.make_commit(change)
        def create_branch(created):
            nonlocal remote_branch
            self.assertEqual(created, commit)
            remote_branch = created
            commands.append("create")

        with (patch.object(publisher, "remote_tip", side_effect=remote_tip),
              patch.object(publisher, "create_github_objects", return_value=commit),
              patch.object(publisher, "create_branch", side_effect=create_branch),
              patch.object(publisher, "existing_draft", side_effect=[None, "draft-url"]),
              patch.object(publisher, "github", return_value="draft-url") as gh):
            self.assertEqual(publisher.publish(self.repo, change, body), "draft-url")
        publisher.verify_commit(self.repo, remote_branch, change)
        self.assertIn(remote_branch, body.read_text(encoding="utf-8"))
        self.assertIn("--draft", gh.call_args.args)
        self.assertEqual(commands, ["create"])

    def test_atomic_create_uses_github_refs_endpoint(self):
        with patch.object(publisher, "github") as gh:
            publisher.create_branch("a" * 40)
        gh.assert_called_once_with("api", "--method", "POST",
            f"repos/{publisher.REPO}/git/refs", "-f", f"ref={publisher.REF}",
            "-f", "sha=" + "a" * 40)

    def test_concurrent_matching_branch_is_reused(self):
        import subprocess
        change = self.prepare()
        commit = self.make_commit(change)
        real_git = publisher.git
        def git(repo, *args):
            return b"" if args[0] == "fetch" else real_git(repo, *args)
        with (patch.object(publisher, "remote_tip", side_effect=[self.base, None, commit, self.base, commit, self.base, commit]),
              patch.object(publisher, "create_github_objects", return_value="a" * 40),
              patch.object(publisher, "create_branch", side_effect=subprocess.CalledProcessError(1, "gh")),
              patch.object(publisher, "git", side_effect=git),
              patch.object(publisher, "existing_draft", return_value="existing-draft")):
            self.assertEqual(publisher.publish(self.repo, change, self.root / "body"), "existing-draft")

    def test_concurrent_conflicting_branch_stops(self):
        import subprocess
        change = self.prepare()
        real_git = publisher.git
        def git(repo, *args):
            return b"" if args[0] == "fetch" else real_git(repo, *args)
        with (patch.object(publisher, "remote_tip", side_effect=[self.base, None, self.base]),
              patch.object(publisher, "create_github_objects", return_value="a" * 40),
              patch.object(publisher, "create_branch", side_effect=subprocess.CalledProcessError(1, "gh")),
              patch.object(publisher, "git", side_effect=git),
              patch.object(publisher, "existing_draft") as draft):
            with self.assertRaisesRegex(publisher.PublishError, "Branch conflict"):
                publisher.publish(self.repo, change, self.root / "body")
        draft.assert_not_called()

    def test_repeat_reuses_matching_draft_without_writes(self):
        change = self.prepare()
        commit = self.make_commit(change)
        record = {"state": "open", "draft": True, "body": change.body(commit).rstrip(),
                  "head": {"sha": commit, "repo": {"full_name": publisher.REPO}},
                  "base": {"ref": "main", "sha": self.base, "repo": {"full_name": publisher.REPO}},
                  "html_url": "existing-draft"}
        real_git = publisher.git

        def checked_git(repo, *args):
            self.assertNotIn(args[0], ("push", "branch", "commit-tree"))
            return b"" if args[0] == "fetch" else real_git(repo, *args)

        with (patch.object(publisher, "remote_tip", side_effect=[self.base, commit] * 3),
              patch.object(publisher, "git", side_effect=checked_git),
              patch.object(publisher, "github", return_value=json.dumps([record])) as gh):
            self.assertEqual(publisher.publish(self.repo, change, self.root / "body"), "existing-draft")
        gh.assert_called_once()

    def test_conflicting_branch_stops_before_pr_or_push(self):
        change = self.prepare()
        real_git = publisher.git

        def checked_git(repo, *args):
            self.assertNotIn(args[0], ("push", "branch"))
            return b"" if args[0] == "fetch" else real_git(repo, *args)

        with (patch.object(publisher, "remote_tip", side_effect=[self.base, self.base]),
              patch.object(publisher, "git", side_effect=checked_git),
              patch.object(publisher, "github") as gh):
            with self.assertRaisesRegex(publisher.PublishError, "Branch conflict"):
                publisher.publish(self.repo, change, self.root / "body")
        gh.assert_not_called()

    def test_refs_move_before_create_and_stop(self):
        change = self.prepare()
        commit = self.make_commit(change)
        real_git = publisher.git
        for moved in ("base", "head"):
            with self.subTest(moved=moved):
                refs = [self.base, commit, self.base, commit,
                        "f" * 40 if moved == "base" else self.base]
                if moved == "head":
                    refs.append("f" * 40)
                with (patch.object(publisher, "remote_tip", side_effect=refs),
                      patch.object(publisher, "git", side_effect=lambda repo, *args:
                          b"" if args[0] == "fetch" else real_git(repo, *args)),
                      patch.object(publisher, "existing_draft", return_value=None),
                      patch.object(publisher, "github") as gh):
                    with self.assertRaisesRegex(publisher.PublishError, "before draft creation"):
                        publisher.publish(self.repo, change, self.root / "body")
                    gh.assert_not_called()

    def test_refs_move_after_creation_report_draft_url(self):
        change = self.prepare()
        commit = self.make_commit(change)
        for moved in ("base", "head"):
            with self.subTest(moved=moved):
                refs = [self.base, commit, self.base, commit, self.base, commit,
                        "f" * 40 if moved == "base" else self.base]
                if moved == "head":
                    refs.append("f" * 40)
                real_git = publisher.git
                with (patch.object(publisher, "remote_tip", side_effect=refs),
                      patch.object(publisher, "git", side_effect=lambda repo, *args:
                          b"" if args[0] == "fetch" else real_git(repo, *args)),
                      patch.object(publisher, "existing_draft", return_value=None),
                      patch.object(publisher, "github", return_value="https://example.invalid/pr/1")):
                    with self.assertRaisesRegex(publisher.PublishError, "Draft created at"):
                        publisher.publish(self.repo, change, self.root / "body")
    def test_github_objects_match_verified_change(self):
        import hashlib
        import subprocess
        change = self.prepare()
        content = self.run_git("show", ":solution/slug.py")
        blob = hashlib.sha1(b"blob " + str(len(content)).encode() + b"\0" + content).hexdigest()
        commit = "d" * 40
        replies = [
            {"sha": self.base, "tree": {"sha": "a" * 40}},
            {"sha": blob}, {"sha": change.tree},
            {"sha": commit, "tree": {"sha": change.tree}, "parents": [{"sha": self.base}]},
        ]
        def api(args, **kwargs):
            calls.append((args, json.loads(kwargs["input"]) if kwargs.get("input") else None))
            return subprocess.CompletedProcess(args, 0, stdout=json.dumps(replies.pop(0)).encode())
        calls = []
        with patch.object(publisher, "verify_index"), patch.object(publisher, "git", side_effect=[
            (change.tree + "\n").encode(), content
        ]), patch.object(publisher.subprocess, "run", side_effect=api):
            self.assertEqual(publisher.create_github_objects(self.repo, change), commit)
        self.assertEqual(calls[1][1]["content"].encode(), content)
        self.assertEqual(calls[2][1]["tree"][0]["path"], publisher.TARGET)
        self.assertEqual(calls[2][1]["tree"][0]["sha"], blob)
        self.assertEqual(calls[3][1]["parents"], [self.base])

    def test_github_tree_mismatch_stops_before_commit(self):
        import hashlib
        import subprocess
        change = self.prepare()
        content = self.run_git("show", ":solution/slug.py")
        blob = hashlib.sha1(b"blob " + str(len(content)).encode() + b"\0" + content).hexdigest()
        replies = [{"sha": self.base, "tree": {"sha": "a" * 40}}, {"sha": blob}, {"sha": "b" * 40}]
        with patch.object(publisher, "verify_index"), patch.object(publisher, "git", side_effect=[
            (change.tree + "\n").encode(), content
        ]), patch.object(publisher.subprocess, "run", side_effect=[
            subprocess.CompletedProcess([], 0, stdout=json.dumps(item).encode()) for item in replies
        ]) as api:
            with self.assertRaisesRegex(publisher.PublishError, "tree differs"):
                publisher.create_github_objects(self.repo, change)
            self.assertEqual(api.call_count, 3)

    def test_github_api_failure_propagates(self):
        import subprocess
        change = self.prepare()
        with patch.object(publisher, "verify_index"), patch.object(publisher, "git", side_effect=[
            (change.tree + "\n").encode(), b"candidate"
        ]), patch.object(publisher.subprocess, "run", side_effect=subprocess.CalledProcessError(1, "gh")):
            with self.assertRaises(subprocess.CalledProcessError):
                publisher.create_github_objects(self.repo, change)
