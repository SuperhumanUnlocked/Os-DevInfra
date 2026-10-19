# AP-2a migration ledger

Source root: D:\Gepetto_Os at 19172a1513cdffeab3973f8d16da9f5e0fe77887. Destination root: D:\Gepetto_DevInfra, foundation base 1f30d7a42107a8dae0296772ce2ce13893a09649. Copies only; product originals are unchanged. Runtime package is gepetto_devinfra, never Gepetto.*.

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

51 copied files: 20 engine modules; 26 test modules; two test-support modules; two fixtures; one stdlib devtools helper. New package markers, shared product-reference fixture, and import-contract probes are authored support files rather than copied product files.

## Quality files not copied

| Source under Gepetto/E3/quality/ | Owner / disposition |
|---|---|
| catalog_consumers.json | KEEP in OS permanently; AP-2b generator/parity, AP-3b explicit runtime reader. No product-data fallback added to runtime. |
| CATALOG_MAP.md | AP-2b: generated map/digest documentation. |
| FACT_SHEET.md | AP-2b: source engine documentation migration; root DevInfra FACT_SHEET is updated independently in AP-2a. |
| tests/catalog_map.py | AP-2b: renderer/generator. |
| tests/consumer_map.py | AP-2b: consumer-map generator. |
| tests/test_catalog_map.py | AP-2b: 24 baseline nodes. |
| tests/test_consumer_map.py | AP-2b: 31 baseline nodes. |

Ignored product bytecode/cache artifacts are not source-copy candidates.

## Partial-module deferrals

| Full source nodeid | Owner | Baseline nodes | Reason |
|---|---|---:|---|
| Gepetto/E3/quality/tests/test_quality_refinement.py::TestWorldsIsBoundedWhileTheDigestHolds::test_the_map_pins_the_digest_it_was_rendered_from | deferred → AP-2b | 1 | Tests rendered CATALOG_MAP digest. Other refinement/selection proofs are copied. |
| Gepetto/E3/quality/tests/test_node_test.py::test_development_wrapper_dispatch_real_node | deferred → AP-2c | 1 | PL/PM ruling for WO-2-A: controller/wrapper harness belongs to AP-2c only. Other independent node-provider tests are copied. |

## AP-0 baseline reconciliation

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
- Product committed consumer-map data is bound explicitly in the test fixture only. Runtime interfaces, catalog selector relocation, operational provider wiring and plugin loading remain later sub-AP work.
- Synthetic candidates, provider fixtures, pytest temporary trees and child outputs remain in ignored directories under Lane 9.
- Source/oracle path assertions that protect this engine now read the copied engine's module location. Product oracle sources remain explicit read-only product inputs.
- pytest-xdist is an additional dev-only runner dependency discovered by preserved real CLI tests invoking pytest -n; no runtime dependency was introduced.
