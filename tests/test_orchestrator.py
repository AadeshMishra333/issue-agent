import unittest
from unittest.mock import Mock

from issue_loop.models import CaseFailure, TestResult, run


def failed_report():
    return TestResult(False, [CaseFailure(text="", expected=False, actual=True)])


class TestRun(unittest.TestCase):
    def test_progress_snapshots_are_independent(self):
        coder = Mock(side_effect=["first_solution", "second_solution"])
        evaluator = Mock(side_effect=[failed_report(), TestResult(True, [])])
        snapshots = []
        result = run("issue", coder, evaluator, on_progress=snapshots.append)
        self.assertEqual([s.status for s in snapshots], ["IN_PROGRESS", "IN_PROGRESS"])
        self.assertEqual([len(s.attempts) for s in snapshots], [1, 2])
        snapshots[0].attempts[0].report.failures.clear()
        self.assertEqual(len(result.attempts[0].report.failures), 1)
        self.assertEqual(len(snapshots[1].attempts[0].report.failures), 1)
        self.assertEqual(result.status, "PASSED")

    def test_progress_callback_error_propagates(self):
        coder = Mock(return_value="first_solution")
        evaluator = Mock(return_value=failed_report())
        progress = Mock(side_effect=OSError("write failed"))
        with self.assertRaisesRegex(OSError, "write failed"):
            run("issue", coder, evaluator, on_progress=progress)
        self.assertEqual(coder.call_count, 1)

    def test_evaluator_error_preserves_completed_attempts(self):
        coder = Mock(side_effect=["first_solution", "second_solution", "unused"])
        evaluator = Mock(side_effect=[failed_report(), ValueError("broken suite")])
        result = run("example issue", coder, evaluator, max_attempts=3)
        self.assertEqual(result.status, "EVALUATOR_ERROR")
        self.assertEqual([a.candidate for a in result.attempts], ["first_solution"])
        self.assertEqual(result.error_candidate, "second_solution")
        self.assertEqual(result.error, "ValueError: broken suite")
        self.assertEqual(coder.call_count, 2)
        self.assertEqual(evaluator.call_count, 2)

    def test_fail_then_pass(self):
        coder = Mock(side_effect=["first_solution", "second_solution"])
        evaluator = Mock(side_effect=[failed_report(), TestResult(True, [])])

        result = run("example issue", coder, evaluator, max_attempts=2)

        self.assertEqual(result.status, "PASSED")
        self.assertEqual(len(result.attempts), 2)
        self.assertEqual(result.attempts[0].candidate, "first_solution")
        self.assertFalse(result.attempts[0].report.passed)
        self.assertEqual(result.attempts[1].candidate, "second_solution")
        self.assertTrue(result.attempts[1].report.passed)
        self.assertEqual(coder.call_count, 2)
        self.assertEqual(evaluator.call_count, 2)

    def test_pass_immediately(self):
        coder = Mock(side_effect=["first_solution", "unused_solution"])
        evaluator = Mock(return_value=TestResult(True, []))

        result = run("example issue", coder, evaluator, max_attempts=2)

        self.assertEqual(result.status, "PASSED")
        self.assertEqual(len(result.attempts), 1)
        self.assertEqual(coder.call_count, 1)
        self.assertEqual(evaluator.call_count, 1)

    def test_fail_until_attempt_limit(self):
        coder = Mock(side_effect=["first_solution", "second_solution", "unused"])
        evaluator = Mock(return_value=failed_report())

        result = run("example issue", coder, evaluator, max_attempts=2)

        self.assertEqual(result.status, "FAILED_MAX_ATTEMPTS")
        self.assertEqual(len(result.attempts), 2)
        self.assertEqual(coder.call_count, 2)
        self.assertEqual(evaluator.call_count, 2)

    def test_zero_limit_raises_before_calling_coder(self):
        coder = Mock()
        evaluator = Mock()

        with self.assertRaises(ValueError):
            run("example issue", coder, evaluator, max_attempts=0)

        coder.assert_not_called()
        evaluator.assert_not_called()

    def test_coder_exhaustion_preserves_attempts(self):
        coder = Mock(side_effect=["first_solution", "second_solution"])
        evaluator = Mock(return_value=failed_report())

        result = run("example issue", coder, evaluator, max_attempts=3)

        self.assertEqual(result.status, "CODER_EXHAUSTED")
        self.assertEqual(len(result.attempts), 2)
        self.assertEqual(coder.call_count, 3)
        self.assertEqual(evaluator.call_count, 2)
        self.assertEqual(
            [attempt.candidate for attempt in result.attempts],
            ["first_solution", "second_solution"],
        )

    
