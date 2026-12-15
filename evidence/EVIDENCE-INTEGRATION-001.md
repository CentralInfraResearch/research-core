# EVIDENCE-INTEGRATION-001 — cross-repository package

**State:** the five topic manuscript/evidence PRs are integrated on their main branches; post-merge snapshot acceptance is recorded below. All five topic claims remain proposed.

## Evidence packages (integrated)

| Topic | Merged PR | Accepted PR HEAD | Main merge SHA | Post-merge CI |
|---|---|---|---|---|
| CIR-01 | [merkle-ci #10](https://github.com/CentralInfraResearch/merkle-ci/pull/10) | `1e3bc5b649763ab95dfb34e7c41be6d86e1d56bd` | `6c02d54980b9608873eaceecbc6f0e134109ee37` | [49366304232 PASS](https://github.com/CentralInfraResearch/merkle-ci/actions/runs/49366304232) |
| CIR-02 | [semantic-primitives #8](https://github.com/CentralInfraResearch/semantic-primitives/pull/8) | `5ffbdde6e80b1c408197c085e5055eb1a6aa79a9` | `0de4b72c6363784fcb67c10691e8bb17820a8e91` | [49366683040 PASS](https://github.com/CentralInfraResearch/semantic-primitives/actions/runs/49366683040) |
| CIR-03 | [semantic-state #8](https://github.com/CentralInfraResearch/semantic-state/pull/8) | `50d6ac306572240dddc4ae6ff2b17fa44c602dbd` | `3ef79416b3ea3a641d1cfecba8f3684ed70a37d1` | [49366872217 PASS](https://github.com/CentralInfraResearch/semantic-state/actions/runs/49366872217) |
| CIR-04 | [verifiable-state-transitions #7](https://github.com/CentralInfraResearch/verifiable-state-transitions/pull/7) | `46c27111238aae2a92b559ede0d10d9570abf15e` | `435d6f9c0dad2146dce146639e57bacedcad1a03` | [49367033903 PASS](https://github.com/CentralInfraResearch/verifiable-state-transitions/actions/runs/49367033903) |
| CIR-05 | [agentic-engineering #10](https://github.com/CentralInfraResearch/agentic-engineering/pull/10) | `cda091892ba8e551c17b05bf926ddc42511d72e2` | `dce24a968f194b8cf1dff3ba00b26cc2226796e7` | [49367220607 PASS](https://github.com/CentralInfraResearch/agentic-engineering/actions/runs/49367220607) |

Each package added a schema-conforming evidence envelope and digest-bound dossier, updated the claim's evidence reference without changing status, revised both manuscript languages, and included a draft next-study protocol. Envelope digests cover dossier bytes only; they are not raw source-artifact digests. Unknown raw digests remain explicitly UNKNOWN.

## Existing schema assessment

The current evidence schema can represent the basic envelope (ID, description, artifact path and SHA-256, source repository/commit, kind), and the claim schema can carry evidence references. The current schemas do not type claim–evidence relations or structured scope, measurement unit, evidence family, original purpose, trust assumptions, or limitations. The topic dossiers therefore retain this interpretation alongside the existing record instead of changing the shared schema or claiming the flat reference itself proves support. A schema revision may be considered later, but it is not part of this package.

## 31-row / 24-node reconciliation

The historical report contains 31 evidence-matrix rows; its original graph listed 24 source nodes. These counts used different units and did leave source items without explicit graph nodes. The revised graph adds 11 pinned or explicitly partially pinned source nodes, for 35 nodes, and a crosswalk maps all 31 report rows to source IDs. Several rows bundle multiple files/runs; some source nodes occur in multiple rows. The number of graph nodes is not a count of independent studies. The previous report's 24-node graph has not been overwritten; this package carries the expanded, row-reconciled graph.

## RESEARCH-INFRA-REMEDIATION-001

### Shared snapshot builder
The pinned builder at the original Core revision derived record kinds with `kind[:-1]`; the directory name `evidence` therefore became the unsupported kind `evidenc`. Research Core PR #11 fixes this with an explicit directory-to-kind mapping, a reverse verifier mapping, shared status contracts, and rejection of unknown validated-index fields. The fix is at HEAD `9d24cf7cccf3e511d2c03898ed32008d59b44ad8`; CI [#49270515060](https://github.com/CentralInfraResearch/research-core/actions/runs/49270515060) passed 52 tests and 18/18 targeted mutations. The first run exposed a malformed test fixture missing the evidence artifact path; that fixture was corrected and the successful CI uses the corrected HEAD.

The topic workflows pin this exact proposed Core revision and run its tests in a dedicated virtual environment with the pinned `mcp==2.3.0` dependency. An initial direct install was invisible to Python isolated mode (`-I`) and correctly failed with `ModuleNotFoundError`; using the venv interpreter preserved isolated execution and the full test suite.

### CIR-05 readback and evidence digest
Two failures were distinct. Run [#49254174068](https://github.com/CentralInfraResearch/agentic-engineering/actions/runs/49254174068) on older HEAD `0b91e1a4f56dcc6ade866f6b887f8a1c0b76399f` uploaded artifact `16733798714`; the immediate same-run download reported zero artifacts, while a later Actions API query listed the same artifact under that run and HEAD. The root cause remains UNKNOWN. No retry or gate relaxation was added.

Run [#49255690866](https://github.com/CentralInfraResearch/agentic-engineering/actions/runs/49255690866) on HEAD `cc8e9f1edbaea9bdde2174926a79e92ff52225de` failed earlier at `CIR-05-E001: digest mismatch`; snapshot creation, upload and readback were skipped. The exact dossier blob bytes were hashed and the evidence envelope digest was corrected to `1db2bae2fd5583d03bd30d91cb528981a1ae0c194462116f0031703445768bc4`, without changing dossier contents. CIR-02 had the same envelope/artifact digest mismatch; its exact blob bytes were recomputed as `b2df516633902fb077025692e17fd9c3595382d1fceeca95be7417c7f4f04fb0` and recorded. Both topics now pass their unchanged digest validation.

### Post-merge snapshot acceptance

Each topic PR was merged from the exact owner-approved HEAD using a merge commit. The resulting main commit triggered the Research integrity workflow. For every run, the CI job checked out the exact main revision, built the deterministic snapshot, uploaded it, then read back the exact artifact and verified its snapshot seal. The Actions artifact API reports the ZIP digest separately from the snapshot seal digest.

| Topic | Accepted PR HEAD | Main merge SHA | Post-merge CI | Artifact ID | Artifact ZIP SHA-256 | Snapshot seal SHA-256 |
|---|---|---|---|---:|---|---|
| CIR-01 | `1e3bc5b649763ab95dfb34e7c41be6d86e1d56bd` | `6c02d54980b9608873eaceecbc6f0e134109ee37` | [49366304232 PASS](https://github.com/CentralInfraResearch/merkle-ci/actions/runs/49366304232) | `16797231603` | `a1dc173e8458ac5ef41681c1fdd5ae878eb468e28de468792a12801bd891d188` | `17e09017ef551526601a433f5178e330cb6c5a28faccf60f0d3d1bfea0aff01b` |
| CIR-02 | `5ffbdde6e80b1c408197c085e5055eb1a6aa79a9` | `0de4b72c6363784fcb67c10691e8bb17820a8e91` | [49366683040 PASS](https://github.com/CentralInfraResearch/semantic-primitives/actions/runs/49366683040) | `16797791466` | `f17584cdb14096bf2d11db55165e91f69b5fcdfa6131f3d5ff85e22ef0242bf1` | `b2e5a84c69a13563ea59a37fff92c6d316d37484834730d992e99f1a27742afb` |
| CIR-03 | `50d6ac306572240dddc4ae6ff2b17fa44c602dbd` | `3ef79416b3ea3a641d1cfecba8f3684ed70a37d1` | [49366872217 PASS](https://github.com/CentralInfraResearch/semantic-state/actions/runs/49366872217) | `16797032373` | `2d0040490d2f3574e8abbef5ace8fc8b13406d240e1384803f63d6121ffa9ffa` | `0d817634bd5af54a768311ba5e0ec4c712429cbbe6b3de23bcfaf140d714eea3` |
| CIR-04 | `46c27111238aae2a92b559ede0d10d9570abf15e` | `435d6f9c0dad2146dce146639e57bacedcad1a03` | [49367033903 PASS](https://github.com/CentralInfraResearch/verifiable-state-transitions/actions/runs/49367033903) | `16798797177` | `cd917a03b54dc57825acd32ac697548b916531e57952bd65df20edd2943c0065` | `ac6ccfaf1831f6b598c73049895ea503bf6e885ccf2c885f81ab316bb82fa88a` |
| CIR-05 | `cda091892ba8e551c17b05bf926ddc42511d72e2` | `dce24a968f194b8cf1dff3ba00b26cc2226796e7` | [49367220607 PASS](https://github.com/CentralInfraResearch/agentic-engineering/actions/runs/49367220607) | `16797873357` | `5043a9ec7901bf7d7d6955ac74079705f145c6ec704ff3bc513d5efe85bc17a7` | `1957dc2f741086f0e5b22d4cdd7cf3cb87adab2d73e510adabfdfe95bc8c2f84` |

The CI logs contain a `PASS artifact readback` record for all five exact merge commits. The artifact ZIP digest and snapshot seal digest identify different objects and must not be conflated.

The live CentralInfraResearch MCP `latest` query was not available to this integration session; its state is therefore **UNVERIFIED**. The five topic CI readbacks are verified independently of that service.
The previous malformed intermediate cross-summary commit is not present in the current branch tree: the corrected file was rebuilt from the prior full content, and this update replaces only the five topic rows and blocker section. The 35 evidence records and 31 crosswalk rows remain in the existing graph; no graph node or scientific claim was changed in this remediation.

## Research boundaries

- Historical observations remain retrospective; no claim was preregistered retroactively.
- No experiment, remeasurement, Click run, claim promotion, implementation change, P3 work, or Factory activation occurred.
- CIR-05's existing 84-root index supports a bounded descriptive account only. The causal/efficiency claim still needs prospective matched work; provider token state remains UNKNOWN.
- The minimum future studies in the five topic protocol drafts are not approved or executed; sample sizes and thresholds remain unfrozen.
- Historical source-artifact digests were not recomputed in this package. Immutable Git commits pin sources; missing raw SHA-256 values are UNKNOWN.

## Evidence de-duplication

- CIR-01 paired JSON files overlap on the same 113 commit pairs; the corrected and legacy mutation sets are not fully paired.
- CIR-02 PR corrections, corpus findings and seeded defects are separate evidence roles but not independent semantic denominators.
- CIR-03 two mutation runs use one 355-mutant population; 28 non-viable mutants are not part of the 327 viable denominator.
- CIR-04 CI log, artifact, checksum list and baseline files belong to one acceptance family; separate verifier processes do not create independent implementations.
- CIR-05 retries, child follow-ups and attempts remain grouped under root job families; 84 roots are a dated index, not the lifetime task population.

The linked graph contains the 31-row crosswalk and 35 source records. The five topic PRs contain the detailed dossiers and bilingual manuscript updates. This package is a scientific integration proposal, not scientific acceptance.


## CIR-LITERATURE-REVIEW-001 — latest topic main snapshots

This section records the later literature-review integration and supplements the earlier evidence-integration baseline above. It does not replace that historical record. Each post-merge workflow checked out the listed exact main commit, built and uploaded its snapshot, and completed the integrity workflow successfully. Artifact ZIP digests come from the GitHub Actions artifact API; snapshot seal digests come from the downloaded `research-snapshot.json`. These are different objects.

| Topic | Approved PR HEAD | Main merge SHA / snapshot source commit | Post-merge CI | Artifact ID | Artifact ZIP SHA-256 | Snapshot seal SHA-256 |
|---|---|---|---|---:|---|---|
| CIR-01 | `ed5004634a9625c9a942a1ff0b5e800170cd7cac` | `4cc2a1c2a5c6cb48a2e4d4552a4c107bcdf8b881` | [49392203011 PASS](https://github.com/CentralInfraResearch/merkle-ci/actions/runs/49392203011) | `16809876957` | `93cbf3b1ad4b42e827d194cc4c92d7694a32f4970eeaa077b1d484ff43752c4f` | `1e8b198893d129354d4cae8604093225684b4cc2c8fc35c39efadb7e8ad93a53` |
| CIR-02 | `e28918b2a457991cf432f4b3e1ece1b39f9a4dbd` | `22b60ae7d0f50669191b52e49cc38a1c404aeae0` | [49392494052 PASS](https://github.com/CentralInfraResearch/semantic-primitives/actions/runs/49392494052) | `16807559578` | `35479cddc70b23aed335e6fedd47a335fddaf1040a329a4d001d84d45c02beb0` | `fd9da024022ad1730a55a270935434d200b9329512e7c2edd4285b4dbe979062` |
| CIR-03 | `b47dc7bffa849b157f8f3eeec44458b27d7176fb` | `3e2e05309a8d745d4977f725710ca2a5a643a181` | [49392733627 PASS](https://github.com/CentralInfraResearch/semantic-state/actions/runs/49392733627) | `16809522702` | `6e54aebeaad4fcb701d6ffb9703b1a5b2cd96eb80295f4842d9a92a6c68accb5` | `29247158dd69cc0181f59c538dd6b39ca583bebd5a8c7f2b5f5787c029e4e5b0` |
| CIR-04 | `72c2abc134f00f78b3e2fe3ccf45400f4d9e5b7d` | `cd66d62880cd1b399e686afe2507c0c6ede4430e` | [49392752953 PASS](https://github.com/CentralInfraResearch/verifiable-state-transitions/actions/runs/49392752953) | `16808739825` | `015bd58e1502c574a6ed5f1d8fdbed1e45c2719034c6a198f1b3efffa65f9194` | `233293d2c1c6e5c7b4bd39f2cc6b4084e6c7c7648d600683cde8dbe2bd18400e` |
| CIR-05 | `8fef99b3e00388be2219483f3a9b81bf433b58fd` | `196988a5ddae0957a75e5171ea485e2253913376` | [49392773388 PASS](https://github.com/CentralInfraResearch/agentic-engineering/actions/runs/49392773388) | `16808719721` | `bfee59a292b7b04ee12457cd48aeddd69508fba464f743307433ecba899c0d41` | `f3f72c92c4e34dd01510def3cd5eccc562824b4c3357470e8dda6f7d8eca574c` |

The five downloaded snapshot JSONs all name the corresponding main merge SHA as `source_commit`, report validation `PASS` with scope `structural_and_local_integrity_only`, contain one claim and one evidence record, retain claim status `proposed`, and resolve the claim's evidence reference. The contents were parsed and checked against the exact topic and commit; this is not scientific validation of the records or claims.

The live Research MCP `latest` query was not invoked or available through the connected tools in this session. Its status remains **UNVERIFIED**. The project catalog is unchanged; the service implementation dynamically resolves current main snapshots, but that source inspection does not substitute for an end-to-end live MCP query.
