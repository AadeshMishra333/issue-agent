"""Bounded proposal generation; proposals are never executed here."""

from dataclasses import asdict, dataclass, replace
import json
import math
from pathlib import Path
from time import monotonic

from .proposal import CoderInput, Proposal, ProposalParseError, ProposalValidationError, parse_proposal
from .provider import Provider, ProviderError, Usage


@dataclass(frozen=True)
class ProposalAttempt:
    feedback: str | None
    outcome: str
    usage: Usage | None = None
    raw_text: str | None = None
    error: str | None = None
    proposal: Proposal | None = None


@dataclass(frozen=True)
class ProposalRun:
    status: str
    attempts: tuple[ProposalAttempt, ...]


def run_proposals(provider: Provider, request: CoderInput, max_attempts: int = 2, *,
                  deadline_seconds: float = 60, clock=monotonic) -> ProposalRun:
    """Retry malformed/invalid responses with format feedback; stop on provider errors.

    Feedback concerns response structure, not execution or correctness of generated code.
    """
    if not isinstance(max_attempts, int) or isinstance(max_attempts, bool) or max_attempts < 1:
        raise ValueError("max_attempts must be a positive integer")
    if not isinstance(request.allowed_target, str) or not request.allowed_target.strip():
        raise ValueError("allowed_target must be a nonempty string")
    if isinstance(deadline_seconds, bool) or not isinstance(deadline_seconds, (int, float)) or not math.isfinite(deadline_seconds) or deadline_seconds <= 0:
        raise ValueError("deadline_seconds must be positive and finite")

    attempts = []
    current = request
    deadline = clock() + deadline_seconds
    for _ in range(max_attempts):
        remaining = deadline - clock()
        if remaining <= 0:
            return ProposalRun("DEADLINE_EXCEEDED", tuple(attempts))
        try:
            response = provider.generate(current, timeout_seconds=remaining)
        except ProviderError as exc:
            attempts.append(ProposalAttempt(current.feedback, "PROVIDER_ERROR", usage=exc.usage, error=str(exc)))
            return ProposalRun("DEADLINE_EXCEEDED" if clock() >= deadline else "PROVIDER_ERROR", tuple(attempts))

        try:
            proposal = parse_proposal(response.text, allowed_target=request.allowed_target)
        except (ProposalParseError, ProposalValidationError) as exc:
            attempts.append(ProposalAttempt(current.feedback, "INVALID_RESPONSE", response.usage,
                                            response.text, str(exc)))
            if clock() >= deadline:
                return ProposalRun("DEADLINE_EXCEEDED", tuple(attempts))
            feedback = ("Response format rejected: " + str(exc) + ". Return a JSON object with exactly "
                        "nonempty string fields target_path, code, and explanation; "
                        "target_path must equal the allowed target.")
            current = replace(current, feedback=(request.feedback + "\n\n" + feedback) if request.feedback else feedback)
            continue

        attempts.append(ProposalAttempt(current.feedback, "PROPOSED", response.usage,
                                        response.text, proposal=proposal))
        return ProposalRun("DEADLINE_EXCEEDED" if clock() >= deadline else "PROPOSED", tuple(attempts))

    return ProposalRun("FAILED_MAX_ATTEMPTS", tuple(attempts))


def write_proposal_report(result: ProposalRun, path) -> None:
    """Save a report; code is serialized as untested data, never executed."""
    report = asdict(result)
    report["proposals_tested"] = False
    report["cost"] = None
    with Path(path).open("w", encoding="utf-8") as output:
        json.dump(report, output, indent=2, ensure_ascii=False)
        output.write("\n")
