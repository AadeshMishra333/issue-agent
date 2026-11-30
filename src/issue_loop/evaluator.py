from .fake_coder import CANDIDATES
from .models import CaseFailure, TestResult

CASES = (("hello", True), ("a-12", True), ("", False), ("-abc", False),
         ("abc-", False), ("a--b", False), ("Hello", False), ("café", False))


def evaluate(candidate_name, cases=CASES):
    cases = tuple(cases)
    if not cases:
        raise ValueError("acceptance suite must not be empty")
    try:
        candidate = CANDIDATES[candidate_name]
    except KeyError:
        raise ValueError(f"unknown candidate: {candidate_name}") from None
    failures = []
    for text, expected in cases:
        actual = candidate(text)
        if actual != expected:
            failures.append(CaseFailure(text=text, expected=expected, actual=actual))
    return TestResult(passed=not failures, failures=failures)
