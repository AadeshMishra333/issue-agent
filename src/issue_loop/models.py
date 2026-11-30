from dataclasses import dataclass
from copy import deepcopy

@dataclass
class CaseFailure:
    text: str
    expected: bool
    actual: bool


@dataclass
class TestResult:
    passed: bool
    failures: list[CaseFailure]


@dataclass
class Attempt:
    """
    Represents the result of a candidate attempt to resolve an issue.
    """
    candidate: str #a field called candidate to represent the attempt
    report: TestResult


@dataclass
class RunResult:
    """
    Represents the overall result of an issue resolution process.
    """
    status: str
    attempts: list[Attempt]
    error: str | None = None
    error_candidate: str | None = None

def run(issue, coder, evaluator, max_attempts=2, on_progress=None):
    """Call on_progress with an independent IN_PROGRESS snapshot after each evaluation.

    Callback errors propagate: a failed checkpoint must not look like a saved run.
    """
    if max_attempts < 1:
        raise ValueError("max_attempts must be at least 1")

    attempts = []

    for _ in range(max_attempts):
        try:
            candidate = coder(issue)
        except StopIteration:
            return RunResult(status="CODER_EXHAUSTED", attempts=attempts)

        try:
            report = evaluator(candidate)
        except Exception as exc:
            return RunResult(
                status="EVALUATOR_ERROR",
                attempts=attempts,
                error=f"{type(exc).__name__}: {exc}",
                error_candidate=candidate,
            )

        attempt = Attempt(candidate=candidate, report=report)
        attempts.append(attempt)

        if on_progress is not None:
            on_progress(RunResult(status="IN_PROGRESS", attempts=deepcopy(attempts)))

        if report.passed:
            return RunResult(status="PASSED", attempts=attempts)

    return RunResult(status="FAILED_MAX_ATTEMPTS", attempts=attempts)

