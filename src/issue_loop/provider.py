"""Provider boundary for unexecuted proposals; no network provider is configured."""

from dataclasses import dataclass
from typing import Protocol

from .proposal import CoderInput, Proposal, parse_proposal


@dataclass(frozen=True)
class Usage:
    """Provider-reported token counts; None means the count was not supplied."""

    input_tokens: int | None = None
    output_tokens: int | None = None


@dataclass(frozen=True)
class ProviderResponse:
    text: str
    usage: Usage | None = None


class ProviderError(Exception):
    """A provider could not produce a response."""
    def __init__(self, message: str, *, usage: Usage | None = None):
        super().__init__(message)
        self.usage = usage


class Provider(Protocol):
    def generate(self, request: CoderInput, *, timeout_seconds: float | None = None) -> ProviderResponse:
        """Return response text and optional usage, or raise ProviderError."""
        ...


@dataclass(frozen=True)
class ProposalResponse:
    proposal: Proposal
    raw_text: str
    usage: Usage | None = None


def request_proposal(provider: Provider, request: CoderInput) -> ProposalResponse:
    """Request and validate a proposal; no generated code is executed or written."""
    response = provider.generate(request)
    proposal = parse_proposal(response.text, allowed_target=request.allowed_target)
    return ProposalResponse(proposal=proposal, raw_text=response.text, usage=response.usage)


class FakeProvider:
    """A deterministic adapter for tests; configuration is provided at construction."""

    def __init__(self, response: ProviderResponse | None = None, *, error: str | None = None):
        if (response is None) == (error is None):
            raise ValueError("provide exactly one of response or error")
        self.response = response
        self.error = error
        self.requests: list[CoderInput] = []

    def generate(self, request: CoderInput, *, timeout_seconds: float | None = None) -> ProviderResponse:
        self.requests.append(request)
        if self.error is not None:
            raise ProviderError(self.error)
        assert self.response is not None
        return self.response
