"""Replay CIR-CORE-REVIEW-001 against isolated copies of the current suite."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
# Replace each specified line with pass, or replace one unique expression.
MUTATIONS = {
    "M01": ('if k in d: raise ValueError(f"duplicate key: {k}")', "pass"),
    "M02": ('if "enum" in s: check(v in s["enum"], f"{path}: invalid enum")', "pass"),
    "M03": ('if s.get("additionalProperties") is False: check(set(v)<=set(props), f"{path}: unknown keys")', "pass"),
    "M04": ('check(bool(claims), "empty claim set")', "pass"),
    "M05": ('check(p.is_relative_to((root/"artifacts").resolve()) and p.is_relative_to(root.resolve()) and p.is_file(),f"{eid}: missing/unsafe artifact")', "pass"),
    "M06": ('check(hashlib.sha256(p.read_bytes()).hexdigest()==e["sha256"],f"{eid}: digest mismatch")', "pass"),
    "M07": ('for eid in c["evidence_refs"]: check(eid in evidence,f"{cid}: unknown evidence {eid}")', "pass"),
    "M08": ('for rid in c["review_refs"]: check(rid in reviews and reviews[rid]["claim_id"]==cid,f"{cid}: invalid review")', "pass"),
    "M09": ('check(bool(c["evidence_refs"]),f"{cid}: missing evidence")', "pass"),
    "M10": ('check(any(reviews[r]["decision"]==c["status"] and reviews[r]["claim_sha256"]==review_digest(c,evidence) for r in c["review_refs"]),f"{cid}: missing matching review declaration")', "pass"),
    "M11": ('reviews[r]["decision"]==c["status"] and ', ''),
    "M12": ('reviews[r]["claim_sha256"]==review_digest(c,evidence)', 'True'),
    "M13": ('("supported","contradicted")', '("supported",)'),
    "M14": ('evidence[e] for', 'evidence[e]["sha256"] for'),
    "M15": ('k != "review_refs"', 'k == "statement"'),
    "M16": ('object_pairs_hook=unique', 'object_pairs_hook=None'),
    "M17": ('if c["status"] in', 'if False and c["status"] in'),
    "M18": ('p.is_relative_to(root.resolve()) and ', ''),
}


def mutate(source, edit):
    old, new = edit
    if not old.strip() or source.count(old) != 1:
        raise ValueError(f"Ambiguous mutation target {old!r}")
    return source.replace(old, new), old.strip()


def probe():
    # These mutations target the canonical validator. Keep this probe scoped to
    # its regression file so unrelated optional integrations (e.g. MCP SDK)
    # are not accidentally omitted from the isolated mutation workspace.
    suite = unittest.defaultTestLoader.discover("tests", pattern="test_gate.py")
    result = unittest.TestResult()
    suite.run(result)
    if not result.testsRun or result.errors or result.skipped or result.unexpectedSuccesses:
        raise RuntimeError(f"Invalid test run: {result!r} {result.errors} {result.skipped}")
    print(json.dumps([result.testsRun, sorted(t.id() for t, _ in result.failures)]))


def run(root):
    source = (root / "tools/validate.py").read_text()
    report = {}
    for name, edit in {"baseline": None, **MUTATIONS}.items():
        code, target = mutate(source, edit) if edit else (source, "original")
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            for sub in ("schemas", "tests", "tools"):
                shutil.copytree(root / sub, work / sub, ignore=shutil.ignore_patterns("__pycache__"))
            (work / "tools/validate.py").write_text(code)
            output = subprocess.check_output(
                [sys.executable, "-IB", str(Path(__file__).resolve()), "--probe"],
                cwd=work, text=True, timeout=30)
        count, failures = json.loads(output)
        if not edit:
            if failures:
                raise RuntimeError(f"Baseline failed: {failures}")
            expected = count
        if count != expected:
            raise RuntimeError(f"{name}: test count changed")
        status = "KILLED" if failures else "SURVIVED" if edit else "PASS"
        report[name] = dict(target=target, tests=count, status=status, failures=failures)
    print(json.dumps(report, indent=2))
    return int(any(row["status"] == "SURVIVED" for row in report.values()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--probe", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.probe:
        probe()
    else:
        sys.exit(run(args.root))
