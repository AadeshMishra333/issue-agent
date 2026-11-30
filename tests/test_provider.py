import json
import unittest

from issue_loop.proposal import CoderInput, ProposalParseError, ProposalValidationError
from issue_loop.provider import (
    FakeProvider, ProviderError, ProviderResponse, Usage, request_proposal,
)


class TestProviderBoundary(unittest.TestCase):
    def setUp(self):
        self.request = CoderInput(
            issue="Validate a slug",
            constraints=("Lowercase ASCII letters, digits and single hyphens",),
            allowed_target="solution/slug.py",
            feedback="Empty input must be rejected",
        )
        self.payload = {
            "target_path": "solution/slug.py",
            "code": "def is_valid_slug(text):\n    return True\n",
            "explanation": "Unverified proposal",
        }

    def test_valid_response_preserves_request_raw_text_and_usage(self):
        text = json.dumps(self.payload)
        usage = Usage(input_tokens=12, output_tokens=8)
        provider = FakeProvider(ProviderResponse(text, usage))
        result = request_proposal(provider, self.request)
        self.assertEqual(provider.requests, [self.request])
        self.assertEqual(result.raw_text, text)
        self.assertEqual(result.proposal.code, self.payload["code"])
        self.assertEqual(result.usage, usage)
        self.assertFalse(hasattr(result.proposal, "passed"))

    def test_usage_can_be_unavailable(self):
        provider = FakeProvider(ProviderResponse(json.dumps(self.payload)))
        self.assertIsNone(request_proposal(provider, self.request).usage)

    def test_malformed_response_is_a_parse_error(self):
        provider = FakeProvider(ProviderResponse('{"target_path":'))
        with self.assertRaises(ProposalParseError):
            request_proposal(provider, self.request)
        self.assertEqual(provider.requests, [self.request])

    def test_invalid_proposal_is_a_validation_error(self):
        provider = FakeProvider(ProviderResponse(json.dumps({**self.payload, "target_path": "../other.py"})))
        with self.assertRaises(ProposalValidationError):
            request_proposal(provider, self.request)

    def test_provider_failure_is_distinct(self):
        provider = FakeProvider(error="simulated provider failure")
        with self.assertRaisesRegex(ProviderError, "simulated provider failure"):
            request_proposal(provider, self.request)
        self.assertEqual(provider.requests, [self.request])

    def test_fake_requires_one_configured_outcome(self):
        with self.assertRaises(ValueError):
            FakeProvider()
        with self.assertRaises(ValueError):
            FakeProvider(ProviderResponse("{}"), error="failure")


if __name__ == "__main__":
    unittest.main()
