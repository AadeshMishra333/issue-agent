import hashlib
import json
import subprocess
from pathlib import Path
import tempfile
import unittest

from issue_loop.fixture_review import prepare


class FixtureReviewTests(unittest.TestCase):
    def test_success_patch_matches_checked_candidate(self):
        with tempfile.TemporaryDirectory() as root:
            out = Path(root) / "valid"
            result = prepare("valid", out)
            self.assertEqual(result["status"], "PASSED")
            data = (out / "candidate.py").read_bytes()
            self.assertEqual(result["candidate_sha256"], hashlib.sha256(data).hexdigest())
            patch = (out / result["patch"]).read_text(encoding="utf-8")
            self.assertIn("+++ b/solution/slug.py", patch)
            self.assertEqual(''.join(line[1:] for line in patch.splitlines(keepends=True)
                                     if line.startswith('+') and not line.startswith('+++')), data.decode())
            self.assertEqual(json.loads((out / "report.json").read_text(encoding="utf-8")), result)

    def test_failure_has_no_publishable_patch(self):
        with tempfile.TemporaryDirectory() as root:
            out = Path(root) / "failure"
            result = prepare("failure", out)
            self.assertEqual(result["status"], "FAILED")
            self.assertTrue(any(case["input"] == "" for case in result["failures"]))
            self.assertIsNone(result["patch"])
            self.assertFalse((out / "candidate.patch").exists())

    def test_existing_destination_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaises(FileExistsError):
                prepare("valid", root)

    def test_patch_preserves_checked_bytes_with_autocrlf(self):
        with tempfile.TemporaryDirectory() as root:
            repo = Path(root) / "repo"
            repo.mkdir()
            subprocess.run(["git", "init", "--quiet"], cwd=repo, check=True)
            subprocess.run(["git", "config", "--local", "core.autocrlf", "true"], cwd=repo, check=True)
            (repo / ".gitattributes").write_bytes(b"solution/slug.py text eol=lf\n")
            packet = Path(root) / "packet"
            result = prepare("valid", packet)
            patch = str(packet / "candidate.patch")
            subprocess.run(["git", "apply", "--check", patch], cwd=repo, check=True)
            subprocess.run(["git", "apply", patch], cwd=repo, check=True)
            file_bytes = (repo / "solution" / "slug.py").read_bytes()
            self.assertEqual(hashlib.sha256(file_bytes).hexdigest(), result["candidate_sha256"])
            subprocess.run(["git", "add", "--", "solution/slug.py"], cwd=repo, check=True)
            staged = subprocess.run(["git", "show", ":solution/slug.py"], cwd=repo,
                                    check=True, capture_output=True).stdout
            self.assertEqual(hashlib.sha256(staged).hexdigest(), result["candidate_sha256"])

    def test_patch_rejected_if_target_exists(self):
        with tempfile.TemporaryDirectory() as root:
            repo = Path(root) / "repo"
            repo.mkdir()
            subprocess.run(["git", "init", "--quiet"], cwd=repo, check=True)
            target = repo / "solution" / "slug.py"
            target.parent.mkdir()
            target.write_text("existing content\n", encoding="utf-8")
            packet = Path(root) / "packet"
            prepare("valid", packet)
            with self.assertRaises(subprocess.CalledProcessError):
                subprocess.run(["git", "apply", "--check", str(packet / "candidate.patch")],
                               cwd=repo, check=True, capture_output=True)
            self.assertEqual(target.read_text(encoding="utf-8"), "existing content\n")


if __name__ == "__main__":
    unittest.main()
