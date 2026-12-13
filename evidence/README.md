# CIR-CORE-FIX-001 regression evidence

Synthetic controls for issue #1, PR #2. Prepared with OpenAI Codex assistance.
No scientific claims, human approval or independent review are implied.

The [original suite](before.json) detected 12 of 18 selected mutations with
14 tests. The [expanded suite](after.json) detected all 18 with 24 tests.
No survivors or equivalence exemptions remain. This is a fixed sample.
Both reports use the same validator and schemas. Each row names the exact
target and failing tests. The replacement expressions are in
[tools/mutations.py](../tools/mutations.py).

| Finding | Control | Evidence |
| --- | --- | --- |
| 001 | Change only the decision after validating a matching review | M11, test_conflicting_decision |
| 002 | Require evidence and current review for both statuses | M13, test_promotion_requirements |
| 003 | Pin the full digest and independently vary evidence metadata and falsification criteria | M14, M15, M12 |
| 004 | Cross-link two real claims, then separately test missing references | M08, test_review_for_other_claim and test_unknown_review_reference |
| 005 | Symlink a file inside the root but outside artifacts, then point the artifacts directory outside the root | M05, M18, real temporary directories |
| 006 | Launch the CI runner with empty and entirely skipped suites, require exit 1 and diagnostic | tests/test_runner.py, separate from the 18 validator mutations |

## Reproduce from the repository root

Use Linux with symlink support and Python 3.10+ (reports generated with
CPython 3.14.4). The baseline revision must be available locally.

```sh
set -eu
tmp=$(mktemp -d)
git archive db051fe7b4337bf9ae5e822860316a8004b42262 tests schemas tools | tar -x -C "$tmp"
python3 -B tools/mutations.py --root "$tmp" > "$tmp/before.json" && exit 1 || test "$?" = 1
diff -u evidence/before.json "$tmp/before.json"
python3 -B tools/run_tests.py
python3 -B tools/mutations.py > "$tmp/after.json"
diff -u evidence/after.json "$tmp/after.json"
```

Each probe uses a new process and a fresh directory. Only assertion failures
count as detections. Errors, skips, zero tests or changed counts invalidate
the run. A survivor gives exit 1, expected only for the historical suite.

## Independent digest vector

Run with Node.js. The fields below are explicitly ordered and exclude
review_refs. Neither validator code nor output is used to calculate the vector.

```js
const hash = data => require("node:crypto").createHash("sha256").update(data).digest("hex");
const claim = {
  evidence_refs: ["CIR-01-E001"], falsification_criteria: "Synthetic negative control",
  id: "CIR-01-C001", statement: "Synthetic hypothesis", status: "supported"
};
const evidence = [{
  description: "Synthetic fixture", id: "CIR-01-E001", kind: "test",
  path: "artifacts/fixture.txt", sha256: hash("synthetic evidence"),
  source_commit: "0".repeat(40), source_repository: "example/fixture"
}];
console.log(hash(JSON.stringify({claim, evidence})));
```

Expected SHA-256 in test_digest_vector:
`ea98e81842d8a9d63c5477b429f4236bdfdcbf413d422d3b8e04f5dfaee0b3ba`

## P2 redirect transport finding

The failed default artifact-download observation and successful runtime-only
diagnostic are preserved in [P2-F001 redirect transport evidence](P2-F001-redirect-transport.md).
The record contains artifact and snapshot digests, but no credentials or signed
download URLs. A post-fix live MCP stdio run with the default transport is now
recorded there: all five snapshots verified and `aggregate_latest()` returned
`AVAILABLE`.
