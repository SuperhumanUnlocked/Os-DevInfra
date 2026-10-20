# AP-2a / AP-2b / AP-2c / AP-2d migration ledger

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

## AP-2a exclusions â€” current dispositions below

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
| Gepetto/E3/quality/tests/test_quality_refinement.py::TestWorldsIsBoundedWhileTheDigestHolds::test_the_map_pins_the_digest_it_was_rendered_from | resolved â†’ AP-2b | 1 | Restored in the existing DevInfra refinement module; pins the rendered catalog digest. |
| Gepetto/E3/quality/tests/test_node_test.py::test_development_wrapper_dispatch_real_node | resolved â†’ AP-2c | 1 | Restored with the copied wrapper harness; deliberate catalog mutation uses a separate disposable tool fixture outside the synthetic product. |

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

## AP-2b delivered count reconciliation (historical)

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

At AP-2b delivery, catalog_consumers.json stayed product-owned and one wrapper-dispatch node remained AP-2c-owned. AP-2c below restores that node. No AP-2b item remains deferred; real-provider integration remains AP-3b.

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

## AP-2c copy / split ledger

Development input: master a1f66a9b9943409967ca9e4be6cd1aa1e980b887. Product reference remains 19172a1513cdffeab3973f8d16da9f5e0fe77887. Product originals are unchanged migration sources until AP-4. Paths are relative to their explicit repository roots. Forty-two source files are represented below; no file in this WO's MOVE set is omitted.

| Product source | DevInfra destination | Disposition |
|---|---|---|
| tools/dev-lanes.core.ps1 | tools/dev-lanes.core.ps1 | MOVE |
| tools/dev-lanes.integrate.ps1 | tools/dev-lanes.integrate.ps1 | MOVE |
| tools/dev-lanes.lifecycle.ps1 | tools/dev-lanes.lifecycle.ps1 | MOVE |
| tools/dev-lanes.preflight.ps1 | tools/dev-lanes.preflight.ps1 | MOVE |
| tools/dev-lanes.ps1 | tools/dev-lanes.ps1 | MOVE |
| tools/dev-lanes.recover.ps1 | tools/dev-lanes.recover.ps1 | MOVE |
| tools/dev-lanes.selfcheck.ps1 | tools/dev-lanes.selfcheck.ps1 | MOVE |
| tools/dev-lanes.status.ps1 | tools/dev-lanes.status.ps1 | MOVE |
| tools/lane-exec.ps1 | tools/lane-exec.ps1 | MOVE |
| tools/dev-lanes.FACT_SHEET.md | tools/dev-lanes.FACT_SHEET.md | MOVE |
| Gepetto/E3/devtools/provenance.py | gepetto_devinfra/devtools/provenance.py | MOVE |
| Gepetto/E3/devtools/env_guard.py | gepetto_devinfra/devtools/env_guard.py | MOVE |
| Gepetto/E3/devtools/tests/test_dev_lanes_dependency.py | tests/devtools/test_dev_lanes_dependency.py | MOVE |
| Gepetto/E3/devtools/tests/test_dev_lanes_fact_sheet.py | tests/devtools/test_dev_lanes_fact_sheet.py | MOVE |
| Gepetto/E3/devtools/tests/test_dev_lanes_forbidden.py | tests/devtools/test_dev_lanes_forbidden.py | MOVE |
| Gepetto/E3/devtools/tests/test_dev_lanes_gate.py | tests/devtools/test_dev_lanes_gate.py | MOVE |
| Gepetto/E3/devtools/tests/test_dev_lanes_hooks.py | tests/devtools/test_dev_lanes_hooks.py | MOVE |
| Gepetto/E3/devtools/tests/test_dev_lanes_mutation.py | tests/devtools/test_dev_lanes_mutation.py | MOVE |
| Gepetto/E3/devtools/tests/test_dev_lanes_state.py | tests/devtools/test_dev_lanes_state.py | MOVE |
| Gepetto/E3/devtools/tests/dev_lanes_harness.py | tests/devtools/dev_lanes_harness.py | MOVE |
| Gepetto/E3/devtools/tests/test_lane_exec.py | tests/devtools/test_lane_exec.py | MOVE |
| Gepetto/E3/devtools/tests/test_env_guard.py | tests/devtools/test_env_guard.py | MOVE |
| Gepetto/E3/devtools/tests/test_provenance.py | tests/devtools/test_provenance.py | MOVE |
| Gepetto/E3/devtools/tests/test_mirror_parity.py | tests/devtools/test_mirror_parity.py | MOVE |
| Gepetto/E3/devtools/tests/test_ownership_ratchet.py | tests/devtools/test_ownership_ratchet.py | MOVE |
| Gepetto/E3/devtools/tests/__init__.py | tests/devtools/__init__.py | SPLIT |
| Gepetto/E3/devtools/tests/conftest.py | tests/devtools/conftest.py | SPLIT |
| Gepetto/E3/devtools/tests/test_dep_surface.py | tests/devtools/test_dep_surface.py | SPLIT |
| Gepetto/E3/tests/__init__.py | tests/drills/__init__.py | MOVE |
| Gepetto/E3/tests/conftest.py | tests/drills/conftest.py | MOVE |
| Gepetto/E3/tests/drill_harness.py | tests/drills/drill_harness.py | MOVE |
| Gepetto/E3/tests/test_assign_sync_drills.py | tests/drills/test_assign_sync_drills.py | MOVE |
| Gepetto/E3/tests/test_control_state_drills.py | tests/drills/test_control_state_drills.py | MOVE |
| Gepetto/E3/tests/test_dependency_drills.py | tests/drills/test_dependency_drills.py | MOVE |
| Gepetto/E3/tests/test_drill_harness.py | tests/drills/test_drill_harness.py | MOVE |
| Gepetto/E3/tests/test_hook_drills.py | tests/drills/test_hook_drills.py | MOVE |
| Gepetto/E3/tests/test_lifecycle_drills.py | tests/drills/test_lifecycle_drills.py | MOVE |
| Gepetto/E3/tests/test_park_drills.py | tests/drills/test_park_drills.py | MOVE |
| Gepetto/E3/tests/test_retire_recover_drills.py | tests/drills/test_retire_recover_drills.py | MOVE |
| Gepetto/E3/tests/test_selfcheck_drills.py | tests/drills/test_selfcheck_drills.py | MOVE |
| Gepetto/E3/tests/test_t3_orchestration_drills.py | tests/drills/test_t3_orchestration_drills.py | MOVE |
| Gepetto/E3/tests/test_write_boundary.py | tests/drills/test_write_boundary.py | MOVE |

