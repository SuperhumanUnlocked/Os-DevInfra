# Quality engine — behaviour reference

## Scope and authority

This sheet describes **executable Test Center behaviour**, not authorization: approved scope, cadence and acceptance come from the issued work order (optional PM pointer: `<PMRoot>\master.md` §6). Where this sheet and the source disagree, the source wins. Neighbours:

| Topic | Owner |
|---|---|
| Activation, immutable exports, dev-tool parity | root `FACT_SHEET.md` |
| Repository worlds, physical selectors, world recovery | [REPOSITORY_WORLDS.md](REPOSITORY_WORLDS.md) |
| T3 controller (`dev-lanes`) | `tools/dev-lanes.FACT_SHEET.md` |
| Test-justification reporting | `os_devinfra/test_justification/FACT_SHEET.md` |
| Live Families, triggers, domains, scopes, dispositions | the catalog, rendered on demand (§10) |

Read only the sections a task needs. Symbol references (`module.symbol`) are stable; counts are not pinned here.

---

## 1. What this is

The quality engine is the package `os_devinfra.quality`, executed only from the verified selected DevInfra export, never from a mutable checkout or a Product tree. Under the logical package `os_organism/E3/quality/` a Product candidate holds exactly one file, the consumer map `catalog_consumers.json` (§2).

It is a **library**. A gate is three moves: build a ChangeSet, plan it against the candidate catalog, execute the plan's batches through the wrapper. There is no development-plan command: the owning PM/EX calls the API (§3) and writes the plan outside the worktree.

- The planner emits `T1` or `T2` only. `GateLevel` is `T1`/`T2`/`T3`, and `validate_development_plan` refuses any other level in a development plan. T3 is the separate integration lifecycle (§3).
- `T0` is not a planner concept. It is a `tools/lane-exec.ps1` label: a basetemp and an xdist heuristic (§6), with no plan and no completeness claim.
- Product owns proof declarations (slot tags) and the consumer map. DevInfra owns slot policy, required roles, independent legs, gate eligibility and the planning rules. A Product tag declares membership only and cannot weaken an obligation.

---

## 2. Boundaries and sources of truth

| Source | Where | Authoritative for |
|---|---|---|
| **Catalog** | `catalog.candidate_catalog` (production), `catalog.representative_catalog` | Families, triggers, members, provider contexts, owner boundaries, irrelevant surfaces. Built in process from the Family factories (`catalog_s1`, `catalog_m2`, `catalog_devinfra`, `catalog_scoped`, `catalog_shared`, `catalog_bootstrap`, `catalog_capabilities`, the assessment and UI Families in `catalog.py`, residual owner Families in `catalog_owners`), then cohort members (§3). There is no catalog file. |
| **Consumer map** | `os_organism/E3/quality/catalog_consumers.json` (Product) | Import edges (§4). Product-owned, generated, never hand-edited. Generator: `python -m os_devinfra.quality.consumer_map --product-root <product> --product-python <canonical-python> --check` (read-only, the default); only `--write` publishes, `--output` alone is no write authority. |
| **Ownership inventory** | `os_organism/E3/devtools/ownership_inventory.json` (Product) | Declared debt of nodes no Family claims. Hand-edited by design, shrink-only. |
| **Timing store** | `<Product Git common dir>\gepetto-devinfra\timing\gate-timing.sqlite3` (`gate_timing.store_path(product_root)`) | Rolling gate cost. **Diagnostic**; its one gate-relevant use is the provider timeout bound (§5). |

**Content addressing.** `catalog.digest` (over `EvidenceCatalog.to_dict`) feeds the ChangeSet, the plan and every receipt, so a catalog that moved invalidates plans built before it. Its inputs are of two kinds:
- **Export modules**: the Family factories, slot policy, `worlds.py` and `devtools/dep_surface.py`. They change only with an export activation.
- **Candidate-derived content**: each Family's resolved cohort members and the `CohortRecord`s (`cohort_inventory_digest`). A Product change that alters a resolved member or a cohort record (a tag, a test under a slot root or a cohort owner root, a node's tier) moves the digest.

No planner path rule binds a Product path to the digest. Product bytes that no cohort reads do not move it.

Provider categories: `pytest`, `pytest_elevated`, `full_pytest`, `powershell_smoke`, `node_test`, `pytest_assessment`. Full pytest is a policy/substitution batch, not a Family member.

### Evidence domains, observation scope and disposition

**Domain** (`EvidenceFamily.evidence_category`, `contracts.EvidenceCategory`): `product`, `devinfra`, `assessment`, or `cross`.
- The domain follows the Family's **ORACLE** members. `tests/quality/test_evidence_category.py::_derive` classifies the paths they run and refuses any declared value that differs; WIRING and NON_VACUITY members do not move it.
- A path of another domain that must re-run the Family is a **trigger** or a consumer-map reach edge, not a domain.
- Classification of an oracle path:
  - under a `worlds.WORLD_ROOTS` root → `assessment`;
  - a non-test module or an entry-root declarer → its import region (product declarers: `bin/*`, `os_organism/bin/*`, `os_organism/EC/bootstrap/{facts,spawn}.py`, `tools/release/*.ps1`, `os_organism/Epoptis/**/*.ps1`; devinfra: `tools/*.ps1`);
  - a test file or other path → the tree it sits in; in the mixed `os_organism/` root, the modules and paths it references.
- **`cross` is declared, never derived.** A P6 oracle is one oracle whose paths have one role, so the rule cannot produce `cross`. The only `cross` Families are the entries of `catalog_devinfra.P6_CROSS_FAMILIES`, each with its reason. Today: `cross.world_lock_parity` (oracle `os_organism/E3/devtools/tests/test_dep_surface.py::TestWorldLockParity`, triggered by the root and Assessment `pyproject.toml`/`uv.lock`), because one assertion constrains both worlds.

**Observation scope** (`contracts.ObservationScope`): `bounded` | `repo_wide` | `not_assessed`. Required, and one of the first two, exactly on `devinfra` and `assessment` Families; refused elsewhere. Declared, and only ever refutable by the detector in `test_evidence_category.py`.

**Omission** (T3 only; `planner.omissible_family_ids`, `eligible_for_omission`, `_narrowable`): only a `devinfra` + `bounded` Family with an independent closure proof, when candidate reach is proven product-only and the invocation actually narrows. Any reached non-product domain, empty reach, unproven closure or non-narrowable evidence stays included. Candidate-bound product Full pytest is never omitted. Domain-GLOBAL in development planning is §4.

**Disposition** (`contracts.Disposition`, declared once in `catalog.FAMILY_DISPOSITIONS`): `KEEP`, `RECLASSIFY`, `SPLIT`, `NARROW` on live Families; `MERGE`/`RETIRE` leave the catalog. An entry naming no live Family refuses the catalog. Catalog identity (moves the digest), **not a planner input**.

**Proof strength.** `semantic_proof_required` demands a required member that is both `ORACLE` and `INDEPENDENT`; `non_vacuity_required` demands a required `NON_VACUITY` member (`contracts.require_family_evidence`, checked on every catalog built or loaded). A `DIAGNOSTIC` member may never be required, and a `SELF_DERIVED` member may never be an oracle (checked when the member is built). A catalog that breaks any of these does not load.

**Owner boundaries.** `complete=True`: `M2`, `S1`, `EC.Bootstrap`, `EC.Contracts`, `EC.DeviceAgents`, `EC.MainHostLifecycle`, `EC.Profiles`, `EC.Registry`, `EC.Router`, `EC.UI`, `EC.WorkerBee`, `Gepetto.Config` (owner id retained by ruling), `MK`, `E3.DevTools`, `E3.CommsHarness`. `complete=False`: `E3`.
- Only a complete boundary can contain a T2. Under an incomplete boundary a surface falls through to domain-GLOBAL or GLOBAL (§4).
- `peer_family_ids` is set for two boundaries only. `S1` names the M2 governance peers and `epoptis.observer_control` (`catalog.S1_BOUNDARY_PEERS`): S1 hosts their transports, while semantic ownership stays with M2 and E3. `E3.DevTools` names `cross.world_lock_parity` and `dev.release_tooling`. A peer is evidence located in the owner, never borrowed coverage (`test_s1_catalog.py::TestS1CompletenessPartition`).
- A Family's declared fallback owner must be one `owner_for_path` can return for its subtree. The E3 boundary therefore names `os_organism/Epoptis/`, `os_organism/persistence/`, `os_organism/E3/tests/` and `os_organism/E3/comms_harness/` (`test_devinfra_catalog.py::TestFallbackOwnersAreReachable`). A surface with no owner declares `fallback=GLOBAL`.

**Exact triggers outside a boundary.** Plan bounded, not `UNMAPPED_CHANGED_PATH`:

| Path | Families |
|---|---|
| `os_organism/EC/caddy/Caddyfile` | `ec_bootstrap.start_decision_core` (placeholders == `facts._CADDY_ENV`), `ec_ui.runtime` (C1 policy) |
| `os_organism/setup.ps1` | `persistence.managed_database_lifecycle` |
| `.python-version` | `dev.release_tooling` |
| `bin/os.cmd`, `bin/os-mcp.cmd` | `ec_bootstrap.start_decision_core` |

**Capability contract** (`catalog_capabilities.py`): one Family per capability. Its ORACLE member is exactly the module root, and there is exactly one. WIRING members must be `INDEPENDENT` and lie outside the prefix. Completeness is structural (prefix trigger plus directory member), so a file added under the prefix is triggered and executed the day it lands. A capability that is also a library needs a second, cross-domain Family for its outside consumers (`cross.worker_tool_surface`, `cross.governance_library_surface`).

**Repository worlds and tool oracles.**
- Every trigger and member carries a declared repository world and physical selector. Absent or unknown bindings refuse (`REPOSITORY_WORLDS.md` owns the mapping).
- Candidate-facing DevInfra oracles run from the verified export against the explicit product root and interpreter, with `devinfra/`-qualified node ids. Product Full pytest cannot replace required tool-world oracle evidence; an absent or skipped-only required selector refuses acceptance.
- Tool-world batches pass `--rootdir <product root>`, so pytest loads the Product `pytest.ini` (`strict_markers`), not DevInfra's `pyproject.toml`. Every marker a DevInfra test uses must be registered there or by a DevInfra conftest (`process`: `tests/devtools/conftest.py`, `tests/drills/conftest.py`).
- DevInfra self-test Families (`dev.*`, among them `dev.quality_engine_core` and `dev.quality_catalog`) are tool-world and never enter a Product plan.

**Live-only evidence.** No required Product member declares `live`. Every Full-pytest batch deselects `live` (§5), so a `live` node would run in no gate.

---

## 3. Candidate catalog and entry points

### Entry points

| Call | Module |
|---|---|
| `candidate_catalog(context, product_root, canonical_python)` | `catalog` |
| `representative_catalog(context, inventory=...)`; `policy_catalog(context)` | `catalog` |
| `collect_development_changeset(...)` | `source` |
| `collect_committed_changeset(root, digest, *, base, tip)`; `committed_source_identity(...)` | `source` |
| `plan_worktree(root, catalog, *, notes=None)`; `plan_committed_range(root, catalog, *, base, tip, notes=None)`; `plan_development(changeset, catalog, ..., notes=None)` | `planner` |
| `plan_notes(catalog, consumers, changeset, product_root)`; `committed_consumer_map(root)` | `planner` |
| `t3_evidence_notes(catalog, plan, inventory)`; `candidate_inventory(catalog)` | `planner`; `catalog` |
| `validate_development_plan`; `execute_plan_batch`; `validate_plan_satisfaction` | `execution` |
| one T1/T2 batch | `execution._cli` (called by `tools/lane-exec.ps1`) |
| T3 | `integration.plan_integration`, `execute_integration_batch` (controller: `dev-lanes`) |

The public names are re-exported lazily by `os_devinfra/quality/__init__.py` (`__all__`).

**Inspection without authority.** `qualification.qualify_development` / `qualify_integration` run the productive planner's selection computation with the normal verified input readers. They return a `QualificationResult` with `qualification_only=true`, `execution_authority=none` and an engine-content fingerprint, never a VERIFIED export or run identity. Productive planning still enforces the selected-export identity.

### Candidate inventory (`consumer_nodes.collect_inventory(product_root, canonical_python, slots)`)

Every production catalog build collects the candidate's inventory once (`catalog.candidate_catalog`) and resolves every cohort from it. Any collection or resolver refusal refuses the catalog; there is no fallback. Callers: `execution._cli` (each T1/T2 batch rebuilds the plan's catalog), `integration._catalog` (T3), and a development-plan caller (`candidate_catalog` then `planner.plan_worktree`).

- **Python worlds.** Each world is collected whole, in its own interpreter, with `--collect-only -n 0`, no addopts and no cache provider. The root world uses Full pytest's scope (`os_organism` with every world root `--ignore`d); each declared world collects its own root. Both load the product root's pytest configuration.
- **Per node:** world, node id, sorted unique `os_organism_proof` slots (from `item.iter_markers`: module, class, function and inherited marks), and effective `tier_b`. Untagged nodes are included.
- **Slot syntax.** Exactly one positional `str` matching `SLOT_ID` (dotted lowercase, at most `SLOT_ID_MAX` characters), no keywords, naming a slot of the (grammar-checked) policy. The literal `os_organism_proof("<slot>")` must appear in the node's own module file. This is a byte search, so a slot inherited from a base class in another module refuses.
- **Node.** `*.test.js` under `NODE_TEST_ROOTS` are read as bytes, never evaluated. Tags are `// @os-organism-proof <slot-id>` lines, one slot each, in the leading comment/blank header of at most `NODE_HEADER_LINES` lines. An untagged `.test.js` outside those roots is not inventoried.
- **Spelling.** Only `os_organism_proof` / `// @os-organism-proof` are read (`consumer_nodes.PROOF_MARKERS`).
- **Budget and identity.** One `INVENTORY_TIMEOUT` (110 s) covers all world collections; the owned process tree is killed when it runs out. Source identity is taken first and rechecked after each world and at the end; each world's identity is rechecked after its collection. Measured cost on the Product: about 25–53 s per inventory, paid once per plan and once more per batch command.
  - **Timeout text (BL-206 AP-A2).** The deadline is checked where it always was: before each world collection, and as that collection's bound. A timeout names the measured phase running when the deadline passed, where the run stopped (when a collection was killed, or before one started), the total and unattributed seconds, and the seconds of every phase so far: `source hash`, `child environment`, `<world> world identity`, `<world> world collection`, `<world> world inventory read`, `<world> world validation`, `source re-hash after <world> world`, `<world> world identity re-hash` (`consumer_nodes._PhaseClock`, measurement only). If the deadline passed between phases (world scope, temporary directory, loop overhead), the message says the budget ran out outside the measured phases and never names a collection that did not start. The text arrives behind `CONSUMER_COLLECTION_UNAVAILABLE: `, because the outer handler rewraps every `ContractError` (pre-existing).
