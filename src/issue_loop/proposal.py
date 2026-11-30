"""Contracts for unexecuted model proposals; independent of the local demo."""

import json
from dataclasses import dataclass
from typing import Mapping


@dataclass(frozen=True)
class CoderInput:
    issue: str
    constraints: tuple[str, ...]
    allowed_target: str
    feedback: str | None = None


@dataclass(frozen=True)
class Proposal:
    target_path: str
    code: str
    explanation: str


class ProposalValidationError(ValueError):
    """The response did not meet the proposal contract."""


def validate_proposal(response: object, *, allowed_target: str) -> Proposal:
    """Validate response shape only. Returned code is untested and unexecuted.

    allowed_target is supplied by the application, never by the model. Exact
    comparison rejects alternate paths, including traversal and absolute paths.
    This function does not open or write the target path.
    """
    if not isinstance(allowed_target, str) or not allowed_target.strip():
        raise ValueError("allowed_target must be a nonempty string")
    if not isinstance(response, Mapping):
        raise ProposalValidationError("proposal must be an object")
    fields = {"target_path", "code", "explanation"}
    if set(response) != fields:
        raise ProposalValidationError("proposal must contain exactly target_path, code, and explanation")
    for field in fields:
        if not isinstance(response[field], str) or not response[field].strip():
            raise ProposalValidationError(f"{field} must be a nonempty string")
    if response["target_path"] != allowed_target:
        raise ProposalValidationError("target_path is not allowed")
    return Proposal(**response)


class ProposalParseError(ValueError):
    """The response text was not valid JSON."""


def parse_proposal(response_text: str, *, allowed_target: str) -> Proposal:
    """Parse JSON and validate its shape without executing or writing code."""
    try:
        response = json.loads(response_text)
    except (json.JSONDecodeError, TypeError) as exc:
        raise ProposalParseError("proposal response must be valid JSON text") from exc
    return validate_proposal(response, allowed_target=allowed_target)