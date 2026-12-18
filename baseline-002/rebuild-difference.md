# Rebuild difference record

SPDX-License-Identifier: CC-BY-4.0

The earlier archive copy with SHA-256 `7173464252407f80ca9fdde68c44502679c8003ae9570518162d9316fb7524be` had embedded-manifest SHA-256 `c23cd382e75d1c778af8bada18c3bd060a74b0944c90a1d04b822a2d569e7a37`. It was valid for its own manifest, but it was not byte-identical to the canonical baseline archive.

A member-by-member manifest comparison found exactly one differing file entry: `verification-tools/tools/evidence_archive.py`. The earlier rebuild contained SHA-256 `fce09bf35e6e96882978e23731043989e27d42562a530a4725257dbe69805919`; the canonical archive contains SHA-256 `82b814f9e54cb9e2702d3c7877d3320ffe8a6e502c51a785a3491baffdb09c82`. The member path inventory and all other manifest file entries matched. The difference therefore came from using a stale bundled verifier copy in the earlier rebuild input, not from changed project snapshots, claims, evidence records, or source artifacts.

Two isolated clean rebuild environments were then populated from the same frozen `package-input` tree. Both used the same `archive-spec.json` SHA-256 `2812b45185b948ffc8b0075830af509d9153df4022e9251431be978f293e8631`, the same builder SHA-256 `82b814f9e54cb9e2702d3c7877d3320ffe8a6e502c51a785a3491baffdb09c82`, and the same archived `research_ci.py` SHA-256 `239b79af06e1cf901ed1411ccf54f0b41e7384b8b9924bdc0d6bc4bce09a50ab`.

## Verifier path-swap remediation

The canonical BASELINE-002 ZIP remains unchanged. Its SHA-256 is still `b6d765fd07f11ba85bf027df2ffed78857bc3299e0fc23022f657cbb97e88b17`, and its manifest SHA-256 is still `ad276402d1df1f0cb7dc68ea3579fc6ca7ef26715eb7023c0ad1cf4c9be5a625`. The updated repository verifier validated and restored this exact archive successfully. No new archive variant was required because no member of the preserved archive was modified; its embedded verifier remains a historical, digest-bound source file, while current verification uses the verifier in the selected Research Core revision.

The current verifier reads the archive path once, creates one ZIP reader backed by those immutable bytes, validates that reader, and uses that same open reader for pinned-record extraction or restoration. Provenance digests are computed from the same input bytes. Deterministic path-swap regressions and two targeted mutants cover both use paths. This code correction does not change the preserved archive or retroactively replace its embedded historical verifier.

Both builds produced the same ZIP SHA-256 `b6d765fd07f11ba85bf027df2ffed78857bc3299e0fc23022f657cbb97e88b17` and embedded-manifest SHA-256 `ad276402d1df1f0cb7dc68ea3579fc6ca7ef26715eb7023c0ad1cf4c9be5a625`. Their ZIP bytes and embedded manifest bytes were compared directly and were identical.

This verifies deterministic reconstruction from those fixed inputs. It does not establish scientific reproduction or grant redistribution rights to files marked `LICENSE-REVIEW-REQUIRED`.