Partial file restored: `Gepetto/E3/quality/tests/test_node_test.py::test_development_wrapper_dispatch_real_node` -> `tests/quality/test_node_test.py::test_development_wrapper_dispatch_real_node` (one node). No AP-2c source node remains deferred.

New support: `tests/process_support.py` (explicit synthetic product/tool roots, live hook-byte fixture and fixture interpreters) and `tests/test_controller_separation.py` (eleven focused boundary proofs). These are authored files, not copied product files.

### SPLIT ownership and later owners

| Source / surface | Copied DevInfra property | Kept / later owner |
|---|---|---|
| devtools/tests/__init__.py | DevInfra test-package marker | Product package marker remains for product-owned tests. |
| devtools/tests/conftest.py | Controller matrix fixtures, process marker, shared temp isolation | Product conftest remains product-owned for its remaining suite; no product edit. |
| devtools/tests/test_dep_surface.py | TestClassify/TestScan/TestChangedFiles/TestRender (29 nodes), plus classify assertion of TestWorldLockParity::test_the_mx_edge_survives_the_guard_exemption (new DevInfra node) | Five whole product parity nodes plus the shared MX node's parity assertion/functions/imports stay product-owned. DevInfra imports no packaging/world-parity support from this split. |
| tools/fetch_dev_binaries.py, tools/bin/manifest.toml, devtools/tests/test_fetch_dev_binaries.py (19 nodes) | None; not AP-2c extraction work | AP-2d. Pinned shell lookup in harnesses uses the explicit read-only product reference until AP-2d. |
| Real provider context / trace loading | No real-provider implementation change | AP-3b; per-world canonical interpreters, wrong root/world refusals and trace integration remain there. Fixture interpreter facades are self-test inputs only. |
| Product tools wrappers / hooks | No source edit | AP-3/AP-4. AP-3c keeps run-state atomicity, real hook/pre-push fingerprint/MERGE_HEAD and recovery route semantics. |

### Exact node reconciliation

| Group | Nodes |
|---|---:|
| WO-2-B delivered baseline | 1,592 |
| Controller matrix (98) + wrapper matrix (76) | +174 |
| Provenance (18), env_guard (19), mirror parity (8), ownership ratchet (4) | +49 |
| Drills | +265 |
| Write boundary | +3 |
| Dependency-surface four classes | +29 |
| Restored quality wrapper-dispatch node | +1 |
| Split MX classify assertion | +1 |
| New separation/adapter proofs | +11 |
| Current expected Lane-9 collection | 2,125 |

The supplied AP-0 groups total 540 (174+68+265+3+29+1). The 68 helper group includes 19 fetch-binaries nodes held for AP-2d: 68-19=49. The newly separated MX classify assertion adds one node. Thus this WO migrates/restores 540-19+1=522 nodes; eleven new boundary tests yield 1,592+522+11=2,125. Source collection was verified read-only under the canonical product interpreter; test_fetch_dev_binaries.py collects exactly 19 nodes. No deletion/skip weakens the stated source properties.

### Controller / harness contracts and PM rulings

- Controller siblings and executable path resolve from their own tools location; product Git/state operations always use explicit -RepoRoot. -CanonicalPython is explicit with no primary/local/DevInfra-venv fallback. Canonical Python children run in the product cwd and restore caller cwd/environment afterwards.
- PL/PM ruling 1: PYTHONPATH is product root first, then DevInfra root. Existing five product provenance checks remain intact; the minimal adapter also requires the declared DevInfra root in the second slot and verifies gepetto_devinfra.__file__ beneath it. Four new red/green cases cover correct order, reversed order, missing root and foreign tool origin. Broader real-provider context stays AP-3b.
- PL/PM ruling 2: only continuation text changes: absolute controller + explicit product root + canonical Python. The recovery matrix and all bound fields/phase/abort rules remain unchanged, including refuse-after-merge. A focused comparison executes original and moved route functions over all 19 declared phases, five kinds and two entry forms (190 combinations), checks every non-command field equal, and normalizes only the approved command-binding differences. No run-state/plan/receipt field or schema changes.
- PL/PM ruling 3: every temporary pre-push hook is built from current product bytes. Exactly one `Gepetto.E3.quality.integration` token must exist before substituting `gepetto_devinfra.quality.integration`; 0 or >1 fails loudly before any destination write. All other bytes/checks and fingerprint logic are identical. AP-3c removal item: delete this fixture substitution and its exact-occurrence tripwire when the real hook changes. The product hook remains untouched.
- Old mirror lists now declare the external DevInfra import closure, not files copied into a product. The eight parity/closure/non-vacuity proofs check the new layout. Candidates contain product namespace markers and actual provenance oracle fixtures/generated oracle stubs; no engine/helper implementation is embedded. Test-only mutation of the node dispatch catalog uses a separate disposable tool fixture under pytest tmp.
- Synthetic candidates get their own pytest.ini to preserve candidate-relative trace node IDs. Fixture-created canonical/world interpreter facades live under the synthetic product and share only the installed self-test libraries via a local .pth; no real product/provider environment is provisioned or qualified. Real provider resolution code is unchanged.
- Wrapper -BasetempRoot is an explicit test-containment input. Its operational default remains D:\Temp; gate/lane/privilege leaf names, collision checks, cleanup and result blocks retain their protected properties. All wrapper self-tests pass a root inside DevInfra. -RepoRoot aliases the wrapper's retained -LaneRoot parameter.
- Dependency preflight delegates through Invoke-CanonicalPython so it gets the same explicit import/cwd binding and timeout. The exhaustive external-call proof now pins two direct bounded starters (Invoke-Git / Invoke-CanonicalPython) and separately requires Invoke-DepSurface to delegate to the latter; no unbounded native path is allowed.
- Mandatory WO-2-C cleanup removes own scratch/diagnostic files, including prior ignored evidence snapshots. Final evidence is recorded in the lane mailbox; no retained XML, log, receipt, screenshot or diagnostic evidence files are part of this delivery.


