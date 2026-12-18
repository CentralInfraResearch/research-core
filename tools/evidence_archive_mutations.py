#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Require deterministic TOCTOU path-reopen mutants to be killed."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PROBES = {
    "pinned_path_reopen": "test_pinned_uses_validated_bytes_if_archive_path_is_replaced",
    "restore_path_reopen": "test_restore_uses_validated_bytes_if_archive_path_is_replaced",
}


def mutate(source: str, function: str) -> str:
    start = source.index(f"def {function}(")
    end = source.find("\ndef ", start + 1)
    if end < 0:
        end = len(source)
    block = source[start:end]
    marker = "with _verified_archive_bytes(raw, trusted_manifest_sha256) as (archive,"
    if block.count(marker) != 1:
        raise ValueError(f"ambiguous archive-use site in {function}")
    line_end = block.index("\n", block.index(marker))
    block = block[:line_end + 1] + "        archive = zipfile.ZipFile(archive_path)\n" + block[line_end + 1:]
    return source[:start] + block + source[end:]


def run_probe(work: Path, test_name: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", "tests/test_evidence_archive.py", f"EvidenceArchiveTests.{test_name}"],
        cwd=work, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)


def run(root: Path = ROOT) -> int:
    source = (root / "tools/evidence_archive.py").read_text(encoding="utf-8")
    report = {}
    for mutant, test_name in PROBES.items():
        with tempfile.TemporaryDirectory(prefix="evidence-archive-mutation-") as temp:
            work = Path(temp)
            for name in ("tools", "tests", "mcp", "schemas"):
                shutil.copytree(root / name, work / name,
                                ignore=shutil.ignore_patterns("__pycache__"))
            shutil.copy2(root / "research-index.json", work / "research-index.json")
            (work / "tools/evidence_archive.py").write_text(
                mutate(source, "archive_pinned_response" if mutant.startswith("pinned") else "restore_archive"),
                encoding="utf-8")
            result = run_probe(work, test_name)
            killed = result.returncode != 0 and "FAIL:" in result.stdout
            report[mutant] = {"test": test_name, "status": "KILLED" if killed else "SURVIVED"}
            if not killed:
                report[mutant]["output"] = result.stdout[-3000:]
    print(json.dumps(report, indent=2, sort_keys=True))
    return int(any(row["status"] != "KILLED" for row in report.values()))


if __name__ == "__main__":
    raise SystemExit(run())
