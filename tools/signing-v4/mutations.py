#!/usr/bin/env python3
"""Mutation-test the fail-closed CIC v4 verifier and hook boundaries."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
MUTATIONS = {
    "M01_REQUIRE_V4": (
        "if manifest != \"cic-tree-manifest/v4\":",
        "if False and manifest != \"cic-tree-manifest/v4\":",
        "tools/signing-v4/verify_range.py",
        "test_v3_commit_is_rejected_even_when_cryptographically_valid",
    ),
    "M02_TRUSTED_SIGNER": (
        "    verify_signer(message, policy, root_bytes, intermediate_bytes)\n",
        "    pass  # mutation: skip signer trust\n",
        "tools/signing-v4/verify_range.py",
        "test_authorized_key_with_other_subject_is_rejected",
    ),
    "M03_V4_DIGEST": (
        'if proc.returncode:\n        raise VerificationError(f\"CIC v4 manifest/signature verification failed for {commit}: {proc.stdout.strip()}\")',
        'if False and proc.returncode:\n        raise VerificationError(f\"CIC v4 manifest/signature verification failed for {commit}: {proc.stdout.strip()}\")',
        "tools/signing-v4/verify_range.py",
        "test_author_change_invalidates_v4_digest",
    ),
    "M04_MERGE_CONTENT": (
        "if len(parents) > 1 and any(commit_tree(repo, parent) == tree for parent in parents):",
        "if len(parents) > 1:",
        "tools/signing-v4/verify_range.py",
        "test_content_introducing_unsigned_merge_is_rejected",
    ),
    "M05_COMPLETE_HISTORY": (
        'if shallow != "false":',
        'if False and shallow != "false":',
        "tools/signing-v4/verify_range.py",
        "test_shallow_history_is_rejected",
    ),
    "M06_HOOK_PROVENANCE": (
        "results = verifier.verify_commits(ROOT, sorted(commits), SIGNING.parent.parent / \"trust\")",
        'results = {commit: "v4" for commit in commits}  # mutation: skip verification',
        "tools/signing-v4/pre_push.py",
        "test_failed_pre_push_leaves_remote_ref_unchanged",
    ),
    "M07_INSTALLED_HOOK_DIGEST": (
        'if [[ "$actual_digest" != "$recorded" ]]; then',
        'if false; then',
        "tools/check-hook-provenance.sh",
        "test_modified_hook_implementation_is_rejected_after_install",
    ),
    "M08_AMBIGUOUS_BUNDLE": (
        "    if len(hits) != 1:\n",
        "    if len(hits) < 1:\n",
        "tools/signing-v4/verify_range.py",
        "test_ambiguous_signer_in_two_bundles_is_rejected",
    ),
    "M09_MISSING_BUNDLE": (
        "    if len(hits) != 1:\n",
        "    if len(hits) > 1:\n",
        "tools/signing-v4/verify_range.py",
        "test_missing_bundle_for_signer_is_rejected",
    ),
    "M10_OWN_ROOT_PER_BUNDLE": (
        "    return hits[0]\n",
        "    return bundles[0]\n",
        "tools/signing-v4/verify_range.py",
        "test_two_bundles_verify_both_eras",
    ),
    "M12_NO_KEY_AUTHORISATION": (
        # The original M02 invariant: a key the policy does not authorise is rejected. Both layers that check it are removed together.
        ("    hits = [b for b in bundles if any(s[\"spki_sha256\"] == spki for s in b[0][\"authorized_signers\"])]\n",
         "        authorized = [s for s in policy[\"authorized_signers\"] if s[\"spki_sha256\"] == spki_digest]\n        if len(authorized) != 1:\n            raise VerificationError(f\"unauthorized signer key: {spki_digest}\")\n        if f\"CN={authorized[0]['subject_cn']}\" not in subject:\n            raise VerificationError(\"certificate subject does not match the authorized signer\")\n"),
        ("    hits = bundles[:1]  # mutation: no key authorisation in the selection\n",
         "        pass  # mutation: no key authorisation in verify_signer\n"),
        "tools/signing-v4/verify_range.py",
        "test_unauthorized_leaf_under_the_trusted_chain_is_rejected",
    ),
    "M11_STRAY_TRUST_ENTRY": (
        "    for entry in sorted(trust_root.iterdir()):\n        bundles.append(read_trust(entry))\n",
        "    for entry in sorted(trust_root.iterdir()):\n        if entry.is_dir():\n            bundles.append(read_trust(entry))\n",
        "tools/signing-v4/verify_range.py",
        "test_stray_entry_in_trust_root_is_rejected",
    ),
}


def run(root: Path) -> int:
    expected_count: int | None = None
    report: dict[str, dict] = {}
    for name, mutation in {"baseline": None, **MUTATIONS}.items():
        with tempfile.TemporaryDirectory(prefix="cic-v4-mut-") as temp_name:
            work = Path(temp_name)
            for sub in ("tools", "trust", "tests"):
                shutil.copytree(root / sub, work / sub, ignore=shutil.ignore_patterns("__pycache__"))
            (work / "tests/__init__.py").touch()
            if mutation:
                old, new, relative, _test_name = mutation
                path = work / relative
                source = path.read_text(encoding="utf-8")
                for o, n in zip(old if isinstance(old, tuple) else (old,), new if isinstance(new, tuple) else (new,)):
                    if source.count(o) != 1:
                        raise RuntimeError(f"{name}: expected one mutation target, found {source.count(o)}")
                    source = source.replace(o, n)
                path.write_text(source, encoding="utf-8")
            count, failures = probe_at(work, _test_name if mutation else None)
            if expected_count is None:
                expected_count = count
                if failures:
                    raise RuntimeError(f"baseline failed ({count} tests): {failures}")
                status = "PASS"
            else:
                if count != 1:
                    raise RuntimeError(f"{name}: targeted mutation test population changed to {count}")
                status = "KILLED" if failures else "SURVIVED"
            report[name] = {"tests": count, "status": status, "failures": failures}
    print(json.dumps(report, indent=2))
    return int(any(row["status"] == "SURVIVED" for row in report.values()))


def probe_at(work: Path, test_name: str | None) -> tuple[int, list[str]]:
    env = dict(__import__("os").environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    command = [sys.executable, "-B", "tests/test_signing_v4.py"]
    if test_name:
        command.append(f"CICSigningV4Tests.{test_name}")
    proc = subprocess.run(
        command,
        cwd=work, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=180,
    )
    marker = next((line for line in proc.stdout.splitlines() if line.startswith("Ran ")), "")
    if not marker:
        raise RuntimeError(f"test probe did not report a test count:\n{proc.stdout}")
    count = int(marker.split()[1])
    failures = [line for line in proc.stdout.splitlines() if line.startswith(("FAIL:", "ERROR:"))]
    if proc.returncode and not failures:
        failures = [proc.stdout[-1200:]]
    return count, failures


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    raise SystemExit(run(args.root.resolve()))
