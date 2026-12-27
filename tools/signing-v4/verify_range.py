#!/usr/bin/env python3
"""Verify newly introduced Git commits under CIC cic-tree-manifest/v4."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SIGNING = ROOT / "tools" / "signing-v4"
GIT_CONTEXT_KEYS = {
    "GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_SHALLOW_FILE",
    "GIT_REPLACE_REF_BASE", "GIT_NAMESPACE", "GIT_PREFIX", "GIT_CEILING_DIRECTORIES",
    "GIT_DISCOVERY_ACROSS_FILESYSTEM", "GIT_CONFIG", "GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS",
}


def isolated_git_env(*, overrides: dict[str, str] | None = None) -> dict[str, str]:
    """Prevent runner or caller Git environment/config from redirecting verification."""
    import os

    env = os.environ.copy()
    for key in list(env):
        if key in GIT_CONTEXT_KEYS or key.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_")):
            env.pop(key, None)
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    if overrides:
        env.update(overrides)
    return env


class VerificationError(RuntimeError):
    pass


def run_git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        ["git", "--no-replace-objects", "-C", str(repo), *args],
        env=isolated_git_env(), text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    if check and proc.returncode:
        raise VerificationError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc


def run_openssl(args: list[str], *, stdin: bytes | None = None) -> bytes:
    proc = subprocess.run(["openssl", *args], input=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if proc.returncode:
        raise VerificationError(f"openssl {' '.join(args)} failed: {proc.stderr.decode(errors='replace').strip()}")
    return proc.stdout


def read_trust(trust_dir: Path) -> tuple[dict, bytes, bytes]:
    try:
        policy = json.loads((trust_dir / "trust.json").read_text(encoding="utf-8"))
        root_bytes = (trust_dir / "root.pem").read_bytes()
        intermediate_bytes = (trust_dir / "developer-ca.pem").read_bytes()
    except (OSError, json.JSONDecodeError) as exc:
        raise VerificationError(f"cannot load pinned trust bundle: {exc}") from exc
    if type(policy) is not dict or policy.get("schema_version") != 1:
        raise VerificationError("unsupported trust policy schema")
    if hashlib.sha256(root_bytes).hexdigest() != policy.get("root_sha256"):
        raise VerificationError("trust root digest mismatch")
    if hashlib.sha256(intermediate_bytes).hexdigest() != policy.get("intermediate_sha256"):
        raise VerificationError("intermediate CA digest mismatch")
    signers = policy.get("authorized_signers")
    if type(signers) is not list or not signers:
        raise VerificationError("authorized signer allowlist is empty or malformed")
    for signer in signers:
        if type(signer) is not dict or not re.fullmatch(r"[0-9a-f]{64}", str(signer.get("spki_sha256", ""))):
            raise VerificationError("malformed authorized signer entry")
    return policy, root_bytes, intermediate_bytes


def _single(pattern: str, text: str, label: str) -> str:
    values = re.findall(pattern, text, flags=re.MULTILINE)
    if len(values) != 1 or not values[0].strip():
        raise VerificationError(f"expected exactly one {label}; observed {len(values)} match(es)")
    return values[0].strip()


def certificate_from_message(message: str) -> bytes:
    certs = re.findall(
        r"-----BEGIN CERTIFICATE-----\s+.*?\s+-----END CERTIFICATE-----",
        message, flags=re.DOTALL,
    )
    if len(certs) != 1:
        raise VerificationError("expected exactly one embedded signer certificate")
    return (certs[0] + "\n").encode("ascii")


def verify_signer(message: str, policy: dict, root_bytes: bytes, intermediate_bytes: bytes) -> None:
    cert_bytes = certificate_from_message(message)
    with tempfile.TemporaryDirectory(prefix="cir-signature-v4-") as temp_name:
        temp = Path(temp_name)
        cert_path = temp / "signer.pem"
        root_path = temp / "root.pem"
        intermediate_path = temp / "intermediate.pem"
        cert_path.write_bytes(cert_bytes)
        root_path.write_bytes(root_bytes)
        intermediate_path.write_bytes(intermediate_bytes)
        pub_der = run_openssl(["x509", "-in", str(cert_path), "-noout", "-pubkey"])
        spki_der = run_openssl(["pkey", "-pubin", "-outform", "DER"], stdin=pub_der)
        spki_digest = hashlib.sha256(spki_der).hexdigest()
        subject = run_openssl(["x509", "-in", str(cert_path), "-noout", "-subject", "-nameopt", "RFC2253"]).decode().strip()
        authorized = [s for s in policy["authorized_signers"] if s["spki_sha256"] == spki_digest]
        if len(authorized) != 1:
            raise VerificationError(f"unauthorized signer key: {spki_digest}")
        if f"CN={authorized[0]['subject_cn']}" not in subject:
            raise VerificationError("certificate subject does not match the authorized signer")
        run_openssl([
            "verify", "-purpose", "any", "-no-CApath", "-no-CAstore",
            "-CAfile", str(root_path), "-untrusted", str(intermediate_path), str(cert_path),
        ])


def commit_message(repo: Path, commit: str) -> str:
    return run_git(repo, "show", "-s", "--format=%B", commit).stdout


def parent_ids(repo: Path, commit: str) -> list[str]:
    line = run_git(repo, "rev-list", "--parents", "-n", "1", commit).stdout.split()
    if not line or line[0] != commit:
        raise VerificationError(f"cannot resolve commit parents: {commit}")
    return line[1:]


def commit_tree(repo: Path, commit: str) -> str:
    return run_git(repo, "rev-parse", f"{commit}^{{tree}}").stdout.strip()


def verify_one(repo: Path, commit: str, bundles: list[tuple[dict, bytes, bytes]]) -> str:
    parents = parent_ids(repo, commit)
    tree = commit_tree(repo, commit)
    if len(parents) > 1 and any(commit_tree(repo, parent) == tree for parent in parents):
        return "merge-no-content"
    if not parents:
        raise VerificationError(f"new root commit has no verifiable parent: {commit}")
    message = commit_message(repo, commit)
    manifest = _single(r"^manifest = (\S+)$", message, "manifest version")
    if manifest != "cic-tree-manifest/v4":
        raise VerificationError(f"new commit is not signed with v4: {commit} ({manifest})")
    policy, root_bytes, intermediate_bytes = select_bundle(bundles, signer_spki(message))
    verify_signer(message, policy, root_bytes, intermediate_bytes)
    # Use the pinned CIC verifier adjacent to this trusted wrapper, never a
    # copy supplied by the repository being inspected. GIT_DIR/GIT_WORK_TREE
    # keep the legacy script's git commands bound to the subject repository
    # even though it changes directory to its own toolchain root.
    git_dir = run_git(repo, "rev-parse", "--absolute-git-dir").stdout.strip()
    env = isolated_git_env(overrides={"GIT_DIR": git_dir, "GIT_WORK_TREE": str(repo)})
    proc = subprocess.run(
        ["bash", str(ROOT / "tools" / "verify-signatures.sh"), "--range", f"{commit}^!"],
        cwd=ROOT, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    if proc.returncode:
        raise VerificationError(f"CIC v4 manifest/signature verification failed for {commit}: {proc.stdout.strip()}")
    # The CIC v4 manifest verifier binds tree, author, committer, commit-message body,
    # and signer SPKI. Parent object IDs are deliberately not part of v4.
    return "v4"


def introduced_commits(repo: Path, base: str, head: str) -> list[str]:
    shallow = run_git(repo, "rev-parse", "--is-shallow-repository").stdout.strip()
    if shallow != "false":
        raise VerificationError("shallow or indeterminate Git history; refusing incomplete verification")
    for oid in (base, head):
        run_git(repo, "cat-file", "-e", f"{oid}^{{commit}}")
    merge_base = run_git(repo, "merge-base", base, head, check=False)
    if merge_base.returncode:
        raise VerificationError("base and head have no provable common history")
    return run_git(repo, "rev-list", "--topo-order", head, "--not", base).stdout.split()


def signer_spki(message: str) -> str:
    cert_bytes = certificate_from_message(message)
    pub_der = run_openssl(["x509", "-noout", "-pubkey"], stdin=cert_bytes)
    return hashlib.sha256(run_openssl(["pkey", "-pubin", "-outform", "DER"], stdin=pub_der)).hexdigest()


def read_trust_set(trust_root: Path) -> list[tuple[dict, bytes, bytes]]:
    """Every pinned bundle under trust_root (one directory each, each with its own trust.json)."""
    if (trust_root / "trust.json").exists():
        return [read_trust(trust_root)]
    bundles = []
    for entry in sorted(trust_root.iterdir()):
        bundles.append(read_trust(entry))
    if not bundles:
        raise VerificationError("no pinned trust bundle found")
    return bundles


def select_bundle(bundles: list[tuple[dict, bytes, bytes]], spki: str) -> tuple[dict, bytes, bytes]:
    # Exactly one bundle may authorise a key; its own root and intermediate then verify the chain.
    hits = [b for b in bundles if any(s["spki_sha256"] == spki for s in b[0]["authorized_signers"])]
    if len(hits) != 1:
        raise VerificationError(f"signer key matches {len(hits)} trust bundles: {spki}")
    return hits[0]


def verify_commits(repo: Path, commits: list[str], trust_dir: Path) -> dict[str, str]:
    if run_git(repo, "rev-parse", "--show-toplevel").stdout.strip() != str(repo.resolve()):
        raise VerificationError("repository path did not resolve exactly")
    bundles = read_trust_set(trust_dir)
    result: dict[str, str] = {}
    for commit in commits:
        if commit in result:
            continue
        result[commit] = verify_one(repo, commit, bundles)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--base", required=True)
    parser.add_argument("--head", required=True)
    parser.add_argument("--trust-dir", type=Path, default=SIGNING.parent.parent / "trust")
    args = parser.parse_args()
    try:
        repo = args.repo.resolve(strict=True)
        commits = introduced_commits(repo, args.base, args.head)
        if not commits:
            print("PASS: no commits introduced relative to the specified base")
            return 0
        results = verify_commits(repo, commits, args.trust_dir.resolve(strict=True))
    except (VerificationError, OSError, subprocess.SubprocessError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    for commit, kind in results.items():
        print(f"PASS {commit} {kind}")
    print(f"PASS: {len(results)} introduced commit(s), v4 policy and signer trust verified")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