## AP-2d binary-channel completion

Baseline: master b41464d6fc57246a799a0b4bb8768c35e208f4b0; product migration source remains
19172a1513cdffeab3973f8d16da9f5e0fe77887. Copies only; no product edit.

| Source | Destination | Disposition |
|---|---|---|
| tools/fetch_dev_binaries.py | tools/fetch_dev_binaries.py | Copied; own-file BIN unchanged in shape, verified resolve_binary API added; normal local mismatch now refuses without repair as documented. |
| tools/bin/manifest.toml | tools/bin/manifest.toml | Identical TOML data; LF normalization only. Five entries and every pin/name/version/member path unchanged. |
| Gepetto/E3/devtools/tests/test_fetch_dev_binaries.py | tests/devtools/test_fetch_dev_binaries.py | Nineteen original offline nodes retained; test repo anchor changes parents[4] to parents[2]. Thirteen added boundary proofs; HTTP(S) blocked by module fixture. |

AP-2c interim pinned-shell link is resolved: tests/devtools/dev_lanes_harness.py loads
the fetcher by absolute TOOL_ROOT path and resolves only the verified DevInfra bundle.
All members, including runtime DLLs and non-executable etc/fstab, remain required.
Ambient PATH/git-adjacent fallbacks are removed: missing or corrupted pins raise rather
than producing a skipped/green hook test. Shell environment prepends the verified usr/bin.
Controller and lane-exec have no direct binary lookup; no PS1 change or provider change.
Product logical catalog paths are retained; no catalog digest/selection semantic change.

Binary setup for this WO used the existing product cache read-only: each source entry was
verified against the unchanged copied manifest before copying its thirteen payloads into
DevInfra, and every destination was verified again. No network provisioning or test-network
access. Installed assets remain ignored local environment files, not source or evidence.

| Collection reconciliation | Nodes |
|---|---:|
| WO-2-C baseline | 2,125 |
| Original fetcher nodes | +19 |
| Added resolver: complete/missing/entry/runtime bundle | +4 |
| Added uncovered entry point; absent/ambiguous identity | +1 / +2 |
| Added no-repair mismatch; cwd-independent install root | +1 / +1 |
| Added harness: valid/missing/entry/runtime, no ambient fallback | +4 |
| Current expected collection | **2,157** |

Focused end-of-WO T0: locked sync; test_fetch_dev_binaries.py (32), all seven
shared-harness controller modules (98: dependency 4, fact_sheet 7, forbidden 1,
gate 11, hooks 2, mutation 7, state 66), import contract (2): **132 nodes**.
Only collection covers the whole tree; no full-suite execution in this WO.
No AP-2d MOVE file remains. AP-2 is complete in DevInfra, not wired to product;
real provider/world/trace interfaces remain AP-3b, hook/state interfaces AP-3c,
and final product integration/full suite AP-4a. The AP-3c temporary-hook substitution
removal item from AP-2c remains unchanged.


## AP-3b provider interfaces (no additional MOVE files)

Baseline: DevInfra master f65efbb22ea23ed7cf7566b934fe6e36f7a791ef; read-only product
cbfa5804ba6f711fd31dff32e6e02cf8a096b027. No product changes or frozen schema changes.

| Site | Resolution |
|---|---|
| member_coverage.provider_pythonpath: quality-dir-first import shortcut | Product root first, self-resolved tool root second; no bare plugin directory injection. |
| gepetto_node_trace.PLUGIN_MODULE / provider trace argv | Fully qualified gepetto_devinfra.quality.gepetto_node_trace; explicit -p required by real launch. |
| execution.build_provider_invocation pytest root discovery | Explicit candidate --rootdir binds candidate-relative IDs in the invocation argv/identity. |
| execution.provider_launch / integration shared launch call | Explicit canonical input reaches run_product_pytest; context product root checked; strict runtime product-world binding, no tool-venv fallback. Injected unit runners remain synthetic transports. |
| worlds.world_interpreter / measure_world_identity projection | Pure catalog derivation/version measurement remains based on supplied canonical input, preserving catalog semantics. Before any real run resolve_product_world validates explicit candidate project/lock and canonical product anchor; central-anchor lock mismatch refuses. No tool-location/primary guessing. |
| provenance product-only/minimal tool adapter | New provider check verifies exact package roots, namespace module origins, selected executable/prefix, Python 3.14 and lock hash. Absolute-file preflight rejects a counterfeit tool namespace before plugin import. Startup/finish guards retain immutable bindings. |
| inherited worker/provider environment | Existing xdist scrub retained; nested plain environments also discard prior provider bindings. |

PL/PM ruling: no device provider context, no device-specific resolution and no
catalog/digest/selection change. Device selectors remain root pytest; PM files F171-05
as a separate BL candidate. Cross/node routing is unchanged. No plan/receipt/run-state
field or schema changed; only invocation argv gains explicit rootdir/plugin identity.

Changed runtime: worlds.py, execution.py, integration.py, member_coverage.py,
gepetto_node_trace.py, devtools/provenance.py. Integration test fixture now has explicit
synthetic product markers, locks and fixture interpreters; it still exercises the real
CLI/receipt assembly/independent validation, without a tool venv posing as product Python.
Product reference is never written. tests/provider_smoke.py exercises the same real launch
boundary under canonical product Python without building a plan.

Added tests/quality/test_product_provider_roots.py: 26 nodes (binding, missing/malformed/
escaped worlds, central-lock parity, child provenance, nested environment, mandatory
interpreter/plugin, foreign package preflight, immutable child guard). Existing nodes
unchanged in count: **2,157 + 26 = 2,183**. Focused T0 modules are listed in FACT_SHEET:
execution, worlds, member coverage/trace, integration, provenance, provider roots and
import contract, expected **265 nodes**, plus one read-only product provider smoke.
No full-suite execution, product gate or acceptance plan. Scratch/evidence removed before
mailbox delivery. AP-3c hook/state/removal items and AP-4 product wiring remain unchanged.

