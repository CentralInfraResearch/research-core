# Research MCP query contract (0.2.0)

The read-only stdio server is implemented in `mcp/server.py` and consumes only the public, revision-bound GitHub Actions snapshot artifacts emitted by the five topic repositories.

- `pinned(project_id, commit_sha, record_id?)`: requires a full immutable 40-character SHA. It returns only a snapshot whose artifact name, repository, successful exact-SHA integrity workflow run, snapshot project/repository/SHA, schema, and self-digest all verify. The run ID must match the artifact metadata. A missing, expired, malformed, ambiguous, or mismatched artifact is `UNAVAILABLE`; branch fallback is forbidden.
- `latest(project_id, record_id?)`: resolves the repository default branch once, records that commit SHA, then performs the same exact-SHA lookup as `pinned`. It does not claim that a record is scientifically supported or independently reviewed.
- `aggregate_latest()`: resolves and verifies each of the five default-branch snapshots, then uses the P1 deterministic aggregator. A missing or unreadable project remains `UNAVAILABLE` in the aggregate and the overall result is `UNKNOWN`; it is not interpreted as an empty project.
- `delta(project_id, before_commit, after_commit)`: fetches and verifies both immutable snapshots, then reports record additions, changes, and removals. If either snapshot is unavailable, the delta is `UNAVAILABLE`; no empty delta is inferred.
- Every response includes a deterministic `response_sha256` over its canonical JSON representation. Latest responses include their resolution timestamp, so their response digest is specific to that response.

## Workflow rerun and duplicate artifacts

The artifact API identifies the parent workflow run but does not itself expose an attempt number on each artifact. For attempt 1, the service accepts only a unique matching artifact for that exact run. For a retried run, it fetches the exact successful `run_attempt` record and accepts only one matching artifact whose `created_at` falls inside that attempt's `run_started_at`–`updated_at` interval. Zero or multiple artifacts in the selected attempt window fail closed. The selected artifact ID, run ID, attempt number, creation time, and digest are included in provenance. Artifact-name order alone is never used to choose between attempts.

The service uses the P1 snapshot verifier and labels its validation scope `structural_and_local_integrity_only`. This is not a truth, ownership-acceptance, or scientific-review verdict. CI artifacts expire after 90 days; expired data remain unavailable until a new snapshot is produced. Public repositories are read without credentials. An optional `GITHUB_TOKEN` may be supplied for rate-limit headroom; it is sent only to the exact `https://api.github.com` origin, removed on cross-origin HTTPS redirects, and never returned. Non-HTTPS redirects and redirect URLs containing embedded credentials are rejected. HTTP errors expose only a status code: neither the token nor temporary signed download URLs are logged or returned. The server is read-only and has no GitHub write operation.

Run locally with `python3 -m pip install -r mcp/requirements.txt` followed by `python3 mcp/server.py`. The server uses MCP stdio transport. No hosted endpoint or Factory runtime is deployed by this change.
