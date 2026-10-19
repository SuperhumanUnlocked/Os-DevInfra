# AP-2a / AP-2b migration ledger

Source root: D:\Gepetto_Os at 19172a1513cdffeab3973f8d16da9f5e0fe77887. Destination root: D:\Gepetto_DevInfra, foundation base 1f30d7a42107a8dae0296772ce2ce13893a09649; AP-2b starts from 3532ca480e1c9263a104e2820ea24688e945c0b7. Copies only; product originals are unchanged. Runtime package is gepetto_devinfra, never Gepetto.*.

| Source (relative to OS) | Destination (relative to DevInfra) |
|---|---|
| Gepetto/E3/quality/__init__.py | gepetto_devinfra/quality/__init__.py |
| Gepetto/E3/quality/catalog.py | gepetto_devinfra/quality/catalog.py |
| Gepetto/E3/quality/catalog_bootstrap.py | gepetto_devinfra/quality/catalog_bootstrap.py |
| Gepetto/E3/quality/catalog_capabilities.py | gepetto_devinfra/quality/catalog_capabilities.py |
| Gepetto/E3/quality/catalog_devinfra.py | gepetto_devinfra/quality/catalog_devinfra.py |
| Gepetto/E3/quality/catalog_m2.py | gepetto_devinfra/quality/catalog_m2.py |
| Gepetto/E3/quality/catalog_s1.py | gepetto_devinfra/quality/catalog_s1.py |
| Gepetto/E3/quality/catalog_scoped.py | gepetto_devinfra/quality/catalog_scoped.py |
| Gepetto/E3/quality/catalog_shared.py | gepetto_devinfra/quality/catalog_shared.py |
| Gepetto/E3/quality/contracts.py | gepetto_devinfra/quality/contracts.py |
| Gepetto/E3/quality/execution.py | gepetto_devinfra/quality/execution.py |
| Gepetto/E3/quality/gate_timing.py | gepetto_devinfra/quality/gate_timing.py |
| Gepetto/E3/quality/gepetto_node_trace.py | gepetto_devinfra/quality/gepetto_node_trace.py |
| Gepetto/E3/quality/identity.py | gepetto_devinfra/quality/identity.py |
| Gepetto/E3/quality/integration.py | gepetto_devinfra/quality/integration.py |
| Gepetto/E3/quality/member_coverage.py | gepetto_devinfra/quality/member_coverage.py |
| Gepetto/E3/quality/node_test.py | gepetto_devinfra/quality/node_test.py |
| Gepetto/E3/quality/planner.py | gepetto_devinfra/quality/planner.py |
| Gepetto/E3/quality/source.py | gepetto_devinfra/quality/source.py |
| Gepetto/E3/quality/tests/__init__.py | tests/quality/__init__.py |
| Gepetto/E3/quality/tests/conftest.py | tests/quality/conftest.py |
| Gepetto/E3/quality/tests/fixtures/bl147_ap2_ap3_dirty_set.txt | tests/quality/fixtures/bl147_ap2_ap3_dirty_set.txt |
| Gepetto/E3/quality/tests/fixtures/node_minimal.test.cjs | tests/quality/fixtures/node_minimal.test.cjs |
| Gepetto/E3/quality/tests/test_bootstrap_catalog.py | tests/quality/test_bootstrap_catalog.py |
| Gepetto/E3/quality/tests/test_capability_catalog.py | tests/quality/test_capability_catalog.py |
| Gepetto/E3/quality/tests/test_conftest_containment.py | tests/quality/test_conftest_containment.py |
| Gepetto/E3/quality/tests/test_consumer_containment.py | tests/quality/test_consumer_containment.py |
| Gepetto/E3/quality/tests/test_cross_domain_catalog.py | tests/quality/test_cross_domain_catalog.py |
| Gepetto/E3/quality/tests/test_dependency_worlds.py | tests/quality/test_dependency_worlds.py |
| Gepetto/E3/quality/tests/test_devinfra_catalog.py | tests/quality/test_devinfra_catalog.py |
| Gepetto/E3/quality/tests/test_domain_selection.py | tests/quality/test_domain_selection.py |
| Gepetto/E3/quality/tests/test_evidence_category.py | tests/quality/test_evidence_category.py |
| Gepetto/E3/quality/tests/test_evidence_proportionality.py | tests/quality/test_evidence_proportionality.py |
| Gepetto/E3/quality/tests/test_gate_timing.py | tests/quality/test_gate_timing.py |
| Gepetto/E3/quality/tests/test_m2_catalog.py | tests/quality/test_m2_catalog.py |
| Gepetto/E3/quality/tests/test_member_coverage.py | tests/quality/test_member_coverage.py |
| Gepetto/E3/quality/tests/test_node_test.py | tests/quality/test_node_test.py |
| Gepetto/E3/quality/tests/test_quality_contracts.py | tests/quality/test_quality_contracts.py |
| Gepetto/E3/quality/tests/test_quality_execution.py | tests/quality/test_quality_execution.py |
| Gepetto/E3/quality/tests/test_quality_integration.py | tests/quality/test_quality_integration.py |
| Gepetto/E3/quality/tests/test_quality_planner.py | tests/quality/test_quality_planner.py |
| Gepetto/E3/quality/tests/test_quality_refinement.py | tests/quality/test_quality_refinement.py |
| Gepetto/E3/quality/tests/test_reason_precedence.py | tests/quality/test_reason_precedence.py |
| Gepetto/E3/quality/tests/test_s1_catalog.py | tests/quality/test_s1_catalog.py |
| Gepetto/E3/quality/tests/test_snapshot_contract.py | tests/quality/test_snapshot_contract.py |
| Gepetto/E3/quality/tests/test_source_modes.py | tests/quality/test_source_modes.py |
| Gepetto/E3/quality/tests/test_state_bracket.py | tests/quality/test_state_bracket.py |
| Gepetto/E3/quality/tests/test_transient_roots.py | tests/quality/test_transient_roots.py |
| Gepetto/E3/quality/tests/test_ui_catalog.py | tests/quality/test_ui_catalog.py |
| Gepetto/E3/quality/worlds.py | gepetto_devinfra/quality/worlds.py |
| Gepetto/E3/devtools/dep_surface.py | gepetto_devinfra/devtools/dep_surface.py |