- Requested-module `collect_consumers` keeps its own `COLLECTION_TIMEOUT` (30 s) and cache.

| Refusal | Cause |
|---|---|
| `CONSUMER_INVENTORY_POLICY_INVALID` | a supplied policy slot is not a valid slot id |
| `CONSUMER_INVENTORY_SLOT_MALFORMED` | non-`str` argument, wrong arity, keyword, grammar or length violation |
| `CONSUMER_INVENTORY_SLOT_NOT_LITERAL` | slot not written literally in the node's module (variable, expression, imported or hook-added mark) |
| `CONSUMER_INVENTORY_SLOT_UNKNOWN` | a Python or Node slot absent from the policy |
| `CONSUMER_INVENTORY_NODE_HEADER_MALFORMED` / `_DUPLICATE` | malformed tag line or tag outside the header / the same slot twice in one file |
| `CONSUMER_INVENTORY_NODE_UNREADABLE` | a Node test file is not UTF-8 readable (also: a tracked file deleted in the worktree but still in the index; stage or commit the deletion) |
| `CONSUMER_INVENTORY_OUTSIDE_ROOT` | a Python node outside its world's roots, or a tagged `.test.js` outside `NODE_TEST_ROOTS` |
| `CONSUMER_INVENTORY_BINDING_MISMATCH` / `_INVALID` / `_PARTIAL` / `_EMPTY` / `_DUPLICATE` | collector output for another root, interpreter, world, source, nonce, scope or mode; malformed fields or a `tier_b`/proof flag that disagrees with the markers; errors, deselection or initial ≠ final items; no node; a duplicate JSON key |
| `CONSUMER_COLLECTION_FAILED` / `_TIMEOUT` / `_SOURCE_CHANGED` / `_WORLD_CHANGED` / `_UNAVAILABLE` | non-zero collection exit (errors, strict-marker refusals), budget exhausted, source or world identity moved, OS/parse failure |

### Proof slots and cohorts (`proof_slots.py`, `catalog_slots.py`, `catalog_cohorts.py`)

- **Policy is export-owned data.** `proof_slots.COHORTS` / `SLOTS` hold, per slot: Families, role, provider, world, allowed roots, `kind`, `derivation`, `ruling`. C1's slots are `proof_slots.C1_SLOTS`; every other slot is a row of `catalog_slots.SLOT_ROWS`. `validate_policy` refuses a malformed entry (`SLOT_POLICY_INVALID`) before any use.
- **Cohorts.** C1 (EC.UI) plus `catalog_slots.AP4_COHORTS`, all mode `DYNAMIC`, all resolved from the candidate's inventory at every build. A cohort is policy data alone; there is no per-cohort builder. Family metadata (property, owner, triggers, category, edge, fallback, disposition) stays in the factories. `catalog_cohorts.apply_cohorts` adds each cohort's resolved members to the Families its slots name, in cohort order. A Family no cohort names keeps its factory members: DevInfra self-test Families and the technical Product pin `e3.comms_harness_capture` with its Full-pytest exclusions.
- **Slot kinds.**
  - A `tag` slot resolves the candidate's tags inside its allowed root; a file, class or function binding is a module, class or function tag at that granularity.
  - A `root` slot resolves every collected node of its world under its one root, untagged (a whole-directory binding). Tagging it refuses (`SLOT_NOT_TAGGABLE`).
  - Assessment-world slots (`pytest_assessment`) resolve from the Assessment world's collection.
