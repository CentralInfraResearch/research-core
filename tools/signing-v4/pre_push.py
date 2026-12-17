#!/usr/bin/env python3
"""Fail-closed pre-push gate for every commit introduced by updated refs."""
from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SIGNING = ROOT / "tools" / "signing-v4"


def fail(message: str) -> None:
    raise RuntimeError(message)


def git(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(["git", "--no-replace-objects", *args], text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if check and proc.returncode:
        fail(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc


def is_zero(oid: str) -> bool:
    return bool(oid) and set(oid) == {"0"}


def is_oid(oid: str) -> bool:
    return bool(re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", oid))


def baseline_for(repository: str) -> str:
    try:
        data = json.loads((SIGNING / "activation-baselines.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        fail(f"cannot read pinned activation baselines: {exc}")
    if type(data) is not dict or data.get("schema_version") != 1 or type(data.get("baselines")) is not dict:
        fail("invalid activation-baseline map")
    baseline = data["baselines"].get(repository)
    if not isinstance(baseline, str) or not re.fullmatch(r"[0-9a-f]{40}", baseline):
        fail(f"no exact activation baseline for {repository}")
    git("cat-file", "-e", f"{baseline}^{{commit}}")
    return baseline


def commit_for_object(oid: str) -> str:
    proc = git("rev-parse", "--verify", "--quiet", f"{oid}^{{commit}}", check=False)
    if proc.returncode:
        fail(f"updated ref does not resolve to a local commit: {oid}")
    return proc.stdout.strip()


def commit_set_after(base: str, head: str) -> list[str]:
    shallow = git("rev-parse", "--is-shallow-repository").stdout.strip()
    if shallow != "false":
        fail("shallow or indeterminate Git history; refusing incomplete push verification")
    git("cat-file", "-e", f"{base}^{{commit}}")
    git("cat-file", "-e", f"{head}^{{commit}}")
    if git("merge-base", base, head, check=False).returncode:
        fail("base and pushed commit have no provable common history")
    return git("rev-list", "--topo-order", head, "--not", base).stdout.split()


def baseline_relative_set(repository: str, head: str) -> list[str]:
    baseline = baseline_for(repository)
    proc = git("merge-base", "--is-ancestor", baseline, head, check=False)
    if proc.returncode == 0:
        return commit_set_after(baseline, head)
    proc = git("merge-base", "--is-ancestor", head, baseline, check=False)
    if proc.returncode == 0:
        # The target is already contained by the activation baseline (e.g. a
        # historical tag); creating the ref introduces no new commit objects.
        return []
    fail("new ref diverges from its recorded activation baseline; introduced commits are indeterminate")


def parse_updates(stdin: str) -> list[tuple[str, str, str, str]]:
    updates = []
    for number, line in enumerate(stdin.splitlines(), start=1):
        parts = line.split()
        if len(parts) != 4:
            fail(f"malformed pre-push update line {number}")
        local_ref, local_oid, remote_ref, remote_oid = parts
        if not is_oid(local_oid) or not is_oid(remote_oid):
            fail(f"invalid object ID in pre-push update line {number}")
        if not (remote_ref.startswith("refs/heads/") or remote_ref.startswith("refs/tags/")):
            fail(f"unsupported ref namespace (fail closed): {remote_ref}")
        updates.append((local_ref, local_oid, remote_ref, remote_oid))
    return updates


def collect_commits(updates: list[tuple[str, str, str, str]], repository: str) -> set[str]:
    commits: set[str] = set()
    for _local_ref, local_oid, remote_ref, remote_oid in updates:
        if is_zero(local_oid):
            # Ref deletion introduces no commit objects.
            continue
        head = commit_for_object(local_oid)
        if remote_ref.startswith("refs/tags/"):
            if not is_zero(remote_oid) and local_oid != remote_oid:
                fail(f"moving an existing tag is not permitted: {remote_ref}")
            if is_zero(remote_oid):
                commits.update(baseline_relative_set(repository, head))
            continue
        if is_zero(remote_oid):
            commits.update(baseline_relative_set(repository, head))
            continue
        if not is_oid(remote_oid):
            fail(f"invalid previous remote object ID: {remote_ref}")
        git("cat-file", "-e", f"{remote_oid}^{{commit}}")
        if git("merge-base", "--is-ancestor", remote_oid, head, check=False).returncode:
            fail(f"non-fast-forward update or incomplete history: {remote_ref}")
        commits.update(commit_set_after(remote_oid, head))
    return commits


def repository_identity(remote_url: str) -> str:
    try:
        data = json.loads((SIGNING / "repository.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        fail(f"cannot read repository identity: {exc}")
    if type(data) is not dict or data.get("schema_version") != 1:
        fail("invalid repository identity file")
    repository = data.get("repository")
    if not isinstance(repository, str) or repository not in baseline_map():
        fail("repository identity has no exact activation baseline")
    match = re.fullmatch(r"(?:https://github\.com/|ssh://git@github\.com/|git@github\.com:)([^/]+)/(.+?)(?:\.git)?/?", remote_url.strip(), re.IGNORECASE)
    if match:
        if f"{match.group(1)}/{match.group(2)}".lower() != repository.lower():
            fail("GitHub remote does not match the repository identity")
    elif remote_url.startswith("file://") and os.environ.get("CIC_V4_TEST_ALLOW_FILE_REMOTE") == "1":
        pass  # Isolated bare remotes are enabled explicitly by regression tests only.
    else:
        fail("unrecognized push remote; cannot bind it to the repository activation baseline")
    return repository


def baseline_map() -> dict[str, str]:
    try:
        data = json.loads((SIGNING / "activation-baselines.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        fail(f"cannot read pinned activation baselines: {exc}")
    if type(data) is not dict or data.get("schema_version") != 1 or type(data.get("baselines")) is not dict:
        fail("invalid activation-baseline map")
    return data["baselines"]


def main() -> int:
    try:
        if len(sys.argv) != 3:
            fail("usage: pre_push.py <remote-name> <remote-url>")
        remote_name, remote_url = sys.argv[1:]
        if git("rev-parse", "--is-shallow-repository").stdout.strip() != "false":
            fail("shallow repository; refusing to push")
        effective = git("rev-parse", "--show-toplevel").stdout.strip()
        if Path(effective).resolve() != ROOT.resolve():
            fail("pre-push verifier is not running from the repository that owns it")
        repo_id = repository_identity(remote_url)
        updates = parse_updates(sys.stdin.read())
        if not updates:
            fail("Git supplied no ref updates; refusing an indeterminate push")
        commits = collect_commits(updates, repo_id)
        if not commits:
            print(f"CIC v4 pre-push: no new commits for {repo_id}")
            return 0
        verifier_path = SIGNING / "verify_range.py"
        spec = importlib.util.spec_from_file_location("cir_signing_v4_verify", verifier_path)
        if spec is None or spec.loader is None:
            fail("cannot load pinned v4 verifier")
        verifier = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(verifier)
        results = verifier.verify_commits(ROOT, sorted(commits), SIGNING.parent.parent / "trust" / "cic-2026")
        print(f"CIC v4 pre-push: {len(results)} introduced commit(s) verified for {repo_id}")
        return 0
    except Exception as exc:
        print(f"CIC v4 pre-push: REJECT — {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