AP-2a input: 51 copied files, 20 engine modules; 26 test modules; two test-support modules; two fixtures; one stdlib devtools helper. New package markers, shared product-reference fixture, and import-contract probes are authored support files rather than copied product files.

## AP-2a exclusions — current dispositions below

| Source under Gepetto/E3/quality/ | Owner / disposition |
|---|---|
| catalog_consumers.json | KEEP in OS permanently. AP-2b generator/check and explicit planner reader implemented; no fallback copy. |
| CATALOG_MAP.md | Resolved in AP-2b; mapping below. |
| FACT_SHEET.md | Resolved in AP-2b; mapping below. |
| tests/catalog_map.py | Resolved in AP-2b; mapping below. |
| tests/consumer_map.py | Resolved in AP-2b; mapping below. |
| tests/test_catalog_map.py | Resolved in AP-2b; mapping below. |
| tests/test_consumer_map.py | Resolved in AP-2b; mapping below. |

Ignored product bytecode/cache artifacts are not source-copy candidates.

## Partial-module deferrals

| Full source nodeid | Owner | Baseline nodes | Reason |
|---|---|---:|---|
| Gepetto/E3/quality/tests/test_quality_refinement.py::TestWorldsIsBoundedWhileTheDigestHolds::test_the_map_pins_the_digest_it_was_rendered_from | resolved → AP-2b | 1 | Restored in the existing DevInfra refinement module; pins the rendered catalog digest. |
| Gepetto/E3/quality/tests/test_node_test.py::test_development_wrapper_dispatch_real_node | deferred → AP-2c | 1 | PL/PM ruling for WO-2-A: controller/wrapper harness belongs to AP-2c only. Other independent node-provider tests are copied. |

## AP-2a baseline reconciliation (historical input to AP-2b)

| Item | Nodes |
|---|---:|
| AP-0 quality baseline (28 test modules) | 1,573 |
| AP-2b full test modules deferred | -55 |
| AP-2b digest-rendering node deferred | -1 |
| AP-2c wrapper-harness node deferred | -1 |
| Copied quality suite (26 modules, two partial) | 1,516 |
| Existing foundation tests | +3 |
| New import-contract tests | +2 |
| Expected Lane-9 collection | 1,521 |

The canonical product-interpreter invocation separately executes the same side-by-side import test; it is not a sixth unique added test node.

## Adaptation boundaries

- Internal engine imports are rewritten to gepetto_devinfra.quality; test-support imports target tests.quality.
- The sole catalog helper is dep_surface.py: catalog_devinfra imports its dependency-contract metadata. It is stdlib-only; no provenance/controller/drill helper is copied here.
- Product paths/interpreter are supplied by the shared product_reference fixture/reference accessor and central pytest options, never inferred from this checkout's location.
- Product collection uses the explicit product interpreter, no pytest cache and no bytecode writes. Repeated identical collection requests share process-local observations of the immutable product reference.
- AP-2b replaces the test-only binding with explicit product-root planner/generator interfaces. Catalog execution-selector relocation, operational providers and plugin loading remain later sub-AP work.
- Synthetic candidates, provider fixtures, pytest temporary trees and child outputs remain in ignored directories under Lane 9.
- Source/oracle path assertions that protect this engine now read the copied engine's module location. Product oracle sources remain explicit read-only product inputs.
- pytest-xdist is an additional dev-only runner dependency discovered by preserved real CLI tests invoking pytest -n; no runtime dependency was introduced.

## AP-2b resolved copy ledger

Source paths below are relative to `D:\Gepetto_Os`; destinations to `D:\Gepetto_DevInfra`. Product originals remain untouched migration sources through AP-4. No file is shipped under a Gepetto namespace.