- **Granularity.** A slot is one independently necessary evidence obligation, not a test implementation. Default: one slot per Family and role (ORACLE, WIRING, NON_VACUITY stay apart). A separate slot exists only for (a) another owner or world, (b) an obligation the catalog source names, or (c) a refusal proof beside a positive one. One slot may span several carriers; a root slot cannot share a slot with tag carriers.
- **Naming.** C1 ids stay. Elsewhere `<family_id>.<role>`, plus `.<obligation>` for a separate slot (the owner root or world for (a), the named obligation for (b), `refusal` for (c)). Never a file, class or function name; no digest suffixes. A test serving several slots carries one tag per slot.
- **Carriers.** Tag at the coarsest correct carrier: a module tag only when every node of the file belongs to that one slot, else a class or function tag. Every tag is effective; an undefined slot id refuses (`SLOT_UNKNOWN`), including a mode-like tag.
- **Member ids.** Provider prefix plus the one path, file or node prefix its selectors share. Selectors compact to a whole file, class or parametrized function when every collected node of it is selected. Members of one Family under one shared prefix get `#<slot id>` (and `#tier_b` for a slot's T3-only part); two slots selecting the same nodes refuse (`SLOT_MEMBER_COLLISION`). Node members are addressed by their declared `product_selectors` (`execution.node_addressed_batch`) for launch and per-file verdict.
- **Gates.**
  - A slot is required at every gate where it has runnable nodes.
  - A wholly `tier_b` slot binds at T3 only (`ALL_TIER_B` in `not_required_t1_t2`, `deselected_markers=("tier_b",)`), and is not refused.
  - A slot over several carriers keeps each wholly `tier_b` carrier as a T3-only member, so merging carriers never moves a T3-only test into T1/T2.
  - Mixed tiers bind T1–T3, and execution's tier deselection runs the T1/T2 part.
  - The factory proves each member's binding (`member_is_bound`) equals its resolved gates (`COHORT_GATE_BINDING_MISMATCH`).

| C1 slot | Provider / world | Families | Role | Allowed root |
|---|---|---|---|---|
| `ec_ui.{behavior,completion,pending,runtime}.oracle` | `node_test` / node | its one `ec_ui.<key>` | oracle | `os_organism/EC/ui` |
| `ec_ui.ledger.wiring` | `pytest` / root | all four | wiring | `os_organism/EC/ui/tests` |
| `ec_ui.router_launch.wiring` | `pytest` / root | `ec_ui.behavior`, `ec_ui.runtime` | wiring | `os_organism/EC/router/tests` |

- **C1 triggers.** All four Families trigger on `os_organism/EC/ui/**`; `ec_ui.runtime` also on the Caddyfile. A non-empty residual triggers on the prefix.
- **Residual (owner-root cohorts, i.e. C1).** Untagged pytest nodes under the owner root become residual members, one per world (`pytest:<root>`); untagged `*.test.js` become `node_test:<root>`. `require_cohort_census` recounts from the inventory independently of the resolver: every node under the root is in a slot member or the residual, and the residual is exactly the untagged nodes. A proven-empty residual is omitted (the planner refuses a triggered Family with no executable member). `require_structural_ownership` skips a DYNAMIC owner, because the census proved it whole.
- **Catalog record.** `EvidenceCatalog.cohorts` holds one `CohortRecord` per cohort: cohort, mode, owner, residual Family, `inventory` (`cohort_inventory_digest` over every tagged node of the cohort's slots and every test under the owner root), `residual_empty_proven`, slots, `tier_b_only_slots`. The record is in `to_dict` and the digest, so the candidate's inventory is bound into `catalog.digest`; Product bytes a cohort does not read do not move it.
  - `require_cohort_records` runs on every build and load: proven empty ⇒ residual Family absent; not proven ⇒ present with members and an oracle.
  - A dropped record is caught by the digest every plan binds, not on load.
  - Each T1/T2 batch command prints what the plan does not claim (T3-only slots, an omitted empty residual) as `[NOTE] cohort C1: ...` lines (`CohortRecord.notices`).
- **Candidate-independent artifacts.** No committed DevInfra file or self-test may go stale because a candidate adds, moves or deletes a tagged test.
  - `catalog.policy_catalog(context)` builds every cohort from `proof_slots.policy_inventory()`, one canonical carrier per slot (`policy_carriers()`). It is a pure function of the export; the catalog map renders it (§10).
  - Self-tests use `tests/catalog_support.py`: `offline_catalog` resolves C1 from test-owned carriers and every other cohort from the configured reference Product's inventory; `reference_catalog` is that candidate's catalog unchanged.
  - `member_coverage.plant_member_stubs` plants one tagged carrier per slot for disposable T3 fixture repos.
- **A Product ref without a mandatory slot's tags cannot plan** under an export that defines the slot (`SLOT_EMPTY`, naming the slots and the remedy). Unknown tags refuse under an older export. Plan an older incompatible ref only with its compatible export, coordinated by the PL; exports are never selected by Product revision.
- **Determinism.** Every tag is checked first, in sorted order, before anything resolves. Everything is sorted, so the same inventory gives an equal resolution and digest.

| Refusal | Cause |
|---|---|
| `SLOT_POLICY_INVALID` | duplicate cohort/slot, bad id, slot Family outside its cohort or on the residual, provider/world/root combination not allowed |
| `SLOT_COHORT_UNKNOWN` | `dynamic` names a cohort the policy does not define |
| `SLOT_UNKNOWN` | a Python or Node tag the policy does not define |
| `SLOT_NOT_TAGGABLE` / `SLOT_RULING_OPEN` | a tag naming a root slot; a cohort holding a slot whose ruling is open |
| `SLOT_PROVIDER_MISMATCH` | a pytest tag on a Node slot, or a Node header on a pytest slot |
| `SLOT_OUTSIDE_WORLD` / `SLOT_OUTSIDE_ROOT` | a pytest tag collected in another world; a tag outside every allowed root |
| `SLOT_EMPTY` | a slot with no tagged node or file (carrier removed or untagged) |
| `SLOT_MEMBER_COLLISION` | two slots resolve to the same member id in one Family |
| `COHORT_INVENTORY_INVALID` / `COHORT_INVENTORY_REQUIRED` | the inventory is not a `CandidateInventory`; `representative_catalog` without one (the test-justification reporter reads no Product and refuses this way by design) |
| `COHORT_CENSUS_INCOMPLETE` / `COHORT_RESIDUAL_CLAIM_FALSE` | a node under the owner root unowned, or a residual that is not exactly the untagged nodes; an empty claim the inventory contradicts |
| `COHORT_GATE_BINDING_MISMATCH` | a member's catalog binding differs from its resolved gates |
| `COHORT_RECORD_INVALID` | malformed record, a mode other than `DYNAMIC`, or a residual Family that is not the owner's |

Scoped Families with Product slots (all E3-owned PRODUCT evidence, no Product test path pinned):

| Family | Triggers | Edge / fallback | Slot |
|---|---|---|---|
| `epoptis.observer_control` | the Observer HTTP adapter, UI DTO and control executor under `os_organism/EC/file_service/` | INCOMPLETE / GLOBAL; S1 peer | `epoptis.observer_control.oracle` (tags under `EC/file_service/tests`) |
| `epoptis.database_reporting` | `os_organism/Epoptis/database_reporting/**` | DERIVABLE_COMPLETE / `OWNER:E3` | `epoptis.database_reporting.oracle` (root slot over its `tests`, untagged) |
| `epoptis.source_reporting` | `os_organism/Epoptis/source_reporting/**` (shared fixtures and their Python tests) and `tools/check_import_boundaries.py` (its domain test loads the file by path, so the consumer map has no edge). The Rust under `os_organism/Epoptis/observer/` belongs to no Family and plans GLOBAL | DERIVABLE_COMPLETE / `OWNER:E3` | `epoptis.source_reporting.oracle` (root slot over its `tests`, untagged) |

Proof: `tests/quality/test_candidate_inventory.py`, `test_proof_slots.py`, `test_cohort_mode.py` (real collection of a disposable tagged and untagged candidate), `test_ui_catalog.py` (UI planning and real Node execution).

### Slot delta report (`slot_delta.py`) — diagnostic only

Tests inside a slot are Product-owned and freely reorganizable, so a membership loss inside a slot is not refused; this report makes it visible. It authorizes, blocks and writes nothing in the Product, and no planner, execution or integration path calls it. The only blocking rule stays `SLOT_EMPTY`.

From `<DevInfraRoot>`:

    .venv/Scripts/python.exe -m os_devinfra.quality.slot_delta --product-root <root> --python <root>/.venv/Scripts/python.exe --base <commit> --json <out.json> [--base-python <python>] [--scratch <dir>]

- **Output.** Summary on stdout; JSON (`gepetto.slot_delta/1`, sorted, byte-identical on a rerun) written atomically to `--json`. Exit 0 for every completed report; exit 2 with `slot_delta: no report: <reason>` and no JSON when an inventory or the base checkout cannot be produced.
- **Compares** the Product root as it stands (HEAD, index, worktree) with `--base`, both as full inventories with `admit_undefined=True` (an undefined, well-formed slot id is reported, not refused). Every defined slot is covered. Tag-slot members are tagged nodes; root-slot members are every node under the root; Node files are `node:<path>`, Python nodes `<world>:<node id>`.
- **Reports** per changed slot: nodes removed and added, state per side (`empty`, `tier_b_only`, `runnable`), `became_empty` / `became_non_empty`, `tier_changed`. Also: nodes that lost all their tags or gained their first, and undefined slot ids.
- **Base without mutation.** Checked out into a new repository under `--scratch` (default: system temp) that borrows the Product's objects read-only through `.git/objects/info/alternates` and copies its `core.autocrlf`, `core.eol`, `core.symlinks`. Each world lock (`worlds.WORLD_DEPENDENCY_FILES`) is checked out in the line ending the Product's worktree holds it in, through the scratch repository's `.git/info/attributes` (`slot_delta.lock_line_endings`): `uv lock` writes LF whatever Git's settings, and the world rule compares exact bytes. Only the representation follows the worktree; the content is always the commit's, so a lock whose content differs from the commit's is still refused. A lock with mixed line endings, none, or none on disk keeps the Product's Git settings. The Product repository is only read: no checkout, stash or `worktree add`. Scratch is deleted afterwards.
- **Interpreters.** Both sides collect in the candidate's world interpreters; every base world lock must equal the candidate's, otherwise `... canonical world lock differs ...`. Pass `--base-python` with a Product tree that carries the base locks.
- **Limits.** A rename or move is one removal plus one addition. It does not judge whether a change keeps an obligation proven. Cost: two full inventories plus the checkout, about 60–70 s.

### Compatibility check (`compat_check.py`, BL-206 AP-B2) — diagnostic only

Before the PL activates DevInfra revision R, this states for each named Product candidate whether R can plan it. It is standalone (PL ruling): no gate, plan, receipt or Activate calls it, it takes no lock and binds to nothing. From any DevInfra checkout:

    .venv/Scripts/python.exe -B -m os_devinfra.quality.compat_check --devinfra-root <DevInfra repo> --revision <R> --json <out.json> --candidate "<lane root>" --python <lane root>/.venv/Scripts/python.exe --candidate "<lane root> at <commit>" --python <lane root>/.venv/Scripts/python.exe [--scratch <dir>]

- **Launcher and child.** The process started is only the launcher. It prints its own revision on the first line, labelled `(launcher only; decides nothing)`. It reads R from `--devinfra-root`, which is the source `revisions.build_export` archives R's committed blobs from. It builds R's export under scratch and runs `os_devinfra.quality.compat_check` of that export as a child, using the launcher's interpreter with `cwd` and `PYTHONPATH` set to the export. Every verdict and every reported identity comes from the child. The launcher alone reports every candidate NOT_CHECKED, with `no child result: <code>`, in these cases: `REVISION_NOT_COMMIT` (R is not a commit in the source; the line names the source), `EXPORT_BUILD_FAILED`, `REVISION_LACKS_CHECK` (R predates this check), `CHILD_FAILED`, `CHILD_RESULT_INVALID`, `CHILD_TIMEOUT` and `LAUNCHER_FAILED`.
- **Proof of the engine.** At start and again at end, the child proves three things: its own file is the export's; `revisions.verify_export(<source>, R, <export>)` passes; and every loaded `os_devinfra` module lies inside the export. If the start proof fails, every candidate is NOT_CHECKED with `EXPORT_PROOF_FAILED`. If the end proof fails, every verdict is withdrawn the same way, and the earlier verdict is kept as `withdrawn_verdict`. The export identity is pure content, so it is the identity Activate publishes for R in any Product.
- **Candidates.** Each one gets exactly one strict inventory through `catalog.candidate_catalog`: no admitted undefined slot and no relaxed rule. `"<lane root>"` is the working state: HEAD, index and worktree as they stand. Its identity is the source identity read before collection, plus `uncommitted` (`git status`, no optional locks). A collection whose source differs from that identity is NOT_CHECKED with `CONSUMER_COLLECTION_SOURCE_CHANGED`. A working candidate whose tags are refused gets one more source identity read, and no second inventory: a changed or unreadable source makes it NOT_CHECKED (`CONSUMER_COLLECTION_SOURCE_CHANGED` or the read failure), with the refusal kept as `withdrawn_refusal`. `"<lane root> at <commit>"` is resolved to the full commit id and checked out with `slot_delta.materialize_base` into scratch that borrows the lane's objects read-only. Both modes collect in the given lane interpreter's worlds. Candidates run one after another, and one candidate's failure never hides another's result.
- **Verdicts.** COMPATIBLE: the catalog builds. INCOMPATIBLE: the strict collection or slot resolution refuses the candidate's tags (`compat_check.INCOMPATIBLE_CODES`). The cause names the slots without a carrier (`SLOT_EMPTY`, all empty slots of the first cohort that refuses) or the unknown tag (`CONSUMER_INVENTORY_SLOT_UNKNOWN`, the first one the collection meets). The strict rules stop at the first refusal, so an INCOMPATIBLE cause may be incomplete: every INCOMPATIBLE candidate carries `complete: false` and a `note` in the JSON, and a `note:` line in the human output, saying that only the first refusal is shown and that further ones may follow after it is fixed. NOT_CHECKED: any other refusal, with its cause, for example `CONSUMER_INVENTORY_SLOT_NOT_LITERAL` for a file the rule cannot read, `WORLD_LOCK_MISMATCH`, `CONSUMER_COLLECTION_SOURCE_CHANGED`, `CONSUMER_COLLECTION_*`, `SLOT_DELTA_GIT` (an unresolved commit) or `GATE_ENVIRONMENT_REFUSED`. A wrapped refusal is judged by its innermost code; the wrapper is kept as `wrapped_by`.
- **Output.** Human output: the launcher line, a header (R, export identity, source, engine interpreter and version, proof at start and end), one line per candidate, and a `cause` line where one applies. A candidate line reads `<VERDICT> <lane root> mode=working|commit source=<identity> uncommitted=yes|no` or `commit=<full id>`, then `devinfra=<R> export=<identity> seconds=<n>`. The JSON `gepetto.compat_check/1` goes atomically to `--json`, with the same fields plus `launcher` and `scratch_removed`.
- **Exit.** 0 only when every candidate is COMPATIBLE. 2 when any candidate is NOT_CHECKED, or when scratch could not be removed. Otherwise 1.
- **Read-only, scratch.** The check uses Product repositories only through `rev-parse`, `ls-files`, `status`, `config --get`, a read of the world lock bytes (commit mode) and collection with `-p no:cacheprovider` and no bytecode. Their refs, index and worktree stay unchanged. Scratch (the export, every commit checkout and the child's result) is removed on every path. A child that is still running is killed first. The killed-child proof covers the child process only, not a collection subprocess still running under it.
- **Cost.** About 3 s for the export, plus one inventory per candidate (25–55 s on the Product).
- **Limits.**
  - It proves only that R can build the candidate's catalog. It does not prove consumer-map freshness, a plan for any change set, that a test passes, or that R's other entry points work (lane-exec, dev-lanes, PowerShell).
  - It builds catalogs only (`catalog.candidate_catalog` per candidate) and never passes batch admission. A check that a gate makes when it admits a batch is not part of its verdict.
  - Commit mode compares the world lock bytes of a scratch checkout with the lane's own. The checkout takes each world lock's line ending from the lane's worktree (`slot_delta.materialize_base`), so a lock that differs from a fresh checkout in line endings only answers. A lock whose content differs from the commit's (an unstaged edit, or a commit with another lock) gets NOT_CHECKED with `WORLD_LOCK_MISMATCH`, and so does a lock with mixed line endings that a fresh checkout does not reproduce.
  - A working candidate is a snapshot of its collection window. A change inside the window is caught; a change after it voids the verdict. Uncommitted changes are reported, not judged.
  - Equality with activation is content identity of R only. Binaries (`tools/bin`), run state, and an existing divergent export in a Product are outside it.
  - The engine interpreter is the caller's; R under another engine Python is not covered.
  - With no lock, activations or commits on a lane during the run are not excluded, beyond the source recheck.

Proof: `tests/quality/test_compat_check.py`.

### Committed-range mode

Committed work is planned straight from git. For a clean tree whose HEAD is the tip T and which descends from base B, the change set is git's tree diff B → T (`source.collect_committed_changeset`, a `CommittedChangeSet` of `RangeEntry` rows). Its identity is `contracts.committed_range_identity(B, T, catalog digest)` in the existing opaque `source_identity` of plan, receipt and attestation; no schema changed. The dirty collector is unchanged.

- **Over B, not HEAD.** `plan_committed_range` passes B to the dependency and consumer-map deltas; the comment-only check compares B with T. The range is collected again after the deltas (`COMMITTED_RANGE_MOVED` if it changed).
- **One collector.** Planning, the executor's probe before and after every provider run, and acceptance all use `committed_source_identity` with the same B and T. lane-exec passes `-CommittedBase`/`-CommittedTip` as `--committed-base`/`--committed-tip`; they go together or refuse (`COMMITTED_RANGE_ARGUMENTS`).

| Refusal | Cause |
|---|---|
| `COMMITTED_RANGE_TIP_INVALID` | T is not a full commit id |
| `COMMITTED_RANGE_HEAD_NOT_TIP` | HEAD is not T, also when it moves during collection or between probes; after a provider ran, the batch is `EXECUTION_ERROR` → BLOCKED |
| `COMMITTED_RANGE_BASE_UNRESOLVED` / `_BASE_NOT_ANCESTOR` | B names no commit / is not an ancestor of T |
| `COMMITTED_RANGE_NOT_CLEAN` | staged, unstaged or non-ignored untracked state (ignored files never refuse) |
| `COMMITTED_RANGE_EMPTY` | B = T, or the range nets to no tree change |

- **B and T are stated** as `committed range: base=<B> tip=<T> (OD5)` (`planner.committed_range_note`): first among `plan_notes` (printed as `[NOTE]` by the batch command), as the lead of every batch result (`ProviderResult.detail`, inside the receipt digest), and as lane-exec's `[*] Source: committed range base=<B> tip=<T>`. An `EvidencePlan` has no notes field.
- **Caller environment** (every plan and acceptance caller, committed or dirty):
  - the lane's canonical interpreter `<lane>\.venv\Scripts\python.exe`;
  - `PYTHONPATH=<export>` only, where `<export>` is the `export` field of `python -m os_devinfra.revisions resolve --repo-root <lane>` (`<git common dir>\gepetto-devinfra\<revision>`). The engine refuses any other origin, the mutable checkout included (`EXECUTED_EXPORT_MISMATCH`, `EXECUTED_MODULE_ORIGIN_MISMATCH`);
  - `OS_DEVINFRA_PRODUCT_ROOT=<lane>` (else `PRODUCT_ROOT_REQUIRED`);
  - `PYTHONDONTWRITEBYTECODE=1` (bytecode in the export breaks its content check, `EXPORT_CONTENT_MISMATCH`).

  lane-exec sets the last two for its child, and `PYTHONPATH` to the lane followed by the export.
- **Procedure.** Git is not touched.
  1. Plan with a caller script, e.g. `plan_committed.py`:

         import sys
         from pathlib import Path
         from os_devinfra.quality.catalog import candidate_catalog, candidate_inventory
         from os_devinfra.quality.contracts import ExecutionContext, PrivilegeLevel, serialize
         from os_devinfra.quality.planner import (
             committed_consumer_map, plan_committed_range, plan_notes, t3_evidence_notes)
         from os_devinfra.quality.source import collect_committed_changeset

         lane, base, tip, out, lane_id, owner = Path(sys.argv[1]).resolve(), *sys.argv[2:7]
         py = Path(sys.executable).resolve()
         ctx = ExecutionContext(
             lane_id=lane_id, worktree_identity=str(lane), privilege=PrivilegeLevel.STANDARD,
             interpreter_identity=f"{py}|{sys.version_info.major}.{sys.version_info.minor}",
             execution_owner=owner, serialized=False, target_identity=None)
         catalog = candidate_catalog(ctx, lane, py)
         world_notes = []
         plan = plan_committed_range(lane, catalog, base=base, tip=tip, notes=world_notes)
         Path(out).write_bytes(serialize(plan))
         changeset = collect_committed_changeset(lane, catalog.digest, base=base, tip=tip)
         for note in plan_notes(catalog, committed_consumer_map(lane), changeset, lane):
             print(note)
         for note in t3_evidence_notes(catalog, plan, candidate_inventory(catalog)):
             print(note)
         for note in world_notes:  # AC16, with the failed clauses
             print(note)

     Run `<lane>\.venv\Scripts\python.exe plan_committed.py <lane> <B> <T> <plan.json> <lane-id> <owner>` in the caller environment.
  2. Each batch, through the Product launcher:

         & <lane>\tools\lane-exec.ps1 -RepoRoot <lane> -Gate <T1|T2> -Lane <n> -EvidencePlanPath <plan.json> -BatchId <id> -AttestationOutput <receipt.json> -ExecutionOwner <owner> -CommittedBase <B> -CommittedTip <T>

     The launcher forwards only the parameters it declares, unchanged, to the export's `tools/lane-exec.ps1`. An export parameter it does not declare (for example `-BasetempRoot`) cannot reach the export and is refused as unknown.
  3. Acceptance, same environment: build the catalog as in step 1, then

         validate_plan_satisfaction(plan=EvidencePlan.from_dict(...), catalog=catalog, receipts=[ExecutionReceipt.from_dict(...)], fresh_source_identity=committed_source_identity(lane, catalog.digest, base=B, tip=T))

  Proof: `tests/quality/test_committed_range.py`.

### T3-only evidence notes (BL-206 AP-B2)

A T1/T2 plan states the evidence of its selected Families that only T3 runs, so the PL can run it as T0 before the terminal gate. `planner.t3_evidence_notes(catalog, plan, inventory)` is printed after `plan_notes` by the batch command (`[NOTE]`) and by the plan procedure above. Print-only: no plan or receipt field, no digest, identity, selection, gate or exit code reads it; because the notes are print-only, no failure of them stops a batch: any failure of it or of the inventory read, of any exception type, prints one bounded line `T3-only evidence unavailable: <type>: <first message line>` and the batch proceeds unchanged. A T3 or integration plan states nothing, and the T3 plan command does not call it.

- **Source.** The per-node `tier_b` of the inventory the plan's catalog was built from: `candidate_catalog` keeps its last `(catalog, inventory)` pair in-process and `catalog.candidate_inventory(catalog)` returns it for that very catalog object, else None (then one `unavailable` line). Nothing is collected; on the Product the notes cost about 0.01 s.
- **Line format**, one line per item, members first, then by Family, provider, world:

      T3-only member family=<F> provider=<P> world=<W> nodes=<n> | <pytest arguments>
      T3-only tier_b family=<F> provider=<P> world=<W> nodes=<n> | <pytest arguments> -m tier_b

  - `member`: a required member the plan's gate defers to T3 (`member_is_bound` holds at T3, not at the plan's gate), its selectors exactly as the provider takes them; `nodes` counts its inventory nodes (`?` for a world outside the Python inventory: `node`, `devinfra`).
  - `tier_b`: per Family, provider and world, the `tier_b` nodes inside the members the gate does run (T1/T2 pass `-m "not tier_b"`); the selectors of the members holding them plus `-m tier_b` run exactly those nodes.
  - `world` is `root` (`pytest`, `pytest_elevated`), `assessment` (`pytest_assessment`), `node` or `devinfra`. Arguments outside `[\w./:\-\[\]+=]` are single-quoted for PowerShell; a parametrised id's `[`/`]` stays bare and reaches pytest unchanged through lane-exec's `-Command` (replayed through `ProcessStartInfo.ArgumentList`, as lane-exec starts it).
  - Nothing to state: `T3-only evidence: none in the selected Families`.
- **GLOBAL** (a plan with a `full_pytest` batch): counts only, one line per provider and world, ending `the terminal T3 runs all of it`: `deferred_members` (Family-members deferred to T3), `member_nodes` (distinct inventory node ids those members select; a world outside the Python inventory contributes none), `tier_b_nodes_in_run_members` (distinct `tier_b` node ids inside the members the gate runs).
- **T0 form.** Paste the text after `| ` as the pytest arguments, with the world's interpreter (`python` for `root`, `os_organism\E3\assessment\.venv\Scripts\python.exe` for `assessment`):

      & <lane>\tools\lane-exec.ps1 -RepoRoot <lane> -CanonicalPython <lane>\.venv\Scripts\python.exe -Gate T0 -Lane <n> -Command @'
      <python> -m pytest <arguments after "| ">
      '@

  The here-string keeps the arguments literal. T0 makes no completeness claim; the terminal T3 still binds this evidence.

Proof: `tests/quality/test_quality_planner.py::test_a_t1_plan_names_its_t3_only_members_and_tier_b_nodes`, `::test_a_global_plan_states_t3_only_counts_and_lists_nothing`; `tests/quality/test_quality_execution.py::test_t3_only_notes_leave_plan_receipt_inputs_and_exit_unchanged`.

### T3 lifecycle

`integration.plan_integration` wraps `plan_development` and creates `GateLevel.T3` / `PlanLifecycle.INTEGRATION` evidence bound to a candidate fingerprint. Production admission requires the active exact prepared candidate (`_require_prepared_candidate`).
- Under `IntegrationPolicy.REQUIRE_FULL_PYTEST`, ordinary `pytest`/`full_pytest` batches are replaced by `_full_batch`. It binds ordinary pytest evidence except Families omitted for this candidate (§2), recording selectors for real `--deselect` narrowing.
- Each dependency world's evidence is replaced by one world policy batch binding that world's complete catalog (`_world_policy_batch`).
- Other providers (`node_test`, required elevated evidence) remain separate batches.

The execution boundary for T0/T1/T2 is `tools\lane-exec.ps1`; T3 runs through the `dev-lanes` controller.

---

## 4. How a plan is decided

`plan_development` walks the surfaces of the ChangeSet. For a live worktree, `planner.plan_worktree(root, catalog)` takes a snapshot, computes the world dependency deltas (`worlds.production_dependency_deltas`) and the consumer-map delta, then plans; T3 planning gets the same dependency deltas.
- Renames: the deleted counterpart is a separate surface. ADDED, RENAMED and UNTRACKED are *introduced*.
- A caller that cannot compute the deltas passes None, and a world lock in the change set then plans GLOBAL.

**Trigger matching is one function**, shared by planning and the catalog guards: `contracts.trigger_matches`, with three shapes: `<prefix>/**`, `**/<glob>` (file-name fnmatch) and exact equality. A `**/<glob>` trigger is supplemental and never bounds a surface on its own (`_bounds_surface`). Families carrying one:
- `config.direct_env_registration` (`**/*.py`): one node, `test_env_architecture.py::test_every_direct_production_env_read_is_registered`, which scans every production `.py`. It runs in every plan that changes a `.py`; the rest of the config suite does not.
- `e3_devtools.repository_hygiene`: the EOL policy surface (`catalog_owners.EOL_POLICY_SURFACE`).
- `dev.dependency_surface_preflight`: Rust toolchain files (§5).

**Provenance is measured first**, outside the surface loop: every Family any changed path triggers is computed before the loop can short-circuit on a broadening surface.

**Order of decision per surface:**

1. **Documentation** → selects no Family and no batch, before any other rule. `planner.is_documentation` is the one classification every decision asks (selection, provenance, the empty-plan allowance, T3 reach):
   - documentation = a path ending exactly in `.md` (not `.MD`) that is not in `catalog_owners.SYSTEM_CRITICAL_DOCUMENTS`, plus the root `LICENSE` and `NOTICE` (`ROOT_DOCUMENTATION`);
   - the system-critical list is **empty**; an entry needs evidence and a PL ruling per document. A listed document is planned like code and is an exact trigger of `e3_devtools.repository_hygiene` (`catalog_owners.EOL_POLICY_SURFACE`, which otherwise holds no `*.md`);
   - the rule is asked per surface, for the source and the target of a rename alike. A listed document cannot leave qualification by a rename, and a functional file renamed to `.md` keeps its old rules through the deleted source surface;
   - a documentation-only change set plans `T1` with no Family, no batch and no reason.

   This is **planner neutrality only**: it decides what a document change selects, not what a selected test reads. A Product test that reads a document, and a Product line-ending check over tracked files, still run against documents whenever another change selects them. No DevInfra self-test reads documentation.
2. **Irrelevant surface** → skipped (`EvidenceCatalog.irrelevant_surfaces`; today `os_organism/EC/ui/assets/os.ico`).
3. **Comment-only Python** → a development plan skips a modified `.py` whose every planned version has the base's location-free AST (`planner.comment_only_paths`). A docstring, mode, encoding or line-ending change, an unparsable file, an add, delete or rename, and every T3 candidate keep normal planning.
4. **Nested `conftest.py`.**
   - `_scoped_conftest` selects and triggers the complete affected Families when ownership has a complete boundary and every required pytest/elevated selector is safely interpretable, with descendant selectors inside that owner and its blocking Families. An ancestor or opaque selector, an explicit consumer outside the derived set, inconsistent ownership or an empty set prevents it, and evaluation goes on.
   - Otherwise `_contained_conftest_owner`: under a complete owner, the owner is recorded for containment with `INCOMPLETE_EDGE`, unless another owner's prefix is nested inside the directory or a non-`**/` trigger of a Family outside the owner's blocking set matches the file.
   - Both branches also select the matching `**/<glob>` Families. The root conftest, no owner or an incomplete owner fall through to rule 5.

   Rules 1–4 end a surface's evaluation. From rule 5 on, every rule only adds *candidate* reasons.
5. **Special global reasons** (`_special_global_reasons`), each GLOBAL:
   - the logical catalog prefix (`os_organism/E3/quality/catalog`, `catalog/…`, `catalog_*`) → `CATALOG_CHANGE`;
   - any other path under `os_organism/E3/quality/` that is not bounded (class table below) → `SHARED_GLOBAL_SURFACE`;
   - `pyproject.toml`, `pytest.ini`, root `conftest.py`, `.gitignore`, `.gitattributes`, or a nested `conftest.py` not bounded above → `GLOBAL_TEST_INFRA_CHANGE`. A root `pyproject.toml` is **section-aware** when the plan has `lock_deltas`: if only `[project.dependencies]`, `[project.optional-dependencies]`, `[dependency-groups]` and periodic-check tool sections (`tool.ruff|pyright|basedpyright|deptry|importlinter|ty`) moved, the reason is dropped and the moved requirements go through the package rule; any other or unknown section keeps it;
   - a world lock (`uv.lock`, `os_organism/E3/assessment/uv.lock`) with no `lock_deltas` → `UNMAPPED_CHANGED_PATH`.

   A surface with a special reason selects nothing on its own account; rules 6–7 still run on it, for the record.
6. **Matching Families:**
   - introduced **structural** path with no `EXPLICIT`/`DERIVABLE_COMPLETE` Family naming it by an **exact** trigger → `STRUCTURAL_EXPANSION` → GLOBAL. Exception: under a complete owner whose prefix is not itself structural → `INCOMPLETE_EDGE` + containment. `os_organism/EC/contracts/` keeps the sweep, because its prefix is structural;
   - `EXPLICIT` / `DERIVABLE_COMPLETE` → the Family, bounded;
   - `fallback == "GLOBAL"` → `INCOMPLETE_EDGE` **resolved by the consumer closure**: Family and closure selected, `T2`. A hole, an absent row or an unavailable map keeps `SHARED_GLOBAL_SURFACE` → GLOBAL; owner `Shared` always keeps it;
   - no boundary for the owner → `UNKNOWN_SEMANTIC_OWNER` → GLOBAL;
   - complete boundary → `INCOMPLETE_EDGE`, owner recorded for containment;
   - incomplete boundary → `INCOMPLETE_EDGE` → **domain-GLOBAL**: every Family of the matching Family's evidence domain plus the closure, ordinary batches, `T2`, never the other domains.
7. **No bounding Family:**
   - introduced + structural → as in rule 6;
   - complete owner → `INCOMPLETE_EDGE` + containment;
   - a hole-free closure with at least one consumer → `INCOMPLETE_EDGE` resolved by it (package markers such as `os_organism/E3/devtools/__init__.py`);
   - an owner → `INCOMPLETE_EDGE` → GLOBAL under the incomplete E3 boundary;
   - no owner → `UNMAPPED_CHANGED_PATH` → GLOBAL.

**Structural** = any path under `os_organism/E3/quality/`, or a path with a component `adapter(s)`/`contract(s)`/`provider(s)`/`route(s)`, or a stem ending `_adapter`/`_contract`/`_provider`/`_route` or starting with those words. A prefix trigger can never satisfy the introduced-completeness check, which demands an exact trigger.

**The `os_organism/E3/quality/**` classes** (`quality_surface_class`):

| class | paths | plans |
|---|---|---|
| `CATALOG` | `catalog.py`, `catalog/…`, `catalog_*`; in a Product candidate this matches the consumer map `catalog_consumers.json` | `CATALOG_CHANGE` + D26 sweep, except a measured tests-only map diff (below) |
| `UNKNOWN` | anything else, including `tests/**`, `gate_timing.py` and any new module | `SHARED_GLOBAL_SURFACE` (fail-closed), with the ordinary rules' secondaries |

The planning machinery is the export's own code, which changes only by activating a new export, so no machinery path has a class. An introduced file adds rule 6's `STRUCTURAL_EXPANSION` as a secondary. Held by `tests/quality/test_quality_refinement.py`, which also replays a recorded dirty set (`tests/quality/fixtures/bl147_ap2_ap3_dirty_set.txt`).

**The consumer map and closure** (`planner.consumer_closure`). The generator (§2) reads the tracked and non-ignored untracked Python files, the ownership inventory and both world venvs.
- **Map edits are catalog changes.** The map is a `catalog_*` file, so regenerating it is `CATALOG_CHANGE`, **except** for a measured diff confined to test modules' own edges, with every such module in the change set (`ConsumerMapDelta`). Such a diff plans nothing of its own: a test module's entry in a `tests` list, its importer-less row, or its entry in a world's `executed`/`distributions`/`unresolved`/`opaque` data.
  - The delta is measured against HEAD (`production_consumer_map_delta`, via `plan_worktree`) or against B (committed range).
  - An unmeasured or unreadable diff, or one touching `production`, `providers` or any other key, stays `CATALOG_CHANGE`. T3 passes no delta, so it always plans a map change as `CATALOG_CHANGE`.
- **Edges** come from one import parser (`consumer_map.scan`, `Graph`): static imports; every package `__init__.py` executed on the way; bare `sys.path` imports resolved upward; string literals naming `os_organism.X` (`-m` launches, `import_module`); and, for an *opaque* file (non-literal dynamic import), every module under each `os_organism` package it names.
- **The closure** is added to every non-GLOBAL surface, and its Families count as triggered. It is one hop:
  - the Families running each test module that imports the surface;
  - everything under each importing `conftest.py`'s directory;
  - the importers of a fixture provider that imports it (under `tests/`, or declared: `EC/file_service/test_support.py`, `EC/registry/test_support.py`);
  - the bounding Families of each production importer outside the surface's owner;
  - (w) every Family of a dependency world whose executed set holds the surface.
- **Holes.** A consumer no Family runs is a **hole**, unless the ownership inventory declares it `unregistered` (live smokes). Holes never narrow: the surface keeps its pre-map answer, but the (w) reach edge is selected regardless. A disposable mirror has no map, so there the planner plans without one.

**E1 map truth and E2 plan completeness.**
- **E1.** `committed_consumer_map` regenerates the map from the candidate tree on load (`consumer_map.freshness_refusals`) and refuses `CONSUMER_MAP_STALE`, naming each stale entry: an importer a row lacks or names stale, a module tracked but not mapped, a world key, or the byte form. No root interpreter → `CONSUMER_MAP_UNVERIFIABLE`. Per-file scans are cached by content, and world metadata by distribution listing, in `<git common dir>/gepetto-devinfra/cache/`.
- **E2.** `require_plan_completeness` checks every plan `plan_development` and `plan_integration` produce, before anything runs, and refuses `PLAN_INCOMPLETE` with:

  | Code | Meaning |
  |---|---|
  | `CONSUMER_NOT_RUN` | a Product test module that imports a changed module, imports a fixture provider that does, or lives under such a conftest or a changed one, is run by no batch |
  | `IMPORTER_NOT_BOUNDED` | a production importer outside the changed module's owner has no selected Family bounding it |
  | `WORLD_NOT_RUN` | a world that executes the changed module runs nothing |

  A Full-pytest batch counts as running every root-world test it does not deselect; declared `unregistered` consumers and DevInfra-world modules are no gate's. So a new cross-root import is refused at plan time rather than shipped by a quiet T1.

**Package rule** (`plan_development(..., lock_deltas=)`, `worlds.dependency_deltas`). For each package a world lock or pyproject moved, reported on `<file>#<package>`:

| Package | Plans |
|---|---|
| `pytest` or a `pytest11` plugin of that world | `GLOBAL_TEST_INFRA_CHANGE`; a plugin of another world, confined (below): `INCOMPLETE_EDGE`, that world's Families plus its contract Families |
| imported by the world's executed modules | `INCOMPLETE_EDGE`: the importers as if modified (root world), or every Family of that world (`world_family_ids`, another world) |
| a declared CLI-only tool | `dev.dependency_surface_preflight` (no such Family in a Product catalog: the next row) |
| transitive-only, unimported or unresolvable | `UNMAPPED_CHANGED_PATH` → GLOBAL; in another world, confined: as the plugin row |

A transitive-only lock move resolves through a DIRECT dependent that moved in the same diff and is imported (`DependencyDeltas.parents`). Consumed deltas are recorded in the digest-bearing `EvidencePlan.lock_deltas` (present only when non-empty).

**World-confined rule** (BL-206 AP-B5, AC16; `planner.world_confinement`). DEVELOPMENT plans only; T3 selection ignores it. A plugin or unresolved package of a world other than the root one plans `world_family_ids(world)` plus `worlds.WORLD_CONTRACT_FAMILIES[world]` (Assessment: `cross.world_lock_parity`, `epoptis.dependency_reporting`) when every clause holds for the change set, decided once per plan and world; otherwise the row's GLOBAL stands:
- **a.** No root or Device dependency file (`dep_surface.ROOT_WORLD`, `DEVICE_AGENT_WORLD`) and not the world's `.python-version` in the change set.
- **b.** No moved package of the world's files is in the root lock, and none enters or leaves the shared set. The root inventory is `DependencyDeltas.root_packages`, computed from the root lock's planned-side bytes even when it is unchanged (`worlds.dependency_deltas`, `root_package_inventory`), never recorded or compared; missing, unparsable, nameless or duplicate entries give None, which fails the clause.
- **c.** No moved package is `pytest` or a plugin of both the world and the root world.
- **d.** A gate-bound member of the world's provider declares the whole world root among its `product_selectors`, and the contract Families exist in the catalog. The member id is not read: a dynamic member's id is only the common physical prefix of its selectors (`proof_slots._physical`), so it can name the root while the selectors cover part of it.
- **e.** The consumer map is available, verified fresh by E1 (`ConsumerMap.fresh`, set only by `committed_consumer_map`), carries both worlds' data, and no module outside the world root imports a module inside it.

**Note** (`planner.world_dependency_plan_notes`, B5-05). Read from the plan alone, never recomputed: its lifecycle, its primary reasons on the world's package surfaces (`<file>#<package>`), and whether it holds a Full-pytest batch. DEVELOPMENT plans only, one line per non-root world with package surfaces:
- a surface at `GLOBAL_TEST_INFRA_CHANGE` or `UNMAPPED_CHANGED_PATH`: not confined. The batch command adds "the plan does not record which clause failed". Where the plan is made, the failed clauses are added from the same inputs it was made from (PL E38): `plan_worktree`, `plan_committed_range` and `plan_development` fill a caller's `notes=[]` list, and `qualify_development` puts them in its notes. Asking for the list changes no selection input (B5-08): the map for it is read after the plan exists, inside the isolated computation, and the clauses are decided at the plan's binding gate (`planner.lifecycle_binding_gate`: T1 for every development plan, whatever gate it requests).
- all surfaces bounded, and the plan GLOBAL through other surfaces: the rule decides nothing.
- all surfaces bounded, and the plan not GLOBAL: bounded to the world. The plan does not record whether the confined rule or the imported-package rule bounded each surface, so the note never says the rule applied.

The note is print-only and isolated (B5-06, `world_dependency_notes_isolated`): any failure of it becomes one bounded line, `AC16 world dependency note unavailable: <type>: <first line>`, and the R3/R5 notes, the T3-only notes, the execution and the verdict stay as they are. Not a plan field.

**Reason precedence** (`planner.REASON_PRECEDENCE`, applied by `resolve_primary`). Of a surface's candidates the highest is its one **primary** reason (`EvidencePlan.reasons`, exactly one per surface); the rest are `secondary_reasons`, diagnostic, in the digest only when present. Only the primary's effect is applied.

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

`_rank_table` refuses a table in which a GLOBAL code does not outrank every other, so a losing reason cannot move the shape. Held by `tests/quality/test_reason_precedence.py`.

**Outcome:**
- GLOBAL fallback → every Family selected, `T2`.
- Otherwise, affected owners → the union of their boundaries' `blocking_family_ids` and `peer_family_ids`, `T2`. A recorded owner whose boundary is incomplete turns the plan GLOBAL.
- Otherwise, an `INCOMPLETE_EDGE` resolved by closure, package rule or domain → `T2`.
- Otherwise `T1`.

**D26 conservative sweep.** If any primary reason is in `_SWEEP_FORCING_REASONS` (only `CATALOG_CHANGE`), every Family with a required member carrying a trigger-dependent marker (`live`/`process`) is forced `TRIGGERED`, derived from the current catalog. Finally `triggered &= selected`.

---

## 5. From plan to attestation

**Batching.** Members are grouped by `(provider, digest(execution context))`; one `ProviderBatch` per group, id `batch:` + 20 hex of a domain-separated digest over provider, members and context. Two rules decide what enters a batch:
- **Binding.** `contracts.member_is_bound`: a `tier_b` member binds only at T3; a required member with a trigger-dependent marker binds only when its Family is triggered. Untriggered means neither executed nor attested.
- **Substitution.** In a GLOBAL plan, a `pytest` member with no deselected markers is replaced by the `full_pytest` provider. A member the full run would deselect stays on an ordinary pytest batch that really runs it.

**Full-pytest scope** (`execution.full_pytest_deselected`, `build_provider_invocation`): the `os_organism` package, default-include, so a new tree cannot be silently omitted. Development deselects `live`, `process` and `tier_b` (`execution._FULL_PYTEST_DESELECTED_MARKERS`: all of `DESELECTABLE_MARKERS`); integration deselects only `live`. At T3, exact selector deselections implement closure-proven omission (§2) for execution and claim alike. `node_test` and other non-pytest evidence are not attested by this batch.

**Dependency worlds** (`worlds.py`). A tree whose imports the root venv does not carry runs in its own uv world. One exists: `os_organism/E3/assessment` (own `pyproject.toml`, `uv.lock`, `.python-version`, `.venv`).
- **Provider.** A world is a provider (`pytest_assessment`, member prefix `pytest-assessment:`) whose context is the root context with `interpreter_identity` derived from the root interpreter's location (`<X>\.venv\Scripts\python.exe` → `<X>\os_organism\E3\assessment\.venv\Scripts\python.exe`), so each lane binds its own world venv.
- **Measured interpreter.** The executor runs in the root world. A world batch's interpreter is measured (`execution.measure_world_identity`, via `world_batch_context`) and must equal the batch context exactly, so a missing or foreign world venv is BLOCKED. The identity is `<interpreter>|<major>.<minor>`: another minor refuses, another patch does not.
- **World environment admission (BL-206 AP-B6, `world_environment.py`).** Every batch that runs Python (`pytest`, `pytest_elevated`, `full_pytest`, and a world provider) asks the candidate's own `tools/Invoke-EnvironmentProvision.ps1 -Action Verify -RepoRoot <root> -Worlds Root[,<world>]`, through the PowerShell the gate was given (`--powershell`), once before the provider starts and once after it exits. `node_test` and `powershell_smoke` run no Product Python and are not checked.
  - **Which environment.** `<root>` is the canonical interpreter's own root (`<root>\.venv\Scripts\python.exe`). Every interpreter a batch runs is derived from it: the root world directly, a world as `<root>\<world root>\.venv\Scripts\python.exe` (`worlds.world_interpreter`, `worlds.resolve_product_world`), which is Verify's own layout. At T3 the candidate is a merge worktree without venvs, so the script comes from the merge worktree and the environment checked is the interpreter's root.
  - **Contract read.** Only the lines Verify guarantees: `WORLD=<w> RESULT=<PASS|BLOCKED> ROOT=<root> PYTHON=<python> PIN=<pin> LOCK=sha256:<hex> INSTALLED=<verdict> REASON=<text>`, then `RESULT=` and `EXIT_CODE=` as the last two, or `REFUSED:`. Free text is ignored. The printed code must equal the exit code, the world lines must be exactly the worlds asked, and the summary must agree with them. `tests/quality/test_world_environment.py` pins this format against the bound Product's real script.
  - **A world is admitted only on complete positive evidence** (`world_environment.judge_world_line`). Every field must be present, in order. `ROOT` must be the `-RepoRoot` asked about. `PYTHON` must be the interpreter the batch executes in that world (the root interpreter, or `worlds.world_interpreter` of it). Both are compared as whole paths, case-insensitively, never split on spaces. A `PASS` line must also carry a pin (not `-`), a `sha256:<64 hex>` lock digest and `INSTALLED=conforms`. A truncated line, another root or Python, or a `PASS` without that evidence is `WORLD_ENV_CHECK_UNAVAILABLE`. Only a complete matching line on which Verify says `BLOCKED` is `WORLD_ENV_UNSYNCED`.
  - **`WORLD_ENV_UNSYNCED`.** Verify ran and reports a world BLOCKED. The message names the root, each blocked world and Verify's reason.
  - **`WORLD_ENV_CHECK_UNAVAILABLE`.** No answer that can be judged: no Verify script in the candidate, no PowerShell, a root that is not `<root>\.venv\Scripts\python.exe`, a start failure, a timeout, incomplete or unreadable output, an unknown result, an exit code that differs from `EXIT_CODE=`, another world set, an inconsistent answer, a world line without complete matching evidence, a `REFUSED:` invocation, or an OS error creating Verify's private temp or reading its output.
  - **Before the batch** a refusal is BLOCKED, exit 2, with no receipt and no provider started (T1/T2 before `world_batch_context`; T3 before its claims). **After the batch** a refusal makes the outcome `EXECUTION_ERROR` with the code in the reason, so the batch is BLOCKED and has no PASS attestation. Receipt, plan and attestation schemas carry no new field.
  - **Limit and temp.** One call has 120 s (`VERIFY_TIMEOUT_SECONDS`). On expiry the gate ends the call's process tree itself (`taskkill /T`, then its job), because a packaged pwsh is not ended with a T3 attempt job. Verify's temp is a private directory outside the lane and outside every state-bracket root, removed after the call.
  - **Cost** (measured on a lane, before plus after): about 2.6 s for a root batch, about 4.2 s for a root+Assessment batch.
- **Placement** is a catalog invariant (`catalog._require_world_placement`): no `pytest`/`pytest_elevated` selector under a world root, no world selector outside it. Full pytest `--ignore`s every world root, and `execution.require_world_coverage` refuses a plan with a Full-pytest batch but no world batch selecting that whole root.
- **Installation.** `os_organism` is installed in no world; it comes from `PYTHONPATH`.
- **Lock parity.** The root and Assessment locks must agree on every shared package, and the root runtime dependencies appear verbatim in the Assessment world (`os_organism/E3/devtools/tests/test_dep_surface.py::TestWorldLockParity`). A root `uv.lock` change reaches the Assessment world only through the package rule (§4).
- **Maintenance guard.** The lane dependency guard does not require `Maintenance` for the Assessment world's contract files (`devtools/dep_surface.py` `DEPENDENCY_WORLDS`, `maintenance_required=False`); the parity tripwire keeps a shared-package move MX.

The Assessment side of this contract is Product `os_organism/E3/assessment/FACT_SHEET.md` §12.

**Rust provisioning guard.**
- `dep_surface` requires the exact `Maintenance` branch-type token for:
  - any `rust-toolchain.toml` (root included);
  - everything under `tools/rust/seed/`;
  - `tools/rust/tool-pins.toml`;
  - `tools/Invoke-RustProvision.ps1`.
- `Get-OracleDepSurface` restates the rules independently.
- Observer `Cargo.toml`/`Cargo.lock` and Rust sources outside the seed tree stay CLEAN unless another rule matches.
- The dependency-guard self-test Family derives its triggers from these rules. It has no product-evidence projection: no bounded Rust selection, no Cargo provider. Rust paths plan GLOBAL.
- `LOCKFILES`, `cross.world_lock_parity` and `WORLD_DEPENDENCY_FILES` stay Python-only.

**Execution authority belongs to the batch, not the gate number.** The whole `ExecutionContext` (privilege, lane, worktree, interpreter, execution owner, serialization, target identity) is checked by exact equality three times:
1. batch vs. live provider context at plan validation;
2. actual vs. required before running, diagnosed field by field by `execution.context_field_diff`;
3. the receipt's recorded context vs. required at satisfaction.

An execution in the wrong context cannot become evidence. `validate_plan_satisfaction` refuses any batch whose outcome is not `PASS`.

**Execution.** `execute_plan_batch` resolves the basetemp, builds the invocation, runs it, probes the source before and after, attests one `Attestation` per member and returns an `ExecutionReceipt`. `provider_launch` (bounded run), `assemble_receipt` (coverage, full output, short text, attestations, phases) and `record_timing` are shared with `integration.execute_integration_batch`; the source checks stay per executor.

**Session state bracket** (`execution.StateBracket`, `run_bracketed_batch`, verdict `block_on_state_drift` applied last). It brackets every batch of either executor at T1, T2 and T3, whatever the provider. The snapshot is taken just before the provider starts and just after it ends.
- **What it observes.**
  - Every `os_organism/**/data` directory of the lane, with `.venv`, `.git`, `__pycache__` and `node_modules` pruned. `*.db` is compared by logical `iterdump()` content, `-shm` never, `-wal` only when its database is absent, everything else by bytes.
  - The `<TempRoot>` roots `execution.STATE_TEMP_ROOTS` (`gepetto-node-trace`, `gepetto-t3`), by entry name, created and removed.
- **Per lane.** A batch observes its own `lane-<id>[-elevated]` subtree entry by entry, plus every top-level entry that is not a `lane-*` subtree. Another lane's subtree is excluded by rule.
- **Exclusions.**
  - The shared timing store (the store, its `-wal`/`-shm`/`-journal` sidecars, its `.corrupt-*` copies) is DECLARED_PERSISTENT and lies under the Product Git common directory, which no root of the bracket covers.
  - This batch's own node trace and its `.progress`/`.collected.*`/`.shard.*` companions (T1/T2 in `gepetto-node-trace`, T3 in `gepetto-t3`).
  - On T3, this batch's own basetemp `gepetto-t3/<lane>/<run16>-<batch>`. A sibling batch's basetemp, or another run's, is drift.
- **Verdict.** Any difference, or a snapshot that could not be taken, makes the outcome `EXECUTION_ERROR`. It is recorded in `ExecutionReceipt.state_drift` (in the digest; never beside `PASS`), and both CLIs report the batch **BLOCKED** (exit 2) with the receipt path. A drifted T3 receipt never enters a bundle.
- **Attribution.** Each batch has its own before/after snapshot, so drift is tied to the batch **window** in which it was observed. The bracket detects that a declared root changed during the batch, not which process changed it: the batch itself, a service, or another lane's test. There is no off switch.

`ProviderOutcome` is closed: `PASS` / `FAIL` / `EXECUTION_ERROR`.

**Member coverage (E4).** Every pytest-family batch runs the `os_devinfra.quality.os_node_trace` plugin (`--os-node-trace`, schema `gepetto-node-trace-v4`). The trace carries outcome and duration per node, plus `unrun` (collected, never reported) and `deselected` (with the marker names each node carried). `load_node_trace` accepts exactly v4.

**Skip list (BL-206 AP-A2).** The trace records an outcome, not a skip reason, and it is retired after a PASS. So the plugin prints the reasons into the provider output instead: at session end the controller (or a serial run) writes `gepetto skipped nodes (<n>)`, then one `SKIPPED <node> :: <reason>` line per node whose outcome is skipped (skip marks, `skipif`, parameterized marks, fixture and runtime skips; an xfail as `xfail: <reason>`) and one `SKIPPED (collection) <module> :: <reason>` line per module-level skip. Reasons are one line, at most 500 characters. Unlike `-rs`, equal reasons are not folded. The list sits in `<receipt>.output.txt` at T1/T2 and T3 alike and stays as long as the receipt does.

`member_coverage_refusals` refuses PASS for a bound member that:
- reported nothing;
- reported only skips;
- has a collected node that never reported (partial run);
- lost a node to an undeclared deselection, i.e. not by the plan (`deselected_selectors`), not by a catalog `full_pytest_exclusion`, not by the member's own `deselected_markers`.

A runtime skip inside a member that also ran is admitted. The rule is deliberately coarse: one non-skipped node settles a member, and narrowing needs plan-time applicability, not a stricter count.

**Timing** is written after the receipt exists, outside everything that decides it (`execution.record_timing`, shared by both executors), so a timing failure can never change a verdict. The store is diagnostic: `no baseline`, `basis changed` and `store blocked` are answers, not failures. Its only gate-relevant use is raising a provider timeout above its floor.

- **Timeouts.** `execution.TIMEOUT_TABLE` is the one table.

  | Site | Bound |
  |---|---|
  | `pytest` family, `full_pytest` | floor 3600 s, or 3 × the slowest comparable PASS wall if larger |
  | `node_test`, PowerShell smoke | floor 600 s, same history rule |
  | `git`, world-interpreter probe | 120 s |
  | `wrapper:*` rows | restated by hand in `tools/lane-exec.ps1` (`$WrapperTimeouts`; no test compares them) |
  | `batch:child_overhead` | 900 s: the whole-child allowance beyond the provider run |

  - **One decision per batch invocation** (`execution.BatchTimeoutDecision`, E1). The parent (lane-exec for T1/T2, `dev-lanes` for T3) asks `gate_timing --timeout-for --plan --batch --gate` once, before launch, and gets one line `TIMEOUT_DECISION=<canonical JSON>`: plan digest, batch, gate, `provider_seconds` (the provider bound above, rounded up, uncapped), `child_seconds` = provider + `batch:child_overhead`, and the source. The allowance covers interpreter start, catalog construction (candidate inventory, about 25–53 s on the Product), validation, source probes, state brackets, collection and receipt publication.
  - The parent bounds the executor child by `child_seconds` and passes the same JSON as `--timeout-decision`. The executor accepts it only if it names this plan, batch and gate, has exactly the declared fields, does not undercut the provider floor and keeps the declared allowance (`accept_batch_timeout`; else `TIMEOUT_DECISION_INVALID`, nothing runs). It then bounds the provider by `provider_seconds` and does not re-read history, so a PASS recorded between decision and launch cannot move either side. A standalone executor run without the argument decides for itself.
  - No comparable history is a valid answer: the floor. A query that times out, exits non-zero, prints no or several decision lines, or names another plan, batch or gate refuses (`TIMEOUT_DECISION_REFUSED`, exit 2) and the parent runs nothing. There is no fallback bound.
  - **Two expiries.** Provider expiry happens inside the executor: process tree killed, `EXECUTION_ERROR` receipt, BLOCKED (below). Child-bound expiry is the parent's watchdog killing the executor's tree. No receipt is claimed then, and lane-exec reports an empty `RECEIPT_PATH`.
  - **Receipt attribution (lane-exec).** A receipt is this invocation's only if it was published during it. lane-exec snapshots the output path (length and SHA-256) before launch. After a normal return it names the file only if the bytes changed and the receipt's `batch_id` and `plan_digest` match this batch's decision. A refusal before publication therefore never claims a file an earlier run left there, and the wrapper says so. A PASS or FAIL exit without that proof becomes BLOCKED. A provider-timeout receipt published over an older file is claimed as before, and diagnostic closure is unchanged.

  - *Comparable* = same gate, provider, catalog digest **and basis** (member set), PASS only (`gate_timing.comparable_walls`).
  - Expiry kills the whole process tree (`execution._ProcessTree`: a Job Object on Windows, `taskkill /T /F` as fallback) and keeps the partial output.
  - The wrapper's own bound (`Stop-ChildTree`) enumerates the descendants from one `Win32_Process` snapshot before killing any, because `Process.Kill($true)` leaves a venv launcher's interpreter alive.
  - Providers write to files, not pipes, so a leaked grandchild cannot hold a reader open.
- **BLOCKED.** A timeout, provider error or source change is `EXECUTION_ERROR` with a `reason:` line, and both CLIs report **BLOCKED (exit 2)** with the receipt path (`execution.receipt_blocks`).
- **Full output.** Written beside the receipt as `<receipt>.output.txt` (`output_text_path`). The receipt text carries `full_output=<path> sha256=<hex> bytes=<n>` and, for a non-PASS, the head facts plus the last 19 lines / 4000 characters (`_tail_diagnostic`). Retention follows the receipt.
- **Phases.** `ExecutionReceipt.phases` = (phase, start µs, µs) in order: `validate`, `probe_before`, `bracket_open`, `collect` (pytest family only), `run`, `bracket_close`, `probe_after`, `receipt`. In the digest only when present. Plan building is not a receipt phase.
- **Worker policy (BL-206 AP-A2).** With the live report (both CLIs; a quiet `timing=False` call prints nothing), each batch states `[*] <gate> batch <id> <provider>: WORKERS=<auto|n|none> (from …)`, read from its effective invocation (`execution.invocation_workers`): the inherited `PYTEST_ADDOPTS` (T1/T2 only), then the provider argv, the last statement winning; `-n 0`, `-p no:xdist` and every non-pytest provider are `none`. The T3 plan prints the same value as `WORKERS=` on each `BATCH=` line (`execution.planned_workers` with `integration.T3_PARALLEL_PYTEST`). `ExecutionContext.serialized` is an identity field whose meaning depends on the gate, so workers are never read from it:

  | gate | `serialized` | workers |
  |---|---|---|
  | T1/T2 | `true` only with `lane-exec -Serialized`, which also withholds the wrapper's `-n auto` | `none` with `-Serialized`, else `auto` through `PYTEST_ADDOPTS` |
  | T3 | always `true`: the controller runs one run's batches one at a time | `auto` for the pytest family (provider argv), `none` otherwise |

  A T3 `SERIALIZED=true` therefore never means a batch without workers.
- **Live line** (`_BatchProgress`, stderr): `gate | domain | provider | completed/total | elapsed | phase [| plan N s]`.
  - A node counts as completed at its call report (at teardown when there was none), never at setup.
  - A node is in flight from `pytest_runtest_logstart`, replayed on the xdist controller. A controller-side ticker refreshes the file, so a long setup is visible.
  - The plan value appears only with a comparable history row (0.1 s precision below 10 s). No remainder is estimated.
- **Store** (`gate_timing.py`, schema `gepetto-gate-timing-v1`, additive columns applied in place):
  - `family_seconds.allocated_seconds`: each node's seconds split 1/k over its k Families; `attributed_seconds` keeps the fan-out.
  - `family_seconds.domain`, `batch_phase`, `run.started_utc` / `finished_utc`.
  - T3 accumulates `gate_seconds` per run id.
  - The window is exactly 3 runs per basis (`gate_timing.WINDOW`).
  - **Empty at activation** (PL ruling E21). The store starts empty when this revision is activated; no earlier timing store is copied or adopted. Until a basis has comparable rows, its timeout decision is the floor (§5 *Timeouts*).
  - **Location (BL-206 AP-A3).** `<Product Git common dir>\gepetto-devinfra\timing\gate-timing.sqlite3`, beside the exports and caches. One resolver, `gate_timing.store_root(product_root)`, serves every reader and writer: the timeout decision, batch recording, T3 accumulation, closure and the report CLI. The root is the explicit Product root (`lane_root` in both executors, `repo_root` for T3 accumulation, `--product-root` on the `gate_timing` CLI, which lane-exec and `dev-lanes` pass). It must be the top level of its worktree; the common directory comes from `git rev-parse --path-format=absolute --git-common-dir`, so all lanes of one repository share one store. Never cwd, `OS_DEVINFRA_TEMP_ROOT` or the system temp. `--db <file>` names a store file directly (self-tests).
  - **Unresolvable location** = `store blocked`: the batch report says `store blocked: store location unresolved: …; not recorded`, the timeout decision is the floor `(store blocked: location unresolved)`, `--close` records nothing, `--report` prints one error line (exit 1). No verdict changes.
  - Emptying `<TempRoot>` leaves the history intact.
- **Closure.** `gate_timing --close --sidecar …` writes `<receipt>.closure.json` and prints it; `gate_timing --closure --sidecar …` builds one over a plan's batches.
  - Schema `gepetto-gate-closure-v1`, built from each batch's `<receipt>.timing.json` (`gepetto-gate-timing-sidecar-v2`).
  - Per batch: `plan_us`/`actual_us`/`gate_us`, the measured phases and `unmeasured_us`. Family and domain rows carry `allocated_us` and `share_bp`, basis points of attributed node work summing to exactly 10 000 (largest remainder).
  - Written at the close of a **development** gate by `tools\lane-exec.ps1`, only after the execution child returns on its own (any result); a child killed at its child bound gets none. Early admission refusals print the gate total and verdict without it. A closure failure never changes the verdict.
  - A T3 batch writes receipt, output and timing sidecar, but no closure.

**Canonical bytes.** Every digest and written payload goes through `identity.canonical_json`: sorted keys, no NaN, no whitespace, and **floats refused**. Digests are domain-separated. `digest_content` hashes exact bytes, so LF and CRLF are different identities.

---

## 6. Configuration and dependencies

**Markers.** `contracts.DESELECTABLE_MARKERS = ("live", "process", "tier_b")` are the only markers a member may declare; `live` and `process` are trigger-dependent (`TRIGGER_DEPENDENT_MARKERS`). Product registers them in its root `pytest.ini` (`strict_markers = true`). DevInfra registers `process` in `tests/devtools/conftest.py` and `tests/drills/conftest.py`.

**Pinned dev binaries and the POSIX `sh`.** `tools/bin/manifest.toml` pins every dev binary by digest; `tools/fetch_dev_binaries.py` fetches and verifies them (Family `dev.dev_binary_channel`).
- **Entry shapes.** A SINGLE-FILE entry names `exe` + `exe_sha256`. A BUNDLE entry names `bundle_dir` + `archive_members`, each with its own `sha256` and no `exe_sha256`.
- **Bundle `exe`.** It is relative to `tools/bin/` and must itself be a verified member; anything else is a manifest defect (`MISMATCH exe … is not a verified member`, exit 2) that no re-fetch repairs.
- **Layout.** Members keep their archive-relative paths. msys derives its root two levels above `msys-2.0.dll`, so only `<bundle_dir>/usr/bin/` lets the shell find its own `date`/`tr`/`cat`/`uname`.
- **Test shell.** `tests/devtools/dev_lanes_harness._posix_sh()` requires the pinned bundle under DevInfra `tools/bin/`, never PATH or a git-adjacent shell. Members are verified before use, and missing or mismatched bytes fail closed. `_posix_sh_env()` prepends the bundle's `usr/bin` to PATH.
- **Commands.** Setup `uv run python -B tools/fetch_dev_binaries.py`; offline verification `.venv\Scripts\python.exe tools\fetch_dev_binaries.py --check` (exit 0 all present and verified, 1 one missing, 2 a defect).

**The one temp root.** The gate and support data DevInfra keeps (wrapper basetemps, node traces, the T3 archive) live under one `<TempRoot>`. The timing store does not (§5 *Store*).
- **Resolver.** Python: `temp_root.resolve_temp_root`. The wrapper, which runs before any interpreter is proven, restates it as `Resolve-DevInfraTempRoot`, with admission twin `Test-DevInfraTempRootValue` and link walk `Resolve-PhysicalPath`.
- **Order.**
  1. An explicit call argument (`lane-exec -BasetempRoot` on the export wrapper; an executor's `state_temp_base`).
  2. Else the environment variable **`OS_DEVINFRA_TEMP_ROOT`**.
  3. Else the system temp directory.
- **Admission.** A configured value must be non-empty, absolute, an existing directory, and outside the DevInfra tool root, every `.git` directory and every Git checkout (a lane is a worktree). It is judged on the spelling given and on the link-resolved path, so a junction cannot smuggle a worktree past it.
  - Anything else is refused with one `TEMP_ROOT_REFUSED: …` line before any write or delete.
  - No `~` expansion.
  - The variable is checked even when an argument wins, because children inherit the environment.
- **System temp fallback.** Python uses `tempfile.gettempdir()` (first writable of `TMPDIR`, `TEMP`, `TMP`); the wrapper uses the first existing of the three, then `GetTempPath()`. The wrapper's leaf reaches Python through `PYTEST_ADDOPTS`. Process-private scratch (provider output spool, consumer collection directories) and the stdlib-only `test_justification` reports stay on the system temp.
- **Scope of the argument.** An explicit argument governs its own call only. `-BasetempRoot` moves the wrapper's own leaves and is not exported. The wrapper's Python children (node traces, T3 archive) follow the variable or system temp, so **set the variable to move everything**. Exporting the argument would put every wrapper self-test's real children on the one shared `-BasetempRoot` they pass.
- **Pinning.** `execute_plan_batch` and `execute_integration_batch` resolve `state_temp_base` once at entry and pin it (`temp_root.binds_temp_root`), so that call's bracket, node trace, T3 basetemp and basetemp refusal share one root. Windows `TEMP`/`TMP` are never changed.
- **Self-tests.** They never touch the configured root: root `tests/conftest.py::no_configured_temp_root` removes the variable for every test and its children, and `isolated_temp_root` (autouse in `tests/quality`, `tests/devtools`, `tests/drills`) also redirects `tempfile.tempdir` and `TMPDIR`/`TEMP`/`TMP`. Only a test requesting `real_temp_root` sees the real root, and it writes nothing there.

**`PYTEST_ADDOPTS` is wrapper-owned.** The wrapper writes `--basetemp="<path>"` quoted, because pytest reads the variable through POSIX `shlex.split`, where an unquoted `X:\dir\…` arrives as `X:dir…`.
- `execution.resolve_provider_basetemp` takes an explicit caller basetemp, otherwise the wrapper's, otherwise **refuses** rather than falling back to pytest's shared root.
- Refused as a basetemp: a relative path; for the system temp root and the resolved `<TempRoot>` alike, the root itself or any ancestor of it; and `<root>/pytest-of-<user>`.
- The configured root is never a basetemp and never removed recursively.

**Basetemp map** (`tools/lane-exec.ps1`), one leaf per gate, lane and privilege. An elevated caller gets the same name with `-elevated`. The wrapper **deletes the leaf before the run**, which is why T1 and T2 must not share one.

| gate | leaf under `<TempRoot>` |
|---|---|
| `T0` | `pytest-scoped-lane-<Lane>` |
| `T1` | `pytest-exec-t1-lane-<Lane>` |
| `T2` | `pytest-exec-t2-lane-<Lane>` |
| `NoTest` | none; `PYTEST_ADDOPTS` untouched |

**xdist.** T1/T2 get `-n auto` from the wrapper unless `-Serialized`. T0 is caller-selected; the heuristic `Get-T0ParallelDecision` decides, and the wrapper prints which way it went. A passing T0 also prints `[*] T0 pytest summary: <pytest's final count line>` (`Get-PytestSummaryLine`; `none in the command output` when the command printed none) before its capture is discarded. `-Command` is never rewritten; the wrapper only appends to the variable it owns.

| `-Command` targets | `-n auto`? |
|---|---|
| no path (pytest collects the rootdir), more than one path, or a directory | yes |
| a single file or node id | no |
| an explicit `-n` / `--numprocesses` / `--dist` / `-p no:xdist` | no |
| not a pytest command | no |

**Child environment** (`member_coverage.provider_environment`):
- drops `PYTEST_ADDOPTS` unless inherited deliberately, and sweeps every `PYTEST_XDIST_*` key;
- sets `PYTHONPATH` product root first, tool root second;
- loads the fully qualified trace plugin explicitly, and provider start and finish verify both namespaces and the world;
- takes runtime locks from the explicit product candidate.

**Gate environment admission** (`gate_environment.admit_gate_environment`, BL-206). The child environments above copy the caller's and drop a deny-list; no launcher builds a clean one. So a gate refuses up front, before Git, collection or a provider sees the environment, when it carries:
- any of `OS_ORGANISM_INSTANCE_DIR`, `OS_ORGANISM_ROOT`, `GEPETTO_INSTANCE_DIR`, `GEPETTO_ROOT` (set at all, even empty), which would bind Product code to an installation's state;
- a `GIT_CONFIG_COUNT` / `GIT_CONFIG_KEY_<n>` / `GIT_CONFIG_VALUE_<n>` set that Git itself refuses: Git's own rule (`config.c`), so a set Git accepts passes unchanged. An absent count declares nothing (orphan indices are ignored). The count is `strtoul` base 10: empty means 0, leading whitespace and a sign are accepted, a trailing character is bogus, and a value above `INT_MAX` or negative is too many entries. Leading zeros count as nothing however many there are, because the digits are bounded before conversion. Every index below the count needs both variables, and an empty VALUE is legitimate. A key needs a section and a variable name around its last dot: the outer parts take ASCII alphanumerics or `-`, the name starts with a letter, and the subsection takes anything but a newline.

| Entry | Where it refuses |
|---|---|
| plan time / every catalog build | `consumer_nodes.collect_inventory`, `collect_consumers` (`candidate_catalog` collects first) |
| T1/T2 | `execution._cli`, first statement |
| T3 | `integration._cli` for `plan`/`execute`/`assemble`/`validate`; `fingerprint` is a value query and is not admitted |
| T3 run start | `dev-lanes.ps1` `prepare` / `integrate start`, before the controller's first Git call (`python -m os_devinfra.quality.gate_environment --entry <command>`), so nothing is fetched, acquired or swept; `abort`, `release` and `recover` are never admitted |
| T0 | `tools/lane-exec.ps1` (`Get-GateEnvironmentRefusals`, section 3), a restatement, because a T0 command runs no admitting interpreter; `NoTest` is not admitted |

A refusal is `GATE_ENVIRONMENT_REFUSED (<entry>): …` (BLOCKED, exit 2, no receipt). It names variables and indices, never values. It claims only what holds at every entry point: no collection, provider or command was started (`gate_environment.REFUSAL_REMEDY`; the wrapper prints the same sentences). At T1/T2 the wrapper may already have removed its basetemp leaf. Nothing is scrubbed or repaired. Proof: one case table drives both implementations, the twin evaluated in one pwsh process through its `-Environment` parameter (`tests/quality/test_gate_environment.py`); wiring: the same module and `tests/devtools/test_lane_exec.py::TestGateEnvironment`.

**Temp roots**, one producer and one class each:

| root | class | cleanup | retention |
|---|---|---|---|
| T1/T2: `gepetto-node-trace\lane-<id>[-elevated]\<plan16>-<batch>.nodeids` (+ companions), `member_coverage.node_trace_path` | TRANSIENT on PASS / RETAINED_ON_FAIL | retired after durable PASS publication; the lane key's next run prunes older FAIL traces (`prune_retained_traces`) | newest `RETAINED_FAIL_TRACES = 3` per lane key |
| T3: `gepetto-t3\lane-<id>[-elevated]\<run16>-<batch>` and its trace group `<run16>-<batch>.nodeids` (+ companions) beside it, `integration.t3_basetemp`, `member_coverage.node_trace_path` | TRANSIENT on PASS / otherwise the run's | removed after PASS publication (`retire_t3_basetemp`, `retire_node_trace`); otherwise by the run's terminal cleanup (`t3_cleanup`, below). No T3 batch prunes | none past the run |
| T3 run output root `gepetto-integrate\<run-id>` (plan, receipts, outputs, sidecars, bundle) or an explicit plan path, `dev-lanes.ps1` | RETAINED until the run is terminal | `t3_cleanup`, below | none past the run |
| `pytest-{scoped,exec-t1,exec-t2}-lane-<n>[-elevated]`, `lane-exec.ps1` | TRANSIENT on PASS / RETAINED_ON_FAIL | removed at gate close after PASS; otherwise kept until the next same-leaf run removes it | the one leaf |

The timing store and its `.corrupt-<ts>` copies (`gate_timing.quarantine`) are DECLARED_PERSISTENT under the Product Git common directory, not a temp root (§5 *Store*): window of 3 rows per basis, copies kept as the only evidence of what corrupted the store.

Cleanup is producer-owned and exact: only entries shaped like the producer's are pruned (`<x>.nodeids` groups of a T1/T2 lane key). An entry this privilege cannot remove is left and reported, never an error. Proof: `tests/quality/test_transient_roots.py`, `tests/devtools/test_lane_exec.py::TestBasetempOwnership`.

**T3 paths are the run's** (BL-206 AP-A3). A T3 path is derived from the invocation's own run and the temp root, bound once (`temp_root.pinned_t3_run`, `pinned_temp_root`) around every producer and consumer of the invocation: claim, executor, bracket, progress, coverage, timing fold and both retirements. `<run16>` is the first 16 hex digits of the run id (`run:<32 hex>`); it takes the place the plan digest's 16 digits had, so no path grows, and a T3 trace is 8 characters shorter than in `gepetto-node-trace`. Without a bound run a T3 path is refused (`T3_RUN_BINDING_REQUIRED`); there is no plan-only name. The binding itself is refused (`T3_RUN_BINDING_REFUSED`) for anything but a controller run id, and for a different run inside a block that already binds one. Whether a path is T3 follows from the plan's lifecycle (`INTEGRATION`), never from a lane id. Earlier `<plan16>-<batch>` T3 entries, and every other artifact in a format before this one, are left untouched: no cleanup, sweep or conversion reads or removes them (PL ruling E23).

**Terminal T3 runs** (`t3_cleanup`, BL-206) -- the one T3 cleanup mechanism.
- **Claims.** Each T3 producer (the `integration` CLI's `plan`, `execute` and `assemble`) holds a claim on every path it writes: `<artifact>.t3claim`, an OS byte-range lock on a file naming the run. It takes the claim, then re-proves while holding it that the control state is the invocation's own run (`--run-id`, required), so neither a run that has ended nor another run's late command produces. The plan, each batch's basetemp (with its node trace group), each receipt (with its output and timing sidecar) and the bundle are one claim each.
- **Crash-consistent claims** (WO-206-A3b4). A claim comes into being whole: its holder (run, kind, batch, time, and the producing process's pid and creation time) is written to a private `<claim>.<pid>.tmp` and renamed onto the free claim name, so whenever its producer dies the claim is absent or complete. It is never rewritten: a retry of the same run keeps the original holder and time and records its own process in `<claim>.attempt-<pid>-<created>`. Absent, empty and damaged claims are distinct states; an empty or damaged one is replaced only when nothing of its group lies there, and refuses otherwise. An interrupted producer therefore never refuses its own run's retry. **A claim alone never gives the run what lies at the path** (WO-206-A3b5): the producer writes the run's note first, then takes the claim, and confirms ownership in `<claim>.owned` only after its occupancy check passed under the claim. The confirmation names the claim it confirms (`gepetto-t3-confirmation-v1`: the SHA-256 of the claim's bytes, which are never rewritten) and is created whole; one that does not name the claim now at the path counts as absent, is replaced by the next confirming attempt and is removed by cleanup (WO-206-A3b6). A producer that withdraws its fresh claim removes its confirmation with it. A claim is reused only for the same run, artifact kind and batch; any other combination is refused and the claim stays as it was. Until then every attempt, first or retry, checks occupancy again, and the sweep deletes nothing at an unconfirmed path (`the run never confirmed the path as its own`). A refused or failed producer, a failure while taking the claim included, takes back a note it wrote only when everything it may have created for the path is observed gone: its claim, the private claim and confirmation files and a confirmation of its claim (WO-206-A3b6). A death at any point of claim creation and registration leaves a note that a sweep follows. Names are matched as the file system matches them, case-insensitively on Windows: a file named in another case lies at the target itself.
- **Earlier writers** (PL ruling on WO-206-A3b4, Option A). The integration CLI `execute` puts its own process into a new, unnamed job whose one limit is kill-on-close (`t3_cleanup.contain_attempt`), before any claim or spawn; if that fails, `execute` is refused with `T3_ATTEMPT_JOB_REFUSED: …(<cause>)` and nothing is produced. Every process of the attempt is a member from birth and ends with the executor, however the executor ends. A retry, the cleaner and the watchdog's set-aside refuse while any recorded process of an earlier attempt (holder or marker) still exists, proven by pid and creation time, never by a held handle. A process this caller cannot open (a SYSTEM service, measured: 183 on the reference host) is judged by the system's process list (`NtQuerySystemInformation`), which needs no handle: a recorded pid listed with another creation time was reused, so the recorded process has ended; an unreadable list counts as alive (WO-206-A3b5). **Permanent named residual (PL rulings on WO-206-A3b5 and E20):** Windows ends the members of the attempt job asynchronously after the executor itself has ended -- measured 6 to 11 ms, up to 26 ms with heavy members (600 MB, 60 blocked threads; 20 of 20 runs). Retry, cleanup and set-aside therefore wait once, `SETTLE_SECONDS` = 2 s, after a recorded executor is observed ended: one wait per producer call, per cleanup invocation and per set-aside. A named job does not close this: its name vanishes with the last handle while members still live (measured). No completion proof is built (PL ruling E20): the job's own zero signals -- `ActiveProcesses` = 0, its process list, its zero message -- clear 5 to 10 ms before the members have ended, so none of them proves completion. The one signal that coincides with the last member's exit is the job object's own, and it needs a job handle, which ends with its holder: an executor killed with its attempt leaves nothing that could prove completion to a later reader (WO-206-A3c-IST, M4 to M6 and Q2). `run_bounded`, T1/T2 and the watchdog's kill are unchanged. **Named residual (PL ruling on WO-206-A3b4, the only accepted one):** Windows starts a packaged (MSIX) app outside every job its starter is in, so processes started through a Store-installed `pwsh` are not ended with the attempt and are not recorded (measured: such a pwsh outlived its contained executor). `execute` is not refused for it; when `--powershell` or the `pwsh` on the providers' PATH lies under a `WindowsApps` directory, it prints per batch `[WARN] T3_PACKAGED_POWERSHELL run=<id> batch=<id>: <which> is a packaged (WindowsApps) pwsh; processes started through a packaged pwsh are not ended with the attempt` (`t3_cleanup.packaged_powershell`). The controller passes its own pwsh as `--powershell`, so a Store-installed controller pwsh draws the line on every T3 batch. Affected: the `POWERSHELL_SMOKE` provider (`powershell_path`) and the Product test modules that start pwsh -- `E3/devtools/tests/release_fixtures.py`, `test_release_activate.py`, `test_release_materialize.py`; `EC/bootstrap/tests/test_convergence_regression.py`, `test_entry_wrappers.py`, `test_spawn.py`, `test_terminal_launch.py`; `EC/mainhost_lifecycle/tests/test_win_process.py`, `test_win_process_windows.py`; `Epoptis/dependency_reporting/tests/test_world_state.py`; `persistence/tests/test_state_root.py` (paths under `os_organism/`). An MSI or zip pwsh is kept in the job. Nothing in Product or DevInfra requests job breakaway.
- **No sharing.** A claim naming another run, or files at the path without a claim, refuse the producer; nothing is produced and nothing is taken over. The controller refuses a run whose plan path, or its directory, already holds a plan, claim, receipt or bundle once the sweep of earlier terminal runs has run.
- **Registration.** Before it produces, the producer writes a durable note to `<Git common dir>/gepetto-devinfra/t3-cleanup/<run-id>/`. That note is the cleanup obligation, whatever happens to the command that would have run the cleanup.
- **Ownership.** A run owns a path when its own authorized producer registered it, the run's archive agrees (run token and batch for temp paths, batch for receipts, recorded plan and bundle path), and the claim still names it. Anything else is kept and reported (`T3_CLEANUP_KEPT`).
- **Exclusion.** The cleaner takes the same claim without waiting and deletes only while it holds it. A claim held elsewhere is reported as in use.
- **Observed, never assumed.** A claim of the run whose kind or batch differs from the note is unclear ownership: the group is kept and reported, never deleted, and the watchdog's set-aside (which reads the note through `--repo-root`) refuses and moves nothing (WO-206-A3b6). A group is settled only when it is observed gone; its note goes only when the claim, its attempt markers, its confirmation and its private files are observed gone too, in every branch (WO-206-A3b5). Anything of a group present beside an absent, empty, damaged or foreign claim, an unreadable note and an unreadable registration are `INCOMPLETE` with their reason, nothing of them is deleted, and every later sweep reports them again. Only the run's own basetemp is removed recursively; a link, a directory or any other type where a file is expected (or a non-directory where the basetemp is expected) is kept and reported.
- **Assemble.** `assemble` reads only receipts the run's own producer registered for a batch of the locked plan and still claims, as a receipt of that batch, with ownership confirmed for that claim, whose content names that batch; any other receipt is a `ContractError` and no bundle is produced.
- **One resolver.** Producers, cleaner and the CLI's controller-state reads resolve the Git common directory through `revisions.common_directory` alone (`integration._control_directory`, `t3_cleanup.common_directory`).
- Nothing is deleted until the run's archive shows it `RELEASED` or `ABORTED` and the run no longer holds the control state. `RELEASED` removes everything of the run. The terminal pass of an `ABORTED` run removes nothing (`DIAGNOSTICS_KEPT`); the next T3 removes all of it. The run-named output directory goes when it is empty, and otherwise stays, reported, for what it holds that is not the run's.
- **Timing is no condition.** A batch whose timing did not reach the store says so when it runs: `[WARN] T3_TIMING_STORE_UNAVAILABLE run=<id> batch=<id>: <reason>`, or `T3_TIMING_NOT_CAPTURED` when no observation was produced. No value is synthesized; cleanup and later runs never wait on the store.
- Each deletion is verified. A run's cleanup has one of four results: `COMPLETE`, every registered artifact proven gone; `INCOMPLETE`, with `T3_CLEANUP_RESIDUE=<path> (<reason>)` per path of the run that stays, and the registration stays for an idempotent retry; `DIAGNOSTICS_KEPT`, the terminal pass of an `ABORTED` run, which removes nothing; `PENDING`, the run is not yet terminal and unowned (it still holds the control state, or its archive is unreadable, another run's or not terminal), so nothing is deleted and a later sweep tries again. A cleanup that fails before it reaches a result (no Git common directory, or an `OSError` no group handles) prints `T3_CLEANUP_ERROR=<type>: <message>` instead and exits 2.

Controller wiring and results: `tools/dev-lanes.FACT_SHEET.md` §4 *T3 run cleanup*. Proof: `tests/drills/test_t3_orchestration_drills.py` (cleanup and admission drills).

**Dependencies.** The quality engine imports only the standard library. DevInfra's `pyproject.toml` declares Python `>=3.14,<3.15`, no runtime dependencies, and a `dev` group that mirrors the Product root dev group verbatim (root `FACT_SHEET.md` "Dev-tool parity", refused on drift by `tests/test_dev_tool_parity.py`), plus `psutil`, which only the self-test harnesses import. The Assessment world declares its own (§5 *Dependency worlds*).

---

## 7. Failure and recovery

**The result block.** Every terminal path emits four lines: `RESULT=` / `EXIT_CODE=` / `RUN_ID=` / `RECEIPT_PATH=`. **Read the block, not the process exit code alone.** `EXIT_ERROR = 3` exists so a crash is never mistaken for a red batch. The gate total is printed above the block, never inside it.

| Symptom | Meaning | Action |
|---|---|---|
| `bound pytest-family members reported no pytest node` | a bound member's selector matched nothing in the trace | the selector is wrong or the node was deselected; fix the member, not the gate |
| `bound pytest-family members reported only SKIPPED pytest nodes` | every node of a member skipped (pytest still exits 0) | one non-skipped node settles a member (§5); narrowing needs plan-time applicability |
| catalog digest mismatch | an argument differs, or the catalog content moved | read the cause `execution.catalog_digest_causes` names (`DEVELOPMENT_CONTEXT_ARGUMENTS` maps each context field to its CLI flag) before re-planning |
| `CONSUMER_MAP_STALE` / `PLAN_INCOMPLETE` | the candidate's map is not what its tree generates / a consumer, importer or world is not run (§4) | regenerate the map with `consumer_map --write` under Product authority / fix the Family or slot coverage; never widen the plan by hand |
| `T3 plan is stale before provider execution` | the candidate fingerprint moved between planning and execution | re-prepare; never re-point an old plan |
| `provider … has no owned basetemp` | run outside the wrapper | run through `tools\lane-exec.ps1`, or pass `pytest_basetemp` explicitly |
| `Basetemp removal failed` | something holds the leaf open; names are privilege- and lane-separated, so not a foreign owner | close the holder; the command was not executed |
| `PYTEST_ADDOPTS is not parseable` | inherited garbage in the variable | clear it and re-run through the wrapper |
| `GATE_ENVIRONMENT_REFUSED (<entry>): …` | the caller's environment carries an instance/root variable or a GIT_CONFIG_* set Git would refuse (§6 *Gate environment admission*) | unset the named variables, or complete or correct the named GIT_CONFIG_* indices, and re-run; no collection, provider or command was started |
| `TEMP_ROOT_REFUSED: …` | the argument or `OS_DEVINFRA_TEMP_ROOT` fails admission (§6) | point it at an existing absolute directory outside the tool root, `.git` and every checkout, or unset it |
| BLOCKED with `state_drift` | a declared state root changed during the batch (§5) | stop the writer (a service writing the candidate's `os_organism/**/data`, or another lane's gate on `<TempRoot>`) and re-run; never widen the bracket |

**Locked or corrupt timing store.**
- A lock is not corruption: `database is locked` is retried for at most `BUSY_BUDGET_SECONDS` (30 s), then answered `store blocked` with its reason, and nothing is renamed.
- `quarantine` renames the store aside only when `verified_unusable` proves it bad (not a regular file, not SQLite, `quick_check` damage, or a foreign schema id), and its `-wal`/`-shm` move with it.
- An unresolvable location is `store blocked` too (§5 *Store*); there is no fallback location.
- History reads (`connect_readonly`) cannot write. `record_batch` and `read_report` are total; nothing raises into a verdict.

---

## 8. Verification

**DevInfra self-tests.** Run directly under the DevInfra environment, never recursively through the productive gate controller. They do not replace approved Product evidence.
- **Parallelism.** Parallel by default (`-n auto` in `addopts`). Pass `-n 0` for a single node or a handful of tests: worker start-up costs more than it saves. `--pdb` forces zero workers.
- **Basetemp.** `OS_DEVINFRA_PYTEST_TEMP` is optional. It may point to an absolute antivirus-excluded root, and `tests/conftest.py` redirects only the default basetemp, never an explicit `--basetemp`, and never `TEMP`/`TMP`.
- **Bytecode.** Child bytecode output is disabled to protect verified exports.
- **Timing files** live outside basetemp: complete runs advance `current.xml`/`previous.xml`, partial runs update `partial.xml`. `OS_DEVINFRA_TIMING_ORDER=off` disables longest-first scheduling.

**Admission.** Permanent tests are admitted and retired by the project test strategy (optional PM pointer: `<PMRoot>\Core\Test_Strategy.md`). It forbids permanent tests of tests and handwritten catalog mirrors; engine refusal tests use malformed inputs to prove engine behaviour. Catalog structure is refused by the engine at build time (`EvidenceCatalog` construction, `require_structural_ownership`), not by committed tests that restate catalog content.

**Guards.**
- `consumer_nodes.collect_consumers` collects per interpreter world and verifies source identity against concurrent edits.
- Reviewed producer → consumer relations are held at slot level in `tests/quality/test_consumer_containment.py` (`RELATIONS`): a producer change must select the Family holding the consumer's slot.
- Export completeness: `tests/devtools/test_mirror_parity.py`.
- State write boundary: `tests/drills/test_write_boundary.py`, `tests/quality/test_state_bracket.py`.

**Process-marked drills.** A WO changing T3 orchestration or planning runs `-m process` in its permitted inner loop (`tests/drills/test_t3_orchestration_drills.py` is `process`-marked, which development Full pytest deselects). Inner-loop evidence never substitutes for the terminal gate.

**Disposable harness.** `tests/drills/drill_harness.py` and `tests/process_support.py` build test-owned Git/Product universes. They must never modify operator Git configuration, real Product state or live control state.

**Documentation-only check** (no Product file changes): plan a synthetic modification of a `*.md` path against a catalog of the reference Product (for example `tests.catalog_support.offline_catalog` and `planner.plan_development`). The expected result is `T1`, no Family, no batch, no reason.

---

## 9. Limits and invariants

- **T0 makes no completeness claim** and cannot satisfy T1/T2.
- **Budget a sweep for the catalog.** The consumer map and any other `CATALOG` path plan GLOBAL with the D26 sweep, unless the map diff is measured tests-only (§4).
- **`live` runs in no gate.** It is deselected from every development and integration Full-pytest batch (`execution.full_pytest_deselected`). A runtime-only `live` node is asserted nowhere; E4 refuses a `live` node silently deselected inside a bound member.
- **The bracket watches the shared `<TempRoot>` roots.** `gepetto-node-trace` and `gepetto-t3` are machine-global. The machinery writes only into `lane-<id>[-elevated]` subtrees, and other lanes' subtrees are excluded by rule. Every T3 run shares the subtree `lane-integration[-elevated]`; its entries are named by run, so another run's entry there is drift, never this batch's. Accepted residual: a *test* that writes into another lane's subtree goes unseen; a top-level entry is still drift.
- **T3 brackets the primary worktree.** A service writing the candidate's `os_organism/**/data` during a T3 batch BLOCKS it. Re-run or stop the writer rather than widen the bracket.
- **Self-test temp isolation needs the environment, not just `tempfile.tempdir`.** Patching `tempfile.tempdir` redirects only the interpreter. A test driving real gate batches would have its children write traces into the operator's temp root. `isolated_temp_root` therefore sets `TMPDIR`/`TEMP`/`TMP` and removes `OS_DEVINFRA_TEMP_ROOT`.
- **A Family claim on another owner's test file must be a real consumer.** A trigger on a foreign test module that imports nothing of the Family's owner cannot fail for that owner's reason. It still makes the foreign test plan T2 over the Family's whole closure where its siblings plan T1 (example: `test_m2_catalog.py::TestPortsIsNoLongerAnM2Surface`).
- **A whole-directory member for packages without `live` nodes.** `epoptis.dependency_reporting` claims its `tests/` directory by one member, so a test written later is covered the day it lands. A `live` node added there is refused by E4 as a silent deselection, and caught at T3 by the ownership census.
- **`PYTEST_XDIST_AUTO_NUM_WORKERS` is not guarded** by the wrapper, and it overrides `-n auto`. Provider children are protected only incidentally, by the `PYTEST_XDIST_` sweep in `provider_environment`; a T0 `-Command` child is not protected.
- **Timing is never evidence** (§5).
- **A confined world plan (§4 *World-confined rule*) proves less than GLOBAL.** Not covered by the selected evidence:
  - (a) The release path syncs the real Assessment lock (Product `tools/release/materialize.ps1`); `release_fixtures.py` reads that lock but derives a reduced fixture lock (closure of `pyyaml` only), which is no full sync proof. `pyyaml` is a root package, so moving it is never confined.
  - (b) Data or format coupling: world outputs read later by root code.
  - (c) Native or binary compatibility on the release host.
  - (d) Root-tree modules the world executes (about 150) under the new packages, beyond what the world's tests exercise.
  - (e) Imports the map records as unresolved, and dynamic imports. Unresolved names do not invalidate the map's local import graph, so clause e still holds with them; an import into the world that the map cannot see (dynamic, by string) is not noticed.
- **The world environment admission is a point-in-time check** (§5). It sees the installed set at the call before and the call after a batch, so a change made and fully restored between them is not seen. It compares distributions and versions as the observer does, not file contents. `compat_check` does not run it. The Device world is not executed by any gate, so no gate checks it.
- **Verify's code comes from two roots.** The script runs from the candidate (`<candidate>\tools\Invoke-EnvironmentProvision.ps1`, with its `tools\release\release-common.ps1`). The observer it imports (`os_organism.Epoptis.dependency_reporting`) comes from the `-RepoRoot` the gate passes: the root of the executing interpreter. Verify puts that root first on the observer's `sys.path` and refuses an Epoptis from anywhere else. At T1/T2 both are the lane. At T3 the candidate is the merge worktree, so the script is the merge candidate's while the observer is the interpreter root's, which can differ from the merge candidate.

---

## 10. Catalog map

The map lists every Family of the live catalog, one row each, grouped by owner, with evidence category, observation scope, disposition, edge quality, fallback, trigger surface and declared property. Cohort Families show their slots, roles, providers, allowed roots and triggers from `policy_catalog` (`DYNAMIC: <n> slots`), never a candidate's members, and the map names `Catalog policy digest (map context)`.

It is rendered on demand from the catalog and **not committed**: to standard output, or to a file named with `--output`. There is no `--write` mode.

    python -m os_devinfra.quality.catalog_map --product-root <product> --product-python <canonical-python> [--output <file>]
