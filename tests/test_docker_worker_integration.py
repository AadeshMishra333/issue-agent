"""Opt-in controlled candidates only; never pass model-generated code here."""
import os
import subprocess
import tempfile
import unittest
import uuid
from unittest.mock import patch

from issue_loop.docker_runner import DockerRunner
from issue_loop.isolated_evaluator import evaluate_proposal
from issue_loop.proposal import Proposal

IMAGE = os.environ.get("ISSUE_AGENT_WORKER_IMAGE")
CASES = (("hello", True), ("a-12", True), ("", False), ("hello\n", False))
GOOD = "import re\ndef is_valid_slug(text):\n    return bool(re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', text))\n"
BAD = "def is_valid_slug(text):\n    return True\n"
NONBOOL = "def is_valid_slug(text):\n    return 1\n"
CRASH = "def is_valid_slug(text):\n    raise ValueError('fixture')\n"
SLEEP = "import time\ndef is_valid_slug(text):\n    time.sleep(30)\n    return True\n"
NOISE = "def is_valid_slug(text):\n    print('unexpected output')\n    return True\n"


@unittest.skipUnless(IMAGE, "set ISSUE_AGENT_WORKER_IMAGE to the reviewed local image ID")
class ControlledWorkerIntegration(unittest.TestCase):
    def run_case(self, source, cases=CASES, timeout=5):
        journal = tempfile.TemporaryDirectory()
        self.addCleanup(journal.cleanup)
        runner = DockerRunner(IMAGE, reviewed_image_id=IMAGE, journal_dir=journal.name, timeout=timeout, cleanup_timeout=10)
        tokens = []
        make_uuid = uuid.uuid4
        def next_id():
            token = make_uuid()
            tokens.append(token.hex)
            return token
        try:
            with patch("issue_loop.docker_runner.uuid.uuid4", side_effect=next_id):
                result = evaluate_proposal(Proposal("solution/slug.py", source, "controlled fixture"), cases, runner)
            self.assertEqual(len(tokens), len(set(tokens)))
            for token in tokens:
                name = "issue-agent-" + token
                found = subprocess.run(["docker", "ps", "-a", "--filter", f"name=^/{name}$", "--format", "{{.Names}}"], capture_output=True, text=True, check=True, timeout=15)
                self.assertEqual(found.stdout.strip(), "", f"leftover container: {name}")
            return result
        finally:
            for token in tokens:
                subprocess.run(["docker", "rm", "-f", "issue-agent-" + token], capture_output=True, timeout=15)

    def test_correct_candidate(self):
        result = self.run_case(GOOD)
        self.assertEqual(result.status, "PASSED")

    def test_failed_candidate(self):
        result = self.run_case(BAD)
        self.assertEqual(result.status, "FAILED")
        self.assertIn("", [failure.text for failure in result.failures])

    def test_non_boolean_and_exception_are_errors(self):
        for source in (NONBOOL, CRASH):
            with self.subTest(source=source):
                self.assertEqual(self.run_case(source).status, "EVALUATION_ERROR")

    def test_unexpected_output_is_rejected(self):
        self.assertEqual(self.run_case(NOISE).status, "EVALUATION_ERROR")

    def test_timeout(self):
        result = self.run_case(SLEEP, (("hello", True),), timeout=2)
        self.assertEqual(result.status, "TIMEOUT")


if __name__ == "__main__":
    unittest.main()
