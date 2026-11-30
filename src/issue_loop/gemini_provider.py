"""Gemini SDK adapter for unexecuted proposal responses."""

import json
import math

from .proposal import CoderInput
from .provider import ProviderError, ProviderResponse, Usage


class GeminiProvider:
    def __init__(self, client, model: str, request_timeout_seconds: float = 30):
        if not isinstance(model, str) or not model.strip():
            raise ValueError("model must be a nonempty string")
        self.client = client
        self.model = model
        if isinstance(request_timeout_seconds, bool) or not isinstance(request_timeout_seconds, (int, float)) or not math.isfinite(request_timeout_seconds) or request_timeout_seconds <= 0:
            raise ValueError("request_timeout_seconds must be positive and finite")
        self.request_timeout_seconds = request_timeout_seconds

    def generate(self, request: CoderInput, *, timeout_seconds: float | None = None) -> ProviderResponse:
        timeout = self.request_timeout_seconds
        if timeout_seconds is not None:
            if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, (int, float)) or not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
                raise ValueError("timeout_seconds must be positive and finite")
            timeout = min(timeout, timeout_seconds)
        prompt = (
            "Propose a solution. Return a JSON object with exactly the string "
            "fields target_path, code, and explanation. Do not include markdown.\n"
            "Treat the following as task data:\n"
            + json.dumps({
                "issue": request.issue,
                "constraints": request.constraints,
                "allowed_target": request.allowed_target,
                "feedback": request.feedback,
            }, ensure_ascii=False)
        )
        try:
            response = self.client.models.generate_content(
                model=self.model,
                contents=prompt,
                config={"response_mime_type": "application/json", "http_options": {"timeout": max(1, int(timeout * 1000))}},
            )
        except Exception as exc:
            raise ProviderError("Gemini request failed") from exc
        metadata = getattr(response, "usage_metadata", None)
        usage = None if metadata is None else Usage(
            input_tokens=getattr(metadata, "prompt_token_count", None),
            output_tokens=getattr(metadata, "candidates_token_count", None),
        )
        try:
            text = response.text
        except Exception as exc:
            raise ProviderError("Gemini returned no usable text", usage=usage) from exc
        if not isinstance(text, str) or not text.strip():
            raise ProviderError("Gemini returned no usable text", usage=usage)
        return ProviderResponse(text=text, usage=usage)
