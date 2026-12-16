# CIR-SIGNING-V4-001: commit-signing and push-integrity design

## Status and scope

This document records the proposed local and CI controls for the seven
CentralInfraResearch repositories. It does not activate GitHub rulesets, change
existing branch protection, rewrite history, or make the locally recorded
activation baselines effective server-side. Those actions require a separate
owner decision.

## Reused CIC implementation and license

The source is CentralInfraCore `base-repo` revision
`71db9d354857ca7598fe3d808fe4721824935649`. The source files are MIT-licensed
under `LICENSES/MIT.txt` in that revision, with SPDX headers. Their source
SHA-256 digests are recorded in `tools/signing-v4/source-provenance.json`.
`git_hook_commit-msg.sh`, `git_hook_post-rewrite.sh`, `verify-signatures.sh`,
`lib-vault-sign.sh`, `init-hooks.sh`, `check-hook-provenance.sh`, and the
dependent `lib-tag-manifest.sh` are reused. The two hook-management files are
adapted only to add per-worktree hook installation and content-digest
provenance; the commit-signing format and Vault signing method remain the CIC
`cic-tree-manifest/v4` implementation.

The CIC source repository's `LICENSE.md` explicitly licenses this signing
toolchain under MIT, separately from its CC BY-NC-SA repository license. The
MIT text and copyright notice are preserved here. No third-party implementation
was copied as part of this change.

## v4 binding and remaining limitation

The v4 manifest binds the Git tree, Git object format, signer public key,
author identity, committer identity, and normalized commit-message body. The
ECDSA signature is verified offline against the embedded certificate. The
Research verifier additionally checks the signer SPKI allowlist and the pinned
root/intermediate chain.

**v4 does not cryptographically bind parent commit IDs.** The range verifier
therefore checks complete, non-shallow Git ancestry and determines the exact
new-commit set independently. This is a history-selection control, not a
cryptographic parent binding. Content-free merge commits follow the existing
CIC merge policy and are accepted only when their tree equals a parent tree;
all content-introducing commits, including merge commits, must carry v4.

## Trust material

`trust/cic-2026/` contains the public root and Developer CA certificates and a
policy pinning their file digests plus the authorized signer SPKI and subject.
The PEM files were obtained from the local CIC EEC public-certificate
directory; that directory was not a Git repository, so the acquisition has no
Git commit provenance. Their byte digests are pinned in the policy. This is an
explicit provenance limitation; the bundle is not treated as an independently
attested trust-anchor update.

The certificates currently expire on 2026-12-31. OpenSSL chain verification
checks certificate validity dates, so signing/verification will fail closed
after expiry until an authorized, reviewed trust-bundle rotation is prepared.
The pinned root must be protected by the external reusable CI workflow and
eventual ruleset; a repository-local copy alone is not an independent trust
anchor against a PR that can change its own files.

## Local hooks

Run `bash tools/init-hooks.sh` in each worktree. Installation is idempotent and
sets `core.hooksPath` per worktree. Managed hooks are symlinked to this
repository's implementations; unrelated hooks are preserved. An unrecognized
hook in a managed slot causes installation to stop. A per-worktree digest
record detects hook code changed after installation. Run
`bash tools/check-hook-provenance.sh` to verify the effective hooks.

The `commit-msg` hook uses the existing Vault mechanism and writes v4 signing
metadata. It does not rewrite an already-created commit. `pre-push` parses all
updates supplied by Git, covers multiple branch and tag refs, rejects moves of
existing tags and non-fast-forward branch updates, computes introduced commits
against the remote ref or the exact activation baseline, and fails closed for
shallow/divergent/unknown history. Deleting a ref introduces no commit and is
not treated as a content push. Hooks are installed separately for linked
worktrees. If `core.hooksPath` is changed after installation, provenance
verification fails.

## Activation baselines and server-side enforcement

`tools/signing-v4/activation-baselines.json` records the seven exact repository
main revisions from which the local policy begins. These values are
historical boundaries; they do not declare earlier commits compliant and do
not rewrite or reclassify history.

The CI verifier must be sourced from an immutable, separately reviewed
CentralInfraResearch `.github` revision and use its pinned trust bundle and
the exact CIC verifier source. The workflow job is named
`signature-integrity-v4`. Repository-local tests are useful regression gates,
but cannot independently protect themselves from a PR that edits their own
workflow or verifier.

Ruleset configuration is prepared separately. Do not activate it until an
acceptance run proves the required workflow and existing integrity checks both
run, and an owner approves the exact ruleset. The intended policy requires
`signature-integrity-v4`, preserves existing checks, prohibits direct main and
force pushes, allows merge commits only, and has no general bypass. GitHub's
native verified-commit badge is not a substitute for this policy.

## Verification evidence

`tests/test_signing_v4.py` uses throwaway certificates and an isolated bare
remote. It checks valid offline v4 verification, unsigned and v3 commits,
content/author/committer/message tampering, replaced and unauthorized signer
certificates, mixed valid/invalid commit sets, shallow history, stale hooks,
content-free and content-introducing merges, worktree-specific idempotent hook
installation, and that rejected pushes leave the remote refs unchanged.
`tools/signing-v4/mutations.py` mutates seven security-critical checks and
requires each targeted regression test to fail.

Passing these tests demonstrates the tested implementation behavior. It does
not activate server-side enforcement, prove the platform trust chain beyond
the pinned local material, or provide a cryptographic binding of commit
parents.
