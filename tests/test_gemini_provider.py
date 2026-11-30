import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from issue_loop.gemini_provider import GeminiProvider
from issue_loop.proposal import CoderInput, ProposalParseError, ProposalValidationError
from issue_loop.provider import ProviderError, Usage, request_proposal


class TestGeminiProvider(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.provider = GeminiProvider(self.client, "gemini-test")
        self.request = CoderInput("slug issue", ("lowercase ASCII",),
                                  "solution/slug.py", "empty input failed")
        self.text = json.dumps({"target_path": "solution/slug.py", "code": "return True",
                                "explanation": "untested"})

    def test_response_and_prompt(self):
        self.client.models.generate_content.return_value = SimpleNamespace(
            text=self.text, usage_metadata=SimpleNamespace(prompt_token_count=12, candidates_token_count=8))
        result = request_proposal(self.provider, self.request)
        self.assertEqual(result.usage, Usage(12, 8))
        self.assertEqual(result.proposal.code, "return True")
        args = self.client.models.generate_content.call_args.kwargs
        self.assertEqual(args["model"], "gemini-test")
        for value in ("slug issue", "lowercase ASCII", "solution/slug.py", "empty input failed"):
            self.assertIn(value, args["contents"])
        self.assertEqual(args["config"]["response_mime_type"], "application/json")

    def test_missing_usage(self):
        self.client.models.generate_content.return_value = SimpleNamespace(text=self.text)
        self.assertIsNone(self.provider.generate(self.request).usage)

    def test_no_text(self):
        for value in (None, "", "  "):
            with self.subTest(value=value):
                self.client.models.generate_content.return_value = SimpleNamespace(text=value)
                with self.assertRaises(ProviderError):
                    self.provider.generate(self.request)

    def test_missing_text_preserves_usage(self):
        self.client.models.generate_content.return_value = SimpleNamespace(
            text=None, usage_metadata=SimpleNamespace(prompt_token_count=3, candidates_token_count=0))
        with self.assertRaises(ProviderError) as caught:
            self.provider.generate(self.request)
        self.assertEqual(caught.exception.usage, Usage(3, 0))

    def test_request_timeout_capped_by_remaining_deadline(self):
        self.client.models.generate_content.return_value = SimpleNamespace(text=self.text)
        self.provider.generate(self.request, timeout_seconds=4)
        args = self.client.models.generate_content.call_args.kwargs
        self.assertEqual(args["config"]["http_options"]["timeout"], 4000)

    def test_request_error(self):
        self.client.models.generate_content.side_effect = RuntimeError("failure")
        with self.assertRaises(ProviderError) as caught:
            self.provider.generate(self.request)
        self.assertIsInstance(caught.exception.__cause__, RuntimeError)

    def test_parsing_and_path_validation_remain_separate(self):
        for text, error in (("{", ProposalParseError),
                            (json.dumps({"target_path": "../secret.py", "code": "x", "explanation": "x"}), ProposalValidationError)):
            with self.subTest(text=text):
                self.client.models.generate_content.return_value = SimpleNamespace(text=text)
                with self.assertRaises(error):
                    request_proposal(self.provider, self.request)


if __name__ == "__main__":
    unittest.main()
