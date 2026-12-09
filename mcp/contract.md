# Proposed MCP research query contract (0.1.0)

This is a protocol design, not an implemented service.

- `pinned`: explicit repository commit, query schema and claim ID. Return resolved commit, evidence refs, response digest, verification status and archive URI if available. Refuse unavailable snapshots; never silently use HEAD.
- `latest`: resolve current accepted main commit and return exact commit and timestamp. Distinguish proposed/unreviewed records from supported findings; do not claim independent validation.
- `delta`: compare two immutable resolved commits; return additions, changes, removals and changed review status. Do not infer semantic equivalence from unchanged hashes outside declared dependencies.

Use deterministic serialization with explicitly versioned canonicalization; hash raw archived response bytes until a canonicalization contract is implemented. No secrets or private artifacts in public responses. Read-only research queries. Archive pinned responses independently of MCP availability.
