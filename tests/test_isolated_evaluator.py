import unittest
from unittest.mock import Mock

from issue_loop.isolated_evaluator import RunnerError, RunnerTimeout, evaluate_proposal
from issue_loop.proposal import Proposal


class TestIsolatedEvaluator(unittest.TestCase):
    def setUp(self):
        self.proposal = Proposal("solution/slug.py", "unexecuted code", "fixture")
        self.cases = (("hello", True), ("", False), ("hello\n", False))
        self.runner = Mock()

    def test_all_cases_pass(self):
        self.runner.evaluate.side_effect = [True, False, False]
        result = evaluate_proposal(self.proposal, self.cases, self.runner)
        self.assertEqual(result.status, "PASSED")
        self.assertEqual(result.failures, ())
        self.assertEqual(self.runner.evaluate.call_count, 3)
        self.runner.evaluate.assert_any_call(self.proposal.code, "hello\n")

    def test_multiple_mismatches_are_retained(self):
        self.runner.evaluate.side_effect = [False, True, False]
        result = evaluate_proposal(self.proposal, self.cases, self.runner)
        self.assertEqual(result.status, "FAILED")
        self.assertEqual([(f.text, f.expected, f.actual) for f in result.failures],
                         [("hello", True, False), ("", False, True)])

    def test_empty_suite_does_not_call_runner(self):
        with self.assertRaisesRegex(ValueError, "empty"):
            evaluate_proposal(self.proposal, [], self.runner)
        self.runner.evaluate.assert_not_called()

    def test_invalid_trusted_case_does_not_call_runner(self):
        with self.assertRaises(ValueError):
            evaluate_proposal(self.proposal, [("hello", 1)], self.runner)
        self.runner.evaluate.assert_not_called()

    def test_non_boolean_result_retains_earlier_failures(self):
        self.runner.evaluate.side_effect = [False, 1]
        result = evaluate_proposal(self.proposal, self.cases, self.runner)
        self.assertEqual(result.status, "EVALUATION_ERROR")
        self.assertEqual(result.error_case, "")
        self.assertEqual(len(result.failures), 1)
        self.assertEqual(self.runner.evaluate.call_count, 2)

    def test_timeout_preserves_failure_and_stops(self):
        self.runner.evaluate.side_effect = [False, RunnerTimeout("time limit")]
        result = evaluate_proposal(self.proposal, self.cases, self.runner)
        self.assertEqual(result.status, "TIMEOUT")
        self.assertEqual(result.error_case, "")
        self.assertEqual(result.error, "time limit")
        self.assertEqual(len(result.failures), 1)
        self.assertEqual(self.runner.evaluate.call_count, 2)

    def test_runner_error_is_not_a_failed_case(self):
        self.runner.evaluate.side_effect = RunnerError("malformed output")
        result = evaluate_proposal(self.proposal, self.cases, self.runner)
        self.assertEqual(result.status, "EVALUATION_ERROR")
        self.assertEqual(result.error_case, "hello")
        self.assertEqual(result.error, "malformed output")
        self.assertEqual(result.failures, ())
        self.assertEqual(self.runner.evaluate.call_count, 1)


if __name__ == "__main__":
    unittest.main()
