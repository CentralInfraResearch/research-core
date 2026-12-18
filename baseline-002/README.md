# CIR-RESEARCH-BASELINE-002

SPDX-License-Identifier: CC-BY-4.0

This repository directory contains the public metadata descriptor for the P1 preservation bundle. The complete archive is kept separately because some source-derived claim, evidence, snapshot, and Core files remain `LICENSE-REVIEW-REQUIRED` under the existing licensing audit.

The descriptor records the five exact P0 topic revisions, workflow run and artifact IDs, original artifact ZIP digests, snapshot seals and file digests, record counts, claim IDs, raw-file paths and digests, and the Core/schema/verifier revision. It contains no claim or evidence payload text. Unknown or unavailable materials are listed explicitly in the private bundle's `unknowns.json`; only the existence and preservation status of those limitations are summarized here.

`offline-pinned-acceptance.json` records the successful exact-revision MCP `pinned` reads performed from the archive without GitHub, Vault, or a live MCP endpoint. This does not claim that `latest` or `aggregate_latest` can run offline.

The preserved archive is `CIR-RESEARCH-BASELINE-002.zip` outside this public source tree. Its archive SHA-256 and manifest SHA-256 are in `archive-digests.json`. The manifest SHA-256 is the verification trust anchor and must be obtained through an independently trusted channel; a checksum file stored next to the archive is not an authenticity guarantee.

The earlier non-identical rebuild and its exact cause are recorded in [`rebuild-difference.md`](rebuild-difference.md). Two subsequent clean builds from the same frozen inputs produced byte-identical ZIPs and manifests.

Offline verification, with no GitHub, Vault, or live MCP service, uses the versioned archive verifier in this Research Core revision. The archived snapshot schema and snapshot-validation code revisions are separately recorded in `source-manifest.json`. Verification also requires the independently held manifest digest:

```text
python3 tools/evidence_archive.py verify CIR-RESEARCH-BASELINE-002.zip \
  --trusted-manifest-sha256 <independently obtained digest>
```

The archive verifies bytes and declared provenance. It does not reproduce experiments, establish scientific validity, or grant rights to redistribute source materials. `LICENSE-REVIEW-REQUIRED` items remain access-controlled pending a rights decision.
