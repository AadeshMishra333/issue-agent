"""Controlled Docker fixture: never interprets or executes the code field."""
import json
import sys
import time

try:
    request = json.load(sys.stdin)
    if not isinstance(request, dict) or not all(
        isinstance(request.get(field), str) for field in ("code", "input")
    ):
        raise ValueError("expected string code and input fields")
    if request["input"] == "__fixture_sleep__":
        time.sleep(30)
    print(json.dumps(request["input"] == "hello"))
except (ValueError, TypeError):
    sys.exit(2)