## AP-3c external hook/state interface

| Surface | Disposition / protected property |
|---|---|
| Product .githooks/pre-push | KEEP product; external fingerprint module, single common-local discovery resolver, exact namespace/module origins; original fingerprint algorithm and master verdict checks unchanged. |
| Product .githooks/prepare-commit-msg | KEEP product; common-dir VERIFIED state, per-worktree MERGE_HEAD; no tool dependency/key requirement. |
| Product .githooks/FACT_SHEET.md | Product-owned hook interface and discovery/activation/run-binding responsibilities. |
| tests/process_support.py | Current product hook bytes copied unchanged; temporary substitution and occurrence tripwire removed. |
| tests/test_controller_separation.py | Two byte-identity cases replace three substitution/tripwire cases (delta -1); dual-root, recovery matrix and wrapper properties retained. |
| tests/devtools/dev_lanes_harness.py; tests/drills/drill_harness.py | Discovery configured in synthetic common local config only; no live config changes. |
| tests/devtools/test_external_hooks.py | Nineteen new isolated cases: regular/linked merge state, absent key, discovery config-source/origin failures, lane bypass and linked controller/hooks/archive lifecycle. |
| tools/dev-lanes.{core,integrate,recover}.ps1 | No edits: atomic state, schema, archive ordering and refuse-after-merge restrictions retained. Route matrix still compared to migration source. |

WO-2-C temporary-hook substitution/removal item is RESOLVED. Earlier rows describe extraction evidence only. Discovery locates the tool; PL activation chooses a tested revision; AP-4a binds immutable executable revision to a run. No activation or run-binding schema is introduced here.
Collection delta: 2,183 - 3 prior substitution proofs + 2 byte-copy proofs + 19 new hook proofs = 2,201 nodes.

Focused final DevInfra T0: locked sync PASS; nine modules / 208 nodes PASS in 397.88s (four isolated workers). Whole-tree collection only: 2,201. Product EOL T0 PASS through unchanged committed tools/lane-exec.ps1 (six source-defined nodes; wrapper RESULT=PASS, EXIT_CODE=0, run:77842938f5ef456b9fd1f65cc7651caa, 1.51s). PL/PM explicitly authorized the established D:\Temp\pytest-scoped-lane-1 mechanism; no modified wrapper was executed. Passed DevInfra tests were not repeated. All WO acceptance complete.

## AP-3d evidence domains and relocation pins

Baseline: master 732fbadbe5a322e633161bfef5120b53007b8fde; product 45230b633854657d18d604ed840a33ed0386fe77. Catalog map-context digest a18f8ced77c00f58f71a6f9d91ede7d55a356d4846fa27766b075f38f7183923; 111 families / 14 owner boundaries. No product source edit.

| Anchor/pin | Current resolution / action | Deletion-coupled owner |
|---|---|---|
| Product Gepetto/Epoptis/dependency_reporting/dependency_manifest.yaml:359â€“361 | Only executable declaration anchor to a MOVE file: tools/lane-exec.ps1, text `$PwshMajor -lt`. Current product source:768 and extracted tool source:769 both contain exactly the same floor. Resolves today; unchanged. | AP-4 wrapper cutover must retain a valid authoritative source/anchor; external-root declaration support is not added here. |
| Same manifest:78,326,370,394 | Prose references to the product wrapper/controller. Originals still exist; no executable resolution is performed for these notes. | AP-4 update to final wrapper/controller ownership. |
| Same manifest:683,724,766 | Prose references to Gepetto/E3/devtools/dep_surface.py as world declaration authority; no anchor. | AP-4 qualify extracted tool authority at deletion; no product manifest mutation here. |
| Same manifest:765 | Product-retained TestWorldLockParity oracle; not relocated. | KEEP; no change. |
| Product Gepetto/E3/devtools/ownership_inventory.json:13 | Enforcement-note reference to moved test_ownership_ratchet.py. Inventory stays product-owned; note still resolves while original exists. | AP-4 update note to tool-qualified oracle when original is deleted; outside this WO product fence. |
| Tool tests/quality/__init__.py:15,43 | CATALOG_OWNERS and OWNER_BOUNDARY_SHAPE semantic pins, including E3 (42, False). No physical path or category inference. | KEEP unchanged; category does not change semantic ownership. |
| Tool catalog_devinfra.py:223,227â€“259 | Three relocated document paths and logical document-oracle declarations. Document paths already point at new layout. | Physical lookup now fixed below; logical registry selectors retained under the no-member-change rule. |
| Tool tests/quality/test_catalog_map.py:149â€“174 | Both document consumers imported from actual tool namespaces; CATALOG_MAP/_SHEET must resolve to tool documents. Product-original importer dependency removed. | Fixed now. |
| Same test:179â€“195 | Independent document/family/logical oracle pins. Catalog trigger/member identity preserved. | AP-4 physical member binding, not a category edit. |
| Same test:197â€“217 | Tracked-document checks now use the owning tool/product repository directly. Two old product-document aliases removed; controller fact sheet also checked in tool root. | Fixed now. |
| Tool tests/quality/test_quality_refinement.py:53â€“79,157â€“166 | Frozen logical source classification and product tracked-quality inventory still include MOVE originals. | AP-4 deletion must replace physical inventory source without altering its protected classification property. |
| Tool planner.py:344â€“349 | QUALITY_ROOT/QUALITY_TESTS_ROOT and DIGEST_PIN_ORACLE retain logical product selector identities. | AP-4 final physical evidence routing; unchanged here. |
| Tool tests/quality/test_quality_refinement.py:284â€“286 | Digest pin reads actual tool CATALOG_MAP. | Re-render after category ruling; no hard-coded digest replacement. |

Detector: exact release oracle protected-subject declarations override neighboring gate-test location; Epoptis reporter entry is product-owned; seven new property/prefix/true-DevInfra regression cases. No ID-prefix classification. PM approved exactly three PRODUCT categories and their mandatory NOT_ASSESSED scopes, with pairing guard unchanged; PM defined existing category-driven T3 omission effects as intended proportionality, not trigger/member-routing changes.

