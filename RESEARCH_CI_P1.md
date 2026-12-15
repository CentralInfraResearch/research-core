# Research CI P1 contract and operation

P1 is an offline, deterministic data layer. It does not expose an MCP server, fetch moving repository heads, publish a release, change claim status, or provide scientific review.

## Versioned artifacts

- Snapshot schema: `CIR-Research-Snapshot/1`, schema version `1.0.0`.
- Aggregate schema: `CIR-Research-Aggregate/1`, schema version `1.0.0`.
- Delta schema: `CIR-Research-Delta/1`, schema version `1.0.0`.

A topic snapshot binds project ID and repository to the full checked-out commit SHA and source index schema version. It includes a sorted inventory of raw repository files and SHA-256 digests, normalized claim/evidence/review records, and the structural/local-integrity validation result. The snapshot digest is SHA-256 over UTF-8 canonical JSON (sorted keys, compact separators, UTF-8 characters, no NaN).

Snapshot generation rejects local edits to included files and rejects a claim/evidence/review inventory that differs from the pinned tree. The validated index must include every committed record in those three directories exactly once. Readback checks that every such inventory entry has a corresponding normalized record. Unrelated worktree files are not snapshot inputs.

The validation label means only the current repository validator's structural and local artifact-integrity scope. It is not owner acceptance, scientific review, or evidence that a claim is true.

## CLI

The topic CI first runs the pinned Core validator to produce its temporary validated index, then:

```sh
python3 -I core/tools/research_ci.py snapshot \
  --root topic \
  --repository "$GITHUB_REPOSITORY" \
  --commit "$TOPIC_SHA" \
  --validated-index "$RUNNER_TEMP/research-index.json" \
  --output "$RUNNER_TEMP/research-snapshot.json"
```

Local aggregation accepts repeated `--snapshot PROJECT_ID=PATH` values and the pinned project catalog:

```sh
python3 -I tools/research_ci.py aggregate \
  --project-index research-index.json \
  --snapshot CIR-01=artifacts/CIR-01.json \
  --output aggregate.json
```

Omitted projects are retained as `UNAVAILABLE`; malformed or digest-invalid snapshots are `INVALID`. Either makes the aggregate `UNKNOWN`. Records from invalid/unavailable inputs are not silently included. The aggregate's counts are derived from the included normalized rows.

A delta compares two sealed aggregates. It reports record additions, changes, removals, review-decision changes, source-revision changes, and projects that are not valid in both inputs. A project that is unavailable on either side is not treated as having removed all its records.

## CI artifact binding and retention

Each topic repository's integrity workflow runs the snapshot command only after validation succeeds. It uploads one JSON snapshot with a deterministic name containing the GitHub repository ID and exact checked-out commit SHA. The workflow run is the artifact's transport envelope: its run ID and artifact ID are exposed by GitHub's Actions artifact API; the snapshot itself carries the repository, full commit SHA, schema version, raw-file digests, validation result, and self-digest.

The workflow retains artifacts for 90 days. A run/artifact API readback must confirm the artifact belongs to the expected repository and workflow run, is not expired, has the expected name, and contains a snapshot whose digest, project, repository, schema, and source commit verify. Re-run artifacts are separate run-bound objects even when they refer to the same source commit. The run ID is operational provenance and is deliberately excluded from the deterministic snapshot bytes.

Same-run readback uses the exact `artifact-id` and `artifact-digest` outputs from `actions/upload-artifact`. It calls the REST API's get-artifact-by-ID and download-artifact-by-ID endpoints; it does not enumerate artifacts or choose by name. `GITHUB_TOKEN` must have `actions: read`. HTTP 404 from either exact-ID metadata lookup or exact-ID ZIP download is polled for at most 30 seconds, at one-second intervals, and only for that ID. A 401/403, unexpected response, malformed metadata, or deadline expiry fails immediately or at the deadline. After the metadata binds artifact ID, name, workflow run ID, and source HEAD, the ZIP is downloaded from the API's 302 signed URL without forwarding the bearer token. The upload action's ZIP digest is verified before extraction; the archive must contain exactly `research-snapshot.json`; the snapshot seal and exact topic HEAD are then verified by the unchanged snapshot verifier. No failure in these checks is converted to a warning or retry of the workflow.

Workflow invocation (after the pinned Research Core checkout and upload step):

```yaml
permissions:
  actions: read
  contents: read

- name: Read back and verify the exact uploaded snapshot
  env:
    GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}
    TOPIC_SHA: ${{ github.event.pull_request.head.sha || github.sha }}
  run: |
    python3 -I core/tools/readback_artifact.py \
      --repository "$GITHUB_REPOSITORY" \
      --artifact-id "${{ steps.upload_snapshot.outputs.artifact-id }}" \
      --artifact-name "cir-research-snapshot-${{ github.repository_id }}-${{ github.event.pull_request.head.sha || github.sha }}" \
      --artifact-digest "${{ steps.upload_snapshot.outputs.artifact-digest }}" \
      --run-id "$GITHUB_RUN_ID" \
      --repository-id "$GITHUB_REPOSITORY_ID" \
      --head "$TOPIC_SHA" \
      --project-index core/research-index.json \
      --output "$RUNNER_TEMP/snapshot-readback/research-snapshot.json" \
      --timeout-seconds 30 \
      --poll-interval-seconds 1
```

The public REST contract provides get and download endpoints for an individual artifact ID. The readiness delay is an observed-workflow mitigation, not a claim about GitHub's internal consistency model or the root cause of earlier delayed visibility.

## Evidentiary limits

Synthetic fixtures are labelled as synthetic and test only the data contract. They are not live topic findings. A CI snapshot is an immutable record of the inputs observed by that run; it does not prove that the repository contents are scientifically valid, that an owner accepted them, or that different runs had identical external environments. External archives and longer-term preservation are outside P1.
