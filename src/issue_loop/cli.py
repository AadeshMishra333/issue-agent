import argparse
import json
from dataclasses import asdict
from pathlib import Path

from .evaluator import evaluate
from .fake_coder import make_fake_coder
from .models import run


def write_report(result, path):
    with Path(path).open("w", encoding="utf-8") as output:
        json.dump(asdict(result), output, indent=2, ensure_ascii=False)
        output.write("\n")


def main():
    parser = argparse.ArgumentParser(description="Run the fixed slug evaluation demo")
    parser.add_argument("--fail-twice", action="store_true", help="evaluate the flawed candidate twice")
    args = parser.parse_args()
    if args.fail_twice:
        candidates = iter(["first_solution", "first_solution"])
        coder = lambda issue: next(candidates)
    else:
        coder = make_fake_coder()
    result = run(
        "validate slug", coder, evaluate,
        on_progress=lambda snapshot: write_report(snapshot, "run.json"),
    )
    write_report(result, "run.json")
    print(f"{result.status}: {len(result.attempts)} attempts; wrote run.json")


if __name__ == "__main__":
    main()
