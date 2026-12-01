"""Prepare a verified slug-fixture commit and optionally open its draft PR."""

import argparse
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile

from .fixture_review import TARGET, prepare

REPO = "AadeshMishra333/issue-agent"
REMOTE = f"git@github.com:{REPO}.git"
BASE = "main"
BRANCH = "issue-agent/slug-fixture"
REF = f"refs/heads/{BRANCH}"
TITLE = "Add slug validator fixture"


class PublishError(RuntimeError):
    pass


def git(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, timeout=120
    ).stdout


@dataclass(frozen=True)
class VerifiedChange:
    base: str
    tree: str
    candidate_sha256: str
    issue: str
    cases: int
    attempts: int

    def body(self, commit):
        return (
            f"## Fixture requirement\n\n{self.issue}.\n\n"
            f"## Verification\n\n"
            f"- Checked commit: `{commit}`\n"
            f"- Base commit: `{self.base}`\n"
            f"- Changed file: `{TARGET}`\n"
            f"- Candidate SHA-256: `{self.candidate_sha256}`\n"
            f"- Result: **PASSED**, {self.cases} fixed cases in {self.attempts} attempt.\n\n"
            "## Limitations\n\n"
            "This is a predetermined demo fixture. It does not use Gemini or a real "
            "GitHub issue. The fixed cases cover only the tested inputs.\n"
        )


def verify_index(repo, base, digest):
    changes = git(repo, "diff", "--cached", "--no-renames", "--name-status", "-z", base, "--")
    if changes != b"A\0" + TARGET.encode() + b"\0":
        raise PublishError(f"Expected exactly one staged addition: {TARGET}")
    entry = git(repo, "ls-files", "--stage", "--", TARGET)
    if not entry.startswith(b"100644 ") or hashlib.sha256(
        git(repo, "show", f":{TARGET}")
    ).hexdigest() != digest:
        raise PublishError("Staged file differs from the evaluated candidate")


def prepare_change(repo, base, packet_dir):
    """Run the built-in fixture and stage its exact bytes in a disposable clone."""
    if not re.fullmatch(r"[0-9a-f]{40}", base):
        raise PublishError("Provide a full base commit SHA")
    resolved = git(repo, "rev-parse", f"{base}^{{commit}}").decode().strip()
    if resolved != base:
        raise PublishError("Base must identify a commit")
    if git(repo, "ls-tree", base, "--", TARGET):
        raise PublishError(f"Target already exists: {TARGET}")
    git(repo, "switch", "--detach", base)
    if (Path(repo) / TARGET).exists() or (Path(repo) / TARGET).is_symlink():
        raise PublishError(f"Target already exists: {TARGET}")
    report = prepare("valid", packet_dir)
    if report["status"] != "PASSED" or not report["patch"]:
        raise PublishError("Trusted fixture checks failed")
    patch = str((Path(packet_dir) / report["patch"]).resolve())
    git(repo, "apply", "--check", patch)
    git(repo, "apply", patch)
    git(repo, "add", "--", TARGET)
    digest = report["candidate_sha256"]
    verify_index(repo, base, digest)
    return VerifiedChange(base, git(repo, "write-tree").decode().strip(), digest,
                          report["issue"], report["cases_checked"], report["attempt_count"])


def verify_commit(repo, commit, change):
    parent_line = git(repo, "rev-list", "--parents", "-n", "1", commit).decode().split()
    tree = git(repo, "rev-parse", f"{commit}^{{tree}}").decode().strip()
    if parent_line != [commit, change.base] or tree != change.tree:
        raise PublishError("Branch conflict: commit has a different base or content")


def create_github_objects(repo, change):
    """Create GitHub objects for the verified staged fixture without creating a ref."""
    verify_index(repo, change.base, change.candidate_sha256)
    if git(repo, "write-tree").decode().strip() != change.tree:
        raise PublishError("Staged tree changed after verification")
    content = git(repo, "show", f":{TARGET}")

    def api(method, endpoint, payload=None):
        result = subprocess.run(
            ["gh", "api", "--method", method, f"repos/{REPO}/{endpoint}",
             *( ["--input", "-"] if payload is not None else [])],
            input=json.dumps(payload).encode("utf-8") if payload is not None else None,
            check=True, capture_output=True, timeout=120,
        )
        try:
            response = json.loads(result.stdout)
            if not isinstance(response, dict):
                raise ValueError("expected object")
            return response
        except (ValueError, TypeError) as exc:
            raise PublishError("GitHub returned an invalid response") from exc

    def sha(value):
        if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{40}", value):
            raise PublishError("GitHub returned an invalid object SHA")
        return value

    base = api("GET", f"git/commits/{change.base}")
    if sha(base.get("sha")) != change.base:
        raise PublishError("GitHub returned a different base commit")
    base_tree = sha(base.get("tree", {}).get("sha"))
    blob = sha(api("POST", "git/blobs", {
        "content": content.decode("utf-8"), "encoding": "utf-8",
    }).get("sha"))
    blob_bytes = b"blob " + str(len(content)).encode("ascii") + b"\0" + content
    if blob != hashlib.sha1(blob_bytes).hexdigest():
        raise PublishError("GitHub blob differs from staged candidate")
    tree = sha(api("POST", "git/trees", {"base_tree": base_tree, "tree": [
        {"path": TARGET, "mode": "100644", "type": "blob", "sha": blob},
    ]}).get("sha"))
    if tree != change.tree:
        raise PublishError("GitHub tree differs from verified tree")
    commit = api("POST", "git/commits", {
        "message": TITLE, "tree": tree, "parents": [change.base],
    })
    commit_sha = sha(commit.get("sha"))
    if sha(commit.get("tree", {}).get("sha")) != tree or [
        sha(parent.get("sha")) for parent in commit.get("parents", [])
    ] != [change.base]:
        raise PublishError("GitHub commit differs from verified change")
    return commit_sha


