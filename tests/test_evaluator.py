import unittest
import json
import tempfile
from unittest.mock import patch
from pathlib import Path

from issue_loop.cli import main, write_report
from issue_loop.evaluator import evaluate
from issue_loop.fake_coder import make_fake_coder
from issue_loop.models import run


class TestSlugEvaluator(unittest.TestCase):
    def test_progress_written_before_next_candidate(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "run.json"
            def coder(issue):
                if path.exists():
                    saved = json.loads(path.read_text(encoding="utf-8"))
                    self.assertEqual(saved["status"], "IN_PROGRESS")
                    self.assertEqual(len(saved["attempts"]), 1)
                    return "second_solution"
                return "first_solution"
            result = run("issue", coder, evaluate,
                         on_progress=lambda snapshot: write_report(snapshot, path))
            write_report(result, path)
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(saved["status"], "PASSED")
            self.assertEqual(len(saved["attempts"]), 2)

    def test_failure_demo_writes_json(self):
        import os
        with tempfile.TemporaryDirectory() as directory:
            previous = os.getcwd()
            try:
                os.chdir(directory)
                with patch("sys.argv", ["issue_loop.cli", "--fail-twice"]):
                    main()
                report = json.loads(Path("run.json").read_text(encoding="utf-8"))
            finally:
                os.chdir(previous)
        self.assertEqual(report["status"], "FAILED_MAX_ATTEMPTS")
        self.assertEqual(len(report["attempts"]), 2)
        self.assertTrue(all(not a["report"]["passed"] for a in report["attempts"]))

    def test_candidates(self):
        first = evaluate("first_solution")
        self.assertFalse(first.passed)
        self.assertEqual([(f.text, f.expected, f.actual) for f in first.failures],
                         [("", False, True)])
        second = evaluate("second_solution")
        self.assertTrue(second.passed)
        self.assertEqual(second.failures, [])

    def test_complete_run(self):
        result = run("validate slug", make_fake_coder(), evaluate)
        self.assertEqual(result.status, "PASSED")
        self.assertEqual([(a.candidate, a.report.passed) for a in result.attempts],
                         [("first_solution", False), ("second_solution", True)])

    def test_empty_suite(self):
        with self.assertRaisesRegex(ValueError, "empty"):
            evaluate("second_solution", [])

    def test_unknown_candidate(self):
        with self.assertRaisesRegex(ValueError, "unknown candidate"):
            evaluate("missing")

    def test_all_failures_are_collected(self):
        result = evaluate("first_solution", [("", False), ("hello", False)])
        self.assertEqual([failure.text for failure in result.failures], ["", "hello"])

    def test_json_report_round_trip(self):
        result = run("validate slug", make_fake_coder(), evaluate)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "run.json"
            write_report(result, path)
            with path.open(encoding="utf-8") as source:
                report = json.load(source)
        self.assertEqual(report["status"], "PASSED")
        self.assertEqual(len(report["attempts"]), 2)
        self.assertEqual(report["attempts"][0]["report"]["failures"],
                         [{"text": "", "expected": False, "actual": True}])
        self.assertTrue(report["attempts"][1]["report"]["passed"])
