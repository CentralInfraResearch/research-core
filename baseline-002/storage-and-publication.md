# CIR-RESEARCH-BASELINE-002 storage and publication proposal

SPDX-License-Identifier: CC-BY-4.0

## Preservation copy

Keep the complete 17,619,726-byte ZIP in a restricted preservation location outside GitHub Actions retention. Record both the archive SHA-256 and canonical manifest SHA-256 in `archive-digests.json`. Keep a second copy in a separately administered storage location with versioning or object lock; do not treat two paths in one account as independent redundancy. Select the storage provider and access control through an owner decision. This PR does not upload the restricted archive to a third party.

The manifest digest is the verification trust anchor. Deliver it separately from the archive and its adjacent checksum sidecar, for example through the signed, reviewed repository history. The archive digest detects transfer damage; neither digest proves scientific truth or legal title.

## Public metadata

The repository may publish `source-manifest.json`, which contains exact source revisions, artifact/run identifiers, snapshot seals, SHA-256 values, record counts, claim IDs, raw paths and per-file rights status. It deliberately omits claim/evidence payload text and raw source bytes. Reassess the license status before publishing any additional fields.

## Restricted materials

Keep all files marked `LICENSE-REVIEW-REQUIRED` in access-controlled preservation storage. Do not copy them into a public release, DOI deposit, paper supplement, or public artifact until the applicable rights holder and license are established. A digest or source pointer may be public only where the relevant contract and repository policy permit it.

## Later publication package

Prepare any future publication deposit as a separately reviewed package containing only rights-cleared manuscripts, metadata, protocols, and evidence. Preserve the baseline archive unchanged; corrections or newly cleared material receive a new version and digest. No DOI, preprint, external upload, or claim-status change is performed by this work.

## Verification limit

Offline verification checks archive integrity, exact source identifiers, source-file digests, snapshot seals, record counts/references, and declared workflow provenance. It does not rerun historical experiments, reproduce a scientific analysis, validate factual claims, authenticate the source author, or prove that every source record was scientifically interpreted correctly.
