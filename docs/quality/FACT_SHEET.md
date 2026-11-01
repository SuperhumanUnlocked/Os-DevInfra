# Quality engine — behaviour and migration reference

## Reference scope

Current repository/world operations: [REPOSITORY_WORLDS.md](REPOSITORY_WORLDS.md).
Source owns executable behavior. BL-171 extraction and WO-specific acceptance notes
below are historical, not current activation status, inventories or test authority.

## Non-authorizing BL-176 interfaces

These interfaces inspect candidate data; they do not activate an export, create an
executable EvidencePlan/receipt, register a Family or migrate a catalog selector.
Product owns proof declarations; DevInfra owns required roles, independent legs
and gate eligibility. Product-proposed roles cannot weaken an obligation.

| Source / interface | Operational boundary |
|---|---|
| `gepetto_devinfra/quality/qualification.py::qualify_development` / `qualify_integration` | Use the productive planner's shared selection computation and normal verified input readers. Return `QualificationResult` with `qualification_only=true`, `execution_authority=none` and an engine-content fingerprint, not VERIFIED export/run identity. Productive planning still enforces selected-export identity. |
| `semantic_resolver.py::capture_candidate` / `read_declarations` | Bind exact candidate source, canonical interpreter worlds, environment and supplied declaration bytes. Adapters decode these bytes; they do not import Product runtime or define a second persistent register. |
| `semantic_resolver.py::resolve_semantic_evidence` | Explicit `ProofObligation`/`RequiredLeg` inputs resolve actual pytest nodes and inherited markers into shadow `EvidenceMember` representations. Missing proof/leg, wrong owner/world, stale source, empty evidence, false Tier-B metadata and overlapping independent legs refuse. Result `ShadowResolution` has no execution authority. Collection proves identity/markers, not semantic assertion adequacy. |
| `product_proofs.py::decode_product_sources` / `load_product_proofs` / `resolve_product_proofs` | The reviewed `SOURCES` carriers and finite AST data decoder own supported syntax. No arbitrary eval/exec or Product-module import. Policy/disputed/owner-open records are retained but cannot silently satisfy mandatory obligations. Flat evidence groups do not supply guessed independent legs. Node associations receive physical file validation, not testcase-level Node collection or runtime PASS. |
| `consumer_nodes.py::collect_consumers` | Bounded requested-module pytest collection per canonical world; inherited markers and source/interpreter/cache identity are checked. It executes collection hooks, not test bodies; failures, partial/empty evidence or stale inputs refuse. |

Use explicit candidate root/interpreter, verified ConsumerMap/catalog contexts and
reviewed DevInfra obligations. Preserve refusal evidence; renew changed source/world
bindings rather than weakening checks. No implicit CLI or automatic production
admission exists for the shadow resolver. Further semantic discovery/migration is
BL-178 scope, not a remaining BL-176 optimization task.

Focused verification entrypoints (run only under an authorized envelope):
`tests/quality/test_pre_activation_qualification.py`, `test_semantic_resolver.py`,
`test_product_proofs.py` and `test_e2_tier_b.py`. Local observation/reporting has its
separate operational reference in
`gepetto_devinfra/test_justification/FACT_SHEET.md` and methodology in
`docs/TEST_JUSTIFICATION.md`.

## BL-171 AP-2b extraction boundary (historical)

Status: **engine present, not wired to product**. This is the moved quality-engine
behaviour reference, owned by DevInfra. Package: `gepetto_devinfra.quality`.
The operating/controller portions below describe the product migration source;
they do not claim that a DevInfra controller or provider integration is active.
Legacy file:line anchors refer to the stated source revision, not current DevInfra
line numbers. Source copied from product `19172a1513cdffeab3973f8d16da9f5e0fe77887`.

| Current interface | Contract |
|---|---|
| Committed consumer map | Product owns `Gepetto/E3/quality/catalog_consumers.json`; DevInfra never carries a fallback copy. |
| Planner | `plan_worktree(product_root, catalog)` forwards its root; `plan_development(..., product_root=product_root)` reads only that candidate's map. `plan_integration(..., product_root=product_root)` forwards the same map input, as does its existing CLI candidate root. Injected `consumers=` remains available for synthetic proofs. Missing root, missing/unreadable/invalid map yields unavailable data and conservative planning. A map that is there is regenerated on load and must equal the tree byte for byte, or the plan is refused (E1, `CONSUMER_MAP_STALE` naming the entries); every plan is then checked against it (E2, `PLAN_INCOMPLETE`). |
| Generator | `gepetto_devinfra.quality.consumer_map`; mandatory `--product-root` and `--product-python` (alias `--canonical-python`). Tracked files and ownership inventory come from the product; root metadata is queried under the canonical interpreter, other world metadata is read from venvs derived from it. |
| Output authority | JSON output defaults to the product-owned path; default mode and `--check` compare bytes without writing. Only explicit `--write` permits output. `--output` selects a different destination but does not authorize writing. This WO never writes the product JSON. |
| Catalog documentation | `docs/quality/CATALOG_MAP.md`, generated by `gepetto_devinfra.quality.catalog_map` with the same explicit inputs; its historical fixed map context makes catalog digests machine-independent. |
| Acceptance | Own-venv direct tests, no DevInfra gate controller. Provider/root/plugin integration remains AP-3b; controller/harness remains AP-2c. |

PowerShell 7 from `D:\Gepetto_DevInfra`, after root FACT_SHEET setup/environment:

~~~powershell
uv run python -B -m gepetto_devinfra.quality.consumer_map --product-root D:\Gepetto_Os --product-python D:\Gepetto_Os\.venv\Scripts\python.exe --check
if ($LASTEXITCODE -ne 0) { throw 'Product consumer-map parity failed' }
uv run python -B -m gepetto_devinfra.quality.catalog_map --product-root D:\Gepetto_Os --product-python D:\Gepetto_Os\.venv\Scripts\python.exe --write
if ($LASTEXITCODE -ne 0) { throw 'DevInfra catalog-map rendering failed' }
~~~

The first command is read-only for the product; the second writes only the DevInfra
catalog document. To request a JSON write in a future authorized WO, supply
`--write` explicitly. Do not treat this documentation as product-write authority.

## Retained behavioural reference

Cold-start reference for the agent or executor driving a development gate: what the
Test Center computes, what it refuses, and how to read the refusal.

**This sheet states behaviour, never policy.** `D:\Gepetto_PM\master.md` §6 is normative
for what *may* be run and what a gate *means*; this describes what the library *does*.
Where they disagree, `master.md` wins and this sheet is the thing that is wrong. Runtime
truth is the live catalog, the plan on disk and the receipts; anything printed is a
projection of those, never their source.

**Describes Code Version:** `5d4dd90e`. Every claim below cites `file:line` at that
commit, or the test that proves it.

---

## 1. What this is

`Gepetto/E3/quality/` is a **library**, not a CLI. A gate is three moves: build a
ChangeSet, plan against the catalog, execute the plan's batches through the wrapper.
There is no development-plan command; the owning PM/EX calls the API
(`Gepetto/E3/quality/__init__.py:72-73`) and writes the plan outside the worktree.

The planner emits `T1` or `T2` and **cannot emit a development T3** — `GateLevel` has
exactly `T1`/`T2`/`T3` (`contracts.py:289`), `plan_development` sets only the first two
(`planner.py:1516-1536`), and `validate_development_plan` refuses anything else
(`execution.py:563-564`). T0 is not a planner concept at all: it appears nowhere in
`GateLevel`, and is a wrapper-only label (`tools/lane-exec.ps1:144-145`).

---

## 2. Boundaries and sources of truth

| Source | Where | What it is authoritative for |
|---|---|---|
| **Catalog** | `catalog.py:592` `representative_catalog(ctx)` | Families, triggers, members, provider contexts, owner boundaries, irrelevant surfaces. Assembled in-process from eight modules (`catalog.py:594-606`); there is no catalog file to read. |
| **Ownership inventory** | `Gepetto/E3/devtools/ownership_inventory.json` | The declared debt of nodes no Family claims. Hand-edited by design, shrink-only. |
| **Generated maps** | `Gepetto/E3/quality/catalog_consumers.json`, `docs/quality/CATALOG_MAP.md` | Generated, never hand-edited: `python -m gepetto_devinfra.quality.consumer_map --product-root <product> --product-python <canonical-python> --check` and `python -m gepetto_devinfra.quality.catalog_map --product-root <product> --product-python <canonical-python> --write`; each is regenerated and compared by its parity test (`tests/test_consumer_map.py::TestParity::test_committed_map_is_what_the_graph_produces`, Family `dev.consumer_map_parity`; `tests/quality/test_catalog_map.py`, Family `dev.catalog_map_consistency`). |
| **Timing store** | `%TEMP%\gepetto-gate-timing\gate-timing.sqlite3` (`gate_timing.py::store_path`) | Rolling gate cost. **Diagnostic** — its only gate-relevant use is the provider **timeout** bound (§5). |

The catalog is content-addressed: `catalog.digest` feeds the ChangeSet, the plan and
every receipt, so a catalog edit invalidates a plan built before it
(`planner.py:1154`, `execution.py:565`).

**Live shape at BL-168 F168-21** (`catalog.py::representative_catalog`, standard context):
111 Families, 412 declared members (summed across Families), 14 owner boundaries,
6 declared provider contexts (`pytest`, `pytest_elevated`, `full_pytest`,
`powershell_smoke`, `node_test`, `pytest_assessment`). No member declares `full_pytest`
(`catalog.py::FULL_PYTEST_PROVIDER`): it appears only as a substitution, in a development
GLOBAL T2 (§5) and in the T3 policy batch. `powershell_smoke` binds no member; the
executor still understands the provider (`execution.py:158-160`). The two irrelevant
surfaces are `Gepetto/EC/ui/Gepetto.ico` and `Gepetto/Gepetto.ico`, decorative icons. The
two machine-consumed documents are `tools/dev-lanes.FACT_SHEET.md` and
`docs/quality/CATALOG_MAP.md`. The full per-Family map is `CATALOG_MAP.md`
(generated; §10). The counts below move with every catalog change; the map is their
current statement.

Edge quality across those 110: `DERIVABLE_COMPLETE` 57, `INCOMPLETE` 32, `EXPLICIT` 21.
Member roles: `oracle` 237, `wiring` 146, `non_vacuity` 28, `diagnostic` 0
(`catalog.py::representative_catalog`; counts include optional diagnostic members,
not just the members bound by a particular plan).

### Evidence domains, observation scope and disposition

