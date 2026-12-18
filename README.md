# CentralInfraResearch — research core

Shared infrastructure, not a sixth research project. Schema 0.1.0 is a starting point. The five research repositories vendor the same initial validator and schema; changes should be propagated via reviewed PRs.

- [CIR-01 — Test Evidence Validity](https://github.com/CentralInfraResearch/merkle-ci)
- [CIR-02 — Compositional Semantic Primitives](https://github.com/CentralInfraResearch/semantic-primitives)
- [CIR-03 — Provenance-Preserving Semantic State](https://github.com/CentralInfraResearch/semantic-state)
- [CIR-04 — Verifiable Semantic State Transitions](https://github.com/CentralInfraResearch/verifiable-state-transitions)
- [CIR-05 — Evidence-Gated Agentic Engineering](https://github.com/CentralInfraResearch/agentic-engineering)

See POLICY.md and mcp/contract.md. No live MCP endpoint or DOI automation is deployed by this bootstrap.


## Research CI P1

The deterministic offline snapshot, aggregation, and delta contract is documented in [RESEARCH_CI_P1.md](RESEARCH_CI_P1.md). The implementation and versioned schemas are under `tools/research_ci.py` and `schemas/research-*.schema.json`.
## Licensing

This repository has mixed, path-scoped licensing. The research manuscript and eligible original research materials are CC-BY-4.0; eligible original implementation code is Apache-2.0. Third-party and unresolved-rights files are excluded. See [LICENSE.md](LICENSE.md), [LICENSING.md](LICENSING.md), and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