Full registry diff: dev.release_tooling category devinfra -> product, scope repo_wide -> not_assessed; epoptis.dependency_reporting and epoptis.real_observation_contract category devinfra -> product, scope bounded -> not_assessed. No other field changes across 111 families, 14 owner boundaries and all provider contexts. New map-context digest sha256:6ee888b20e9e89ec5eea30912d88f47af042831dfc6e83492a28372119df1c42. The omission-eligible supplement set remains exactly 23 families. Changed reach cases and policy semantics are documented in FACT_SHEET.md.

The first focused T0 exposed the third family mismatch and two stale class/marker collection pins after the product AP-3a split. PM explicitly approved the third correction. tests/quality/test_devinfra_catalog.py now measures the four moved dep_surface classes under the tool interpreter and aliases only their node prefixes to the unchanged logical catalog selector; product parity nodes remain product-collected. Collection errors fail closed. No catalog member or marker declaration changed.

| Additional relocation proof pin | Resolution |
|---|---|
| tests/quality/test_devinfra_catalog.py:842â€“883 | Four classes split in AP-3a are collected from tests/devtools/test_dep_surface.py under the tool interpreter and projected to unchanged logical selectors. Root collection excludes the declared Assessment world exactly as the runtime root provider does; collection errors fail closed with bounded diagnostics. |

Final acceptance: uv sync --locked PASS; six focused modules / 333 nodes PASS in 73.64s. Collection total 2,208 (+7 regression nodes vs 2,201). No further declared-property/category contradiction across all 111 families. Source generator/renderer hashes are identical to a1f66a9; exact AP-3a-only consumer-map delta and category independence proved per PM ruling 4. Product JSON unchanged; refresh remains AP-4 on the final tree. No product file edit, hence no affected Epoptis or product EOL T0. Full proof details/current digests and omission effects: FACT_SHEET.md.


## AP-4a immutable run binding

| Surface | Resolution |
|---|---|
| revisions.py | Bound source repository + revision + content identity verification; common control transaction for activation/acquisition/cleanup; explicit PL cleanup and conservative stale-artifact checks. |
| tools/dev-lanes.ps1/core | Pre-sibling dispatch to selected export, mandatory binding at exclusive acquisition, reverified readers and product-root child context; common state remains schema 1 with additive devinfra block. |
| tools/lane-exec.ps1 | Active/plan-bound execution selects verified exported wrapper; canonical interpreter equality and existing gate/basetemp rules retained. |
| quality/contracts.py | EvidencePlan v3 with mandatory digest-bearing tool_revision/export_content_identity; old plans refused. |
| quality/execution.py/integration.py | ExecutionReceipt v2; actual-export/plan/receipt identity checks and bundle/satisfaction checks; other evidence schemas unchanged. |
| Product .githooks/pre-push | Same protected-push verdict/fingerprint algorithm; resolver verifies run-bound Git export before import; activation/discovery changes ignored for active runs. prepare-commit-msg untouched. |
| Synthetic harnesses | Tested temporary Git snapshot exports and verified bin-store resolution, no embedded engine. Scoped in-process fake-provider identities do not apply to real children. |
| Remaining owners | WO-4-C product launcher selection; WO-4-D MOVE deletion and final product consumer-map refresh. |

Already-bound recovery routes, abort restrictions (including refuse-after-merge), state archive location and durable-before-release ordering are unchanged. Binary-store garbage collection is not introduced. Ambiguous historical state and legacy stages keep exports/artifacts rather than guessing ownership.

Legacy flat-lock conversion is retired by explicit PL ruling: LEGACY_UNBOUND_RUN, file untouched, no current activation adoption, including VERIFIED. Manual PL resolution is documented in tools/dev-lanes.FACT_SHEET.md; already-bound route matrix and refuse-after-merge remain unchanged. Cleanup retains exports while a legacy lock exists. Common-state JSON escapes non-ASCII so the unchanged merge hook can read schema 1 with Unicode source-root bindings.

WO-4-B collection: 2,246 -> 2,304 (+58): tests/test_run_bindings.py +39; tests/quality/test_quality_execution.py +5; tests/devtools/test_external_hooks.py +7; tests/test_controller_separation.py +4; tests/drills/test_control_state_drills.py +3 (one legacy conversion replaced by four named-refusal cases). Other module cardinalities unchanged; relocation ownership unchanged; no node deferred.

Real synthetic provider subprocesses select the verified export explicitly and carry declared root/Assessment metadata. Failure injections are committed disposable tool revisions under the real canonical interpreter, not interpreter shims. Both entrypoints refuse malformed verifier success output with BINDING_PROBE_INVALID.

Missing canonical Python refuses CANONICAL_PYTHON_REQUIRED before any controller sibling is loaded; poisoned-sibling tests cover both omitted argument and absent file. The refusal verdict remains BLOCKED/2.

Registered-worktree/bare-root refusals precede activation lookup, preserving the before-fetch REGISTERED guard. Recovery/handoff assertions bind the exported controller path without changing routes or arguments. Real T3 synthetic candidates declare root/Assessment locks; fake write-bracket unit tests declare their synthetic identity locally. No production identity check is bypassed.

## Product thin launchers

| Product surface | Result / protected property |
|---|---|
| tools/dev-lanes.ps1 | Thin host-floor/verified-dispatch launcher; positional command/action, all existing bound parameters and result/exit contract delegated. Product sibling originals retained for final deletion, never loaded by the launcher. |
| tools/lane-exec.ps1 | Thin host-floor/verified-dispatch launcher; LaneRoot preserved, RepoRoot alias supported; command string untouched, gate behavior stays in the export. |
| Epoptis dependency_manifest.yaml | powershell-7 executable anchor follows the executed host floor, prose attributes child behavior to the exported executor. |
| tests/test_product_launchers.py | Live product launcher bytes in disposable Git products/exports: A-bound continuation after activation B, new acquisition B, refusal/tamper, all-parameter forwarding, explicit/default canonical interpreter, delegated output/exit codes, real below-floor execution, structural boundary, real exported entrypoint smoke. |