**Domain.** `EvidenceFamily.evidence_category` (enum `EvidenceCategory`, `contracts.py:207-229`) is the Family's
evidence domain: `product` (the Gepetto runtime), `devinfra` (Test Center, lane tooling,
dev tooling), `assessment` (the Assessment Center and its dependency world) or `cross`
— the exception bridge for one oracle that necessarily protects more than one domain
(P6), never a fourth equal world. The domain follows the Family's **ORACLE** (P5):
`tests/test_evidence_category.py::_derive` classifies the paths a Family's ORACLE
members run — WIRING and NON_VACUITY members do not move it — and refuses any declared
value that differs. A path of another domain that must re-run the Family is a
**trigger** or a consumer-map reach edge, not a domain: `assessment.evaluation_pipeline`
triggers on `Gepetto/E3/assessment/**` and reaches the root modules the Assessment world
executes through the map's (w) edge (§4); `e3.comms_harness_capture` triggers on the
seven product modules the harness measures. Classification of an oracle path: under a
`worlds.WORLD_ROOTS` root â†’ `assessment`; a non-test module or an entry-root declarer â†’
its import region (declarers: `Gepetto/bin/*` and the bootstrap service table for
product; `tools/*.ps1` and `Gepetto/Epoptis/**/*.ps1` for devinfra); a test file or other
non-module path â†’ the tree it sits in, and where that is only the mixed `Gepetto/` root,
the repository modules and paths it references. There is no free-form `category` slug.
Live: product 70 · devinfra 37 · assessment 2 · cross 1.

**`cross` is declared, never derived by default.** A P6 oracle is ONE oracle, so its
paths have one role and the oracle rule cannot produce `cross`; the only `cross` Families
are the entries of `catalog_devinfra.P6_CROSS_FAMILIES`, each with its reason, and
`tests/test_evidence_category.py::TestP6CrossIsDeclaredAndRefutable` refutes an entry
that names more than one oracle or whose triggers do not reach two domains. One entry:
**`cross.world_lock_parity`** — oracle
`Gepetto/E3/devtools/tests/test_dep_surface.py::TestWorldLockParity`, triggered by the
root and Assessment `pyproject.toml`/`uv.lock`. *Rationale:* one assertion constrains
the root world and the Assessment world together — shared packages resolve to one
version and the root runtime dependencies are declared verbatim in the Assessment world
— so a change on either side breaks it.

**Observation scope** (`contracts.py::ObservationScope`) is `bounded` | `repo_wide` |
`not_assessed`, declared and only ever *refutable* by the detector in
`tests/test_evidence_category.py`. It is assessed — required, and required to be one of
the first two — exactly on `devinfra` and `assessment` Families (`SCOPED_CATEGORIES`),
and refused anywhere else. Live: devinfra 27 `bounded` / 10 `repo_wide`,
assessment 1 / 1.

**Omission:** only `devinfra` + `bounded` with independent closure proof may be omitted
at T3, when candidate reach is proven product-only and the invocation actually narrows
(`planner.py::omissible_family_ids`, `eligible_for_omission`, `_narrowable`). Any reached
non-product domain, empty reach, unproven closure and non-narrowable evidence remain
included; candidate-bound product Full pytest remains mandatory under Stage-5.
Domain-GLOBAL in development planning is §4 rule 6.

**Disposition** (`EvidenceFamily.disposition`, `contracts.py::Disposition`) records the
ruling per Family: `KEEP`, or `RECLASSIFY` / `SPLIT` / `NARROW` (a surviving parent keeps
its record, a dissolved parent leaves the catalog with it and its successors are `KEEP`);
`MERGE` / `RETIRE` leave the catalog, so no live Family carries them. One declaration,
`catalog.py::FAMILY_DISPOSITIONS` (`catalog.py:541`); an id there naming no live Family
refuses the catalog. It is catalog identity (it moves the digest) and **not a planner
input**. Live: KEEP 96 · RECLASSIFY 11 · NARROW 2 · SPLIT 1.

**Split Families.** The lifecycle drills are eight `dev.drill_*` Families, one per drill
module, each triggered by the controller scripts whose verbs it drives
(`catalog_scoped.DRILL_FAMILIES`); `dev.integration_candidate_state_machine` names no
drill. The quality engine is four Families: `dev.quality_engine_core` (core modules and
`tests/**` â†’ whole suite; `dev.quality_engine_tests` selected the same suite and was folded
into it, plan-neutral, BL-178 WO-1h-A), `dev.quality_catalog`, `dev.quality_gate_timing`,
`dev.quality_node_trace`. The split selects as well as
attributes: a test, fixture or `worlds.py` edit plans bounded to the Families naming it
(§4 refinement). `tools/check_import_boundaries.py` is a trigger of
`dev.ownership_ratchet`, whose member `Gepetto/E3/devtools/tests/test_import_boundaries.py`
runs it.

**Wiring and diagnostic evidence cannot stand in for a proof.** `semantic_proof_required`
demands a required member that is both `ORACLE` and `INDEPENDENT`; `non_vacuity_required`
demands a required `NON_VACUITY` member; a `DIAGNOSTIC` member may never be required, and
a `SELF_DERIVED` member may never be an oracle (`contracts.py:505-514`,
`contracts.py:384-387`). All four are construction-time refusals: a catalog that breaks
them does not load.

**Boundaries with `complete=True`:** `M2`, `S1`, `EC.Bootstrap`, `EC.Contracts`,
`EC.DeviceAgents`, `EC.MainHostLifecycle`, `EC.Profiles`, `EC.Registry`, `EC.Router`,
`EC.UI`, `EC.WorkerBee`, `Gepetto.Config`, `MK`.
`complete=False`: `E3` (`catalog.py::representative_catalog`). Only a
`complete=True` boundary can contain a T2; under an incomplete boundary a surface falls
through to domain-GLOBAL (the matching Family's domain) or GLOBAL (§4). `S1` is complete
over its blocking Families **and** four M2 peers (`catalog.py:573`, `S1_BOUNDARY_PEERS`):
the S1-located evidence of M2 governance enforcement stays M2's by property, so the S1
partition holds only with it.

**Exact triggers outside a boundary.** `Gepetto/EC/caddy/Caddyfile` lies under no
boundary prefix and is mapped by exact trigger in two Families, one per thing its bytes
are proved for: `ec_bootstrap.start_decision_core` (its `{$GEPETTO_*}` placeholders ==
`facts._CADDY_ENV`, `EC/bootstrap/tests/test_facts.py`) and `ec_ui.runtime`
(`UI_EXTERNAL_TRIGGERS`; the runtime Node oracle reads the UI handler's revalidation
header). A Caddyfile edit plans those Families bounded, not `UNMAPPED_CHANGED_PATH`.
The same holds for `Gepetto/setup.ps1` (`persistence.managed_database_lifecycle`, whose
`test_state_root.py` pins its `$DevStoreRoles` and runs it) and the root `.python-version`
(`dev.release_tooling`, whose manifest names that pin), BL-178 WO-1h-A (F180-01/06).
Nine of the eleven self-test modules no Family claimed (export, binding, provenance and
product-map self-tests) joined `dev.mirror_parity`, `dev.lane_provenance`,
`dev.quality_engine_core`, `dev.dev_binary_channel` and `dev.dependency_surface_preflight`;
`tests/test_oracle_binding.py` and `tests/devtools/test_external_hooks.py` stay unclaimed,
because their collection and tree reads refute a BOUNDED owner (F178-13).
Neither boundary's prefixes change; the bootstrap and UI catalog proofs admit exactly
these external triggers.

**The capability contract** (`catalog_capabilities.py:176-204`): one Family per
capability; its ORACLE member is exactly the module root and exactly one; WIRING members
are permitted, must be `INDEPENDENT`, and must lie **outside** the prefix. Completeness is
structural — prefix trigger plus directory member — so a file added under the prefix is
triggered and executed the day it lands, with no catalog edit
(`catalog_capabilities.py:37-42`). A capability that is also a library needs a second,
cross-domain Family for its outside consumers — `cross.worker_tool_surface`,
`cross.governance_library_surface` (`catalog_capabilities.py:68-75`).

**Live-only evidence.** `Gepetto/Epoptis/dependency_reporting/live_tests/` is triggered
by `epoptis.dependency_reporting` (its trigger is the package root) but claimed by no
member: its nodes never run in a gate (`catalog_scoped.py:544-547`; every Full-pytest
batch also deselects `live`, §5). The ownership inventory declares those 11 nodes
`unregistered`, so they are no closure holes.

---

## 3. Entry points

    representative_catalog(required_context)      catalog.py:592
    collect_development_changeset(...)            source.py  (via __init__.py:73)
    plan_development(changeset, catalog)          planner.py:1132
    validate_development_plan(plan, catalog)      execution.py:555
    execute_plan_batch(...)                       execution.py:2180
    validate_plan_satisfaction(...)               execution.py:2353

T3 is a separate lifecycle in the same package: `integration.py::plan_integration`
wraps `plan_development` and creates `GateLevel.T3` / `PlanLifecycle.INTEGRATION`
evidence bound to a candidate fingerprint. Production admission requires the active
exact prepared candidate (`integration.py::_require_prepared_candidate`). Under
`IntegrationPolicy.REQUIRE_FULL_PYTEST`, ordinary `pytest`/`full_pytest` batches are
replaced by `_full_batch`: it binds ordinary pytest evidence except Families omitted
under §6.7 for this candidate, recording selectors for actual `--deselect` narrowing.
Other selected provider batches, including `node_test` and required elevated evidence,
remain separate. Each dependency world's evidence is likewise replaced by one world
policy batch binding that world's complete catalog (`integration.py::_world_policy_batch`),
so the Full-pytest `--ignore` below never costs a T3 its world tree. Omission does not
replace or waive candidate-bound product Full pytest
(`integration.py::_full_batch`, `plan_integration`, `validate_integration_plan`).

The execution boundary for T0/T1/T2 is `tools\lane-exec.ps1`; T3 runs through the
`dev-lanes` controller (see `tools/dev-lanes.FACT_SHEET.md`).

---

## 4. How a plan is decided

`plan_development` walks the surfaces of the ChangeSet. The development entry point for
a live worktree is `planner.plan_worktree(root, catalog)`: snapshot, world dependency
deltas (`worlds.production_dependency_deltas`), plan -- and `integration.py plan`
passes the same deltas to T3 planning. A caller that cannot compute them passes None,
and a world lock in the change set then plans GLOBAL. A transitive-only lock move
resolves through a DIRECT dependent that moved in the same lock diff and is imported
(`DependencyDeltas.parents`); without one it is GLOBAL. Deleted counterparts of renames
are surfaced separately (`planner.py:119-121`); ADDED, RENAMED and UNTRACKED are marked
`introduced` (`planner.py:116`).

**Trigger matching is one function**, shared by planning and by the catalog's own guards:
`trigger_matches` (`contracts.py:86-102`) knows three shapes — `<prefix>/**` (prefix),
`**/<glob>` (the file name, fnmatch) and exact equality. A `**/<glob>` trigger is
supplemental: it never bounds a surface on its own (`_bounds_surface`, `planner.py:250`).
`config.direct_env_registration` carries one (`**/*.py`, `catalog_scoped.py`), as does the
product hygiene Family (`e3_devtools.repository_hygiene`, the EOL policy surface). The first
is one node, `config/tests/test_env_architecture.py::test_every_direct_production_env_read_is_registered`.
That node scans every production `.py`, while its owner `config.runtime_configuration_contract`
triggers on `Gepetto/config/**` only. So the scan runs in every plan that changes a `.py`
file, and the rest of the config suite does not (BL-168 F168-21).

**Provenance is measured first, outside the loop** (`planner.py:1179`): every Family
any changed path triggers, computed before the loop can short-circuit on a broadening
surface. Without that, `Gepetto/E3/quality/execution.py` — both a `SHARED_GLOBAL_SURFACE`
and a real trigger — would never be seen as triggered.

**Order of decision per surface** (`planner.py::plan_development`):

1. **Validated document** â†’ select and trigger its dedicated oracle Family before
   other surface rules. `tools/dev-lanes.FACT_SHEET.md` maps to
   `dev.lanes_fact_sheet_consistency`; `docs/quality/CATALOG_MAP.md` maps to
   `dev.catalog_map_consistency`. `_document_oracle` requires machine consumption,
   an exact trigger, an `EXPLICIT`/`DERIVABLE_COMPLETE` edge and exactly one required
   pytest ORACLE member naming the declared consumer. Conflicting prose/irrelevant
   declarations or an invalid oracle contract raise instead of silently skipping.
2. **Irrelevant surface** â†’ skipped entirely. The live catalog declares
   `Gepetto/EC/ui/Gepetto.ico` and `Gepetto/Gepetto.ico`: decorative icons with no
   behavioral contract (`catalog.py::representative_catalog`).
3. **Positively declared prose** â†’ skipped before broad infrastructure rules.
   `documentation_only` requires membership in `DECLARED_DOCUMENTATION` and absence
   from both `DOCUMENTATION_ORACLE_FAMILIES` and `machine_consumed_documents`.
   This FACT_SHEET is declared prose. A document extension or lack of an exact
   trigger alone does not exempt an undeclared document from normal planning.
   A development plan also skips a modified `.py` whose every planned version has the
   base's location-free AST (`planner.comment_only_paths`: comments and layout only; a
   docstring, mode, encoding or line-ending change, an unparsable file, an add, delete or
   rename, and every T3 candidate keep normal planning; BL-178 WO-1h-A, F178-03).
