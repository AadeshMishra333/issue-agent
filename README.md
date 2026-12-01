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

## Run the GitHub Actions demo

1. Open the repository's **Actions** tab and select **Issue Agent demo**.
2. Select **Run workflow**, choose a branch and a scenario, then start the run.
   The workflow must exist on the default branch for the manual run button to appear.
3. Open the completed run and download `issue-agent-run-success` or
   `issue-agent-run-fail_twice` from its **Artifacts** section. Extract the ZIP
   to inspect `run.json`.

`success` expects `PASSED` with a failed attempt followed by a passing attempt.
`fail_twice` expects `FAILED_MAX_ATTEMPTS` with two failed attempts. Either is
successful if the observed report matches its expectation. Test failures and
unexpected reports fail the job. This workflow uses fixed local fixtures; it
does not call Gemini or execute model-generated code.

## Gemini proposal demo

Install the optional Gemini SDK in a virtual environment and record its version:

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install google-genai
.\.venv\Scripts\python -m pip show google-genai
$env:PYTHONPATH = "src"
```

Confirm the selected key's project is on the free tier before a live call. Set
`GEMINI_API_KEY` in this PowerShell session without committing it; for example,
use a local secret manager. Run:

```powershell
.\.venv\Scripts\python -m issue_loop.proposal_cli
Get-Content proposal-report.json
```

This makes at most one adapter call and overwrites `proposal-report.json`. It
contains model-generated code as untested data, reported token usage where
available, and unknown cost. A `PROPOSED` status only means the response passed
format and path checks. Generated code is neither executed nor written to its
proposed target. Gemini free-tier content may be used to improve Google products.

The workflow checks a monotonic deadline before and after the call and retains
late responses with `DEADLINE_EXCEEDED`. The SDK request timeout is not a hard
guarantee that every provider or retry ends before the deadline. Provider errors
stop the run. Request and token limits are not a monetary spending cap.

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
- The Gemini proposal workflow generates untested proposals; it does not execute them.
- There is no GitHub issue trigger or pull request
  automation.
- The experimental manual evaluator executes reviewed proposals; it is not an adversarial-code sandbox.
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
- Connect isolated evaluation to model-backed proposals.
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

## Experimental container worker

The controlled worker is an experiment, not an adversarial-code sandbox. Candidate code shares a Python process with the output wrapper and can interfere with the reported result. Treat every returned value as untrusted; passing the fixed cases is not proof of safety or correctness. Docker isolation reduces exposure but does not eliminate container escape or host vulnerabilities.

The worker Dockerfile pins its Python base by digest. After reviewing and building the image, supply its full immutable local `sha256:` image ID as both `image` and `reviewed_image_id` to `DockerRunner`, and supply a persistent, private `journal_dir` outside the repository. This equality check enforces the caller's approval decision; it does not independently certify the image. Review and record the ID out of band, and do not accept it from a model or untrusted request.

The runner persists a run record before container creation. After an interruption, use a new runner with the same reviewed image ID and journal directory and call `recover(name)` for an exact recorded `issue-agent-<32 hex>` name. Recovery verifies the exact container name, image and run label before removing it, and leaves the record if verification or removal fails. Do this only after the original create client has stopped and any in-flight Docker request is known to be quiescent. A missing container remains pending because a delayed creation could still arrive; the runner does not prove the daemon has quiesced. Failed or pending records require follow-up. Do not run multiple owners against the same journal or recover an active run. Journal access is trusted; do not place it in a candidate-accessible location.

### Manual proposal evaluation

Proposal generation and evaluation are separate steps. The Gemini proposal demo
writes `proposal-report.json` without executing its code. To evaluate a proposal,
first review the worker Dockerfile and build it, then independently inspect and
record the full local image ID. Use a persistent private journal outside the
repository and check for unresolved records before proceeding:

```powershell
docker build -t issue-agent-controlled-worker:local tests/docker_worker
docker image inspect issue-agent-controlled-worker:local --format '{{.Id}}'
$env:PYTHONPATH = 'src'
$journal = 'C:\Users\YourUser\AppData\Local\IssueAgent\journal'
New-Item -ItemType Directory -Path $journal -Force | Out-Null
.\.venv\Scripts\python -m issue_loop.recovery list --journal $journal
```

After verifying the image ID and confirming that the journal has no unresolved
entries, supply that ID to the manual evaluator. Choose a new output path; the
command does not overwrite an existing report. Inspect the displayed code and
image ID before typing `EVALUATE`. Any other response records `NOT_EVALUATED`.

```powershell
.\.venv\Scripts\python -m issue_loop.manual_review --proposal-report proposal-report.json --image-id 'sha256:REPLACE_WITH_REVIEWED_FULL_IMAGE_ID' --journal $journal --output manual-evaluation-report.json
```

`PASSED` means the worker's reported outputs matched the fixed cases; `FAILED`
means at least one output differed. `TIMEOUT` means execution exceeded the
runner's limit, and `EVALUATION_ERROR` means evaluation could not be completed,
for example because the worker returned malformed output or Docker failed.
The report preserves the proposal, available usage, and evaluation details.
This is an experimental, manual workflow: container output is untrusted, and a
pass does not prove safety or general correctness. See the recovery instructions
below if the journal contains unresolved entries.
### Manual recovery

From PowerShell in the repository, set `PYTHONPATH` to `src` and point to the **same persistent private journal directory** supplied to the runner. Listing is read-only and does not contact Docker:

```powershell
$env:PYTHONPATH = 'src'
$journal = 'C:\Users\YourUser\AppData\Local\IssueAgent\journal'
.\.venv\Scripts\python -m issue_loop.recovery list --journal $journal
```

Each JSON record is `UNRESOLVED`: listing cannot determine whether a create request is still in flight, whether the container exists, or whether removal is safe. Invalid or unreadable records are displayed with an error and retained. If the directory is missing, the list is empty; verify it is the correct directory before concluding nothing is pending.

Stop the original runner and establish that its Docker create request is no longer in flight. Do not recover a live run. If quiescence cannot be established, leave the entry pending. Review the exact recorded run name and independently reviewed full image ID, and with Docker running inspect the exact name:

```powershell
docker inspect 'issue-agent-REPLACE_WITH_EXACT_32_HEX_ID'
```

Compare the name, image ID and `issue-agent.run` label with the record. Then explicitly recover only that record:

```powershell
.\.venv\Scripts\python -m issue_loop.recovery recover --journal $journal --image-id 'sha256:REPLACE_WITH_REVIEWED_FULL_IMAGE_ID' --name 'issue-agent-REPLACE_WITH_EXACT_32_HEX_ID'
```

The command verifies identity again and removes only the named container. It removes the journal record only after successful removal. If Docker is unavailable, identity differs, the container is absent, or removal fails, it reports an error and retains the record; absence alone does not establish that a delayed create cannot arrive. Investigate and repeat after the cause is resolved. Do not bulk-delete containers or records.

The same-process output limitation and Docker's shared-kernel risks remain. These controls do not establish an adversarial-code sandbox.

## Local fixture review packet

Prepare a patch and report for a predetermined, trusted slug fixture. Choose
new output directories outside the repository; existing directories are never
replaced. The failure scenario returns exit code 1 and produces no patch.

```powershell
$env:PYTHONPATH = 'src'
python -m issue_loop.fixture_review --scenario valid --output "$env:TEMP/issue-agent-review-valid"
python -m issue_loop.fixture_review --scenario failure --output "$env:TEMP/issue-agent-review-failure"
```

Review `report.json` and, for a passing run, `candidate.patch`. The report's
SHA-256 identifies the candidate bytes evaluated. The patch adds
`solution/slug.py` and requires that target to be absent; verify it with
`git apply --check` before use. This demo executes only built-in trusted
fixtures; it does not execute generated code, read a GitHub issue, create a
branch or commit, or publish a pull request. Passing fixed cases does not prove
general correctness. Treat reports and patches as review artifacts, not
as verified authorization to publish.

## Verify the draft PR fixture locally

From the repository root, select a committed base and run the publisher in
preview mode. It regenerates the trusted fixture, stages it in a temporary
checkout, and prints the verified base, tree, digest, and test counts.

```powershell
$env:PYTHONPATH = 'src'
$base = git rev-parse HEAD
python -m issue_loop.fixture_publish --base $base
```

The optional `--publish` flag requires an authenticated GitHub CLI, GitHub SSH
access, Git author identity, and a base SHA that matches the current remote
`main`. It targets only `AadeshMishra333/issue-agent` and the fixed
`issue-agent/slug-fixture` branch. A rerun reuses a matching open draft, or
stops if the branch, base, or PR conflicts. The GitHub create-reference operation requires the ref to be absent, so an
existing branch is never overwritten. The published
change is the predetermined fixture, and merging remains a separate action.
