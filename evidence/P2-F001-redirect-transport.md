# P2 F001 — Redirect transport evidence

Status: live post-fix verification complete. This record preserves the failed
default-transport observation, successful runtime diagnostic, and successful
live MCP stdio verification without storing credentials or temporary signed
download URLs.

## Observations

The P2 service at baseline `7de07680b25ba703a970337a009b018243dfd07a` queried
the five main snapshots using the local GitHub CLI credential transferred to
`GITHUB_TOKEN` only for the process lifetime. GitHub API authentication worked.
The default `urllib` transport then failed all five artifact ZIP requests with
`HTTP 401`; the aggregate correctly returned `UNKNOWN`.

The GitHub artifact ZIP endpoint returned an HTTPS redirect to an Azure Blob
host. A separate runtime-only diagnostic handler removed `Authorization` on
the cross-origin hop. With that handler and otherwise unchanged
`ResearchService.aggregate_latest()`, all five snapshot archives downloaded,
their GitHub artifact digests and internal snapshot digests verified, and the
aggregate returned `AVAILABLE`. This was a service-method integration check,
not an MCP stdio protocol check. No signed redirect URL was retained.

The transport behavior was independently checked with a synthetic token. The
default Python redirect handler retains `Authorization` across a host change.
This establishes a potential credential-forwarding path; it does not prove
that the previously used token was accepted, logged, or otherwise exposed by
the redirect destination. Owner-led token rotation remains pending and the
prior token must not be used for further tests.

## Successful diagnostic result

Aggregate response SHA-256:

`8dc04add20a478dc1fb48877060d232bec93db4d9012e28cfa311b2c0074c0b1`

| Project | Source commit | Artifact ID | Attempt | Artifact SHA-256 | Snapshot SHA-256 |
| --- | --- | ---: | ---: | --- | --- |
| CIR-01 | `7c1218947b79c32e9fb2923a8680db5d7e250981` | `16689097012` | 1 | `67b53c396f4a03a6409149d9b2c7942770914bbe817a7bbda3241640f9e7c1b6` | `cf5d83f35e20568e5139b706badd60513966b9084d4e044dc4c8f628ae9ce05b` |
| CIR-02 | `34c08a37b33cc098ef4c76ec15ba3fabd0d82031` | `16688524173` | 1 | `356902c8fc881b9757381a8988f3563d008b28c1c6f3346d9d480d7456544aff` | `12125b6217866d071ab8ae391031bf2d7f50bed25032382219cad1e662f391f4` |
| CIR-03 | `b6c6ba66c25322f09a1426e73829ff20aef6a06c` | `16689012139` | 1 | `2eef8ac6136e389e750539578c6f9635d49e2121f06b650f445eca0d8f7127d3` | `54f96180de3a8bb62da9e5048f019ac55d85bc7eca709bbb2051f5b832ada4d8` |
| CIR-04 | `2744e7e5e7139a13cf082371a3ccbea429c51edd` | `16688154676` | 1 | `64453f956a589ec53c3d5ff0a5c0e356e0f804fdff6a1f260742a99e9f71b9a8` | `9d61d4f6040dac062fbf2a3fc8997a5c62f22e4b2bb894fc55f7fe2f72d86f99` |
| CIR-05 | `451dc37d050593bdc6213fbd42acb9475c7dc72e` | `16689285019` | 2 | `871d19495eb2b56e136ff14b2e7533b487fdfad1dd3ca37d42574003ab65cf20` | `a67bac70f9f7a69026b299eca2a8517fbf9e9cd79271a11cf36e3087a9a7a110` |

The duplicate CIR-05 artifact `16688073720` belongs to the earlier failed
attempt and is excluded. Its `created_at` is before attempt 2's start; artifact
`16689285019` falls inside the successful attempt's time window.

## Post-fix live MCP stdio verification

On 2026-12-13, the default transport from the redirect fix was exercised in a
real MCP stdio subprocess against all five current main snapshots. A read-only
GitHub token was provided to the process at runtime from the owner's secret
store; neither the token nor any temporary signed download URL was written to
logs, output, or repository evidence.

- MCP stdio end-to-end: PASS; `aggregate_latest()` returned `AVAILABLE`.
- Snapshot checks: 5/5 AVAILABLE; source revisions, artifact digests, and
  snapshot digests matched the verified expected values in the table above.
- Retry selection: CIR-05 selected successful attempt 2 artifact
  `16689285019`; earlier artifact `16688073720` was excluded.
- Aggregate response SHA-256:
  `8dc04add20a478dc1fb48877060d232bec93db4d9012e28cfa311b2c0074c0b1`.

The first harness invocation retrieved the complete successful response but
exited nonzero because it raised `SystemExit` before the MCP client context
closed. The harness shutdown order was corrected and the complete live stdio
check was repeated; it then exited cleanly with the same aggregate response
digest. This was a harness lifecycle error, not a service or transport failure.

## Verification state

- Unit controls prove credentials stay on the exact GitHub API origin, HTTP
  redirects and embedded-credential redirect URLs are rejected, redirect
  chains do not restore credentials, and errors do not expose token or signed
  URL markers.
- An MCP stdio subprocess test exercises `aggregate_latest()` over the wire
  using synthetic snapshots.
- The live five-snapshot check and MCP stdio end-to-end run with the fixed
  default transport are complete. No credential material or signed URLs were
  retained.