4. **Bounded nested `conftest.py`** â†’ `_scoped_conftest` selects and triggers the
   complete affected Families when ownership has a complete boundary and all
   required pytest/elevated selectors can be interpreted safely. Descendant
   selectors must belong to that same owner and its blocking Families. An ancestor
   or opaque selector, an explicit consumer outside the derived set, inconsistent
   ownership or an empty affected set prevents this narrowing. Families remain
   indivisible; an unsuccessful derivation continues to the global rules.
   **Otherwise, contained by a complete owner** (`_contained_conftest_owner`,
   `planner.py:209`): a nested conftest whose directory lies under an owner with
   `complete=True` records that owner for containment with `INCOMPLETE_EDGE` — unless
   another owner's prefix is nested inside the directory or a Family outside the owner's
   blocking set has an exact or prefix (non-`**/`) trigger matching the file
   (`_bounds_surface`); the root conftest, no owner or an incomplete owner fall through
   to rule 5 unchanged. Both branches also select the `**/<glob>` Families matching the
   file (`config.direct_env_registration` and the hygiene Family on every `.py`).
   Rules 1-4 are proofs about the surface, not reasons, and end its evaluation. From rule
   5 on, every rule adds the reasons it finds as *candidates*; none decides alone.
5. **Special global reasons** (`planner.py::_special_global_reasons`, `:420`), each GLOBAL:
   - a catalog module (`catalog.py`, `catalog/…`, `catalog_*`) → `CATALOG_CHANGE`
   - a quality machinery path or an unclassified quality path (refinement below)
     â†’ `SHARED_GLOBAL_SURFACE`
   - `pyproject.toml`, `pytest.ini`, root `conftest.py`, `.gitignore`,
     `.gitattributes` or a nested `conftest.py` not bounded above
     â†’ `GLOBAL_TEST_INFRA_CHANGE`. Root `pyproject.toml` is **section-aware** when the
     plan has `lock_deltas`: if only
     `[project.dependencies]`/`[project.optional-dependencies]`/`[dependency-groups]`
     and periodic-check tool sections (`tool.ruff|pyright|basedpyright|deptry|importlinter|ty`)
     moved, the reason is dropped and the moved requirements go through the package rule
     below; any other or unknown section keeps it.
   - a world lock (`uv.lock`, `Gepetto/E3/assessment/uv.lock`) with **no** `lock_deltas`
     â†’ `UNMAPPED_CHANGED_PATH` (an unresolved package set is an unknown one)

   A surface with a special reason selects nothing on its own account; rules 6-7 still
   run on it, for the record only.
6. **Matching Families** (a bounded quality surface takes the refinement's branch instead):
   - an *introduced* **structural** path with no `EXPLICIT`/`DERIVABLE_COMPLETE` family
     naming it by an **exact** trigger â†’ `STRUCTURAL_EXPANSION` â†’ GLOBAL
     (`_exact_trigger`, `planner.py:125`)
     — **except** under a complete owner whose prefix is not itself structural: then
     `INCOMPLETE_EDGE` + owner containment (`Gepetto/EC/contracts/` keeps the sweep, its
     prefix is structural)
   - `EXPLICIT` or `DERIVABLE_COMPLETE` â†’ the Family is selected, bounded
   - `fallback == "GLOBAL"` (the `cross.*`/INCOMPLETE fallbacks) â†’ `INCOMPLETE_EDGE`
     **resolved by the consumer closure** (below): the Family and the closure are
     selected, `T2`. A hole, an absent map row or an unavailable map keeps
     `SHARED_GLOBAL_SURFACE` â†’ GLOBAL; owner `Shared` always keeps it
   - no boundary for the owner â†’ `UNKNOWN_SEMANTIC_OWNER` â†’ GLOBAL
   - boundary `complete` â†’ `INCOMPLETE_EDGE`, owner recorded for containment
   - boundary not `complete` â†’ `INCOMPLETE_EDGE` â†’ **domain-GLOBAL**: every
     Family of the matching Family's evidence domain, plus the closure, ordinary
     batches, `T2` — never the other domains
7. **No bounding Family**: introduced + structural â†’ `STRUCTURAL_EXPANSION` (or
   containment, as in 6); a complete owner â†’ `INCOMPLETE_EDGE` + containment; otherwise
   a hole-free consumer closure with at least one consumer â†’ `INCOMPLETE_EDGE` resolved
   by that closure (package markers such as `Gepetto/E3/devtools/__init__.py`);
   otherwise an owner â†’ `INCOMPLETE_EDGE` â†’ GLOBAL under the incomplete E3 boundary; no
   owner â†’ `UNMAPPED_CHANGED_PATH` â†’ GLOBAL.

**The consumer map and closure** (`planner.py::consumer_closure`). `catalog_consumers.json`
is generated by `python -m gepetto_devinfra.quality.consumer_map --product-root <product> --product-python <canonical-python> --check` from the tracked
and non-ignored untracked Python files, the ownership inventory and both world venvs, and
it is never hand-edited. It is a `catalog_*` file: regenerating it is a
`CATALOG_CHANGE` — **except** a measured diff confined to test modules' own edges
(`planner.py::ConsumerMapDelta`): a test module's entry in a `tests` list, its own
importer-less row, or its entry in a world's `executed`/`distributions`/`unresolved`/`opaque`
data, with every such test module in the change set. That diff plans nothing of its own,
so the change plans what the test module plans. The diff is measured by the caller against HEAD
(`production_consumer_map_delta`, passed by `plan_worktree`); unmeasured, unreadable, or
touching `production`/`providers`/any other key, it stays `CATALOG_CHANGE`.
`integration.plan_integration` passes no delta, so T3 always plans a map change as
`CATALOG_CHANGE`. Edges, read by the engine's one import parser (`consumer_map.scan` and
`Graph`, which the evidence-category guards read through its `direct` view): static
imports, every package `__init__.py`
executed on the way, bare `sys.path` imports resolved from the importing file upward,
string literals naming `Gepetto.X` (`-m` launches, `import_module`), and for an *opaque*
file (a non-literal dynamic import) every module under each Gepetto package it names. The
closure of a surface — added to **every** non-GLOBAL surface, and its Families counted as
triggered — is one hop: the Families running each test module importing it; under each
importing `conftest.py`'s directory; through any other fixture provider (under `tests/`,
or declared: `EC/file_service/test_support.py`, `EC/registry/test_support.py`), that
provider's own importers; the bounding Families of each production importer outside the
surface's owner; and (w) every Family of a dependency world whose executed set holds the
surface (the Assessment world executes 150 modules outside its own tree). A consumer no
Family runs is a **hole**, unless the ownership inventory declares it `unregistered` (the
live smokes). Holes never narrow: the surface keeps the answer it had without the map, but
the (w) reach edge is selected regardless. A disposable mirror carries no map, so there
the planner is the pre-map planner.

**E1 and E2 (BL-163 AP-5): the planner checks the map and its own plans.** E1, map truth:
`committed_consumer_map` regenerates the map from the candidate tree when it loads it
(`consumer_map.freshness_refusals`) and refuses the plan with `CONSUMER_MAP_STALE`, naming
each stale entry (an importer a row lacks or names stale, a module tracked but not mapped,
a world key, or the byte form). Per-file scans are kept by content and world metadata by
the venv's distribution listing in `<git common dir>/gepetto-devinfra/cache/`, so a
re-plan parses only changed files. No root interpreter (`.venv`) to read the world
metadata refuses with `CONSUMER_MAP_UNVERIFIABLE`. E2, plan completeness:
`require_plan_completeness` checks every plan `plan_development` and `plan_integration`
produce against the map, at plan time so nothing runs first, and refuses with
`PLAN_INCOMPLETE`: `CONSUMER_NOT_RUN` (a product test module that imports a changed module,
imports a fixture provider that does, or lives under such a conftest or under a changed
conftest, is run by no batch), `IMPORTER_NOT_BOUNDED` (a production importer outside the
changed module's owner has no selected Family bounding it) and `WORLD_NOT_RUN` (a world
that executes the changed module runs nothing). A Full-pytest batch runs every root-world
test it does not deselect; declared `unregistered` consumers and DevInfra-world modules are
no gate's. A hole the closure keeps bounded (an EXPLICIT Family with an unrun consumer) is
therefore a refused plan, not a quiet T1.