| Source | Destination | Protected property / adaptation |
|---|---|---|
| Gepetto/E3/quality/tests/consumer_map.py | gepetto_devinfra/quality/consumer_map.py | Product tracked AST graph, ownership and world metadata; explicit candidate/interpreter; byte-check default, --write opt-in. |
| Gepetto/E3/quality/tests/catalog_map.py | gepetto_devinfra/quality/catalog_map.py | Deterministic catalog rendering/splicing; explicit product CLI inputs; DevInfra document destination. |
| Gepetto/E3/quality/tests/test_consumer_map.py | tests/quality/test_consumer_map.py | 31 parity, closure, world reach and tests-only-delta nodes preserved; explicit root/interpreter. |
| Gepetto/E3/quality/tests/test_catalog_map.py | tests/quality/test_catalog_map.py | 24 parity, red-proof, documentation consumer/oracle nodes preserved; destination resolution and product interpreter subprocess for the not-yet-moved controller consumer. |
| Gepetto/E3/quality/CATALOG_MAP.md | docs/quality/CATALOG_MAP.md | Regenerated with DevInfra renderer/catalog; document path pins relocated. |
| Gepetto/E3/quality/FACT_SHEET.md | docs/quality/FACT_SHEET.md | Retained source behaviour content with current extraction/interface overlay; source line anchors explicitly historical. |

The digest node `Gepetto/E3/quality/tests/test_quality_refinement.py::TestWorldsIsBoundedWhileTheDigestHolds::test_the_map_pins_the_digest_it_was_rendered_from` is restored at `tests/quality/test_quality_refinement.py` (one node, existing copied file). The six rows above extend the AP-2a 51-copy ledger to 57 copied files (22 engine/generator modules, 28 test modules, two support modules, two fixtures, one helper and two documents). Package markers and new DevInfra-specific support/tests are additions, not product copies.

## Current count reconciliation and remaining owner

| Item | Nodes |
|---|---:|
| WO-2-A delivered Lane-9 baseline | 1,521 |
| Restored consumer-map tests | +31 |
| Restored catalog-map tests | +24 |
| Restored refinement digest node | +1 |
| New tests/test_product_map_interface.py boundary proofs | +15 |
| Expected AP-2b Lane-9 collection | 1,592 |
| Included quality source baseline nodes | 1,572 / 1,573 |
| AP-2c-only wrapper/harness node still deferred | 1 |

Only `catalog_consumers.json` is an uncopied quality source artifact (KEEP product). Only `Gepetto/E3/quality/tests/test_node_test.py::test_development_wrapper_dispatch_real_node` is a remaining omitted source node; owner AP-2c, never AP-3b. No AP-2b item remains deferred. Controller/devtools/drill/provider work stays with its declared later AP.

## AP-2b adaptation/equivalence boundary

- Every planner test call passes `product_root=reference().root` (or explicit synthetic consumers); consumer-addition helpers pass the same root. The autouse CONSUMER_MAP_PATH monkeypatch is removed. No engine fallback locates product data relative to the tool module.
- Registry document paths and their independent pins move to docs/quality; product execution selectors are retained until provider integration. Source product-inventory and historical replay tests project those two relocated document identities at the inspection boundary; historical fixture bytes remain intact.
- The controller fact-sheet consumer is still resolved under the explicit product interpreter; the moved catalog-map consumer is resolved in the DevInfra test module. Neither imports the product namespace into the DevInfra environment.
- Documentation source-tracking proof checks original product paths remain tracked and each relocated destination exists; DevInfra files are intentionally uncommitted until PL commits, so the oracle does not require an executor Git operation.
- Exact product registry payload is compared under the fixed map context and matches after normalizing only the documentation relocation. No family, member, boundary, provider, property, fallback, domain or selection algorithm change is introduced.
- Product JSON check uses raw bytes, not parsed equivalence or newline normalization. Generated output is 531,707 bytes, SHA-256 420843c0bacbe8677d660b0de2345abc92a1a2e51dae3c8839ae5185cf3b2fe6.

## Full-suite correction notes (AP-2b)

The first full suite exposed four boundary-adaptation failures; none required a product edit or weakening an assertion. The process proof's local `reference` loop variable shadows a same-named accessor, so its import is aliased `product_inputs`. The synthetic lock-delta repository now includes a committed copy of the explicit reference map before taking its base snapshot; the previous global fixture had incorrectly supplied product data even for that empty scratch candidate. `plan_integration` accepts/forwards `product_root`, and its existing CLI passes its already-explicit candidate root; this changes no controller wiring or authority. The UI source-consumer ledger keeps the old FACT_SHEET source path because that test inspects the unchanged product tree; runtime document pins remain relocated to DevInfra. The domain-delta T3 test now passes its explicit product root. All original node assertions remain.

The next full run found 19 failures from one missed accessor rename in the shared collection helper (`reference().python`); this was corrected to `product_inputs().python`. The entire catalog test module, not just the original shadowed method, is checked before terminal verification. No node or assertion is removed.