def github(*args):
    return subprocess.run(
        ["gh", *args], check=True, capture_output=True, timeout=120
    ).stdout.decode().strip()


def existing_draft(commit, change):
    pulls = json.loads(github(
        "api", "--method", "GET", f"repos/{REPO}/pulls", "-f", "state=all",
        "-f", f"head={REPO.split('/')[0]}:{BRANCH}",
        "-f", "per_page=2",
    ))
    if not pulls:
        return None
    if len(pulls) != 1:
        raise PublishError("Multiple PRs use the fixture branch")
    pull = pulls[0]
    if (pull["state"] != "open" or not pull["draft"] or pull["head"]["sha"] != commit
            or pull["base"]["ref"] != BASE or pull["base"]["sha"] != change.base
            or pull["head"]["repo"]["full_name"] != REPO
            or pull["base"]["repo"]["full_name"] != REPO
            or (pull["body"] or "").rstrip() != change.body(commit).rstrip()):
        raise PublishError("Existing PR differs from the verified draft")
    return pull["html_url"]


def remote_tip(repo, ref):
    lines = git(repo, "ls-remote", "--refs", REMOTE, ref).decode().splitlines()
    return lines[0].split()[0] if lines else None


def create_branch(commit):
    """Create a GitHub ref without updating any existing ref."""
    github("api", "--method", "POST", f"repos/{REPO}/git/refs",
           "-f", f"ref={REF}", "-f", f"sha={commit}")


def verify_remote_refs(repo, change, commit, stage):
    if (remote_tip(repo, f"refs/heads/{BASE}") != change.base
            or remote_tip(repo, REF) != commit):
        raise PublishError(f"Remote refs changed {stage}; inspect any draft and branch before retrying")


def publish(repo, change, body_path):
    """Publish only a verified tree. The fixed branch is created at most once."""
    if remote_tip(repo, f"refs/heads/{BASE}") != change.base:
        raise PublishError("Remote base moved. Prepare again against current main.")
    commit = remote_tip(repo, REF)
    if commit:
        git(repo, "fetch", "--no-tags", REMOTE, REF)
        verify_commit(repo, commit, change)
    else:
        commit = create_github_objects(repo, change)
        try:
            create_branch(commit)
        except subprocess.CalledProcessError:
            # The create may have lost a race or its response may have been lost.
            # Reuse only a branch whose actual commit matches the verified tree.
            existing = remote_tip(repo, REF)
            if not existing:
                raise
            git(repo, "fetch", "--no-tags", REMOTE, REF)
            verify_commit(repo, existing, change)
            commit = existing

    verify_remote_refs(repo, change, commit, "before draft lookup")
    prior = existing_draft(commit, change)
    if prior:
        verify_remote_refs(repo, change, commit, "after draft lookup")
        return prior
    body_path.write_bytes(change.body(commit).encode("utf-8"))
    verify_remote_refs(repo, change, commit, "before draft creation")
    try:
        url = github("pr", "create", "--repo", REPO, "--base", BASE, "--head", BRANCH,
                     "--draft", "--title", TITLE, "--body-file", str(body_path))
    except subprocess.CalledProcessError:
        verify_remote_refs(repo, change, commit, "after failed draft creation")
        prior = existing_draft(commit, change)
        if prior:
            verify_remote_refs(repo, change, commit, "after draft lookup")
            return prior
        raise
    try:
        verify_remote_refs(repo, change, commit, "after draft creation")
        if existing_draft(commit, change) != url:
            raise PublishError("Created draft did not match the verified change")
        verify_remote_refs(repo, change, commit, "after draft verification")
    except (PublishError, subprocess.SubprocessError, OSError, ValueError) as exc:
        raise PublishError(f"Draft created at {url}, but verification failed: {exc}") from exc
    return url


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True, help="full SHA of the expected main commit")
    parser.add_argument("--publish", action="store_true", help="push and open a GitHub draft")
    args = parser.parse_args(argv)
    try:
        source = git(Path.cwd(), "rev-parse", "--show-toplevel").decode().strip()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repo = root / "checkout"
            git(root, "clone", "--no-local", "--no-checkout", source, str(repo))
            if args.publish:
                git(repo, "fetch", "--no-tags", REMOTE, f"refs/heads/{BASE}")
            change = prepare_change(repo, args.base, root / "packet")
            if args.publish:
                print(publish(repo, change, root / "pr-body.md"))
            else:
                print(json.dumps(change.__dict__, indent=2))
    except (PublishError, OSError, subprocess.SubprocessError) as exc:
        detail = (exc.stderr or b"").decode(errors="replace").strip() if isinstance(
            exc, subprocess.CalledProcessError
        ) else ""
        parser.exit(1, f"Fixture publishing stopped: {detail or exc}\n")


if __name__ == "__main__":
    main()