No MOVE node transfer or deletion in this cut. No schema, recovery-route or binary pin/layout changes. Existing product and tool controller FACT_SHEETs plus hook interface documentation record discovery/activation/run-binding separation and the exact canonical-default rule. No mutable tool checkout code executes before verified delegation.

PL/PM approved closure of the pre-delegation ambient-Git trust gap: all four entrypoints strip inherited GIT_* only in probe children, with synthetic GIT_DIR/GIT_COMMON_DIR/GIT_CONFIG* foreign-verifier regression proofs. No command/schema/recovery-route change.

Collection reconciliation: 2,304 -> 2,350 (+46 new launcher nodes, no removals or transfers). Focused terminal scope: 172 nodes / seven modules; exact commands and module list in root FACT_SHEET.md.

Terminal focused T0: locked sync PASS; 172/172 DevInfra nodes PASS (273.84s); direct product Epoptis+EOL rerun 367/367 PASS (40.04s). Initial product 348/19 was caused by the enclosing DevInfra .git at the mandated basetemp; PL/PM approved the same direct scope at Git-ancestor-free D:/Temp/pytest-scoped-lane-1, with no code/oracle change. Both runs are retained as summarized evidence, not retained scratch files.


## WO-4-D1 — D-14 catalog v2 and candidate-facing node projection

| Surface | Result / owner |
|---|---|
| quality/repository_policy.py (new) | Mandatory world/physical addresses, explicit product projection, strict audience and Full exclusion metadata; catalog v2 only. |
| catalog.py / catalog_devinfra.py / catalog_map.py | New approved dev.product_launchers ID; candidate Python supplemental catalog trigger; all baseline logical member identities retained. |
| planner.py / integration.py / execution.py / member_coverage.py | Product-only selection view, homogeneous world batches and bound-export tool oracles with explicit candidate input; plan/receipt/state schemas unchanged. |
| gepetto_node_trace.py | Tool-world trace IDs use devinfra/ qualification; product-relative IDs unchanged. |
| tests/conftest.py / process_support.py | Candidate oracle mode verifies bound export and sources fixture binaries from its verified hash store. |
| tests/catalog_fixture.py | Explicit test-only world declarations for synthetic mechanics catalogs; production remains strict. |
| docs/quality/REPOSITORY_WORLDS.md | All 34 baseline DEVINFRA families plus approved new family; protected-property/audience/standing-check table and aggregate candidate-node census. |
| Product MOVE originals / committed map refresh | Untouched; physical deletion and final-tree JSON refresh remain WO-4-D2. |

PM rulings: quality_catalog/consumer_map member projection; catalog-only schema v2 and focused provider tests; comms capture self-proof with M2 product-node retention; real candidate hooks facing; new product_launchers family (shell_python_identity unchanged); two aggregate engine families SELF-TEST conditional on collected-node candidate census proof. No selection removal follows cost/duplication recommendations alone.

WO-4-D1 scoped-routing ruling: 16 explicit dev.quality_catalog.<domain> guard families bind exactly one candidate domain each; dev.quality_catalog keeps only the whole-tree Python graph projection. All original family/member/trigger/edge declarations remain intact. Catalog-v2 complete_guard_trigger is digest-bound and supplemental; it cannot satisfy ownership mapping. Plan v3 / receipt v2 / run-state v1 remain unchanged. Exact IDs, properties, domains and node census: docs/quality/REPOSITORY_WORLDS.md.

### WO-4-D1 final contract

Catalog v2; strict explicit product-candidate/devinfra addresses and projected node selectors; plan v3 / receipt v2 / run-state v1 unchanged. Product view: 98 of 128 families, including 21 DEVINFRA candidate-facing declarations; 30 pure tool families remain self-proof only. Original 34 DEVINFRA family fields unchanged; 17 approved additions = dev.product_launchers + 16 dev.quality_catalog.<domain> guards. Exact classification, protected domains, source anchors, overlap recommendations and node mapping: docs/quality/REPOSITORY_WORLDS.md. No cost/duplication recommendation is a routing rule.

Full integration evidence keeps tool-owned candidate guards in a separate verified-export pytest batch; it never replaces them with product Full. Every explicit projected selector needs non-skipped execution evidence. Candidate inputs are explicit, and tool node IDs carry devinfra/ identity. Product files, committed consumer map and live activation remain untouched; final physical MOVE deletion/map refresh are WO-4-D2.

Renderer-context catalog digest: `sha256:af7754421df69c56ac1edc53c0485bb1e1f146a6506272519a016206f536155e`.

### WO-4-D1 focused acceptance

Locked sync PASS. Final declared 26-module T0: 1,471 PASS in 244.81s; first declared T0: 1,468 PASS / 3 FAIL in 243.27s, followed only by the three failing nodes (3 PASS in 8.97s) and this one final rerun. The failures were legacy marker-exemption/product-Full narrowing expectations; raw marker-exemption coverage and forged-narrowing rejection remain tested. No full suite ran. Whole-tree collect-only: 2,390 = 2,350 + 40 new repository-world regression nodes; existing node cardinalities unchanged.

Whole-tree graph guard: 11.76s total (9.68s setup, 1.92s call). Inventory projection: 29 nodes, 585.713s accumulated per-node worker time in final parallel T0 (includes setup; not a serial or real provider batch wall-time estimate). This cost is a standing-check optimization recommendation, never a removal rule.

| Focused module | Nodes |
|---|---:|
| tests/devtools/test_lane_exec.py | 76 |
| tests/devtools/test_mirror_parity.py | 8 |
| tests/devtools/test_ownership_ratchet.py | 4 |
| tests/drills/test_write_boundary.py | 3 |
| tests/quality/test_bootstrap_catalog.py | 34 |
| tests/quality/test_capability_catalog.py | 231 |
| tests/quality/test_catalog_map.py | 24 |
| tests/quality/test_conftest_containment.py | 16 |
| tests/quality/test_consumer_containment.py | 159 |
| tests/quality/test_cross_domain_catalog.py | 18 |
| tests/quality/test_dependency_worlds.py | 24 |
| tests/quality/test_devinfra_catalog.py | 145 |
| tests/quality/test_domain_selection.py | 69 |
| tests/quality/test_evidence_category.py | 38 |
| tests/quality/test_evidence_proportionality.py | 26 |
| tests/quality/test_m2_catalog.py | 49 |
| tests/quality/test_member_coverage.py | 41 |
| tests/quality/test_node_test.py | 56 |
| tests/quality/test_quality_execution.py | 93 |
| tests/quality/test_quality_integration.py | 66 |
| tests/quality/test_quality_planner.py | 100 |
| tests/quality/test_reason_precedence.py | 59 |
| tests/quality/test_repository_worlds.py | 40 |
| tests/quality/test_s1_catalog.py | 42 |
| tests/quality/test_ui_catalog.py | 48 |
| tests/test_import_contract.py | 2 |

