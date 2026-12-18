# Licensing scope and rights review

Repository: `CentralInfraResearch/research-core`
Audited base revision: `fe0ea0da9e5f08832562e310279b471891702ece`

## Grants

1. CC-BY-4.0: original research manuscripts and original research writing/data/figures under `paper/`, `experiments/`, `evidence/`, `claims/`, `decisions/`, `limitations/`, `literature/`, and `reviews/`; also original project documentation and repository metadata. This applies only to original expression and data that the project has authority to license. It does not relicense quoted, adapted, or source-owned material.
2. Apache-2.0: original implementation code, tests, schemas, and workflow/configuration code under `tools/`, `tests/`, `schemas/`, `mcp/`, `.github/workflows/`, and `governance/`, where present and where rights are clear.
3. `CITATION.cff` (topic repositories only) identifies the cited manuscript's CC-BY-4.0 license; it does not purport to license all repository contents.

The path groups above are subject to the exact exclusions below. All external content keeps its original terms. No historic commit is rewritten.

## LICENSE-REVIEW-REQUIRED exclusions

- tools/research_ci.py — Research Core PR #14 contributor Rommel; no explicit relicensing permission verified.
- tests/test_research_ci.py — Research Core PR #14 contributor Rommel; no explicit relicensing permission verified.
- RESEARCH_CI_P1.md — Research Core PR #14 contributor Rommel; no explicit relicensing permission verified.
- tests/fixtures/research-ci/five-project-snapshots.json — generated cross-repository snapshot data; separate source-rights review required.
- Current files with remaining lines attributed to the unresolved Git identity `Your Name <you@example.com>`; listed exactly below. The commit identity alone does not establish a licensor:
- `.github/ISSUE_TEMPLATE/research-candidate.md` — LICENSE-REVIEW-REQUIRED until the historical author identity/rights are confirmed.
- `POLICY.md` — LICENSE-REVIEW-REQUIRED until the historical author identity/rights are confirmed.
- `PUBLICATION.md` — LICENSE-REVIEW-REQUIRED until the historical author identity/rights are confirmed.
- `README.md` pre-existing content: LICENSE-REVIEW-REQUIRED until the historical author identity/rights are confirmed. The new `## Licensing` section appended by this PR is separately authored by the project and falls under CC-BY-4.0.
- `VALIDATOR.md` — LICENSE-REVIEW-REQUIRED until the historical author identity/rights are confirmed.
- `research-index.json` — LICENSE-REVIEW-REQUIRED until the historical author identity/rights are confirmed.
- `schemas/claims.schema.json` — LICENSE-REVIEW-REQUIRED until the historical author identity/rights are confirmed.
- `schemas/evidence.schema.json` — LICENSE-REVIEW-REQUIRED until the historical author identity/rights are confirmed.
- `schemas/reviews.schema.json` — LICENSE-REVIEW-REQUIRED until the historical author identity/rights are confirmed.
- `tests/test_artifact_readback.py` — LICENSE-REVIEW-REQUIRED until the historical author identity/rights are confirmed.
- `tools/readback_artifact.py` — LICENSE-REVIEW-REQUIRED until the historical author identity/rights are confirmed.
- `tools/validate.py` — LICENSE-REVIEW-REQUIRED until the historical author identity/rights are confirmed.

## Source and trust boundary

The project licenses only its own eligible contribution. Upstream code/data, platform output, citations, repository pins, and generated artifacts are not treated as first-party merely because they are referenced or processed here. Exact source pins and known licenses are recorded in `THIRD_PARTY_NOTICES.md`. Where the exact historical source tree has no license declaration, the status remains `LICENSE-REVIEW-REQUIRED`.
