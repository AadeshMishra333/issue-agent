"""Opt-in integration tests for a harmless fixture; no candidate code runs."""
import json
import contextlib
import io
import os
import subprocess
import tempfile
import unittest
import uuid
from unittest.mock import patch

from issue_loop.docker_runner import DockerRunner
from issue_loop.isolated_evaluator import RunnerTimeout
from issue_loop.recovery import main as recovery_main

IMAGE = os.environ.get("ISSUE_AGENT_FIXTURE_IMAGE")


def docker(*args):
    return subprocess.run(
        ["docker", *args], capture_output=True, text=True, check=True, timeout=15
    )


@unittest.skipUnless(IMAGE, "set ISSUE_AGENT_FIXTURE_IMAGE to a local image ID")
class DockerFixtureIntegrationTests(unittest.TestCase):
    def setUp(self):
        journal = tempfile.TemporaryDirectory()
        self.addCleanup(journal.cleanup)
        self.runner = DockerRunner(IMAGE, reviewed_image_id=IMAGE, journal_dir=journal.name, timeout=5, cleanup_timeout=10)

    def check_removed(self, name):
        result = docker("ps", "-a", "--filter", f"name=^/{name}$", "--format", "{{.Names}}")
        self.assertEqual(result.stdout.strip(), "")

    def evaluate_with_name(self, input_text, expected, timeout=5):
        token = uuid.uuid4()
        name = "issue-agent-" + token.hex
        self.runner.timeout = timeout
        try:
            with patch("issue_loop.docker_runner.uuid.uuid4", return_value=token):
                if expected == "timeout":
                    with self.assertRaises(RunnerTimeout):
                        self.runner.evaluate("this is not Python and must never execute", input_text)
                else:
                    self.assertIs(self.runner.evaluate("this is not Python and must never execute", input_text), expected)
            self.check_removed(name)
        finally:
            # Remove only this test's unique container, if it unexpectedly remains.
            subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=15)

    def test_fixture_results_and_cleanup(self):
        self.evaluate_with_name("hello", True)
        self.evaluate_with_name("other", False)

    def test_timeout_and_cleanup(self):
        self.evaluate_with_name("__fixture_sleep__", "timeout", timeout=3)

    def test_recover_created_container_from_prior_run(self):
        name = 'issue-agent-' + uuid.uuid4().hex
        record = self.runner._record(name)
        try:
            docker(*self.runner._command(name)[1:])
            resumed = DockerRunner(IMAGE, reviewed_image_id=IMAGE,
                                   journal_dir=self.runner.journal_dir, cleanup_timeout=10)
            resumed.recover(name)
            self.assertFalse(record.exists())
            self.check_removed(name)
        finally:
            subprocess.run(['docker', 'rm', '-f', name], capture_output=True, timeout=15)

    def test_recovery_cli_lists_and_removes_exact_recorded_container(self):
        name = 'issue-agent-' + uuid.uuid4().hex
        record = self.runner._record(name)
        try:
            docker(*self.runner._command(name)[1:])
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                recovery_main(['list', '--journal', str(self.runner.journal_dir)])
            self.assertEqual(json.loads(output.getvalue())[0]['name'], name)
            with contextlib.redirect_stdout(io.StringIO()):
                recovery_main(['recover', '--journal', str(self.runner.journal_dir),
                               '--image-id', IMAGE, '--name', name])
            self.assertFalse(record.exists())
            self.check_removed(name)
        finally:
            subprocess.run(['docker', 'rm', '-f', name], capture_output=True, timeout=15)

    def test_image_and_container_configuration(self):
        image = json.loads(docker("image", "inspect", IMAGE).stdout)[0]
        self.assertFalse(image["Config"].get("Volumes"))
        name = "issue-agent-fixture-inspect-" + uuid.uuid4().hex
        try:
            docker(*self.runner._command(name)[1:])
            info = json.loads(docker("inspect", name).stdout)[0]
            config, host = info["Config"], info["HostConfig"]
            self.assertEqual(host["NetworkMode"], "none")
            self.assertEqual(config["User"], "65534:65534")
            self.assertTrue(host["ReadonlyRootfs"])
            self.assertIn("ALL", host["CapDrop"])
            self.assertTrue(any("no-new-privileges" in item for item in host["SecurityOpt"]))
            self.assertEqual(host["Memory"], 128 * 1024 * 1024)
            self.assertEqual(host["MemorySwap"], 128 * 1024 * 1024)
            self.assertEqual(host["NanoCpus"], 500000000)
            self.assertEqual(host["PidsLimit"], 32)
            self.assertEqual(info["Mounts"], [])
            self.assertFalse(host.get("Binds"))
        finally:
            subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=15)


if __name__ == "__main__":
    unittest.main()