## Final product cut — WO-4-D2

The 97 originals below are physically removed from the product. The committed consumer JSON,
product launchers and their short FACT_SHEET, ownership inventory, comms harness, release
fixtures/tests, six world-parity tests, EOL/import-boundary tests and product fixture modules
remain product-owned. conftest.py contains only product fixtures; the temporary controller
registration block and test_dep_surface_devinfra.py are gone. retained_independence.py has a
dynamic retained-file census and import tripwire, no fixed count or node-list output.
PRODUCT_TEST_BOUNDARY.md is a short durable contract, not a node inventory.

| Deleted product original | Existing DevInfra destination / disposition |
|---|---|
| Gepetto/E3/devtools/dep_surface.py | gepetto_devinfra/devtools/dep_surface.py |
| Gepetto/E3/devtools/env_guard.py | gepetto_devinfra/devtools/env_guard.py |
| Gepetto/E3/devtools/provenance.py | gepetto_devinfra/devtools/provenance.py |
| Gepetto/E3/devtools/tests/dev_lanes_harness.py | tests/devtools/dev_lanes_harness.py |
| Gepetto/E3/devtools/tests/test_dep_surface_devinfra.py | tests/devtools/test_dep_surface.py (temporary duplicate removed) |
| Gepetto/E3/devtools/tests/test_dev_lanes_dependency.py | tests/devtools/test_dev_lanes_dependency.py |
| Gepetto/E3/devtools/tests/test_dev_lanes_fact_sheet.py | tests/devtools/test_dev_lanes_fact_sheet.py |
| Gepetto/E3/devtools/tests/test_dev_lanes_forbidden.py | tests/devtools/test_dev_lanes_forbidden.py |
| Gepetto/E3/devtools/tests/test_dev_lanes_gate.py | tests/devtools/test_dev_lanes_gate.py |
| Gepetto/E3/devtools/tests/test_dev_lanes_hooks.py | tests/devtools/test_dev_lanes_hooks.py |
| Gepetto/E3/devtools/tests/test_dev_lanes_mutation.py | tests/devtools/test_dev_lanes_mutation.py |
| Gepetto/E3/devtools/tests/test_dev_lanes_state.py | tests/devtools/test_dev_lanes_state.py |
| Gepetto/E3/devtools/tests/test_env_guard.py | tests/devtools/test_env_guard.py |
| Gepetto/E3/devtools/tests/test_fetch_dev_binaries.py | tests/devtools/test_fetch_dev_binaries.py |
| Gepetto/E3/devtools/tests/test_lane_exec.py | tests/devtools/test_lane_exec.py |
| Gepetto/E3/devtools/tests/test_mirror_parity.py | tests/devtools/test_mirror_parity.py |
| Gepetto/E3/devtools/tests/test_ownership_ratchet.py | tests/devtools/test_ownership_ratchet.py |
| Gepetto/E3/devtools/tests/test_provenance.py | tests/devtools/test_provenance.py |
| Gepetto/E3/quality/CATALOG_MAP.md | docs/quality/CATALOG_MAP.md |
| Gepetto/E3/quality/FACT_SHEET.md | docs/quality/FACT_SHEET.md |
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
| Gepetto/E3/quality/tests/catalog_map.py | gepetto_devinfra/quality/catalog_map.py |
| Gepetto/E3/quality/tests/conftest.py | tests/quality/conftest.py |
| Gepetto/E3/quality/tests/consumer_map.py | gepetto_devinfra/quality/consumer_map.py |
| Gepetto/E3/quality/tests/fixtures/bl147_ap2_ap3_dirty_set.txt | tests/quality/fixtures/bl147_ap2_ap3_dirty_set.txt |
| Gepetto/E3/quality/tests/fixtures/node_minimal.test.cjs | tests/quality/fixtures/node_minimal.test.cjs |
| Gepetto/E3/quality/tests/test_bootstrap_catalog.py | tests/quality/test_bootstrap_catalog.py |
| Gepetto/E3/quality/tests/test_capability_catalog.py | tests/quality/test_capability_catalog.py |
| Gepetto/E3/quality/tests/test_catalog_map.py | tests/quality/test_catalog_map.py |
| Gepetto/E3/quality/tests/test_conftest_containment.py | tests/quality/test_conftest_containment.py |
| Gepetto/E3/quality/tests/test_consumer_containment.py | tests/quality/test_consumer_containment.py |
| Gepetto/E3/quality/tests/test_consumer_map.py | tests/quality/test_consumer_map.py |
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
| Gepetto/E3/tests/__init__.py | tests/drills/__init__.py |
| Gepetto/E3/tests/conftest.py | tests/drills/conftest.py |
| Gepetto/E3/tests/drill_harness.py | tests/drills/drill_harness.py |
| Gepetto/E3/tests/test_assign_sync_drills.py | tests/drills/test_assign_sync_drills.py |
| Gepetto/E3/tests/test_control_state_drills.py | tests/drills/test_control_state_drills.py |
| Gepetto/E3/tests/test_dependency_drills.py | tests/drills/test_dependency_drills.py |
| Gepetto/E3/tests/test_drill_harness.py | tests/drills/test_drill_harness.py |
| Gepetto/E3/tests/test_hook_drills.py | tests/drills/test_hook_drills.py |
| Gepetto/E3/tests/test_lifecycle_drills.py | tests/drills/test_lifecycle_drills.py |
| Gepetto/E3/tests/test_park_drills.py | tests/drills/test_park_drills.py |
| Gepetto/E3/tests/test_retire_recover_drills.py | tests/drills/test_retire_recover_drills.py |
| Gepetto/E3/tests/test_selfcheck_drills.py | tests/drills/test_selfcheck_drills.py |
| Gepetto/E3/tests/test_t3_orchestration_drills.py | tests/drills/test_t3_orchestration_drills.py |
| Gepetto/E3/tests/test_write_boundary.py | tests/drills/test_write_boundary.py |
| tools/bin/manifest.toml | tools/bin/manifest.toml |
| tools/dev-lanes.core.ps1 | tools/dev-lanes.core.ps1 |
| tools/dev-lanes.integrate.ps1 | tools/dev-lanes.integrate.ps1 |
| tools/dev-lanes.lifecycle.ps1 | tools/dev-lanes.lifecycle.ps1 |
| tools/dev-lanes.preflight.ps1 | tools/dev-lanes.preflight.ps1 |
| tools/dev-lanes.recover.ps1 | tools/dev-lanes.recover.ps1 |
| tools/dev-lanes.selfcheck.ps1 | tools/dev-lanes.selfcheck.ps1 |
| tools/dev-lanes.status.ps1 | tools/dev-lanes.status.ps1 |
| tools/fetch_dev_binaries.py | tools/fetch_dev_binaries.py |

