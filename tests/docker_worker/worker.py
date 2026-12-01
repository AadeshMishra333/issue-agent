"""Experimental worker for controlled fixtures; not an adversarial-code sandbox."""
import json
import sys


def main():
    request = json.load(sys.stdin)
    if not isinstance(request, dict) or any(
        not isinstance(request.get(field), str) for field in ("code", "input")
    ):
        raise ValueError("expected code and input strings")
    namespace = {"__name__": "candidate"}
    exec(compile(request["code"], "<candidate>", "exec"), namespace)
    candidate = namespace.get("is_valid_slug")
    if not callable(candidate):
        raise ValueError("candidate must define is_valid_slug")
    result = candidate(request["input"])
    if type(result) is not bool:
        raise ValueError("candidate must return a boolean")
    print(json.dumps(result))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        print("worker error", file=sys.stderr)
        sys.exit(2)
