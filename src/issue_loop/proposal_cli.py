"""One manually initiated Gemini proposal run; generated code is not executed."""
import os
from pathlib import Path

from .gemini_provider import GeminiProvider
from .proposal import CoderInput
from .proposal_workflow import run_proposals, write_proposal_report


def main():
    from google import genai

    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise SystemExit("Set GEMINI_API_KEY for this session before running.")
    request = CoderInput(
        issue="Implement is_valid_slug(text) for a URL slug.",
        constraints=("Nonempty lowercase ASCII letters and digits, grouped by single hyphens; no leading or trailing hyphen.",),
        allowed_target="solution/slug.py",
    )
    provider = GeminiProvider(genai.Client(api_key=key), "gemini-3.5-flash-lite")
    result = run_proposals(provider, request, max_attempts=1, deadline_seconds=60)
    path = Path("proposal-report.json")
    write_proposal_report(result, path)
    print(f"{result.status}: {len(result.attempts)} attempt(s); wrote {path}; proposals are untested")


if __name__ == "__main__":
    main()