**Package rule** (`plan_development(..., lock_deltas=)`, `worlds.py::dependency_deltas`).
For each package a world lock or pyproject moved, reported on `<file>#<package>`: `pytest`
or a `pytest11` plugin of that world â†’ `GLOBAL_TEST_INFRA_CHANGE`; imported by the world's
executed modules â†’ `INCOMPLETE_EDGE`, the importers planned as if modified (root world) or
the world's own Families (another world); a declared CLI-only tool â†’
`dev.dependency_surface_preflight`; anything else — transitive-only, unimported,
unresolvable â†’ `UNMAPPED_CHANGED_PATH` â†’ GLOBAL. The consumed deltas are recorded in the
diagnostic, digest-bearing plan field `EvidencePlan.lock_deltas` (present only when
non-empty).

**Reason precedence** (`planner.py:297` `REASON_PRECEDENCE`, data applied by
`resolve_primary`, `:329`). Of a surface's candidates the highest in this table is its
one **primary** reason (`EvidencePlan.reasons`: exactly one per surface, refused
otherwise by `EvidencePlan`); the rest are `EvidencePlan.secondary_reasons`, diagnostic
and without plan-shape effect. Only the primary's effect is applied.

| rank | code | shape |
|---|---|---|
| 1 | `CATALOG_CHANGE` | GLOBAL |
| 2 | `SHARED_GLOBAL_SURFACE` | GLOBAL |
| 3 | `GLOBAL_TEST_INFRA_CHANGE` | GLOBAL |
| 4 | `STRUCTURAL_EXPANSION` | GLOBAL |
| 5 | `UNKNOWN_SEMANTIC_OWNER` | GLOBAL |
| 6 | `UNMAPPED_CHANGED_PATH` | GLOBAL |
| 7 | `INCOMPLETE_EDGE` | containment, or GLOBAL under an incomplete boundary |
| 8 | `DEVINFRA_ONLY_OMITTED` | omission (T3 only; surface = the omitted Family id) |

Every GLOBAL code outranks every other, and `_rank_table` refuses a table that breaks
that, so a losing reason is always under a GLOBAL winner and cannot move the shape.
`secondary_reasons` enters the plan digest when present and is absent from the payload
when empty (uncontested plans keep their identity). Held by
`tests/test_reason_precedence.py`.

**The `Gepetto/E3/quality/**` refinement** (`planner.py:403` `quality_surface_class`,
`:458` `_quality_bounded`). GLOBAL is kept where gate semantics change; the rest is
bounded.

| class | paths | plans |
|---|---|---|
| `MACHINERY` | `planner.py`, `execution.py`, `integration.py`, `contracts.py` | `SHARED_GLOBAL_SURFACE` + D26 sweep |
| `CATALOG` | `catalog.py`, `catalog/…`, `catalog_*` | `CATALOG_CHANGE` + D26 sweep (`catalog_consumers.json`: bounded for a measured tests-only diff) |
| `BOUNDED` | `tests/**` except `conftest.py`; `FACT_SHEET.md`; `CATALOG_MAP.md`; `gate_timing.py` (diagnostic, cannot alter a receipt) | the Families whose bounding trigger matches or whose required member runs the path, plus any `**/<glob>` Family matching it (the two documents keep rules 1/3) |
| `DIGEST_BOUND` | `worlds.py` | bounded as above while the catalog digest is unchanged, else `CATALOG_CHANGE` |
| `UNKNOWN` | anything else: `__init__`, `identity`, `source`, `node_test`, `member_coverage`, `gepetto_node_trace`, `tests/**/conftest.py`, any new module | `SHARED_GLOBAL_SURFACE` (fail-closed) |

The bounded branch selects the naming Families **regardless of their declared edge**:
`dev.quality_engine_core` and `dev.quality_catalog` declare INCOMPLETE/GLOBAL because the
machinery and the catalog can change what every trigger means, and those paths keep
their GLOBAL through rule 5. "Digest unchanged" is decided from the changeset: the map
pins the map-context catalog digest (`Catalog digest (map context)` in `CATALOG_MAP.md`,
rendered by `gepetto_devinfra/quality/catalog_map.py`, refused stale by `tests/quality/test_catalog_map.py`), so a
digest move cannot land without `CATALOG_MAP.md` in the same change. `worlds.py` beside a
changed `CATALOG_MAP.md`, or with no selected member running `test_catalog_map.py`, is
`CATALOG_CHANGE`. `Gepetto/E3/devtools/dep_surface.py`, which also feeds the digest, is
judged by the same digest rule. An introduced file keeps rule 6's `STRUCTURAL_EXPANSION`
(a new test module still sweeps). Held by `tests/test_quality_refinement.py`, which also
replays a recorded dirty set (`tests/fixtures/bl147_ap2_ap3_dirty_set.txt`).

**Structural** means any path under `Gepetto/E3/quality/`, or a path whose components
include `adapter(s)`/`contract(s)`/`provider(s)`/`route(s)`, or whose stem ends
`_adapter`/`_contract`/`_provider`/`_route` or starts with those prefixes
(`planner.py:264`, `planner.py:72`).

**Outcome** (`planner.py::plan_development`): GLOBAL fallback â†’ every Family selected, `T2`;
otherwise affected owners â†’ the union of their boundaries' `blocking_family_ids` and
`peer_family_ids`, `T2`; otherwise an `INCOMPLETE_EDGE` resolved by closure, package rule
or domain â†’ `T2`; otherwise `T1`. A recorded owner whose boundary is not `complete` turns
the plan GLOBAL (`planner.py:1497-1502`); the later raise (`:1522-1523`) is a guard that
cannot be reached.

**The D26 conservative sweep** (`planner.py:1508`): if any primary reason is
`CATALOG_CHANGE`, or any changed path is `contracts.py` / `execution.py` /
`integration.py` / `planner.py` (`planner.py:84`), then every Family carrying a required
member with a deselected marker is forced `TRIGGERED`. At `5d4dd90e` that is 13 Families.
Finally `triggered &= selected` (`planner.py:1538`).

---

## 5. From plan to attestation

**Batching** (`planner.py:1037-1094`). Members are grouped by
`(provider, digest(execution context))` and one `ProviderBatch` is emitted per group,
id = `batch:` + 20 hex of a domain-separated digest over provider, members and context
(`planner.py:1014-1034`).

Two rules decide what enters a batch:

- **Binding.** `member_is_bound` (`contracts.py:164-175`) — a required member with a
  deselected marker is claimed **only** when its Family is triggered. Untriggered means
  neither executed nor attested, so the claim and the execution are the same set.
- **Substitution.** A `pytest` member with **no** deselected markers may be replaced by
  the `full_pytest` provider when the plan is a GLOBAL fallback (`planner.py:1065-1072`,
  `full_pytest_substitution=global_fallback` at `planner.py:1539`). A member the full run
  deselects is exempted and stays on an ordinary pytest batch that really runs it.

**Full-pytest scope and deselection** (`execution.py::full_pytest_deselected`,
`build_provider_invocation`): scope is the `Gepetto` package (default-include, so a
new tree cannot be silently omitted). Development marker filtering deselects `live`
and `process`; integration marker filtering deselects only `live`. At T3, additional
exact selector deselections implement closure-proven §6.7 devinfra omission, reducing
both execution and claimed members. Required process evidence remains unless that
omission is authorized and executable; candidate-bound product Full pytest remains
binding. Non-pytest evidence such as `node_test` is not attested by this policy batch
(`integration.py::_full_batch`, `plan_integration`).