Logical family/member identities are retained. Their strict catalog-v2 physical addresses
resolve to the tool root or candidate root; raw legacy paths are identities, not fallback
files. The physical refinement inventory inspects the live tool package, two tool documents
and product JSON. Documentation consumers name tests/devtools/test_dev_lanes_fact_sheet.py
and tests/quality/test_catalog_map.py; dedicated-oracle validation compares physical
addresses. The generator helpers resolve under gepetto_devinfra/quality, not tests/quality.
One serialized generator address changes the map-context digest from af775442… to
sha256:06546d3a8270ffcf31ac6d0a52798d17d2508081d2ec5373832bb5a059585adf.
Reconstructing only that old address yields the exact previous digest; all family fields,
product routing and plan/receipt/run-state schemas are unchanged. Preventive legacy
self-test exclusions remain a boundary policy, not an oracle claiming deleted files ran.

## Qualification status — WO-4-D2

DELIVERED: 221 retained product tests pass with the removed-module import tripwire.
Final focused DevInfra T0: 910 passed; locked sync passed. Collection only:
root product 9,284; Assessment 2,078 (disjoint, union 11,362); DevInfra 2,396
(+6 versus 2,390: three address proofs, one inventory case, two boundary proofs).
The observation guard follows relocated Tool evidence, test helpers and conftests.
Only initialize_revision_fixture and install_tool_export in tests/process_support.py
are excluded at function level: they construct disposable export fixtures. All other
functions remain visible; injected candidate-wide reads are still refuted.
The consumer map checks byte-identically (SHA256
f5dd16460522cca1397e308372aeceefaf0274eabc5aa21c7299e69d66cbc448).
No full suite, product gate or live activation was run. Changes await PL review/commit.

## Self-proof repair contract

Orchestration self-tests alone install a committed disposable tool revision whose
catalog factory imports tests/orchestration_catalog.py. This is a final-v2 catalog
validated by the productive EvidenceCatalog constructor, with candidate-owned child
pytest oracles. Real controller, provider, member-coverage, receipt, identity and
recovery behaviour remain active. There is no productive arbitrary-catalog flag,
environment variable or factory override; tracked engine/controller code is unchanged.
Real candidate-facing guards retain their own tests and later product acceptance.

Historical recovery equivalence now uses tests/fixtures/recovery_routes_19172a15.json:
285 complete original state combinations, verified original blob identities and frozen
hashes; derivation is in tests/fixtures/RECOVERY_ROUTES.md. The obsolete registry
migration-equivalence node is removed: present contracts are protected by catalog-map
render parity, catalog-v2 strict schema/world/digest roundtrips and D-14 routing guards
in tests/quality/test_catalog_map.py and test_repository_worlds.py. Product catalog digest,
family declarations, selection, plan/receipt/run-state schemas are unchanged.

The concurrent-config self-test's direct CRT read can report native Windows sharing
violation 32 during atomic replacement. Only this test probe retries that proven error,
for at most 250 ms; other errors and budget exhaustion fail, and the never-mixed before/
after byte-set assertion is unchanged. Productive config readers/writers are unchanged.
The snapshot/UI oracles resolve actual Tool/product physical addresses; the state-drift
fake uses receipt v2 and valid tool identity while preserving both drift refusals.

Qualification of this repaired source state is recorded in the current Lane-9 mailbox;
PL commit selection and activation remain separate from that self-proof.

## Canonical export transport

Exports contain exact committed Git blob bytes, independent of Windows checkout EOL
rules. The builder archives through a disposable bare Git metadata directory inside
its unpublished stage, reading only the source object store. A private highest-priority
`* -text` attribute disables Git archive's checkout text conversion. The child ignores
ambient Git configuration/attribute routing. Committed export-ignore/substitution rules
still cannot bypass the complete inventory and exact blob-hash checks; unsupported
transformations fail closed. There is no post-extraction normalization or relaxed check.
Existing export re-verification and schema/content-identity fields are unchanged.

At baseline 45d2b520, ordinary Windows archive conversion changed 13 LF blobs: the frozen
driver, ten Tool PowerShell scripts, a .txt fixture and a .cjs fixture. Exact blob/archive
comparison refused the first path. The driver worktree also had a single final CRLF,
while its committed blob was entirely LF; it now has an explicit LF attribute exception
because its bytes are pinned. Its canonical bytes equal the previous committed driver
blob. Only source.driver_sha256 metadata and the JSON/hash pin change; all 285 frozen
routes, their state domain and original source identities are unchanged.

## Development oracle binding repair

Both tests/conftest.py oracle guards select activation without a run and preserve an
existing run binding. Parent plan v3 / receipt v2 identity enforcement is unchanged.
member_coverage.enforce_bound_member_coverage forwards its existing catalog argument
to preserve physical repository-world projection; missing/skipped/wrong-world nodes
still refuse. New synthetic tests/test_oracle_binding.py covers the guard/provider
chain and these refusals; no product changes, schemas, routing or live activation.
