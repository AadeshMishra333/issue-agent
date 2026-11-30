import json
import unittest
import tempfile
from pathlib import Path
from unittest.mock import Mock

from issue_loop.proposal import CoderInput
from issue_loop.provider import ProviderError, ProviderResponse, Usage
from issue_loop.proposal_workflow import run_proposals, write_proposal_report


class TestProposalWorkflow(unittest.TestCase):
    def setUp(self):
        self.request = CoderInput("slug issue", ("ASCII",), "solution/slug.py")
        self.valid = json.dumps({"target_path": "solution/slug.py", "code": "return True", "explanation": "untested"})

    def test_invalid_then_proposed_preserves_usage_and_feedback(self):
        provider = Mock()
        provider.generate.side_effect = [ProviderResponse("{", Usage(10, 5)), ProviderResponse(self.valid, Usage(11, 6))]
        result = run_proposals(provider, self.request)
        self.assertEqual(result.status, "PROPOSED")
        self.assertEqual([a.outcome for a in result.attempts], ["INVALID_RESPONSE", "PROPOSED"])
        self.assertEqual(result.attempts[0].usage, Usage(10, 5))
        self.assertEqual(result.attempts[0].raw_text, "{")
        self.assertIn("valid JSON", provider.generate.call_args_list[1].args[0].feedback)
        self.assertEqual(provider.generate.call_count, 2)

    def test_provider_error_stops(self):
        provider = Mock()
        provider.generate.side_effect = ProviderError("unavailable")
        result = run_proposals(provider, self.request, 3)
        self.assertEqual(result.status, "PROVIDER_ERROR")
        self.assertEqual(result.attempts[0].error, "unavailable")
        self.assertEqual(provider.generate.call_count, 1)

    def test_invalid_path_stops_at_limit_and_preserves_usage(self):
        provider = Mock()
        provider.generate.return_value = ProviderResponse(json.dumps({"target_path": "../bad", "code": "x", "explanation": "x"}), Usage(2, 3))
        result = run_proposals(provider, self.request, 2)
        self.assertEqual(result.status, "FAILED_MAX_ATTEMPTS")
        self.assertEqual([a.usage for a in result.attempts], [Usage(2, 3), Usage(2, 3)])
        self.assertEqual(provider.generate.call_count, 2)

    def test_bad_limit_prevents_provider_call(self):
        provider = Mock()
        with self.assertRaises(ValueError):
            run_proposals(provider, self.request, 0)
        provider.generate.assert_not_called()

    def test_original_feedback_survives_format_retry(self):
        from dataclasses import replace
        request = replace(self.request, feedback="Reject empty input")
        provider = Mock()
        provider.generate.side_effect = [ProviderResponse("{"), ProviderResponse(self.valid)]
        result = run_proposals(provider, request)
        self.assertIn("Reject empty input", result.attempts[1].feedback)
        self.assertIn("valid JSON", result.attempts[1].feedback)

    def test_deadline_stops_before_retry_and_retains_attempt(self):
        provider = Mock()
        provider.generate.return_value = ProviderResponse("{", Usage(2, 3))
        clock = Mock(side_effect=[0, 0, 1, 60])
        result = run_proposals(provider, self.request, deadline_seconds=60, clock=clock)
        self.assertEqual(result.status, "DEADLINE_EXCEEDED")
        self.assertEqual(len(result.attempts), 1)
        self.assertEqual(provider.generate.call_count, 1)
        self.assertEqual(provider.generate.call_args.kwargs["timeout_seconds"], 60)

    def test_late_valid_response_keeps_proposal_and_usage(self):
        provider = Mock()
        provider.generate.return_value = ProviderResponse(self.valid, Usage(4, 7))
        result = run_proposals(provider, self.request, deadline_seconds=60,
                               clock=Mock(side_effect=[0, 0, 60]))
        self.assertEqual(result.status, "DEADLINE_EXCEEDED")
        self.assertEqual(result.attempts[0].outcome, "PROPOSED")
        self.assertEqual(result.attempts[0].proposal.target_path, "solution/slug.py")
        self.assertEqual(result.attempts[0].usage, Usage(4, 7))
        self.assertEqual(provider.generate.call_count, 1)

    def test_late_invalid_response_is_deadline_not_attempt_limit(self):
        provider = Mock()
        provider.generate.return_value = ProviderResponse("{", Usage(1, 2))
        result = run_proposals(provider, self.request, max_attempts=1, deadline_seconds=60,
                               clock=Mock(side_effect=[0, 0, 61]))
        self.assertEqual(result.status, "DEADLINE_EXCEEDED")
        self.assertEqual(result.attempts[0].outcome, "INVALID_RESPONSE")

    def test_provider_error_preserves_known_or_unknown_usage(self):
        for usage in (Usage(10, 0), None):
            with self.subTest(usage=usage):
                provider = Mock()
                provider.generate.side_effect = ProviderError("no text", usage=usage)
                result = run_proposals(provider, self.request)
                self.assertEqual(result.attempts[0].usage, usage)

    def test_report_round_trip(self):
        provider = Mock()
        provider.generate.side_effect = [ProviderResponse("{", Usage(2, 3)), ProviderResponse(self.valid)]
        result = run_proposals(provider, self.request)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "report.json"
            write_proposal_report(result, path)
            report = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(report["status"], "PROPOSED")
        self.assertFalse(report["proposals_tested"])
        self.assertIsNone(report["cost"])
        self.assertEqual(report["attempts"][0]["usage"]["input_tokens"], 2)
        self.assertIn("valid JSON", report["attempts"][1]["feedback"])
