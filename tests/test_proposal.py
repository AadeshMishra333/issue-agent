import json
import unittest

from issue_loop.proposal import (Proposal, ProposalParseError, ProposalValidationError, parse_proposal, validate_proposal)


class TestProposalContract(unittest.TestCase):
    def setUp(self):
        self.valid = {"target_path": "solution/slug.py", "code": "def is_valid_slug(text):\n    return True\n", "explanation": "Proposed implementation"}

    def test_valid_shape_does_not_assert_correctness(self):
        proposal = validate_proposal(self.valid, allowed_target="solution/slug.py")
        self.assertIsInstance(proposal, Proposal)
        self.assertEqual(proposal.code, self.valid["code"])

    def test_rejects_untrusted_paths(self):
        for path in ("../solution/slug.py", "/solution/slug.py", "solution/other.py"):
            with self.subTest(path=path), self.assertRaises(ProposalValidationError):
                validate_proposal({**self.valid, "target_path": path}, allowed_target="solution/slug.py")

    def test_rejects_missing_extra_blank_and_wrong_type(self):
        for response in (None, {}, {**self.valid, "extra": 1}, {**self.valid, "code": "  "}, {**self.valid, "code": 3}):
            with self.subTest(response=response), self.assertRaises(ProposalValidationError):
                validate_proposal(response, allowed_target="solution/slug.py")

    def test_empty_trusted_target_is_invalid_configuration(self):
        with self.assertRaises(ValueError):
            validate_proposal(self.valid, allowed_target="")


class TestProposalTextBoundary(unittest.TestCase):
    def setUp(self):
        self.target = "solution/slug.py"
        self.valid = {"target_path": self.target, "code": "def is_valid_slug(text):\n    return True\n", "explanation": "Unverified proposal"}

    def test_valid_but_incorrect_code_is_only_a_proposal(self):
        proposal = parse_proposal(json.dumps(self.valid), allowed_target=self.target)
        self.assertEqual(proposal, Proposal(**self.valid))
        self.assertFalse(hasattr(proposal, "passed"))

    def test_invalid_json_is_a_parse_error(self):
        with self.assertRaises(ProposalParseError):
            parse_proposal('{"target_path":', allowed_target=self.target)

    def test_valid_json_wrong_top_level_is_a_contract_error(self):
        for text in ('null', '["solution/slug.py"]'):
            with self.subTest(text=text), self.assertRaises(ProposalValidationError):
                parse_proposal(text, allowed_target=self.target)

    def test_invalid_fields_and_paths_are_contract_errors(self):
        responses = [
            {"target_path": self.target, "code": "x"},
            {**self.valid, "extra": True},
            *({**self.valid, "target_path": path} for path in ("../solution/slug.py", "/solution/slug.py", "solution/other.py")),
            {**self.valid, "code": "  "},
            {**self.valid, "code": 42},
        ]
        for response in responses:
            with self.subTest(response=response), self.assertRaises(ProposalValidationError):
                parse_proposal(json.dumps(response), allowed_target=self.target)

if __name__ == "__main__":
    unittest.main()
