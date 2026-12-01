"""Host-side evaluation contract; this module never executes candidate code."""

from dataclasses import dataclass
from typing import Iterable, Protocol

from .models import CaseFailure
from .proposal import Proposal


class RunnerError(Exception):
    """A runner could not execute a case or return a well-formed result."""


class RunnerTimeout(RunnerError):
    """A runner exceeded its execution time limit."""


class CandidateRunner(Protocol):
    def evaluate(self, code_text: str, input_text: str) -> object:
        """Return a candidate value or raise RunnerError/RunnerTimeout."""
        ...


@dataclass(frozen=True)
class EvaluationResult:
    status: str
    failures: tuple[CaseFailure, ...] = ()
    error: str | None = None
    error_case: str | None = None


def evaluate_proposal(
    proposal: Proposal,
    cases: Iterable[tuple[str, bool]],
    runner: CandidateRunner,
) -> EvaluationResult:
    """Compare runner results with trusted host-owned expectations.

    The caller supplies a validated proposal and trusted cases. No proposal
    code is executed here; execution is solely the runner's responsibility.
    """
    cases = tuple(cases)
    if not cases:
        raise ValueError("acceptance suite must not be empty")
    for text, expected in cases:
        if not isinstance(text, str) or type(expected) is not bool:
            raise ValueError("each case must contain a string and a boolean")

    failures = []
    for text, expected in cases:
        try:
            actual = runner.evaluate(proposal.code, text)
        except RunnerTimeout as exc:
            return EvaluationResult("TIMEOUT", tuple(failures), str(exc), text)
        except RunnerError as exc:
            return EvaluationResult("EVALUATION_ERROR", tuple(failures), str(exc), text)
        except Exception as exc:
            return EvaluationResult("EVALUATION_ERROR", tuple(failures),
                                    f"{type(exc).__name__}: {exc}", text)
        if type(actual) is not bool:
            return EvaluationResult(
                "EVALUATION_ERROR", tuple(failures),
                "runner returned a non-boolean result", text,
            )
        if actual != expected:
            failures.append(CaseFailure(text=text, expected=expected, actual=actual))
    return EvaluationResult("FAILED" if failures else "PASSED", tuple(failures))
