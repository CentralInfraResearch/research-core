# Research MCP query contract (0.2.0)

The read-only stdio server is implemented in `mcp/server.py` and consumes only the public, revision-bound GitHub Actions snapshot artifacts emitted by the five topic repositories.

- `pinned(project_id, commit_sha, record_id?)`: requires a full immutable 40-character SHA. It returns only a snapshot whose artifact name, source repository, successful main-branch workflow run, snapshot repository, project ID, source SHA, schema, and self-digest all verify. A missing, expired, malformed, or mismatched artifact is `UNAVAILABLE`; branch fallback is forbidden.
- `latest(project_id, record_id?)`: resolves the repository default branch once, records that commit SHA, then performs the same exact-SHA lookup as `pinned`. It does not claim that a record is scientifically supported or independently reviewed.
- `aggregate_latest()`: resolves and verifies each of the five default-branch snapshots, then uses the P1 deterministic aggregator. A missing or unreadable project remains `UNAVAILABLE` in the aggregate and the overall result is `UNKNOWN`; it is not interpreted as an empty project.
- `delta(project_id, before_commit, after_commit)`: fetches and verifies both immutable snapshots, then reports record additions, changes, and removals. If either snapshot is unavailable, the delta is `UNAVAILABLE`; no empty delta is inferred.
- Every response includes a deterministic `response_sha256` over its canonical JSON representation. Latest responses include their resolution timestamp, so their response digest is specific to that response.

The service uses the P1 snapshot verifier and labels its validation scope `structural_and_local_integrity_only`. This is not a truth, ownership-acceptance, or scientific-review verdict. CI artifacts expire after 90 days; expired data remain unavailable until a new snapshot is produced. Public repositories are read without credentials. An optional `GITHUB_TOKEN` may be supplied for rate-limit headroom; it is used only for GitHub API requests and is never returned. The server is read-only and has no GitHub write operation.

Run locally with `python3 -m pip install -r mcp/requirements.txt` followed by `python3 mcp/server.py`. The server uses MCP stdio transport. No hosted endpoint or Factory runtime is deployed by this change.