**Dependency worlds** (`worlds.py`). A tree whose imports the root venv does not carry
runs in its own uv world; one exists: `Gepetto/E3/assessment` (own
`pyproject.toml`/`uv.lock`/`.python-version`/`.venv`). A world is a **provider**
(`pytest_assessment`, member prefix `pytest-assessment:`) whose catalog context is the
root context with `interpreter_identity` derived from the root interpreter's location
(`<X>\.venv\Scripts\python.exe` â†’ `<X>\Gepetto\E3\assessment\.venv\Scripts\python.exe`;
lane 2 therefore binds the primary's world venv). The executor always runs in the root
world; a world batch's interpreter is **measured**
(`execution.py::measure_world_identity`, via `world_batch_context`) and must equal the
batch context exactly, so a missing or foreign world venv is BLOCKED. The identity is
`<interpreter>|<major>.<minor>`: another minor is refused, another patch is not. Placement is a
catalog invariant (`catalog.py::_require_world_placement`): no `pytest`/`pytest_elevated`
selector under a world root, no world selector outside it. Full pytest `--ignore`s every
world root — the root interpreter cannot collect it — and `require_world_coverage` refuses
any plan holding a Full-pytest batch without a world batch selecting that whole root.
`Gepetto` is installed in no world; it comes from `PYTHONPATH`. The root lock and
the Assessment lock must agree on every shared package, and the root runtime
dependencies appear verbatim in the Assessment world
(`Gepetto/E3/devtools/tests/test_dep_surface.py::TestWorldLockParity`). A root `uv.lock`
change reaches the Assessment world only through the package rule (§4) -- a moved package
that world's executed modules import; without `lock_deltas` any world lock plans GLOBAL.
A package moved in a non-root world selects every Family of that world
(`planner.py::world_family_ids`), not a per-importer subset. The lane dependency guard
does not require `Maintenance` for the Assessment world's contract files
(`devtools/dep_surface.py` `DEPENDENCY_WORLDS`, `maintenance_required=False`); the parity
tripwire is what keeps a shared-package move MX. The Assessment side of this contract:
`Gepetto/E3/assessment/FACT_SHEET.md` §12.

**Execution authority belongs to the batch, not the gate number.** The context is checked
three times — batch vs. live provider context at plan validation (`execution.py:593`),
actual vs. required before running (`execution.py:2238`, diagnosed field-by-field by
`context_field_diff`, `execution.py:473`), and the receipt's recorded context vs. required
at satisfaction (`execution.py:2382`). Each is an exact equality on the **whole**
`ExecutionContext` — privilege, lane, worktree, interpreter, execution owner,
serialization and target identity together, never privilege alone. An execution in the
wrong context therefore cannot become evidence. `validate_plan_satisfaction` also refuses
any batch whose outcome is not `PASS` (`execution.py:2385-2386`).

**Execution.** `execute_plan_batch` (`execution.py:2180`) resolves the basetemp, builds the
invocation, runs it, probes the source before and after, attests one `Attestation` per
member (`execution.py:2110-2124`), and returns an `ExecutionReceipt`.

**Session state bracket** (`execution.py:1092` `StateBracket`). Every batch either
executor runs, at T1, T2 and T3 alike (`execute_plan_batch`, and
`integration.py::execute_integration_batch` at `:650`), whatever the provider (`pytest`,
`full_pytest`, `pytest_assessment`, `pytest_elevated`, `node_test`, `powershell_smoke`),
is bracketed through one callable, `execution.run_bracketed_batch` (`:1224`); the verdict
`block_on_state_drift` (`:1286`) is applied last, after each executor's own identity
probe. The snapshot of the declared state roots is taken just before the provider starts
and just after it ends: every `Gepetto/**/data` directory of the lane (discovered,
`.venv`/`.git`/`__pycache__`/`node_modules` pruned; `*.db` by logical `iterdump()`
content, `-shm` never, `-wal` only when its database is absent, everything else by bytes)
and the three `%TEMP%` roots `gepetto-node-trace`, `gepetto-t3`, `gepetto-gate-timing` (by
entry name, created and removed). The roots are **per lane**: a batch observes its own
`lane-<id>[-elevated]` subtree entry by entry plus every top-level entry that is not a
`lane-*` subtree; another lane's subtree is excluded **by rule**, and the shared timing
store (the store, its `-wal`/`-shm`/`-journal` sidecars and its `.corrupt-*` copies) is
DECLARED_PERSISTENT and not observed. The only other exclusions are exact: this batch's
own node trace and its `.progress`/`.collected.*`/`.shard.*` companions, and, on T3 only,
this batch's own basetemp `gepetto-t3/<lane>/<plan16>-<batch>`; a sibling batch's basetemp
is drift. Any difference — or a snapshot that could not be taken — makes the outcome
`EXECUTION_ERROR`, is recorded in `ExecutionReceipt.state_drift` (`execution.py:217`;
part of the receipt digest; never beside `PASS`), and the CLI reports the batch
**BLOCKED** (exit 2) with the receipt path; the T3 `execute` CLI does the same after its
`RECEIPT_DIGEST`/`OUTCOME` lines. A drifted T3 receipt is non-`PASS` and never enters a
bundle. Per batch, never per batch group: each batch is its own process with its own
before/after, so a write is attributed to exactly the batch that made it. There is no off
switch. `ProviderOutcome` is closed: `PASS` / `FAIL` / `EXECUTION_ERROR`
(`contracts.py:315-318`).

**Member coverage.** Every pytest-family batch runs with the `gepetto_devinfra.quality.gepetto_node_trace` plugin
(`TRACE_OPTION = --gepetto-node-trace`, `TRACE_SCHEMA = gepetto-node-trace-v4`). The v4
trace carries outcome **and** duration per reported node, plus `unrun` (collected, never
reported) and `deselected` (removed by `-m`/`--deselect`, with the marker names each node
carried); `load_node_trace` fails closed on any shape that is not exactly v4 — an older
file is rejected, not upgraded. **E4 (BL-163 AP-4):** `member_coverage_refusals` refuses
PASS for a bound member that reported nothing, reported only skips, has a collected node
that never reported (partial run), or lost a node to a deselection nobody declared — not
the plan (`deselected_selectors`), not a catalog `full_pytest_exclusion`, not the member's
own `deselected_markers` (silent deselection). A runtime skip inside a member that also
ran is admitted: it is reported with its outcome.

**Timing** is written after the receipt exists and outside everything that decides it
(`execution.py::record_timing`, shared by both executors), wrapped so a timing failure can
never change a verdict.

**Bounded runs, full output, phases, live line, closure.** One implementation serves
`execute_plan_batch` and `integration.execute_integration_batch`: `provider_launch`
(bounded run), `assemble_receipt` (coverage, full output, short text, attestations,
phases) and `record_timing`. The source checks stay per executor.

- **Timeouts.** `execution.TIMEOUT_TABLE` is the one table: provider rows (`pytest`
  family and `full_pytest` 3600 s, `node_test` and PowerShell smoke 600 s floors) are
  bounded by max(floor, 3 x the slowest comparable PASS wall); `git` 120 s; the
  `wrapper:*` rows are restated in `tools/lane-exec.ps1` (`$WrapperTimeouts`, parity
  asserted by a test), and the wrapper's execution child gets the batch's provider bound
  plus a 900 s margin (`gate_timing --timeout-for`). Comparable = same gate, provider,
  catalog digest **and basis** (member set), PASS only (`gate_timing.comparable_walls`).
  Expiry kills the whole process tree (`execution._ProcessTree`: a Job Object on Windows,
  `taskkill /T /F` as fallback) and keeps the partial output. The wrapper's own bound
  (`tools/lane-exec.ps1` `Stop-ChildTree`) enumerates the descendants from one
  `Win32_Process` snapshot **before** killing any, then kills each: `Process.Kill($true)`
  walks the tree while killing it and leaves a venv launcher's interpreter alive (drill:
  `test_lane_exec.py::TestWrapperContract::test_a_timed_out_child_is_killed_with_its_whole_tree`).
  Providers write to **files**, not pipes, so a leaked grandchild cannot hold the reader
  open.
- **BLOCKED.** A timeout, a provider error or a source change is `EXECUTION_ERROR` with a
  `reason:` line in the receipt text, and both CLIs report it **BLOCKED (exit 2)** with
  the receipt path (`execution.receipt_blocks`). No other outcome exists.
- **Full output.** The complete provider output is written beside the receipt as
  `<receipt>.output.txt` (`output_text_path`); the receipt text carries
  `full_output=<path> sha256=<hex> bytes=<n>` and, for a non-PASS, the head facts plus
  the **last** 19 lines / 4000 characters (`_tail_diagnostic`). Retention = the receipt's.
- **Phases.** `ExecutionReceipt.phases` = (phase, start us, us) in order: `validate`,
  `probe_before`, `bracket_open`, `collect` (launch to first node report; pytest family
  only), `run`, `bracket_close`, `probe_after`, `receipt`. In the digest only when present,
  so a receipt without phases keeps its digest. Plan building runs outside the gate and
  is not a receipt phase.
- **Live line** (`_BatchProgress`, stderr): `gate | domain | provider | completed/total |
  elapsed | phase [| plan N s]`. Plugin progress v2 counts a node **completed** at its
  call report (at teardown when there was no call), never at setup, and names the oldest
  nodes still in flight. A node is in flight from its **start** (`pytest_runtest_logstart`,
  replayed on the xdist controller), and a controller-side ticker refreshes the progress
  file while nothing reports, so a node in a long setup is visible. The plan value appears
  only when a comparable history row exists, with 0.1 s precision below 10 s
  (`plan 0.4 s`, never `plan 0 s`). No remainder is estimated.
- **Store** (`gate_timing.py`, schema id unchanged, additive columns applied in place):
  `family_seconds.allocated_seconds` = each node's seconds split 1/k over its k Families
  (sums to node work; the fan-out `attributed_seconds` stays), `family_seconds.domain`,
  `batch_phase`, `run.started_utc` = executor start, `run.finished_utc`; T3 accumulates
  `gate_seconds` per run id.
- **Closure:** `gate_timing --close --sidecar` writes `<receipt>.closure.json`
  and prints it at gate close; `gate_timing --closure --sidecar …` builds one over a
  plan's batches. Schema `gepetto-gate-closure-v1`, built from each batch's
  `<receipt>.timing.json` sidecar (`gepetto-gate-timing-sidecar-v2`). Per batch
  `plan_us`/`actual_us`/`gate_us`, the measured `phases` and `unmeasured_us`; Family and
  domain rows carry `allocated_us` and `share_bp`, basis points of allocated node work
  summing to exactly 10 000 (largest remainder; all 0 when there is no node work). Only
  owned nodes are allocated, so 100 % is of attributed work. (`allocated_seconds` is the
  store column, not a closure field.) The closure is written at the close of a
  **development** gate by `tools\lane-exec.ps1`. A T3 batch writes its receipt,
  `<receipt>.output.txt` and the timing sidecar, but no closure report
  (`integration.py` calls `record_timing` and `close_run` only).

**Canonical bytes.** Every digest and every written payload goes through `canonical_json`
— sorted keys, no NaN, no whitespace — and **floats are refused outright**
(`identity.py:43-44`, `identity.py:57-65`). Digests are domain-separated
(`identity.py:68-73`); `digest_content` hashes exact bytes, so LF and CRLF are
deliberately different identities (`identity.py:76-80`).

---

## 6. Configuration and dependencies

**Markers.** `DESELECTABLE_MARKERS = ("live", "process")` (`contracts.py:48`) — the only
two a member may declare. They are registered **beside their tests**, not in the root
`pytest.ini`, because the root config is a global test-infrastructure surface and every
edit to it broadens to GLOBAL: `Gepetto/E3/tests/conftest.py:32`,
`Gepetto/E3/devtools/tests/conftest.py:44`,
`Gepetto/Epoptis/dependency_reporting/tests/conftest.py:27`,
`Gepetto/Epoptis/dependency_reporting/live_tests/conftest.py:29`. Registration only
removes the unknown-marker warning; `-m "not process"` selects against the marker either
way (`Gepetto/E3/devtools/tests/conftest.py:35-42`).

**Pinned dev binaries, and the POSIX `sh` the hook tests need.** `tools/bin/manifest.toml`
pins every dev binary by digest; `tools/fetch_dev_binaries.py` fetches and verifies them
and is collected by Family `dev.dev_binary_channel`. Two entry shapes: a SINGLE-FILE entry
names one `exe` + `exe_sha256`; a BUNDLE entry names `bundle_dir` + `archive_members`, each
member carrying its own `sha256` and **no** `exe_sha256` — every digest lives exactly once.
A bundle's `exe` is a path relative to `tools/bin/` and **must itself be one of the
digest-verified members**; a manifest naming anything else is refused as a manifest defect
(`MISMATCH exe … is not a verified member`, exit 2), not reported as a missing file, because
no re-fetch can repair it. Members keep their archive-relative paths and are never
flattened: msys derives its virtual root two levels above `msys-2.0.dll`, so only
`<bundle_dir>/usr/bin/` puts the shell where it can find its own `date`/`tr`/`cat`/`uname`.

`dev_lanes_harness._posix_sh()` requires the pinned bundle under the DevInfra
`tools/bin/`; it never falls back to PATH or a git-adjacent shell. Every bundle member
and the entry-point membership are verified by the tool-root fetcher resolver before
use. Missing or hash-mismatched bytes fail closed. `_posix_sh_env()` prepends that verified
bundle's `usr/bin` to PATH: MinGit has no launcher to add its own utilities. The product
reference supplies no binaries. Setup: `uv run python -B tools/fetch_dev_binaries.py`;
offline verification: append `--check`. Payload names, hashes and layout are unchanged.

