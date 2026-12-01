import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from issue_loop.isolated_evaluator import RunnerError
from issue_loop.recovery import list_pending, main


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.name = 'issue-agent-' + 'a' * 32
        self.image = 'sha256:' + 'b' * 64
        self.record = self.root / (self.name + '.json')

    def test_list_is_read_only_and_marks_creation_unresolved(self):
        self.record.write_text(json.dumps({'name': self.name, 'image': self.image}), encoding='utf-8')
        self.assertEqual(list_pending(self.root), [{'record': self.record.name, 'status': 'UNRESOLVED',
                         'name': self.name, 'image': self.image, 'error': None}])
        self.assertTrue(self.record.exists())

    def test_bad_and_mismatched_records_are_visible(self):
        self.record.write_text('{', encoding='utf-8')
        other = self.root / 'other.json'
        other.write_text(json.dumps({'name': self.name, 'image': self.image}), encoding='utf-8')
        records = list_pending(self.root)
        self.assertEqual(len(records), 2)
        self.assertTrue(all(item['status'] == 'UNRESOLVED' and item['error'] for item in records))
        self.assertTrue(self.record.exists())

    def test_missing_journal_is_empty_and_file_path_is_error(self):
        self.assertEqual(list_pending(self.root / 'missing'), [])
        self.record.write_text('{}', encoding='utf-8')
        with self.assertRaises(RunnerError):
            list_pending(self.record)

    def test_list_cli_never_calls_docker(self):
        with patch('issue_loop.docker_runner.subprocess.run') as run, contextlib.redirect_stdout(io.StringIO()):
            main(['list', '--journal', str(self.root)])
        run.assert_not_called()

    def test_recover_cli_passes_exact_reviewed_id_and_name(self):
        with patch('issue_loop.recovery.DockerRunner') as runner, contextlib.redirect_stdout(io.StringIO()):
            main(['recover', '--journal', str(self.root), '--image-id', self.image, '--name', self.name])
        runner.assert_called_once_with(self.image, reviewed_image_id=self.image, journal_dir=str(self.root))
        runner.return_value.recover.assert_called_once_with(self.name)
