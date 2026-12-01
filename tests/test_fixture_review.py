import hashlib
import json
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


if __name__ == "__main__":
    unittest.main()