**`PYTEST_ADDOPTS` is wrapper-owned.** The wrapper writes `--basetemp="<path>"` — quoted,
because pytest reads the variable through POSIX `shlex.split`, where an unquoted
`D:\Temp\…` arrives as `D:Temp…` (`tools/lane-exec.ps1:670-673`).
`resolve_provider_basetemp` (`execution.py:922`) takes an explicit caller basetemp,
otherwise the wrapper's, otherwise **refuses** rather than falling back to pytest's shared
root (`execution.py:938-943`). Refused as a basetemp: a relative path, the system temp
root or any ancestor of it, and `<tmp>/pytest-of-<user>` — the trees pytest rotates
(`execution.py:892-919`).

**Basetemp map** (`tools/lane-exec.ps1:634-643`), one leaf per gate, lane and privilege:

| gate | leaf under `D:\Temp` |
|---|---|
| `T0` | `pytest-scoped-lane-<Lane>` |
| `T1` | `pytest-exec-t1-lane-<Lane>` |
| `T2` | `pytest-exec-t2-lane-<Lane>` |
| `NoTest` | none; `PYTEST_ADDOPTS` untouched |

An elevated caller gets the same name with `-elevated` appended
(`tools/lane-exec.ps1:642`). The wrapper **deletes the leaf before the run**
(`tools/lane-exec.ps1:653-668`), which is why T1 and T2 must not share one.

**xdist.** T1/T2 get `-n auto` from the wrapper unless `-Serialized`
(`tools/lane-exec.ps1:578-579`, `:674`). T0 is caller-selected, so its policy is the
heuristic `Get-T0ParallelDecision` (`tools/lane-exec.ps1:284`) and the wrapper **says
which way it went** on a line of its own (`tools/lane-exec.ps1:680-685`):

| `-Command` targets | `-n auto`? |
|---|---|
| no path at all — pytest collects the whole rootdir | yes (`:346`) |
| more than one path | yes (`:349`) |
| a directory | yes |
| a single file or node id | no |
| an explicit `-n` / `--numprocesses` / `--dist` / `-p no:xdist` | no (`:322-326`) |
| not a pytest command | no (`:311-314`) |

`-Command` is never rewritten; the wrapper only appends to a variable it already owns
(`tools/lane-exec.ps1:294-297`).

**Child environment.** `provider_environment` (`member_coverage.py:638`) drops
`PYTEST_ADDOPTS` unless inherited deliberately and sweeps every `PYTEST_XDIST_*` key, so a
child never inherits an outer worker id; `PYTHONPATH` is product-root-first/tool-root-second. The fully qualified tool trace
plugin is loaded explicitly; provider startup and finish verify both namespaces and world.
Runtime locks come from the explicit product candidate; central canonical anchors require
identical world locks. The engine CLI canonical-interpreter equality check remains unchanged.

**Temp roots**, each with one producer and one class:

| root | class | cleanup point | retention |
|---|---|---|---|
| `%TEMP%\gepetto-node-trace\lane-<id>[-elevated]\<plan16>-<batch>.nodeids` (+ companions) — `member_coverage.node_trace_path` | TRANSIENT on PASS / RETAINED_ON_FAIL | retired after durable PASS publication; the next run of the lane key prunes older FAIL traces (`prune_retained_traces`) | newest `RETAINED_FAIL_TRACES = 3` per lane key |
| `%TEMP%\gepetto-t3\lane-<id>[-elevated]\<plan16>-<batch>` — `integration.t3_basetemp` | TRANSIENT on PASS / RETAINED_ON_FAIL | removed after PASS publication (`retire_t3_basetemp`); the next T3 batch of the lane key prunes (`prune_retained_basetemps`) | newest `RETAINED_FAIL_BASETEMPS = 3` per lane key |
| `%TEMP%\gepetto-gate-timing\gate-timing.sqlite3` (+ sidecars) | DECLARED_PERSISTENT | window of 3 rows per basis | the store |
| `…\gate-timing.sqlite3.corrupt-<ts>` — `gate_timing.quarantine` | DECLARED_PERSISTENT | none by design: the only evidence of what corrupted the store | all |
| `D:\Temp\pytest-{scoped,exec-t1,exec-t2}-lane-<n>[-elevated]` — `lane-exec.ps1` | TRANSIENT on PASS / RETAINED_ON_FAIL | removed at gate close after PASS; after any other result kept until the next same-leaf run removes it before starting | the one leaf (N=1) |

Cleanup is producer-owned and exact: only entries shaped like the producer's are pruned
(`<hex16>-<hex20>` batch dirs, `<x>.nodeids` groups), anything else in a subtree is left,
and an entry this privilege cannot remove is left and reported, never an error. Proved by
`tests/test_transient_roots.py` (AC11) and `test_lane_exec.py::TestBasetempOwnership`.

**Dependencies** (root `pyproject.toml`): Python `>=3.14,<3.15` (`:4`); runtime
dependencies `:5-14`, of which only `psutil>=6` (`:13`) is used by Test Center code, and
only by its test harnesses (`Gepetto/E3/tests/drill_harness.py`,
`quality/tests/test_quality_execution.py`); the quality engine itself imports no
third-party package. The dev group (`[dependency-groups]` `:16`, `dev` `:17` ff.) carries
`pytest>=9.0`, `pytest-asyncio>=1.0`, `pytest-xdist>=3.8.0` and `ruff>=0.16.1` among the
pinned tooling. The Assessment world declares its own
(`Gepetto/E3/assessment/pyproject.toml`, §5 *Dependency worlds*). `drill_harness` imports
`psutil` defensively so it stays importable if `psutil` is ever dropped
(`Gepetto/E3/tests/drill_harness.py:31-34`).

---

## 7. Failure and recovery

**The result block.** Every terminal path emits four lines —
`RESULT=` / `EXIT_CODE=` / `RUN_ID=` / `RECEIPT_PATH=` (`execution.py:405-470`,
`tools/lane-exec.ps1:415`, `:489`). `EXIT_ERROR = 3` exists so a crash is never mistaken
for a red batch (`execution.py:422`). The gate total is printed **above** the block,
never inside it (`tools/lane-exec.ps1:469`).

| Symptom | What it means | What to do |
|---|---|---|
| `bound pytest-family members reported no pytest node` | A bound member's selector matched nothing in the trace (`member_coverage.py:519-523`). | The selector is wrong, or the node was deselected. Fix the member, not the gate. |
| `bound pytest-family members reported only SKIPPED pytest nodes` | Every node of a member skipped; pytest still exits 0 (`member_coverage.py:524-528`). | The rule is deliberately coarse — **one** non-skipped node settles a member (`member_coverage.py:509-514`). Narrowing needs plan-time applicability, not a stricter count. |
| catalog digest mismatch | Either an argument differs or the catalog content moved. `catalog_digest_causes` (`execution.py:506`) separates the two; `DEVELOPMENT_CONTEXT_ARGUMENTS` (`execution.py:428`) names the CLI flag behind each context field. | Read the named cause before re-planning. |
| `T3 plan is stale before provider execution` | The candidate fingerprint moved between planning and execution (`integration.py:709`). | Re-prepare; never re-point an old plan. |
| `provider … has no owned basetemp` | Run outside the wrapper (`execution.py:938-943`). | Run through `tools\lane-exec.ps1`, or pass `pytest_basetemp` explicitly. |
| `Basetemp removal failed` | Something still holds the leaf open. Names are privilege- and lane-separated, so this is **not** a foreign owner (`tools/lane-exec.ps1:660-667`). | Close the holder. The command is not executed. |
| `PYTEST_ADDOPTS is not parseable` | Inherited garbage in the variable (`execution.py:863-889`). | Clear it and re-run through the wrapper. |

**Locked or corrupt timing store.** A lock is not corruption: `database is locked` is
retried for at most `BUSY_BUDGET_SECONDS` (30 s) and then answered `store blocked` with
its reason — nothing is renamed. `quarantine` *renames* the store aside only when
`verified_unusable` proves it bad (not a regular file, not a SQLite database,
`quick_check` damage, or a foreign schema id), and its `-wal`/`-shm` move with the copy.
An up-to-date store is opened without taking the write lock, and the history reads
(`connect_readonly`) cannot write at all. None of this raises into a verdict:
`record_batch` and `read_report` are total.

---

## 8. Verification

