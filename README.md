# Issue Agent

A small Python project for learning how an issue-to-solution workflow can
record attempts, evaluate candidates, and stop safely after a limited number
of tries.

## The problem

When an automated coding workflow tries to solve an issue, a final “pass” or
“fail” alone may not explain what happened. A useful workflow should show
which candidates were tried, which checks failed, and why it stopped.

Issue Agent explores that idea with a local, deterministic demo. It evaluates
predefined solutions to a slug-validation issue and saves the attempt history
as a JSON report.

## Requirements

- Python 3.10 or newer.

## Run the demo

From the repository root in PowerShell, make the `src` folder available to
Python for this terminal session:

```powershell
$env:PYTHONPATH = "src"
```

Run the default demo:

```powershell
python -m issue_loop.cli
```

**Expected status: `PASSED`.** The first candidate fails a check, and the
second, predetermined candidate passes. The report contains two attempts.
The first failure is recorded, but its feedback is not yet supplied to the
coder.

Run the failure demo:

```powershell
python -m issue_loop.cli --fail-twice
```

**Expected status: `FAILED_MAX_ATTEMPTS`.** The flawed candidate is evaluated
twice, and both failures are recorded.

Both commands write `run.json` in the current directory. Running either
command again replaces the previous report.

To run the tests:

```powershell
python -m unittest discover -s tests -v
```

## How it works

1. A fake coder selects a predefined candidate for the fixed issue.
2. An evaluator checks the candidate against fixed acceptance cases.
3. The orchestrator records the candidate and its test result as an attempt.
4. A progress callback writes an `IN_PROGRESS` snapshot to `run.json`.
5. If the candidate passes, the run stops with `PASSED`. Otherwise, it
   retries until the attempt limit is reached.
6. The final result replaces the progress snapshot in `run.json`.

If evaluation raises an error, the run reports `EVALUATOR_ERROR` and retains
earlier completed attempts. If the fake coder runs out of candidates, the
run reports `CODER_EXHAUSTED`.

## Current limitations

- The issue is fixed: validate a slug using a defined set of rules.
- Candidate solutions are predefined Python functions.
- There is no AI model or model-generated solution.
- There is no GitHub issue trigger, GitHub Actions workflow, or pull request
  automation.
- The project does not execute arbitrary generated code.
- Passing the fixed checks shows that a candidate passed those cases; it
  does not prove the solution is correct for every possible input.
- Progress reports are written directly to `run.json`; an interrupted write
  could leave an incomplete file.
- The fake coder follows a predetermined sequence; it does not use evaluator feedback to choose or improve its next candidate.

## Future scope

The local demo provides a foundation for exploring a more useful development
workflow:

- Accept a narrowly scoped issue and translate it into a testable
  specification.
- Connect a model-backed coder that proposes a change.
- Evaluate changes against trusted checks in an appropriately isolated
  environment.
- Record feedback, attempts, execution time, and model usage or cost.
- Integrate with a controlled GitHub workflow to prepare a reviewable draft
  pull request for a human.

A developed version could help teams **triage small, well-defined changes**
and make automated attempts easier to inspect. For example, a maintainer
could see the proposed change, the checks it passed or failed, and why the
workflow stopped before deciding whether to continue or review a pull
request.

These capabilities are planned directions, not features of the current
demo. Human review and safe handling of generated code would remain
important parts of such a system.