import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from issue_loop.manual_review import review_report
from issue_loop.isolated_evaluator import RunnerError, RunnerTimeout


class ManualReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = self.root / 'proposal.json'
        self.payload = {'target_path': 'solution/slug.py', 'code': 'fixture code', 'explanation': 'fixture'}
        self.data = {'status': 'PROPOSED', 'attempts': [{'outcome': 'PROPOSED',
                     'proposal': self.payload, 'usage': {'input_tokens': 3}}]}
        self.path.write_text(json.dumps(self.data), encoding='utf-8')
        self.factory = Mock()
        self.runner = self.factory.return_value
        self.image = 'sha256:' + 'a' * 64
        (self.root / 'journal').mkdir()

    def review(self, response):
        return review_report(self.path, self.factory, self.root / 'journal', self.image,
                             confirm=lambda _: response, show=lambda _: None)

    def test_decline_never_creates_runner(self):
        self.assertEqual(self.review('no')['evaluation_status'], 'NOT_EVALUATED')
        self.factory.assert_not_called()

    def test_success_preserves_proposal_usage_and_results(self):
        self.runner.evaluate.side_effect = [True, True, False, False, False, False, False, False, False]
        report = self.review('EVALUATE')
        self.assertEqual(report['evaluation_status'], 'PASSED')
        self.assertEqual(report['source_attempts'][0]['usage']['input_tokens'], 3)
        self.assertTrue(report['experimental'])

    def test_timeout_stops_immediately(self):
        self.runner.evaluate.side_effect = RunnerTimeout('timeout')
        self.assertEqual(self.review('EVALUATE')['evaluation_status'], 'TIMEOUT')
        self.assertEqual(self.runner.evaluate.call_count, 1)

    def test_runner_error_stops_and_preserves_detail(self):
        self.runner.evaluate.side_effect = RunnerError('unavailable')
        report = self.review('EVALUATE')
        self.assertEqual(report['evaluation_status'], 'EVALUATION_ERROR')
        self.assertEqual(report['evaluation']['error'], 'unavailable')
        self.assertEqual(self.runner.evaluate.call_count, 1)

    def test_failed_candidate_records_failures(self):
        self.runner.evaluate.return_value = True
        report = self.review('EVALUATE')
        self.assertEqual(report['evaluation_status'], 'FAILED')
        self.assertTrue(report['evaluation']['failures'])

    def test_pending_record_prevents_execution(self):
        journal = self.root / 'journal'
        (journal / 'unfinished.json').write_text('{}', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'unresolved'):
            self.review('EVALUATE')
        self.factory.assert_not_called()

    def test_disallowed_proposal_prevents_execution(self):
        self.payload['target_path'] = '../x'
        self.path.write_text(json.dumps(self.data), encoding='utf-8')
        with self.assertRaises(ValueError):
            self.review('EVALUATE')
        self.factory.assert_not_called()