**Self-test temp and durations** — set `GEPETTO_DEVINFRA_PYTEST_TEMP` to an absolute,
antivirus-excluded folder before running the DevInfra suite directly; `tests/conftest.py`
then replaces the addopts default `--basetemp=.pytest-tmp` with
`<folder>\<worktree-name>-<8-hex path hash>` (xdist workers use `…\popen-gwN` below it).
Reason: Defender real-time protection quarantines the synthetic `payloads\solo.exe`
binary-store fixtures under any scanned basetemp (`ERROR_VIRUS_INFECTED`, BL-178
WO-1e-B), turning `test_revisions`/`test_run_bindings`/`test_oracle_binding` red.
Unset, the repo-relative `.pytest-tmp` remains; an explicit `--basetemp` (lane-exec,
gates) is never redirected, and `TEMP`/`TMP` are not touched. `addopts` also prints the
25 slowest phases ≥ 0.5 s (`--durations=25 --durations-min=0.5`) to the console only.
`tests/conftest.py` sets `PYTHONDONTWRITEBYTECODE=1` for every child, so a self-test run
from a plain shell cannot write `__pycache__` into a verified export, which
`verify_export` would refuse (`EXPORT_CONTENT_MISMATCH`, BL-178 WO-1f-C2).
Every run without its own `--junitxml` (collect-only excepted) writes all test timings as
junit-xml into `<folder>\<worktree-name>-<8-hex path hash>.timings\` (unset:
`.pytest_cache\gepetto-timings`, outside the wiped basetemp; BL-178 WO-1f-E).
Only a completed run of the whole suite (testpaths with no path, `-k`, `-m`, deselect, ignore,
last-failed or stepwise narrowing) moves `current.xml` to `previous.xml` and becomes
`current.xml`; every other run lands in `partial.xml` and leaves the pair untouched
(`conftest.whole_suite_shape`, BL-178 WO-1h-A).
`tests/conftest.py` runs the tests longest-first by that folder's `current.xml` (unknown
tests after the known ones; no file, collect-only or `GEPETTO_DEVINFRA_TIMING_ORDER=off`
keeps collection order), and addopts' `--maxschedchunk=1` lets xdist hand them out one by
one (BL-178 WO-1f-F).

**Per-world collection recipe** — a WO verify-first step that needs product node ids or
markers collects once per interpreter world, then filters by file in memory:
`consumer_nodes.collect_consumers(<product root>, <product python>, <all files>)` starts
one `--collect-only` child per world (root, `Gepetto/E3/assessment`) and returns
`{file: ((nodeid, markers), …)}`, and the T1 view is the nodes without `tier_b`. Never
start one pytest per selector or per file: a product pytest start costs about 3.3 s, its
collection about 0.31 s (BL-178 WO-1e-A). The source identity is checked before and
after each world and at the end, so a tree edited during collection refuses
(`CONSUMER_COLLECTION_SOURCE_CHANGED`) instead of returning mixed nodes.

**Partition proofs** — two-directional, measured rather than declared, each failing the
moment either half stops holding:

- `tests/test_m2_catalog.py::TestM2CompletenessPartition` (M2, `catalog.py:681-684`)
- `tests/test_s1_catalog.py::TestS1CompletenessPartition` (S1, `catalog.py:656-659`) —
  over blocking **and** peer Families; asserts the peers are M2 evidence located under
  the S1 prefix and load-bearing together, and that exactly 109 nodes in five files are
  M2's alone
- `tests/test_bootstrap_catalog.py::TestCompletenessPartition` (`catalog.py:727-730`)
- `tests/test_capability_catalog.py::TestCompletenessPartition` (`catalog.py:617-626`)

**Ownership ratchet** — `Gepetto/E3/devtools/tests/test_ownership_ratchet.py::TestOwnershipRatchet`.
Two set inclusions asserted separately, because their failure messages mean opposite
things: `unowned âŠ† inventory` (new undeclared debt) and `inventory âŠ† unowned` (stale debt,
the half that makes the ratchet monotone). Ownership is resolved with the gate's own
matcher, `member_coverage.selector_matches_nodeid` (`member_coverage.py:237`), and
collection is a real `--collect-only` over `execution._FULL_PYTEST_SCOPE`, not a parse
(`test_ownership_ratchet.py:25-27`) — two collections that partition the tree: the root
interpreter with every world root ignored, and each world's own interpreter over its
root; a missing world venv fails the ratchet rather than skipping. Inventory state
(`ownership_inventory.json`): **exempt 0, unregistered 11**, all the Epoptis
`live_tests/` nodes (§2).

**Write boundary** — the executor's per-batch state bracket (§5), not a test.
`dev.session_write_boundary` binds the evidence that the bracket decides a batch:
`Gepetto/E3/tests/test_write_boundary.py::TestTheBracketBlocksAWrite` (ORACLE: a planted
write in a declared temp root or data dir BLOCKS the batch and the receipt names it) and
`::TestACleanBatchPasses` (NON_VACUITY: a batch writing only its basetemp and its own
trace passes). The property is about sessions, so it is observed around the real
batches, not in a replica run. The snapshot mechanics — logical DB projection (a
checkpoint is not drift, a row in the WAL is), sidecars, temp entries, the exact
own-trace exclusion, fail-closed snapshots, the receipt contract — are proved in
`Gepetto/E3/quality/tests/test_state_bracket.py`. In the library, `_external_output`
(`execution.py:2412`) refuses to write any output *inside* the lane root, and
`_write_atomic` routes every write through it (`execution.py:2423-2424`).

**Mirror parity** — `Gepetto/E3/devtools/tests/test_mirror_parity.py::TestMirrorParity`
asserts the three hand-maintained mirror lists agree with the collected
`Gepetto/E3/quality` module set: `drill_harness.MIRRORED_MODULES`
(`Gepetto/E3/tests/drill_harness.py:65`), `dev_lanes_harness._MIRRORED`
(`Gepetto/E3/devtools/tests/dev_lanes_harness.py:104`), `test_lane_exec._MIRRORED`
(`Gepetto/E3/devtools/tests/test_lane_exec.py:103`). Both halves are checked — parity, and
**closure**: every intra-`Gepetto` import of a mirrored module must itself be mirrored,
measured by AST (`test_mirror_parity.py:98-124`). Closure is the half that matters; parity
alone passes a list that mirrors a module whose import is missing.

**A WO that changes T3 planning runs `-m process` in its inner loop.** The drills that
exercise T3 orchestration end to end — `Gepetto/E3/tests/test_t3_orchestration_drills.py`
— are `process`-marked and live *outside* `Gepetto/E3/quality/`, so a T0 loop scoped to
the module being changed never reaches them. A development Full-pytest batch runs
`-m "not live and not process"` (`execution.py:142-144`), so the substituting run does
not reach them either; they run on their own standard batch only when their Family is
triggered (its own triggers, or the D26 sweep any machinery edit forces), so without the
inner loop the first thing that executes them is the acceptance gate. `-m process` is
about 325 nodes and several minutes — cheap against discovering a T3 planning defect at
integration.

**Drill harness** — `Gepetto/E3/tests/drill_harness.py` builds disposable git universes
under `tmp_path`. Containment is structural: no builder changes cwd or environment, and
every git call runs with `-C` plus a sanitized env whose global config is redirected into
that same `tmp_path` (`drill_harness.py:1-12`). `mirror_lane_root` reads the live lane
root and copies out only.

---

## 9. Documented limits and hard-won rules

Real limits, so nobody rediscovers them under a red gate — and beside them the rules
that were bought by discovering one: what remains is the invariant and the test that
holds it.

- **T0 makes no completeness claim and no plan.** It is a wrapper label with a basetemp
  and a heuristic, nothing more. It cannot satisfy T1/T2.
- **`peer_family_ids` is populated for `S1` only.** `planner.py:1531` unions a contained
  owner's peers into the selection. The S1 boundary names four M2 Families whose evidence
  lives under its prefix (`catalog.py:573`, `S1_BOUNDARY_PEERS`); every other
  `OwnerBoundary` passes `()` (`catalog.py:617-626` for the nine capability boundaries,
  `:683`, `:719`, `:729`, `:732-734`). A peer is evidence located in the owner, never
  borrowed coverage — `TestS1CompletenessPartition` asserts it.
- **A prefix trigger can never satisfy the introduced-completeness check**, which demands
  an *exact* trigger (`planner.py:504-509`, `:1301-1305`). A new **structural** file under
  a complete capability prefix is contained by its owner (T2); under
  `Gepetto/EC/contracts/` it broadens to GLOBAL, since `contracts` is itself a structural
  component (`planner.py:1291-1317`, `catalog_capabilities.py:76-84`).
- **The Test Center bounds a change to itself only outside its machinery and catalog**
  (§4 refinement). The four machinery modules, the catalog and every unclassified module
  still plan GLOBAL (machinery and catalog with the D26 sweep); tests (except
  `conftest.py`), fixtures, the two documents, `gate_timing.py` and a digest-neutral
  `worlds.py` plan bounded. Budget a sweep for any AP that touches the machinery or the
  catalog.
- **`live` is deselected from every development and integration gate**
  (`execution.py:131-145`). Evidence that only runs under `live` is asserted by no gate:
  the Epoptis `live_tests/` (§2).
- **The state bracket watches the three `%TEMP%` roots too, in both directions.**
  `gepetto-node-trace`, `gepetto-t3` and `gepetto-gate-timing` are machine-global and
  outside every worktree. The machinery writes only into `lane-<id>[-elevated]` subtrees
  and the bracket excludes other lanes' subtrees by rule. Accepted residual: a TEST that
  writes into another lane's subtree goes unseen; a top-level entry is still drift.
- **T3 brackets the primary worktree.** A T3 batch snapshots the candidate worktree's
  `Gepetto/**/data`, where the services run from; a service writing there during a T3
  batch BLOCKS it, exactly as another lane's gate does on the `%TEMP%` roots. Re-run, or
  stop the writer, rather than widen the bracket.
- **The `tempfile.tempdir` redirect covers all three E3 test packages, environment
  included.** `E3/quality/tests/`, `E3/tests/` and `devtools/tests/` import the same
  fixture. Patching `tempfile.tempdir` alone redirects the interpreter and nothing it
  spawns: a test that drives real gate batches would have its children resolve the true
  `%TEMP%`, writing node traces and rows into the operator's timing store and evicting
  real rows from its window of 3. The fixture sets `TMPDIR`/`TEMP`/`TMP` as well; a test
  whose subject is the true root opts out by requesting `real_temp_root`.
- **A Family's declared fallback owner must be an owner `owner_for_path` can return for
  the subtree it claims.** The E3 boundary names `Gepetto/Epoptis/`, `Gepetto/persistence/`,
  `Gepetto/E3/tests/` and `Gepetto/E3/comms_harness/` for that reason; `complete` is
  unchanged by it, because every such path is bound by a Family trigger, which
  `owner_for_path` is never reached for — the reason code and the owner are true if a
  binding ever narrows. A surface with no owner declares `fallback=GLOBAL`, which is how
  `Gepetto/E3/quality/` stays deliberately unmapped without an exemption list. Held by
  `test_devinfra_catalog.py::TestFallbackOwnersAreReachable`.
- **Reviewed material consumer relations have terminal dispositions and required
  foreign assertions execute.** The consumer-containment ledger covers the producer roots
  (`PRODUCER_ROOTS`: bootstrap, device_agents, mainhost_lifecycle, profiles, registry)
  plus the extra and internal relations (producers under `M2/flow`, `EC/file_service`,
  `persistence/state_root.py`, `E3/devtools/dep_surface.py`,
  `device_agents/deploy/binding.py`) against every reviewed consumer (`RELATIONS`,
  `BL152_RELATIONS`). Live import-edge parity detects
  new unreviewed relations; producer plans bind the required foreign assertions without
  widening consumer-root triggers. Lost-member controls keep this closure enforceable in
  `tests/test_consumer_containment.py`:
  `test_no_new_external_production_relation_can_hide_behind_complete_true`,
  `test_every_reviewed_relation_selects_its_foreign_assertion`,
  `test_foreign_members_never_widen_consumer_root_triggers`,
  `test_losing_foreign_assertions_is_red`.
- **The ledger questions a boundary; it does not certify one.** A bounded T1 never
  selects the devinfra Families that hold the ledgers — `master.md` §6.1's named failure
  mode — so an unreviewed cross-root edge can ship through any number of T1-planned
  changes unseen. A wrong boundary is **narrowed rather than reviewed** (e.g. a consumer
  asks a package for its registration instead of naming its emitter modules). The
  standing rule: a WO that adds an import across a capability root runs the two ledger
  tests in its T0 loop and justifies the edge as the right boundary, not merely as the
  one its concept produced.
- **A Family claim on another owner's test file is a real cost, and must be a real
  consumer.** A trigger on a foreign test module that imports nothing of the Family's
  owner cannot fail for that owner's reason, yet makes the foreign test plan T2 over the
  Family's whole closure where its siblings plan T1. `m2.config_dynamic_endpoint` does not
  claim `EC/bootstrap/tests/test_ports.py`; the M2 half of the port contract is proven by
  `test_service_config.py`, an ORACLE of the same Family. Held by
  `test_m2_catalog.py::TestPortsIsNoLongerAnM2Surface`.
- **`epoptis.dependency_reporting` selects its whole offline test directory.** A
  file-level member of a module that mixes `live` and offline tests is credited with
  evidence the gate never runs, so no module mixes them: every `live` node in the package
  sits in `dependency_reporting/live_tests/`, the offline directory is claimed by one
  member the way the persistence and drill trees are, and a test written later is
  covered the day it lands. The 11 unregistered nodes in the inventory are that live
  directory, and no required member claims them. Held at run time by E4 (a live node
  inside the offline directory is a silent deselection under `-m "not live"`) and at T3
  by the ownership census (a node in neither directory is unowned).
- **`PYTEST_XDIST_AUTO_NUM_WORKERS` is not guarded by the wrapper**, and it overrides
  `-n auto`. Provider children are protected only incidentally, by the `PYTEST_XDIST_`
  prefix sweep in `provider_environment` (`member_coverage.py:643-645`), whose stated
  purpose is a different one. A T0 `-Command` child is not protected at all.
- **Timing is never evidence.** The store is diagnostic by design (`gate_timing.py` module
  docstring); a `no baseline`, `basis changed` or `store blocked` report is an answer, not a
  failure, and the window is exactly 3 runs per basis (`gate_timing.WINDOW`). The one
  gate-relevant use is the provider timeout bound, and it only ever raises a bound above
  its floor.

---

## 10. Catalog map

The map is `docs/quality/CATALOG_MAP.md`: every Family in the live catalog, one row
each, grouped by owner, with its evidence category, observation scope, disposition, edge
quality, fallback, trigger surface and declared property.

It is **generated, never written** — `gepetto_devinfra/quality/catalog_map.py` renders it and
`tests/quality/test_catalog_map.py` regenerates it and refuses any difference — and it is
therefore machine-consumed, so an edit to it is gated:

    python -m gepetto_devinfra.quality.catalog_map --product-root <product> --product-python <canonical-python> --write

It lives in its own file so that this sheet can stay documentation-only
(`planner.documentation_only`): a machine-consumed document keeps a dedicated oracle
Family and earns a gate (§4 rule 1), and a map embedded here would make every line of
prose cost one.

## Evidence domain and omission contract

| Family | Evidence category | Observation scope | Protected property |
|---|---|---|---|
| dev.release_tooling | PRODUCT | NOT_ASSESSED | Product release materialization, integrity and activation safety. The dev. ID and neighboring gate tests do not make it DevInfra evidence. |
| epoptis.dependency_reporting | PRODUCT | NOT_ASSESSED | Product dependency observation/declaration/world truth. Gate invocation does not change the protected domain. |
| epoptis.real_observation_contract | PRODUCT | NOT_ASSESSED | Product reporter real-host readings and observation fidelity. |

Only these three categories and their mandatory scope normalizations change. Contracts retain the existing PRODUCT/NOT_ASSESSED pairing. IDs, property text, triggers, members, providers, owner/reach boundaries and all routing fields are unchanged. Full registry map-context digest changes from `sha256:a18f8ced77c00f58f71a6f9d91ede7d55a356d4846fa27766b075f38f7183923` to `sha256:6ee888b20e9e89ec5eea30912d88f47af042831dfc6e83492a28372119df1c42`.

Observation scope is not read by trigger matching or member routing. Its one planner read is in the existing omission predicate, after a DEVINFRA category check; all three corrected PRODUCT families fail that check regardless of scope. Other reads validate/serialize declarations or render evidence documentation.

The planner algorithm is unchanged. Let C={dev.release_tooling, epoptis.dependency_reporting, epoptis.real_observation_contract} and R be reached families. The exact changed omission cases are R intersect C nonempty and every family in R outside C already PRODUCT. Before, the incorrect DEVINFRA reach blocked omission; now the PRODUCT-only reach permits the same 23 eligible DevInfra supplements to be omitted. This includes each singleton, every nonempty subset of C, and those subsets with any other PRODUCT families. If R also reaches any remaining DEVINFRA, ASSESSMENT or CROSS family, omission remains blocked. Empty reach and reaches disjoint from C are unchanged. None of the corrected families was itself eligible for omission before; the eligible set is identical. This is the existing proportionality policy effect, not a trigger/member-routing change.

Plans bind the new catalog digest and therefore have new identities; old catalog-bound evidence cannot be silently reused. When a batch contains any corrected family, execution.family_domains labels it product rather than devinfra in evidence/timing metadata. The regenerated map displays product and no assessed scope for those rows. No plan/receipt/run-state schema changes, acceptance plans or live planner runs are introduced.

Category-domain containment uses the same unchanged planner lookup: domain_family_ids(PRODUCT) gains exactly the three corrected families, DEVINFRA loses exactly those three, and CROSS/ASSESSMENT sets are unchanged. Existing domain-GLOBAL containment therefore follows the corrected evidence labels. Trigger/member/provider and owner/reach declarations remain identical.

## Evidence-domain acceptance and consumer-map handoff

All 111 declared properties were reviewed; no further family's declared property contradicts its category. Final distribution: 74 PRODUCT, 34 DEVINFRA, 2 ASSESSMENT, 1 CROSS. The full registry diff contains exactly six fields: the three approved categories and their three mandatory scope normalizations; every other registry field is identical.

Focused T0: locked sync PASS; 333 nodes PASS in 73.64s across test_quality_contracts (65), test_evidence_category (38), test_devinfra_catalog (145), test_quality_refinement (43), test_catalog_map (24), test_cross_domain_catalog (18). Collection only: 2,208 = 2,201 +7 new product-property/prefix/true-DevInfra regression nodes. No full suite. The catalog collection proof measures the four AP-3a split classes at the tool location, preserving logical catalog identities and marker declarations; its root collection uses the real root provider's existing WORLD_ROOTS exclusions.

PM authorized an equivalent consumer-map proof instead of byte identity against the stale committed product JSON. The final AP-4 tree owns refresh after MOVE/scaffolding deletion. The product JSON remains untouched (531,707 bytes; SHA256 420843c0bacbe8677d660b0de2345abc92a1a2e51dae3c8839ae5185cf3b2fe6). Current generated bytes: 532,368; SHA256 b94e03466563a585325c3715561119330dcc66f0eb79850f561bcae27e3dbc4c.

| Replacement proof | Result |
|---|---|
| consumer_map.py source since a1f66a9b9943409967ca9e4be6cd1aa1e980b887 | Byte-identical; SHA256 554b5461b427918cea01a77218d4a685f771008416a1f3cab5fdb36e081ba9da. |
| catalog_map.py source since same revision | Byte-identical; SHA256 497867649e2c4b689e056f4cc1dee51634cf996ef3a15988f4b8f7400903d9fd. |
| Complete JSON delta | Exact asserted transformation: three AP-3a module additions (product_fixtures.py, retained_independence.py, test_dep_surface_devinfra.py); eight existing importer rows reflecting their fixture/split closure; root pytest attribution replaces the old dep_surface test importer and adds product_fixtures/new split test. Every other JSON value is identical. |
| Category independence | Rebuilt identical generated bytes with both public/catalog representative_catalog factories disabled and proved neither was consulted. Generator inputs remain product tree, ownership inventory and world metadata, not evidence categories. |

Product Epoptis declarations/pins require no current edit: the one executable MOVE-related anchor still resolves to the retained wrapper; Final ownership follows concept §3.6 and repository declarations in code. Product tests/EOL T0 are therefore not applicable to this WO. No product gate, live planner, acceptance plan or schema change.


## BL-171 WO-4-D1 — candidate evidence worlds

Catalog schema v2 requires digest-bound repository world and physical selector for every trigger/member; unknown or missing worlds refuse, with no catalog-v1 compatibility. Plan v3, receipt v2 and run-state v1 are unchanged. Product planning excludes pure tool self-test families; explicit candidate-facing projections retain ownership, consumer-map parity, candidate catalog guards, real candidate hooks. Engine aggregate families remain Lane-9 self-proof; their candidate guard constituents are mapped node-by-node in docs/quality/REPOSITORY_WORLDS.md. Product and tool tools/dev-lanes.FACT_SHEET.md are distinct entities.

Tool-owned candidate guards run from the verified run-bound export, under the product-world interpreter, with explicit --product-root/--product-python and --gepetto-product-oracle. Child pytest loads the tool trace plugin explicitly; tool node IDs are qualified devinfra/<physical selector>, candidate IDs stay candidate-relative. Full candidate pytest never substitutes tool-world guards and excludes legacy MOVE self-tests by declared path or class, retaining M2 product comms nodes. Lane-9 direct pytest still collects all projected-out engine tests. No product hooks/launchers or consumer-map JSON are edited by WO-4-D1.

WO-4-D1 scoped-routing ruling: 16 explicit dev.quality_catalog.<domain> guard families bind exactly one candidate domain each; dev.quality_catalog keeps only the whole-tree Python graph projection. All original family/member/trigger/edge declarations remain intact. Catalog-v2 complete_guard_trigger is digest-bound and supplemental; it cannot satisfy ownership mapping. Plan v3 / receipt v2 / run-state v1 remain unchanged. Exact IDs, properties, domains and node census: docs/quality/REPOSITORY_WORLDS.md.

### WO-4-D1 final contract

Catalog v2; strict explicit product-candidate/devinfra addresses and projected node selectors; plan v3 / receipt v2 / run-state v1 unchanged. Product view: 97 of 127 families, including 20 DEVINFRA candidate-facing declarations; 30 pure tool families remain self-proof only. Original 34 DEVINFRA family fields unchanged; 16 approved additions = dev.quality_catalog.<domain> guards. Exact classification, protected domains, source anchors, overlap recommendations and node mapping: docs/quality/REPOSITORY_WORLDS.md. No cost/duplication recommendation is a routing rule.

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

## Current product shape — WO-4-D2

Product MOVE originals are removed (ownership: concept §3.6 + code); the product
keeps its committed consumer map, ownership inventory, three worlds/locks, release and
retained tests, comms harness, hooks and thin launchers. Product launcher documentation is
a short reference to this tool's controller truth. No live activation is performed.
Physical catalog members and documentation consumers resolve from their declared world;
logical member IDs are stable. Catalog digest (map context):
sha256:06546d3a8270ffcf31ac6d0a52798d17d2508081d2ec5373832bb5a059585adf.
Only one generator-address declaration changed; schemas/routing/family declarations did not.
Direct product T0 uses its canonical interpreter, not an unactivated launcher.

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
