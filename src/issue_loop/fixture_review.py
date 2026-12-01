"""Prepare a local review packet for a fixed, trusted slug-change fixture.

This prototype never executes model output or writes into the source repository.
"""
import argparse
import difflib
import hashlib
import json
from pathlib import Path

TARGET = "solution/slug.py"
ISSUE = "Add is_valid_slug: lowercase ASCII letters/digits separated by single hyphens"
CASES = (("hello", True), ("a-12", True), ("", False), ("-a", False),
         ("a-", False), ("a--b", False), ("Hello", False), ("café", False),
         ("hello\n", False))
SOURCES = {
    "valid": "import re\n\ndef is_valid_slug(text):\n    return bool(re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', text))\n",
    "failure": "def is_valid_slug(text):\n    return True\n",
}


def prepare(scenario, output_dir):
    """Check exactly the selected built-in fixture and produce local artifacts."""
    if scenario not in SOURCES:
        raise ValueError("unknown fixture")
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=False)
    # Source comes exclusively from the two reviewed constants above, never external input.
    source = SOURCES[scenario]
    candidate = output / "candidate.py"
    candidate.write_text(source, encoding="utf-8", newline="\n")
    content = candidate.read_bytes()
    if content != source.encode("utf-8"):
        raise RuntimeError("candidate changed before evaluation")
    namespace = {}
    exec(compile(content, str(candidate), "exec"), namespace)
    failures = []
    for text, expected in CASES:
        actual = namespace["is_valid_slug"](text)
        if type(actual) is not bool or actual != expected:
            failures.append({"input": text, "expected": expected, "actual": actual})
    passed = not failures
    patch = None
    if passed:
        patch = "candidate.patch"
        patch_text = ''.join(difflib.unified_diff([], content.decode("utf-8").splitlines(keepends=True),
                             fromfile="/dev/null", tofile="b/" + TARGET))
        (output / patch).write_text(patch_text, encoding="utf-8", newline="\n")
    report = {"issue": ISSUE, "target": TARGET, "fixture": scenario,
              "status": "PASSED" if passed else "FAILED", "attempt_count": 1,
              "candidate_sha256": hashlib.sha256(content).hexdigest(),
              "cases_checked": len(CASES), "failures": failures, "patch": patch,
              "limitations": ["Predefined trusted fixture only; no generated code or GitHub issue is executed.",
                              "The patch adds a new file and requires the target to be absent.",
                              "Passing fixed cases does not establish general correctness.",
                              "No branch, commit, pull request, or publication was created."]}
    (output / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", choices=SOURCES, required=True)
    parser.add_argument("--output", required=True, help="new directory for local artifacts")
    args = parser.parse_args()
    result = prepare(args.scenario, args.output)
    print(f"{result['status']}: {result['cases_checked']} cases; report in {args.output}")
    return 0 if result["status"] == "PASSED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
