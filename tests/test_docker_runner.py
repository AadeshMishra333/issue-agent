import io
import json
import subprocess
import tempfile
from pathlib import Path
import threading
import unittest
from unittest.mock import Mock, patch

from issue_loop.docker_runner import DockerRunner
from issue_loop.isolated_evaluator import RunnerError, RunnerTimeout


class Sink(io.BytesIO):
    def close(self):
        self.saved = self.getvalue()
        super().close()


def process(output=b'true', error=b'', exit_code=0, running=False):
    p = Mock()
    p.stdin = Sink()
    p.stdout = io.BufferedReader(io.BytesIO(output))
    p.stderr = io.BufferedReader(io.BytesIO(error))
    p.returncode = exit_code
    p.poll.return_value = None if running else exit_code
    return p


class DockerRunnerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.image = 'sha256:' + 'a' * 64
        self.runner = DockerRunner(self.image, reviewed_image_id=self.image, journal_dir=self.tmp.name,
                                   timeout=0.02, output_limit=64)
        self.create = patch('issue_loop.docker_runner.subprocess.run').start()
        self.spawn = patch('issue_loop.docker_runner.subprocess.Popen').start()
        self.addCleanup(patch.stopall)
        self.create.return_value = subprocess.CompletedProcess([], 0)
        self.proc = process()
        self.spawn.return_value = self.proc

    def test_config_and_data_are_separate(self):
        code, text = 'code "x"\nnext', 'a "b"\nend'
        self.assertTrue(self.runner.evaluate(code, text))
        cmd = self.create.call_args_list[0].args[0]
        for part in ('--network', 'none', '--read-only', '--user', '65534:65534',
                     '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges=true',
                     '--memory', '--memory-swap', '--cpus', '--pids-limit', '--pull', 'never'):
            self.assertIn(part, cmd)
        for part in ('--mount', '--volume', '-v', '--env', '-e', '--privileged'):
            self.assertNotIn(part, cmd)
        self.assertNotIn(code, cmd)
        self.assertNotIn(text, cmd)
        self.assertEqual(json.loads(self.proc.stdin.saved), {'code': code, 'input': text})
        name = cmd[cmd.index('--name') + 1]
        self.assertEqual(self.create.call_args_list[1].args[0], ['docker', 'rm', '--force', name])
        self.assertEqual(list(Path(self.tmp.name).iterdir()), [])

    def test_rejects_unreviewed_and_mutable_image(self):
        for image, reviewed in [('worker:latest', 'worker:latest'),
                                ('sha256:' + 'b' * 64, self.image)]:
            with self.subTest(image=image), self.assertRaises(ValueError):
                DockerRunner(image, reviewed_image_id=reviewed, journal_dir=self.tmp.name)

    def test_recovery_checks_identity_and_removes_only_recorded_container(self):
        name = 'issue-agent-' + 'b' * 32
        self.runner._record(name)
        info = [{'Name': '/' + name, 'Image': self.image,
                 'Config': {'Labels': {'issue-agent.run': name}}}]
        self.create.side_effect = [subprocess.CompletedProcess([], 0, stdout=json.dumps(info).encode()),
                                   subprocess.CompletedProcess([], 0)]
        self.runner.recover(name)
        self.assertEqual(self.create.call_args_list[-1].args[0], ['docker', 'rm', '--force', name])
        self.assertFalse((Path(self.tmp.name) / (name + '.json')).exists())

    def test_recovery_rejects_unrelated_container_and_retains_record(self):
        name = 'issue-agent-' + 'c' * 32
        self.runner._record(name)
        info = [{'Name': '/' + name, 'Image': self.image, 'Config': {'Labels': {}}}]
        self.create.return_value = subprocess.CompletedProcess([], 0, stdout=json.dumps(info).encode())
        with self.assertRaisesRegex(RunnerError, 'identity'):
            self.runner.recover(name)
        self.assertEqual(self.create.call_count, 1)
        self.assertTrue((Path(self.tmp.name) / (name + '.json')).exists())

    def test_recovery_keeps_record_when_absent_or_cleanup_fails(self):
        name = 'issue-agent-' + 'd' * 32
        self.runner._record(name)
        self.create.return_value = subprocess.CompletedProcess([], 1)
        with self.assertRaises(RunnerError):
            self.runner.recover(name)
        self.assertTrue((Path(self.tmp.name) / (name + '.json')).exists())
        info = [{'Name': '/' + name, 'Image': self.image,
                 'Config': {'Labels': {'issue-agent.run': name}}}]
        self.create.side_effect = [subprocess.CompletedProcess([], 0, stdout=json.dumps(info).encode()),
                                   subprocess.CompletedProcess([], 1)]
        with self.assertRaises(RunnerError):
            self.runner.recover(name)
        self.assertTrue((Path(self.tmp.name) / (name + '.json')).exists())

    def test_bad_output_or_exit_rejected(self):
        for output, error, exit_code in [(b'true false', b'', 0), (b'not json', b'', 0),
                                          (b'1', b'', 0), (b'true' + b' ' * 70, b'', 0),
                                          (b'true', b'x' * 70, 0), (b'true', b'', 1)]:
            with self.subTest(output=output, exit_code=exit_code):
                self.spawn.return_value = process(output, error, exit_code)
                with self.assertRaises(RunnerError):
                    self.runner.evaluate('code', 'input')

    def test_unavailable_docker(self):
        self.create.side_effect = FileNotFoundError()
        with self.assertRaises(RunnerError):
            self.runner.evaluate('code', 'input')
        self.spawn.assert_not_called()

    def test_timeout_cleans_container(self):
        self.proc = process(running=True)
        self.spawn.return_value = self.proc
        with self.assertRaises(RunnerTimeout):
            self.runner.evaluate('code', 'input')
        name = self.create.call_args_list[0].args[0][3]
        self.assertEqual(self.create.call_args_list[1].args[0], ['docker', 'rm', '--force', name])
        self.proc.kill.assert_called_once()

    def test_creation_timeout_cleans_up_after_late_success(self):
        started = threading.Event()
        release = threading.Event()
        cleaned = threading.Event()
        names = []

        def run_command(command, **kwargs):
            if command[1] == 'create':
                names.append(command[3])
                started.set()
                release.wait(timeout=5)
                return subprocess.CompletedProcess(command, 0)
            self.assertEqual(command, ['docker', 'rm', '--force', names[0]])
            cleaned.set()
            return subprocess.CompletedProcess(command, 0)

        self.create.side_effect = run_command
        self.runner.cleanup_timeout = 0.05
        try:
            with self.assertRaisesRegex(RunnerError, 'delayed cleanup pending'):
                self.runner.evaluate('code', 'input')
            self.assertTrue(started.is_set())
            self.assertFalse(cleaned.is_set())
            self.spawn.assert_not_called()
        finally:
            release.set()
        self.assertTrue(cleaned.wait(timeout=5))

    def test_streams_closed_after_success(self):
        stdout, stderr = self.proc.stdout, self.proc.stderr
        self.assertTrue(self.runner.evaluate('code', 'input'))
        self.assertTrue(stdout.closed)
        self.assertTrue(stderr.closed)
    def test_cleanup_failure_cannot_succeed(self):
        self.create.side_effect = [subprocess.CompletedProcess([], 0), subprocess.CompletedProcess([], 1)]
        with self.assertRaisesRegex(RunnerError, 'cleanup'):
            self.runner.evaluate('code', 'input')

    def test_cleanup_timeout_cannot_succeed(self):
        self.create.side_effect = [subprocess.CompletedProcess([], 0), subprocess.TimeoutExpired('docker', 1)]
        with self.assertRaisesRegex(RunnerError, 'cleanup'):
            self.runner.evaluate('code', 'input')


if __name__ == '__main__':
    unittest.main()
