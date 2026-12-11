# Quality engine — behaviour and migration reference

## Scope and authority

Current repository/world selection is documented in [REPOSITORY_WORLDS.md](REPOSITORY_WORLDS.md). This sheet describes **executable Test Center behaviour**, not authorization: approved scope, cadence and acceptance come from the issued work order (optional PM pointer: `<GEPETTO_PM_HOME>\master.md` §6). Current catalog, verified source, plan and receipts own executable truth; source locations and counts can evolve. The DevInfra root `FACT_SHEET.md` owns activation and immutable exports. Read only task-relevant sections for an authorized gate or DevInfra quality change; historical WOs are not execution preconditions.

## Candidate inspection (non-authorizing)

These interfaces inspect candidate data; they do not activate an export, create an
executable EvidencePlan/receipt, register a Family or migrate a catalog selector.
Product owns proof declarations; DevInfra owns required roles, independent legs
and gate eligibility. Product-proposed roles cannot weaken an obligation.

| Source / interface | Operational boundary |
|---|---|
| `os_devinfra/quality/qualification.py::qualify_development` / `qualify_integration` | Use the productive planner's shared selection computation and normal verified input readers. Return `QualificationResult` with `qualification_only=true`, `execution_authority=none` and an engine-content fingerprint, not VERIFIED export/run identity. Productive planning still enforces selected-export identity. |
| `consumer_nodes.py::collect_consumers` | Bounded requested-module pytest collection per canonical world; inherited markers and source/interpreter/cache identity are checked. It executes collection hooks, not test bodies; failures, partial/empty evidence or stale inputs refuse. |
| `consumer_nodes.py::collect_inventory` | Candidate-node inventory: every collected node of every Python world plus the Node test files, with literal proof slots and effective `tier_b`. Same subprocess boundary and identity checks; uncached. Nothing in planner, catalog or execution consumes it yet. |
| `proof_slots.py::resolve_cohorts` | Export-owned slot policy and cohort modes (C1 = DYNAMIC), and the resolver from an inventory to per-Family members, residual and T3-only slots. Every production catalog build goes through it (`catalog.candidate_catalog`). |

**Candidate-node inventory contract** (`collect_inventory(product_root, canonical_python, slots)`):
- **Python worlds.** Each world is collected whole in its own interpreter, with `--collect-only -n 0`, no addopts and no cache provider.
  - The root world uses Full pytest's scope: `os_organism`, with every `WORLD_ROOTS` entry `--ignore`d.
  - Each declared world collects its own root.
  - Both load the product root's pytest configuration.
- **What each node records.** World, node id, sorted unique `os_organism_proof` slots, and effective `tier_b`.
  - Slots come from `item.iter_markers`: module `pytestmark`, class, function and inherited marks alike.
  - Untagged nodes are part of the inventory.
- **Slots.** A slot is exactly one positional `str` matching `SLOT_ID` (dotted lowercase, at most `SLOT_ID_MAX` characters), with no keywords.
  - It must name a slot of the supplied policy, which is itself grammar-checked.
  - The literal `os_organism_proof("<slot>")` must appear in the node's own module file. This is a byte search, not AST membership inference.
- **Node.** `*.test.js` files under `NODE_TEST_ROOTS` are inventoried from bytes only; JS is never evaluated.
  - Tags are `// @os-organism-proof <slot-id>` lines, one slot each, several per file. They must sit in the leading comment/blank header of at most `NODE_HEADER_LINES` lines.
- **Spellings (BL-205).** The reader accepts `os_organism_proof` / `// @os-organism-proof` and, until M2.4, the pre-M2 `gepetto_proof` / `// @gepetto-proof` (`consumer_nodes.PROOF_MARKERS`); generated carriers write the new spelling only.
- **Budget.** One `INVENTORY_TIMEOUT` (110 s) covers all world collections; the owned process tree is killed when it runs out.
  - Source identity (`_source_state`) is taken first and rechecked after each world and at the end; each world's identity (`_world_identity`) is rechecked after its collection.
  - Requested-module `collect_consumers` keeps its payload, cache and `COLLECTION_TIMEOUT`.

| Refusal | Cause |
|---|---|
| `CONSUMER_INVENTORY_POLICY_INVALID` | a supplied policy slot is not a valid slot id |
| `CONSUMER_INVENTORY_SLOT_MALFORMED` | non-`str` argument, wrong arity, keyword argument, or grammar/length violation |
| `CONSUMER_INVENTORY_SLOT_NOT_LITERAL` | the slot is not written literally in the node's module (variable, expression, imported or hook-added mark) |
| `CONSUMER_INVENTORY_SLOT_UNKNOWN` | a Python or Node slot is absent from the supplied policy |
| `CONSUMER_INVENTORY_NODE_HEADER_MALFORMED` / `_DUPLICATE` | malformed tag line or tag outside the header / the same slot twice in one file |
| `CONSUMER_INVENTORY_NODE_UNREADABLE` | a trusted Node test file is not UTF-8 readable |
| `CONSUMER_INVENTORY_OUTSIDE_ROOT` | a Python node outside its world's roots, or a tagged `.test.js` outside `NODE_TEST_ROOTS` |
| `CONSUMER_INVENTORY_BINDING_MISMATCH` / `_INVALID` / `_PARTIAL` / `_EMPTY` / `_DUPLICATE` | collector output for another root, interpreter, world, source, nonce, scope or mode; malformed fields or a `tier_b`/proof flag that disagrees with the markers; errors, deselection or initial ≠ final items; no node; a duplicate JSON key |
| `CONSUMER_COLLECTION_FAILED` / `_TIMEOUT` / `_SOURCE_CHANGED` / `_WORLD_CHANGED` / `_UNAVAILABLE` | the shared boundary: non-zero collection exit (including errors and strict-marker refusals), budget exhausted, source or world identity moved, OS/parse failure |

**Inventory limits.**
- An untagged `.test.js` outside `NODE_TEST_ROOTS` is not inventoried.
- Literalness is judged per module file. A slot inherited from a base class in another module refuses rather than being traced.
- Every call collects; wall time is bounded by `INVENTORY_TIMEOUT`, not amortized.
- Proof: `tests/quality/test_candidate_inventory.py`.

**Proof-slot policy, cohorts and the candidate catalog** (`proof_slots.py`, `catalog.py`, `catalog_cohorts.py`, BL-182).
- **Cohorts.** 19 cohorts: C1 (EC.UI, `proof_slots.C1`) and the 18 AP-4 cohorts (`catalog_slots.AP4_COHORTS`, one per census tranche). Every cohort is resolved from the candidate's inventory at every catalog build; there is no other way to build one. No slot holds an open ruling.
  - The catalog factories declare each Family's metadata and triggers and name no Product test. A Family's members are its cohorts' resolved slots, plus, for a Family no cohort names, its own factory members (DevInfra self-test Families, and the one technical Product pin `e3.comms_harness_capture` with its 13 Full-pytest exclusions).
  - Each cohort's record (`CohortRecord`, digest-bearing) carries mode `DYNAMIC`; a record naming any other mode refuses (`COHORT_RECORD_INVALID`).
  - A candidate's only input, the inventory, carries tags. A mode-like tag is an unknown slot.
- **Candidate catalog (every production build).** `catalog.candidate_catalog(context, product_root, canonical_python)` collects `consumer_nodes.collect_inventory` once for the call and builds every cohort from it (`representative_catalog(context, inventory=...)`). Any collection or resolver refusal refuses the catalog; there is no fallback.
  - Entry points: `execution._cli` (each T1/T2 batch command) and `integration._catalog` (T3). A development plan is built the same way by its caller (no plan CLI exists): `candidate_catalog(...)` then `planner.plan_worktree`.
  - **Node members are their declared files.** A resolved Node member id is the common parent of the files its slot's candidate tagged, or the residual's root; `execution.node_addressed_batch` addresses each member by its declared `product_selectors`, both for the launch and for the per-file verdict (`run_bracketed_batch(..., outcome_batch=...)`, development and T3).
- **Committed artifacts are candidate-independent (BL-182 WO-3-A A1).** No committed DevInfra file and no DevInfra self-test may go stale or red because a candidate adds, renames, moves or deletes a tagged C1 test.
  - `catalog.policy_catalog(context)` builds every cohort from `proof_slots.policy_inventory()`, one canonical carrier per slot (`policy_carriers()`), so it is a pure function of the export. `docs/quality/CATALOG_MAP.md` renders it: cohort Families show their slots, roles, providers, allowed roots and triggers (a "Cohort C1 ... DYNAMIC, policy" section, and `DYNAMIC: <n> slots` per Family), never a candidate's members, and the map pins `Catalog policy digest (map context)`. `catalog_map --check` and `tests/quality/test_catalog_map.py` compare that policy view only.
  - Self-tests: `tests/catalog_support.offline_catalog` resolves C1 from test-owned carriers and every other cohort from the configured reference Product's own inventory, so DevInfra names no Product test for them; `reference_catalog` is that candidate's catalog unchanged. Pure resolver cases and disposable repositories use the export's policy carriers (`with_ap4`, `ap4_carriers`).
  - `representative_catalog(context)` without the inventory refuses (`COHORT_INVENTORY_REQUIRED`). The test-justification reporter reads no Product by design (`os_devinfra/test_justification/eligibility.py`, `load`), so its current eligibility refuses that way. `member_coverage.plant_member_stubs` (disposable T3 fixture repos) plants one tagged carrier per slot and builds its catalog from exactly those carriers.
  - `representative_catalog` accepts only a `CandidateInventory`; anything else refuses (`COHORT_INVENTORY_INVALID`). Self-tests pass test-owned inventories (`tests/catalog_support.py`).
- **A Product ref without the slot tags cannot plan** under this export. Empty mandatory slots refuse `SLOT_EMPTY`; unknown tags refuse under an older export that does not define them. BL-192 adds `epoptis.observer_control.oracle`: the historical BL-182 tag commits alone no longer suffice. PM1 must mark the compatible Observer Control evidence before qualification with this export. Older incompatible candidates require their previous compatible export, explicitly coordinated by PL; retained exports are not automatically selected by Product revision.
- **Observer Control (BL-192).** `epoptis.observer_control` is E3-owned PRODUCT evidence with INCOMPLETE edges and GLOBAL fallback. Its three exact production triggers are the Observer HTTP adapter, UI DTO and control executor under `os_organism/EC/file_service/` (`catalog_scoped.scoped_families`). Mandatory C6 slot `epoptis.observer_control.oracle` resolves independent pytest/Root oracle members from Product markers under `os_organism/EC/file_service/tests`; no Product test paths are pinned. S1 keeps physical ownership and names the Family as a peer. Governance Families and slots are unchanged. `os_organism/Epoptis/observer/FACT_SHEET.md` alone is positively declared prose; Rust sources and Cargo contracts retain their existing classification.
- **Database Guard (BL-194).** `epoptis.database_reporting` is E3-owned PRODUCT evidence with a DERIVABLE_COMPLETE edge and `OWNER:E3` fallback: one prefix trigger, `os_organism/Epoptis/database_reporting/**` (`catalog_scoped.scoped_families`), so an edit of an existing package file plans bounded on it instead of INCOMPLETE_EDGE through the incomplete `os_organism/Epoptis/` boundary. Mandatory C6 root slot `epoptis.database_reporting.oracle` resolves every collected node under `os_organism/Epoptis/database_reporting/tests`, untagged; no Product test path is pinned and no Product tag is needed. A new module still plans `CATALOG_CHANGE` through the regenerated consumer map. `os_organism/Epoptis/database_reporting/FACT_SHEET.md` is declared prose (`catalog_devinfra.DECLARED_DOCUMENTATION`). Rust and Cargo paths keep GLOBAL planning.
- **Cost.** One inventory collection per catalog build: about 25–53 s measured on the Product (WO-1-D, WO-2-C), inside `INVENTORY_TIMEOUT` (110 s). A plan pays it once; each batch command pays it once more, because the executor rebuilds the plan's catalog.
- **Policy.** Export-owned source; a tag declares membership only.
  - `COHORTS` and `SLOTS` hold, per slot: Families, role, provider, world, allowed roots, `kind`, `derivation` and `ruling` (an open PL ruling).
  - C1's slots are in `proof_slots.C1_SLOTS`. Every other slot -- the AP-4 slots and the later BL-192 Observer and BL-194 Database Guard slots -- is maintained policy data in `catalog_slots.SLOT_ROWS`. Current membership, including the later BL-192 Observer slot, resolves from Product markers under the export's policy.
  - There are no policy gates (R3).
  - `validate_policy` refuses a malformed entry (`SLOT_POLICY_INVALID`) before any use.
- **Generic mechanism (BL-182 AP-4 R1).** A cohort is policy data alone: its slots, and for C1 its owner root and triggers. There is no per-cohort builder.
  - Family metadata (property, owner, triggers, evidence category, edge, fallback, disposition) stays in the factories. C1's Families come from `catalog._ui_families`, metadata only; C1's policy owns its triggers.
  - `catalog_cohorts.apply_cohorts` adds each cohort's resolved members to the Families its slots name, in cohort order; a Family named by two cohorts holds both cohorts' members.
  - A factory Family is declared before its members exist, so its evidence demand (a required independent ORACLE when `semantic_proof_required`, a NON_VACUITY member when `non_vacuity_required`) is checked by the catalog that holds it (`contracts.require_family_evidence`, on every `EvidenceCatalog` built or loaded).
  - A cohort with an owner root (C1) also has a residual: every node under the root without a slot of that cohort. AP-4 cohorts have none; their whole-directory bindings are root slots.
  - A slot with an open ruling refuses the build (`SLOT_RULING_OPEN`).
- **Slot kinds (R3).** A `tag` slot resolves the candidate's `os_organism_proof` tags inside its allowed root. A file, class or function binding becomes a module, class or function tag at that exact granularity. A `root` slot resolves every collected node of its world under its one root, without tags, as the directory selector (a whole-directory binding); tagging it refuses (`SLOT_NOT_TAGGABLE`). Assessment-world slots (`pytest_assessment`) resolve from the Assessment world's collection.
- **Granularity (PL ruling, BL-182 WO-4-A).** A slot is one independently necessary evidence obligation, not a test implementation. The default is one slot per Family and role; roles (ORACLE, WIRING, NON_VACUITY) stay apart. A separate slot exists only where (a) its obligation has another owner or another world than the Family's other members of that role, (b) the catalog source names the member as its own obligation, or (c) it is a refusal proof beside a positive one. One slot may span several carriers. A root slot (one whole directory) cannot share a slot with tag carriers.
- **Naming.** C1 ids stay. Elsewhere `<family_id>.<role>`, plus `.<obligation>` for a separate slot: the owner's root name or the world for (a), the obligation the catalog names for (b), `refusal` for (c). Never a file, class or function name; no digest suffixes. A test serving several slots carries one tag per slot.
- **Carriers.** Tag at the coarsest correct carrier: a module tag only when every node of the file belongs to that one slot, else a class or function tag.
- **Every tag is effective.** A tag of a policy-defined slot is validated and resolved; an undefined slot id refuses (`SLOT_UNKNOWN`).
- **Member ids.** A resolved member's id is its provider prefix plus the one path, file or node prefix its selectors share. Selectors compact to a whole file, a whole class or a whole parametrized function when every collected node of it is selected. Where members of one Family select different nodes under one shared prefix, `#<slot id>` (and `#tier_b` for a slot's T3-only part) follows it; two slots selecting the same nodes still refuse (`SLOT_MEMBER_COLLISION`).
- **Gates per carrier (R5).** A slot wholly `tier_b` is T3 only. A slot over several carriers keeps each wholly `tier_b` carrier (file, class or function) as a T3-only member beside the member of its other carriers, so merging carriers into one obligation never moves a T3-only test into T1 or T2.

| C1 slot | Provider / world | Families | Role | Allowed root |
|---|---|---|---|---|
| `ec_ui.{behavior,completion,pending,runtime}.oracle` | `node_test` / node | its one `ec_ui.<key>` | oracle | `os_organism/EC/ui` |
| `ec_ui.ledger.wiring` | `pytest` / root | all four | wiring | `os_organism/EC/ui/tests` |
| `ec_ui.router_launch.wiring` | `pytest` / root | `ec_ui.behavior`, `ec_ui.runtime` | wiring | `os_organism/EC/router/tests` |

- **Gates (R3).** A slot is required at every gate where it has runnable nodes.
  - When every tagged node is `tier_b`, the slot binds at T3 only (`ALL_TIER_B` in `not_required_t1_t2`), with `deselected_markers=("tier_b",)`. It is not refused.
  - Mixed tier binds at T1–T3; execution's tier deselection runs its T1/T2 part.
  - The factory proves that each member's catalog binding (`member_is_bound`) equals its resolved gates (`COHORT_GATE_BINDING_MISMATCH`).
- **DYNAMIC C1 triggers (R4).** All four Families trigger on `os_organism/EC/ui/**`, and `ec_ui.runtime` also on the Caddyfile.
  - A non-empty residual triggers on the prefix.
  - There is no per-file source list.
- **Resolver contract.** `resolve_cohorts(inventory, dynamic)` returns one `CohortResolution` per DYNAMIC cohort:
  - per Family, its triggers and its `ResolvedMember`s;
  - the residual members and `not_required_t1_t2`;
  - `owner`, `owner_root` and `residual_empty_proven`.
- **Member shape.**
  - Each member carries its slot and gates.
  - `member_id` is `<provider prefix>:<physical>`, where physical is the one file or the common parent of all selectors, so the path-parsing sites keep working.
  - Selectors are node ids, or the whole file when every collected node of that file carries the slot.
  - `repository_selector()` is the projection that `maintained_declarations(families, resolved)` uses verbatim (`DYNAMIC_PROJECTION_INVALID` / `_UNUSED`).
- **Residual (R3, R5).**
  - Untagged pytest nodes under the owner root become residual members, one per world (`pytest:<root>`).
  - Untagged `*.test.js` under the owner root become the Node part (`node_test:<root>`).
  - **Census.** `catalog_cohorts.require_cohort_census` recounts from the inventory, independently of the resolver: every node under the root is in a slot member or the residual, the residual is exactly the untagged nodes, and `residual_empty_proven` holds iff nothing there is untagged.
  - **Proven empty.** The catalog then omits the residual Family, because the planner refuses a triggered Family with no executable member.
  - **Ownership.** `require_structural_ownership` skips a DYNAMIC owner, since the census proved it whole at this candidate.
- **Catalog record (an extension of v2).** `EvidenceCatalog.cohorts` holds one `CohortRecord` per DYNAMIC cohort: cohort, mode, owner, residual Family, `inventory`, `residual_empty_proven`, slots, `tier_b_only_slots`.
  - `inventory` is `cohort_inventory_digest`: the digest of every tagged node of the cohort's slots and every test under the owner root, with slots and tier. The candidate's inventory is bound into `catalog.digest` through it; Product bytes the cohort does not read do not move it.
  - The record is in `to_dict` and the digest. The key is omitted when there are no records.
  - **What a plan does not claim, stated.** A T1/T2 plan over this catalog binds no member of a slot in `tier_b_only_slots` (all its nodes are `tier_b`), and a proven-empty residual is omitted. Both facts are in the record the plan's `catalog_digest` binds, and each T1/T2 batch command prints them after its receipt as `[NOTE] cohort C1: ...` lines (`CohortRecord.notices`). Plan and receipt schemas are unchanged.
  - `catalog_cohorts.require_cohort_records` checks it on every build and load:
    - proven empty ⇒ the residual Family is absent;
    - not proven ⇒ the residual is present with members and an oracle;
    - any residual Family present without members refuses;
    - a catalog may hold any subset of Families, so a dropped record is caught by the digest every plan is bound to, not on load.
- **Determinism.** Everything is sorted; the same inventory gives an equal resolution and catalog digest.

| Refusal | Cause |
|---|---|
| `SLOT_POLICY_INVALID` | duplicate cohort/slot, bad id, slot Family outside its cohort or on the residual, provider/world/root combination not allowed |
| `SLOT_COHORT_UNKNOWN` | `dynamic` names a cohort the policy does not define |
| `SLOT_UNKNOWN` | a Python or Node tag the policy does not define (including a candidate-declared mode) |
| `SLOT_NOT_TAGGABLE` / `SLOT_RULING_OPEN` | a tag naming a root slot of a DYNAMIC cohort; a DYNAMIC cohort holding a slot whose PL ruling is open |
| `SLOT_PROVIDER_MISMATCH` | a pytest tag on a Node slot, or a Node header on a pytest slot |
| `SLOT_OUTSIDE_WORLD` | a pytest tag collected in another Python world than the slot's |
| `SLOT_OUTSIDE_ROOT` | a tag outside every allowed root of its slot |
| `SLOT_EMPTY` | a slot of a DYNAMIC cohort with no tagged node or file (carrier removed or untagged); the message names the slots and the remedy (a candidate that contains the tag commit) |
| `SLOT_MEMBER_COLLISION` | two slots resolve to the same member id in one Family |
| `COHORT_INVENTORY_INVALID` / `COHORT_INVENTORY_REQUIRED` | the inventory is not a `CandidateInventory`; a catalog built without a candidate inventory |
| `COHORT_CENSUS_INCOMPLETE` / `COHORT_RESIDUAL_CLAIM_FALSE` | a node under the owner root unowned, or a residual that is not exactly the untagged nodes; an empty claim the inventory or the catalog contradicts |
| `COHORT_GATE_BINDING_MISMATCH` | a member's catalog binding differs from its resolved gates |
| `COHORT_RECORD_INVALID` | malformed record, a mode other than `DYNAMIC`, or a residual Family that is not the owner's |

- **Order.** Every tag is checked first, in sorted order; nothing resolves until all of them pass. Every resolver refusal refuses the catalog build (R2: no fallback to pins).
- Proof: `tests/quality/test_proof_slots.py`, `tests/quality/test_cohort_mode.py` (including a real collection of a disposable tagged and untagged candidate), `tests/quality/test_ui_catalog.py` (UI planning and real Node execution).

**Slot delta report** (`slot_delta.py`, BL-182 AP-10). Diagnostic only.
- **Purpose.** Tests inside a slot are Product-owned and freely reorganizable (PL ruling), so a membership loss inside a slot is not refused. This report makes it visible for Product review. It authorizes nothing, blocks nothing, writes nothing into the Product, and no planner, execution or integration path calls it (`tests/quality/test_slot_delta.py` pins that nothing else imports it). The only blocking rule stays `SLOT_EMPTY`.
- **Invocation** (from `<DevInfraRoot>`):
  `.venv/Scripts/python.exe -m os_devinfra.quality.slot_delta --product-root <root> --python <root>/.venv/Scripts/python.exe --base <commit> --json <out.json> [--base-python <python>] [--scratch <dir>]`
  - Prints the human summary on stdout and writes the JSON (`gepetto.slot_delta/1`, sorted keys and lists, byte-identical on a rerun) atomically to `--json`.
  - Exit 0 for every completed report, whatever it contains. Exit 2, with `slot_delta: no report: <reason>` on stderr and no JSON written, when either inventory or the base checkout cannot be produced.
- **What it compares.** The candidate is the Product root as it stands: HEAD, index and worktree, collected by `consumer_nodes.collect_inventory`. The base is the `--base` commit. Both are full inventories, collected with `admit_undefined=True` so that an undefined but well-formed slot id is reported rather than refused. Every one of the defined slots (`proof_slots.SLOTS`: C1's and every `catalog_slots.SLOT_ROWS` row) is covered, whatever its cohort mode. A tag slot's members are the nodes tagged with it. A root slot's members are every collected node of its world under its root, as `proof_slots` resolves them. Node test files are members by their header (`node:<path>`). Python nodes are `<world>:<node id>`.
- **Per slot** (a slot is listed only if something changed): nodes removed, nodes added, and the state on each side (`empty`, `tier_b_only` or `runnable`), with these flags:
  - `became_empty` / `became_non_empty`;
  - `tier_changed`: wholly `tier_b` on one side and has runnable nodes on the other.
- **Also reported:** nodes present on both sides that lost all their tags or gained their first one, and undefined slot ids with their nodes, per side.
- **The base without mutation.** The base is checked out into a new repository under `--scratch` (default: the system temp root), which borrows the Product's object store read-only through `.git/objects/info/alternates`. It copies the Product's `core.autocrlf`, `core.eol` and `core.symlinks`, so the bytes match a Product checkout. The scratch directory is deleted afterwards. The Product repository is only read (`rev-parse`, `config --get`, and the inventory's own reads): there is no checkout, stash or `worktree add` in it.
- **Interpreters.** Both sides collect in the candidate's interpreter worlds, so every world lock of the base must equal the candidate's. Otherwise the report fails with `... canonical world lock differs ...`; pass `--base-python` with an interpreter of a Product tree that carries the base locks.
- **What it cannot tell.**
  - A rename or move is one removal plus one addition. There are no rename heuristics, and a renamed node is not "the same node", so no tag loss or gain is claimed for it.
  - It does not judge whether a change keeps the obligation proven.
  - A tracked Node test file deleted in the worktree but still in the index makes the candidate inventory refuse (`CONSUMER_INVENTORY_NODE_UNREADABLE`): stage or commit the deletion.
- **Cost.** Two full inventories plus the base checkout, about 60–70 s measured on a full Product clone (BL-182 WO-10-A). Each inventory has its own `INVENTORY_TIMEOUT` budget.

Use explicit candidate root/interpreter, verified ConsumerMap/catalog contexts and
reviewed DevInfra obligations. Preserve refusal evidence; renew changed source/world
bindings rather than weakening checks. Product declarations remain product-owned; inspection does not grant execution or change gate ownership.

Focused verification entrypoints (run only under an authorized envelope):
`tests/quality/test_pre_activation_qualification.py` and `test_e2_tier_b.py`. Local
observation/reporting has its
separate operational reference in
`os_devinfra/test_justification/FACT_SHEET.md` and methodology in
`docs/TEST_JUSTIFICATION.md`.

## Source and generated-map boundary

The product owns `os_organism/E3/quality/catalog_consumers.json`; DevInfra owns its generator and the generated `docs/quality/CATALOG_MAP.md`. `consumer_map --product-root <product> --product-python <canonical-python> --check` verifies without writing; only explicit `--write` permits output. `--output` alone is not write authority. The planner refuses stale candidate maps (`CONSUMER_MAP_STALE`) and incomplete plans (`PLAN_INCOMPLETE`). §2 lists canonical sources; §4 owns algorithm details. The quality engine is `os_devinfra.quality`, executed from the verified selected export rather than an old product extraction or mutable checkout.

---

## 1. What this is

`os_organism/E3/quality/` is a **library**, not a CLI. A gate is three moves: build a
ChangeSet, plan against the catalog, execute the plan's batches through the wrapper.
There is no development-plan command; the owning PM/EX calls the API
(`os_devinfra/quality/__init__.py:92-93`) and writes the plan outside the worktree.

The planner emits `T1` or `T2` and **cannot emit a development T3** — `GateLevel` has
exactly `T1`/`T2`/`T3` (`contracts.py:292`), `plan_development` sets only the first two
(`planner.py:2149-2172`), and `validate_development_plan` refuses anything else
(`execution.py:578-579`). T0 is not a planner concept at all: it appears nowhere in
`GateLevel`, and is a wrapper-only label (`tools/lane-exec.ps1:191-192`).

---

## 2. Boundaries and sources of truth

| Source | Where | What it is authoritative for |
|---|---|---|
| **Catalog** | `catalog.py:634` `representative_catalog(ctx)` | Families, triggers, members, provider contexts, owner boundaries, irrelevant surfaces. Assembled in-process (`catalog.py:645-660`) from the Family factories `catalog_s1`, `catalog_m2`, `catalog_devinfra`, `catalog_scoped`, `catalog_shared`, `catalog_bootstrap` and `catalog_capabilities`, the assessment and UI Families inside `catalog.py`, and the residual owner Families of `catalog_owners`; cohort members are then applied (`catalog_cohorts.apply_cohorts`). There is no catalog file to read. |
| **Ownership inventory** | `os_organism/E3/devtools/ownership_inventory.json` | The declared debt of nodes no Family claims. Hand-edited by design, shrink-only. |
| **Generated maps** | `os_organism/E3/quality/catalog_consumers.json`, `docs/quality/CATALOG_MAP.md` | Generated, never hand-edited: `python -m os_devinfra.quality.consumer_map --product-root <product> --product-python <canonical-python> --check` and `python -m os_devinfra.quality.catalog_map --product-root <product> --product-python <canonical-python> --write`; each is regenerated and compared by its parity test (`tests/quality/test_consumer_map.py::TestMapFreshness` and the planner map-freshness checks (the former `dev.consumer_map_parity` Family is retired); `tests/quality/test_catalog_map.py`, Family `dev.catalog_map_consistency`). |
| **Timing store** | `<TempRoot>\gepetto-gate-timing\gate-timing.sqlite3` (`gate_timing.py::store_path`) | Rolling gate cost. **Diagnostic** — its only gate-relevant use is the provider **timeout** bound (§5). |

The catalog is content-addressed: `catalog.digest` feeds the ChangeSet, the plan and
every receipt, so a catalog edit invalidates a plan built before it
(`planner.py:1748`, `execution.py:580`).

The generated `CATALOG_MAP.md` is the current Family/domain/ownership inventory; historical counts, digests and node totals are not pinned here. Provider categories are `pytest`, `pytest_elevated`, `full_pytest`, `powershell_smoke`, `node_test` and `pytest_assessment`. Full pytest is a policy/substitution batch, not an individual Family member. The machine-consumed documents `tools/dev-lanes.FACT_SHEET.md` and `docs/quality/CATALOG_MAP.md` have dedicated guards; this prose is documentation-only.

### Evidence domains, observation scope and disposition

**Domain.** `EvidenceFamily.evidence_category` (enum `EvidenceCategory`, `contracts.py:210-232`) is the Family's
evidence domain: `product` (the Os product runtime), `devinfra` (Test Center, lane tooling,
dev tooling), `assessment` (the Assessment Center and its dependency world) or `cross`
— the exception bridge for one oracle that necessarily protects more than one domain
(P6), never a fourth equal world. The domain follows the Family's **ORACLE** (P5):
`tests/quality/test_evidence_category.py::_derive` classifies the paths a Family's ORACLE
members run — WIRING and NON_VACUITY members do not move it — and refuses any declared
value that differs. A path of another domain that must re-run the Family is a
**trigger** or a consumer-map reach edge, not a domain: `assessment.evaluation_pipeline`
triggers on `os_organism/E3/assessment/**` and reaches the root modules the Assessment world
executes through the map's (w) edge (§4); `e3.comms_harness_capture` triggers on the
seven product modules the harness measures. Classification of an oracle path: under a
`worlds.WORLD_ROOTS` root → `assessment`; a non-test module or an entry-root declarer →
its import region (declarers: `bin/*`, `os_organism/bin/*`, the bootstrap service table
`os_organism/EC/bootstrap/{facts,spawn}.py`, `tools/release/*.ps1` and
`os_organism/Epoptis/**/*.ps1` for product; `tools/*.ps1` for devinfra); a test file or other
non-module path → the tree it sits in, and where that is only the mixed `os_organism/` root,
the repository modules and paths it references. There is no free-form `category` slug.
Each Family's live domain is in the generated `CATALOG_MAP.md`; no count is pinned here.

**`cross` is declared, never derived by default.** A P6 oracle is ONE oracle, so its
paths have one role and the oracle rule cannot produce `cross`; the only `cross` Families
are the entries of `catalog_devinfra.P6_CROSS_FAMILIES`, each with its reason. One entry:
**`cross.world_lock_parity`** — oracle
`os_organism/E3/devtools/tests/test_dep_surface.py::TestWorldLockParity`, triggered by the
root and Assessment `pyproject.toml`/`uv.lock`. *Rationale:* one assertion constrains
the root world and the Assessment world together — shared packages resolve to one
version and the root runtime dependencies are declared verbatim in the Assessment world
— so a change on either side breaks it.

**Observation scope** (`contracts.py::ObservationScope`) is `bounded` | `repo_wide` |
`not_assessed`, declared and only ever *refutable* by the detector in
`tests/quality/test_evidence_category.py`. It is assessed — required, and required to be one of
the first two — exactly on `devinfra` and `assessment` Families (`SCOPED_CATEGORIES`),
and refused anywhere else. Each Family's live scope is in `CATALOG_MAP.md`.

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
`catalog.py::FAMILY_DISPOSITIONS` (`catalog.py:549`); an id there naming no live Family
refuses the catalog. It is catalog identity (it moves the digest) and **not a planner
input**. Each Family's live disposition is in `CATALOG_MAP.md`.

**Split evidence and ownership.** Current Family IDs, physical selectors and repository-world projections are owned by the catalog, generated map and `REPOSITORY_WORLDS.md`. Retired Families `dev.ownership_ratchet` and `dev.consumer_map_parity` must never be requested as new WO evidence. The active planner, T3 ownership census and direct DevInfra tests now own the relevant checks; `tools/check_import_boundaries.py` remains a separately authorized T0/quality probe.

**Wiring and diagnostic evidence cannot stand in for a proof.** `semantic_proof_required`
demands a required member that is both `ORACLE` and `INDEPENDENT`; `non_vacuity_required`
demands a required `NON_VACUITY` member; a `DIAGNOSTIC` member may never be required, and
a `SELF_DERIVED` member may never be an oracle (`contracts.py:111-118`,
`contracts.py:387-389`). The first two are checked by `EvidenceCatalog` for every Family it
holds, the last two when the member is built; a catalog that breaks any of them
does not load.

**Boundaries with `complete=True`:** `M2`, `S1`, `EC.Bootstrap`, `EC.Contracts`,
`EC.DeviceAgents`, `EC.MainHostLifecycle`, `EC.Profiles`, `EC.Registry`, `EC.Router`,
`EC.UI`, `EC.WorkerBee`, `Gepetto.Config`, `MK`, and the two owners carved out of `E3`:
`E3.DevTools` and `E3.CommsHarness`.
`complete=False`: `E3` (`catalog.py::representative_catalog`). Only a
`complete=True` boundary can contain a T2; under an incomplete boundary a surface falls
through to domain-GLOBAL (the matching Family's domain) or GLOBAL (§4). `S1` is complete
over its blocking Families **and** four M2 peers plus the E3 Observer Control peer
(`catalog.S1_BOUNDARY_PEERS`). S1 hosts their transports; semantic ownership stays with
M2 governance and E3 Observer Control, so the S1 partition includes their evidence.

**Exact triggers outside a boundary.** `os_organism/EC/caddy/Caddyfile` lies under no
boundary prefix and is mapped by exact trigger in two Families, one per thing its bytes
are proved for: `ec_bootstrap.start_decision_core` (its `{$GEPETTO_*}` placeholders ==
`facts._CADDY_ENV`, `EC/bootstrap/tests/test_facts.py`) and `ec_ui.runtime`
(the C1 cohort policy, `proof_slots.C1`; the runtime Node oracle reads the UI handler's
revalidation header). A Caddyfile edit plans those Families bounded, not `UNMAPPED_CHANGED_PATH`.
The same holds for `os_organism/setup.ps1` (`persistence.managed_database_lifecycle`, whose
`test_state_root.py` pins its `$DevStoreRoles` and runs it) and the root `.python-version`
(`dev.release_tooling`, whose manifest names that pin), BL-178 WO-1h-A (F180-01/06).
Nine of the eleven self-test modules no Family claimed (export, binding, provenance and
product-map self-tests) joined `dev.mirror_parity`, `dev.lane_provenance`,
`dev.quality_engine_core`, `dev.dev_binary_channel` and `dev.dependency_surface_preflight`;
`tests/test_oracle_binding.py` and `tests/devtools/test_external_hooks.py`, whose collection
and tree reads refute a BOUNDED owner, own the REPO_WIDE `dev.bound_export_execution`
(F178-13, BL-178 WO-1h-B).
Neither boundary's prefixes change; the bootstrap and UI catalog proofs admit exactly
these external triggers.

**The capability contract** (`catalog_capabilities.py:151-178`): one Family per
capability; its ORACLE member is exactly the module root and exactly one; WIRING members
are permitted, must be `INDEPENDENT`, and must lie **outside** the prefix. Completeness is
structural — prefix trigger plus directory member — so a file added under the prefix is
triggered and executed the day it lands, with no catalog edit
(`catalog_capabilities.py:17-22`). A capability that is also a library needs a second,
cross-domain Family for its outside consumers — `cross.worker_tool_surface`,
`cross.governance_library_surface` (`catalog_capabilities.py:47-54`).

**Live-only evidence.** No Product test carries the `live` marker. Every Full-pytest batch
deselects `live` (§5), so a live node added later would run in no gate; the ownership
inventory records no `unregistered` nodes.

---

## 3. Entry points

    candidate_catalog(context, root, python)      catalog.py:600
    representative_catalog(required_context)      catalog.py:634
    collect_development_changeset(...)            source.py:97  (via __init__.py:51)
    collect_committed_changeset(root, digest, base=, tip=)   source.py:262
    committed_source_identity(root, digest, base=, tip=)     source.py:241
    plan_worktree(root, catalog)                  planner.py:1626
    plan_committed_range(root, catalog, base=, tip=)         planner.py:1645
    plan_development(changeset, catalog)          planner.py:1681
    validate_development_plan(plan, catalog)      execution.py:570
    execute_plan_batch(...)                       execution.py:2308
    validate_plan_satisfaction(...)               execution.py:2493
    execution._cli (one T1/T2 batch)              execution.py:2601

**Committed-range mode (BL-182 OD5, PL ruling).** Work that is already committed is
planned straight from git, without the scratch-branch detour. For a clean tree whose
HEAD is the tip T and which descends from the base B, the change set is git's tree
diff B -> T (`source.collect_committed_changeset`, a `CommittedChangeSet` of
`RangeEntry` rows read from the tip commit). Its identity is
`contracts.committed_range_identity(B, T, catalog digest)` (domain
`committed-range-identity-v1`), where B is the resolved base commit. It occupies the
existing opaque `source_identity` of plan, receipt and attestation; no schema changed,
and a `CommittedChangeSet` has no serialized form. The dirty collector and every
existing plan are unchanged.
- **Over B, not HEAD.** `planner.plan_committed_range` passes B to the dependency
  deltas and to the consumer-map delta. The comment-only check compares B with T. The
  range is collected again after the deltas and refuses `COMMITTED_RANGE_MOVED` if it
  changed.
- **Same collector everywhere.** Planning, the executor's probe before and after
  every provider run, and acceptance all go through `committed_source_identity` with
  the same B and T. lane-exec passes `-CommittedBase`/`-CommittedTip` through as
  `--committed-base`/`--committed-tip`; the two go together, or refuse
  (`COMMITTED_RANGE_ARGUMENTS`).
- **Refusals.**
  - `COMMITTED_RANGE_TIP_INVALID`: T is not a full commit id.
  - `COMMITTED_RANGE_HEAD_NOT_TIP`: HEAD is not T, also when HEAD moves during
    collection or between the probes. After the provider has run, the batch becomes
    `EXECUTION_ERROR` and is reported BLOCKED.
  - `COMMITTED_RANGE_BASE_UNRESOLVED`: B names no commit.
  - `COMMITTED_RANGE_BASE_NOT_ANCESTOR`: B is not an ancestor of T.
  - `COMMITTED_RANGE_NOT_CLEAN`: staged, unstaged or non-ignored untracked state.
    Ignored files never refuse.
  - `COMMITTED_RANGE_EMPTY`: B = T, or the range nets to no tree change.
- **B and T are stated.** `planner.committed_range_note` reads
  `committed range: base=<B> tip=<T> (OD5)`. The serialized plan carries B and T
  only inside its opaque `source_identity`: an `EvidencePlan` has no notes field.
  The note appears in three places:
  - first among `plan_notes(catalog, consumers, changeset, lane)`, which a caller
    computes after planning and the batch command prints as `[NOTE]` lines;
  - as the lead of every batch result (`ProviderResult.detail`, inside the receipt
    digest, and printed as `Batch proof`);
  - as lane-exec's run line `[*] Source: committed range base=<B> tip=<T>`, above
    the result block.
- **Caller environment.** This applies to every plan and acceptance caller,
  committed range or dirty (`plan_worktree`).
  - Run the lane's canonical interpreter (`<lane>\.venv\Scripts\python.exe`).
  - Set `PYTHONPATH=<export>` only. `<export>` is the verified selected export,
    `<git common dir>\gepetto-devinfra\<revision>`; it is the `export` field of
    `python -m os_devinfra.revisions resolve --repo-root <lane>`. The engine
    refuses to execute from anywhere else, the mutable checkout included
    (`EXECUTED_EXPORT_MISMATCH`, `EXECUTED_MODULE_ORIGIN_MISMATCH`).
  - Set `OS_DEVINFRA_PRODUCT_ROOT=<lane>`. Plan creation asks the executing export for
    its identity and refuses `PRODUCT_ROOT_REQUIRED` without it.
  - Set `PYTHONDONTWRITEBYTECODE=1`. Bytecode written into the export breaks its
    content check (`EXPORT_CONTENT_MISMATCH`).
  - lane-exec sets the last two for its own child, and PYTHONPATH to the lane
    followed by the export.
- **Executor invocation.** `<B>` is the base and `<T>` the full tip id. Git is not
  touched.
  1. Plan, with a short caller script (for example `plan_committed.py`):

         import sys
         from pathlib import Path
         from os_devinfra.quality.catalog import candidate_catalog
         from os_devinfra.quality.contracts import ExecutionContext, PrivilegeLevel, serialize
         from os_devinfra.quality.planner import (
             committed_consumer_map, plan_committed_range, plan_notes)
         from os_devinfra.quality.source import collect_committed_changeset

         lane, base, tip, out, lane_id, owner = Path(sys.argv[1]).resolve(), *sys.argv[2:7]
         py = Path(sys.executable).resolve()
         ctx = ExecutionContext(
             lane_id=lane_id, worktree_identity=str(lane), privilege=PrivilegeLevel.STANDARD,
             interpreter_identity=f"{py}|{sys.version_info.major}.{sys.version_info.minor}",
             execution_owner=owner, serialized=False, target_identity=None)
         catalog = candidate_catalog(ctx, lane, py)
         plan = plan_committed_range(lane, catalog, base=base, tip=tip)
         Path(out).write_bytes(serialize(plan))
         changeset = collect_committed_changeset(lane, catalog.digest, base=base, tip=tip)
         for note in plan_notes(catalog, committed_consumer_map(lane), changeset, lane):
             print(note)

     Run it as `<lane>\.venv\Scripts\python.exe plan_committed.py <lane> <B> <T>
     <plan.json> <lane-id> <owner>`, in the caller environment above.
  2. Each batch, through the Product launcher:

         & <lane>\tools\lane-exec.ps1 -RepoRoot <lane> -Gate <T1|T2> -Lane <n> -EvidencePlanPath <plan.json> -BatchId <id> -AttestationOutput <receipt.json> -ExecutionOwner <owner> -CommittedBase <B> -CommittedTip <T>

     The launcher has an explicit parameter list, and it forwards only the
     parameters bound to it, unchanged, to the export's `tools/lane-exec.ps1`. It
     declares `-CommittedBase` and `-CommittedTip`. An export parameter the
     launcher does not declare cannot reach the export: it is refused as an
     unknown parameter until it is added to the launcher, and nothing is
     forwarded generically.
  3. Acceptance, in the same environment: build the catalog as in step 1, then

         validate_plan_satisfaction(plan=EvidencePlan.from_dict(...), catalog=catalog, receipts=[ExecutionReceipt.from_dict(...)], fresh_source_identity=committed_source_identity(lane, catalog.digest, base=B, tip=T))

  Proof: `tests/quality/test_committed_range.py`.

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
are surfaced separately (`planner.py:110-112`); ADDED, RENAMED and UNTRACKED are marked
`introduced` (`planner.py:107`).

**Trigger matching is one function**, shared by planning and by the catalog's own guards:
`trigger_matches` (`contracts.py:56-79`) knows three shapes — `<prefix>/**` (prefix),
`**/<glob>` (the file name, fnmatch) and exact equality. A `**/<glob>` trigger is
supplemental: it never bounds a surface on its own (`_bounds_surface`, `planner.py:242`).
`config.direct_env_registration` carries one (`**/*.py`, `catalog_scoped.py`), as does the
product hygiene Family (`e3_devtools.repository_hygiene`, the EOL policy surface). The first
is one node, `config/tests/test_env_architecture.py::test_every_direct_production_env_read_is_registered`.
That node scans every production `.py`, while its owner `config.runtime_configuration_contract`
triggers on `os_organism/config/**` only. So the scan runs in every plan that changes a `.py`
file, and the rest of the config suite does not (BL-168 F168-21).

**Provenance is measured first, outside the loop** (`planner.py:1773`): every Family
any changed path triggers, computed before the loop can short-circuit on a broadening
surface. Without that, `os_organism/E3/quality/execution.py` — both a `SHARED_GLOBAL_SURFACE`
and a real trigger — would never be seen as triggered.

**Order of decision per surface** (`planner.py::plan_development`):

1. **Validated document** → select and trigger its dedicated oracle Family before
   other surface rules. `tools/dev-lanes.FACT_SHEET.md` maps to
   `dev.lanes_fact_sheet_consistency`; `docs/quality/CATALOG_MAP.md` maps to
   `dev.catalog_map_consistency`. `_document_oracle` requires machine consumption,
   an exact trigger, an `EXPLICIT`/`DERIVABLE_COMPLETE` edge and exactly one required
   pytest ORACLE member naming the declared consumer. Conflicting prose/irrelevant
   declarations or an invalid oracle contract raise instead of silently skipping.
2. **Irrelevant surface** → skipped entirely. The live catalog declares
   `os_organism/EC/ui/assets/os.ico` and `os_organism/Gepetto.ico`: decorative icons with no
   behavioral contract (`catalog.py::representative_catalog`).
3. **Positively declared prose** → skipped before broad infrastructure rules.
   `documentation_only` requires membership in `DECLARED_DOCUMENTATION` and absence
   from both `DOCUMENTATION_ORACLE_FAMILIES` and `machine_consumed_documents`.
   This FACT_SHEET is declared prose. A document extension or lack of an exact
   trigger alone does not exempt an undeclared document from normal planning.
   A sheet is declared only when no program or test reads, parses or pins its content (a
   directory-wide trigger or a pointer citing its path is not such a reader), with two
   documented exceptions, both open for BL-201: `os_organism/EC/caddy/README.md` stays
   declared although `dependency_manifest.yaml` anchors on its text, because that anchor is
   verified only at runtime (`--verify-anchors`) and no test owns it; and the UI consumer
   ledger (`test_ui_external_consumer_ledger.py`, `ec_ui.*`) scans every file for UI
   references repository-wide, so a declared sheet's edit can break it unplanned.
   A development plan also skips a modified `.py` whose every planned version has the
   base's location-free AST (`planner.comment_only_paths`: comments and layout only; a
   docstring, mode, encoding or line-ending change, an unparsable file, an add, delete or
   rename, and every T3 candidate keep normal planning; BL-178 WO-1h-A, F178-03).
4. **Bounded nested `conftest.py`** → `_scoped_conftest` selects and triggers the
   complete affected Families when ownership has a complete boundary and all
   required pytest/elevated selectors can be interpreted safely. Descendant
   selectors must belong to that same owner and its blocking Families. An ancestor
   or opaque selector, an explicit consumer outside the derived set, inconsistent
   ownership or an empty affected set prevents this narrowing. Families remain
   indivisible; an unsuccessful derivation continues to the global rules.
   **Otherwise, contained by a complete owner** (`_contained_conftest_owner`,
   `planner.py:201`): a nested conftest whose directory lies under an owner with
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
     → `SHARED_GLOBAL_SURFACE`
   - `pyproject.toml`, `pytest.ini`, root `conftest.py`, `.gitignore`,
     `.gitattributes` or a nested `conftest.py` not bounded above
     → `GLOBAL_TEST_INFRA_CHANGE`. Root `pyproject.toml` is **section-aware** when the
     plan has `lock_deltas`: if only
     `[project.dependencies]`/`[project.optional-dependencies]`/`[dependency-groups]`
     and periodic-check tool sections (`tool.ruff|pyright|basedpyright|deptry|importlinter|ty`)
     moved, the reason is dropped and the moved requirements go through the package rule
     below; any other or unknown section keeps it.
   - a world lock (`uv.lock`, `os_organism/E3/assessment/uv.lock`) with **no** `lock_deltas`
     → `UNMAPPED_CHANGED_PATH` (an unresolved package set is an unknown one)

   A surface with a special reason selects nothing on its own account; rules 6-7 still
   run on it, for the record only.
6. **Matching Families** (a bounded quality surface takes the refinement's branch instead):
   - an *introduced* **structural** path with no `EXPLICIT`/`DERIVABLE_COMPLETE` family
     naming it by an **exact** trigger → `STRUCTURAL_EXPANSION` → GLOBAL
     (`_exact_trigger`, `planner.py:116`)
     — **except** under a complete owner whose prefix is not itself structural: then
     `INCOMPLETE_EDGE` + owner containment (`os_organism/EC/contracts/` keeps the sweep, its
     prefix is structural)
   - `EXPLICIT` or `DERIVABLE_COMPLETE` → the Family is selected, bounded
   - `fallback == "GLOBAL"` (the `cross.*`/INCOMPLETE fallbacks) → `INCOMPLETE_EDGE`
     **resolved by the consumer closure** (below): the Family and the closure are
     selected, `T2`. A hole, an absent map row or an unavailable map keeps
     `SHARED_GLOBAL_SURFACE` → GLOBAL; owner `Shared` always keeps it
   - no boundary for the owner → `UNKNOWN_SEMANTIC_OWNER` → GLOBAL
   - boundary `complete` → `INCOMPLETE_EDGE`, owner recorded for containment
   - boundary not `complete` → `INCOMPLETE_EDGE` → **domain-GLOBAL**: every
     Family of the matching Family's evidence domain, plus the closure, ordinary
     batches, `T2` — never the other domains
7. **No bounding Family**: introduced + structural → `STRUCTURAL_EXPANSION` (or
   containment, as in 6); a complete owner → `INCOMPLETE_EDGE` + containment; otherwise
   a hole-free consumer closure with at least one consumer → `INCOMPLETE_EDGE` resolved
   by that closure (package markers such as `os_organism/E3/devtools/__init__.py`);
   otherwise an owner → `INCOMPLETE_EDGE` → GLOBAL under the incomplete E3 boundary; no
   owner → `UNMAPPED_CHANGED_PATH` → GLOBAL.

**The consumer map and closure** (`planner.py::consumer_closure`). `catalog_consumers.json`
is generated by `python -m os_devinfra.quality.consumer_map --product-root <product> --product-python <canonical-python> --check` from the tracked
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
string literals naming `os_organism.X` (`-m` launches, `import_module`), and for an *opaque*
file (a non-literal dynamic import) every module under each `os_organism` package it names. The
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
or a `pytest11` plugin of that world → `GLOBAL_TEST_INFRA_CHANGE`; imported by the world's
executed modules → `INCOMPLETE_EDGE`, the importers planned as if modified (root world) or
the world's own Families (another world); a declared CLI-only tool →
`dev.dependency_surface_preflight`; anything else — transitive-only, unimported,
unresolvable → `UNMAPPED_CHANGED_PATH` → GLOBAL. The consumed deltas are recorded in the
diagnostic, digest-bearing plan field `EvidencePlan.lock_deltas` (present only when
non-empty).

**Reason precedence** (`planner.py:289` `REASON_PRECEDENCE`, data applied by
`resolve_primary`, `:321`). Of a surface's candidates the highest in this table is its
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
`tests/quality/test_reason_precedence.py`.

**The `os_organism/E3/quality/**` refinement** (`planner.py:395` `quality_surface_class`,
`:452` `_quality_bounded`). GLOBAL is kept where gate semantics change; the rest is
bounded.

| class | paths | plans |
|---|---|---|
| `MACHINERY` | `planner.py`, `execution.py`, `integration.py`, `contracts.py` | `SHARED_GLOBAL_SURFACE` + D26 sweep |
| `CATALOG` | `catalog.py`, `catalog/…`, `catalog_*` | `CATALOG_CHANGE` + D26 sweep (`catalog_consumers.json`: bounded for a measured tests-only diff) |
| `BOUNDED` | `tests/**` except `conftest.py`; `FACT_SHEET.md`; `CATALOG_MAP.md`; `gate_timing.py` (diagnostic, cannot alter a receipt) | the Families whose bounding trigger matches or whose required member runs the path, plus any `**/<glob>` Family matching it (the two documents keep rules 1/3) |
| `DIGEST_BOUND` | `worlds.py` | bounded as above while the catalog digest is unchanged, else `CATALOG_CHANGE` |
| `UNKNOWN` | anything else: `__init__`, `identity`, `source`, `node_test`, `member_coverage`, `os_node_trace`, `tests/**/conftest.py`, any new module | `SHARED_GLOBAL_SURFACE` (fail-closed) |

The bounded branch selects the naming Families **regardless of their declared edge**:
`dev.quality_engine_core` and `dev.quality_catalog` declare INCOMPLETE/GLOBAL because the
machinery and the catalog can change what every trigger means, and those paths keep
their GLOBAL through rule 5. "Digest unchanged" is decided from the changeset: the map
pins the map-context policy catalog digest (`Catalog policy digest (map context)` in `CATALOG_MAP.md`, rendered from `catalog.policy_catalog`;
rendered by `os_devinfra/quality/catalog_map.py`, refused stale by `tests/quality/test_catalog_map.py`), so a
digest move cannot land without `CATALOG_MAP.md` in the same change. `worlds.py` beside a
changed `CATALOG_MAP.md`, or with no selected member running `test_catalog_map.py`, is
`CATALOG_CHANGE`. `os_organism/E3/devtools/dep_surface.py`, which also feeds the digest, is
judged by the same digest rule. An introduced file keeps rule 6's `STRUCTURAL_EXPANSION`
(a new test module still sweeps). Held by `tests/quality/test_quality_refinement.py`, which also
replays a recorded dirty set (`tests/quality/fixtures/bl147_ap2_ap3_dirty_set.txt`).

**Structural** means any path under `os_organism/E3/quality/`, or a path whose components
include `adapter(s)`/`contract(s)`/`provider(s)`/`route(s)`, or whose stem ends
`_adapter`/`_contract`/`_provider`/`_route` or starts with those prefixes
(`planner.py:263-264`, `planner.py:61`).

**Outcome** (`planner.py::plan_development`): GLOBAL fallback → every Family selected, `T2`;
otherwise affected owners → the union of their boundaries' `blocking_family_ids` and
`peer_family_ids`, `T2`; otherwise an `INCOMPLETE_EDGE` resolved by closure, package rule
or domain → `T2`; otherwise `T1`. A recorded owner whose boundary is not `complete` turns
the plan GLOBAL (`planner.py:2129-2134`); the later raise (`:2155-2156`) is a guard that
cannot be reached.

**The D26 conservative sweep** (`planner.py:2140-2147`): if any primary reason is
`CATALOG_CHANGE`, or any changed path is `contracts.py` / `execution.py` /
`integration.py` / `planner.py` (`planner.py:73-78`), then every Family carrying a required
member with a deselected marker is forced `TRIGGERED`. The triggered set is derived from the current catalog.
Finally `triggered &= selected` (`planner.py:2174`).

---

## 5. From plan to attestation

**Batching** (`planner.py:1557-1618`). Members are grouped by
`(provider, digest(execution context))` and one `ProviderBatch` is emitted per group,
id = `batch:` + 20 hex of a domain-separated digest over provider, members and context
(`planner.py:1534-1554`).

Two rules decide what enters a batch:

- **Binding.** `member_is_bound` (`contracts.py:159-178`) — a required member with a
  deselected marker is claimed **only** when its Family is triggered. Untriggered means
  neither executed nor attested, so the claim and the execution are the same set.
- **Substitution.** A `pytest` member with **no** deselected markers may be replaced by
  the `full_pytest` provider when the plan is a GLOBAL fallback (`planner.py:1593-1597`,
  `full_pytest_substitution=global_fallback` at `planner.py:2179`). A member the full run
  deselects is exempted and stays on an ordinary pytest batch that really runs it.

**Full-pytest scope and deselection** (`execution.py::full_pytest_deselected`,
`build_provider_invocation`): scope is the `os_organism` package (default-include, so a
new tree cannot be silently omitted). Development marker filtering deselects `live`
and `process`; integration marker filtering deselects only `live`. At T3, additional
exact selector deselections implement closure-proven §6.7 devinfra omission, reducing
both execution and claimed members. Required process evidence remains unless that
omission is authorized and executable; candidate-bound product Full pytest remains
binding. Non-pytest evidence such as `node_test` is not attested by this policy batch
(`integration.py::_full_batch`, `plan_integration`).

**Dependency worlds** (`worlds.py`). A tree whose imports the root venv does not carry
runs in its own uv world; one exists: `os_organism/E3/assessment` (own
`pyproject.toml`/`uv.lock`/`.python-version`/`.venv`). A world is a **provider**
(`pytest_assessment`, member prefix `pytest-assessment:`) whose catalog context is the
root context with `interpreter_identity` derived from the root interpreter's location
(`<X>\.venv\Scripts\python.exe` → `<X>\os_organism\E3\assessment\.venv\Scripts\python.exe`;
each lane therefore binds its own world venv). The executor always runs in the root
world; a world batch's interpreter is **measured**
(`execution.py::measure_world_identity`, via `world_batch_context`) and must equal the
batch context exactly, so a missing or foreign world venv is BLOCKED. The identity is
`<interpreter>|<major>.<minor>`: another minor is refused, another patch is not. Placement is a
catalog invariant (`catalog.py::_require_world_placement`): no `pytest`/`pytest_elevated`
selector under a world root, no world selector outside it. Full pytest `--ignore`s every
world root — the root interpreter cannot collect it — and `require_world_coverage` refuses
any plan holding a Full-pytest batch without a world batch selecting that whole root.
`os_organism` is installed in no world; it comes from `PYTHONPATH`. The root lock and
the Assessment lock must agree on every shared package, and the root runtime
dependencies appear verbatim in the Assessment world
(`os_organism/E3/devtools/tests/test_dep_surface.py::TestWorldLockParity`). A root `uv.lock`
change reaches the Assessment world only through the package rule (§4) -- a moved package
that world's executed modules import; without `lock_deltas` any world lock plans GLOBAL.
A package moved in a non-root world selects every Family of that world
(`planner.py::world_family_ids`), not a per-importer subset. The lane dependency guard
does not require `Maintenance` for the Assessment world's contract files
(`devtools/dep_surface.py` `DEPENDENCY_WORLDS`, `maintenance_required=False`); the parity
tripwire is what keeps a shared-package move MX. The Assessment side of this contract:
`os_organism/E3/assessment/FACT_SHEET.md` §12.

**Rust provisioning guard.** `dep_surface` requires the exact `Maintenance`
branch type token for any file named `rust-toolchain.toml` anywhere (root included),
all descendants of `tools/rust/seed/`, `tools/rust/tool-pins.toml` and
`tools/Invoke-RustProvision.ps1`. `Get-OracleDepSurface` restates the rules
independently. Observer `Cargo.toml`, `Cargo.lock` and Rust sources outside the
seed tree remain CLEAN unless another guarded rule matches; Python-world
classification and the Assessment exemption are unchanged. The dependency-guard
self-test Family derives filename, prefix and exact-file triggers from those
Rust rules. It has no product-evidence projection: this adds neither bounded
Rust selection nor a Cargo provider. Rust paths retain GLOBAL planning;
`LOCKFILES`, `cross.world_lock_parity` and `WORLD_DEPENDENCY_FILES` remain Python-only.

**Execution authority belongs to the batch, not the gate number.** The context is checked
three times — batch vs. live provider context at plan validation (`execution.py:613`),
actual vs. required before running (`execution.py:2370`, diagnosed field-by-field by
`context_field_diff`, `execution.py:488`), and the receipt's recorded context vs. required
at satisfaction (`execution.py:2524`). Each is an exact equality on the **whole**
`ExecutionContext` — privilege, lane, worktree, interpreter, execution owner,
serialization and target identity together, never privilege alone. An execution in the
wrong context therefore cannot become evidence. `validate_plan_satisfaction` also refuses
any batch whose outcome is not `PASS` (`execution.py:2527-2528`).

**Execution.** `execute_plan_batch` (`execution.py:2308`) resolves the basetemp, builds the
invocation, runs it, probes the source before and after, attests one `Attestation` per
member (`execution.py:2235-2248`), and returns an `ExecutionReceipt`.

**Session state bracket** (`execution.py:1164` `StateBracket`). Every batch either
executor runs, at T1, T2 and T3 alike (`execute_plan_batch`, and
`integration.py::execute_integration_batch` at `:650`), whatever the provider (`pytest`,
`full_pytest`, `pytest_assessment`, `pytest_elevated`, `node_test`, `powershell_smoke`),
is bracketed through one callable, `execution.run_bracketed_batch` (`:1224`); the verdict
`block_on_state_drift` (`:1286`) is applied last, after each executor's own identity
probe. The snapshot of the declared state roots is taken just before the provider starts
and just after it ends: every `os_organism/**/data` directory of the lane (discovered,
`.venv`/`.git`/`__pycache__`/`node_modules` pruned; `*.db` by logical `iterdump()`
content, `-shm` never, `-wal` only when its database is absent, everything else by bytes)
and the three `<TempRoot>` roots `gepetto-node-trace`, `gepetto-t3`, `gepetto-gate-timing` (by
entry name, created and removed). The roots are **per lane**: a batch observes its own
`lane-<id>[-elevated]` subtree entry by entry plus every top-level entry that is not a
`lane-*` subtree; another lane's subtree is excluded **by rule**, and the shared timing
store (the store, its `-wal`/`-shm`/`-journal` sidecars and its `.corrupt-*` copies) is
DECLARED_PERSISTENT and not observed. The only other exclusions are exact: this batch's
own node trace and its `.progress`/`.collected.*`/`.shard.*` companions, and, on T3 only,
this batch's own basetemp `gepetto-t3/<lane>/<plan16>-<batch>`; a sibling batch's basetemp
is drift. Any difference — or a snapshot that could not be taken — makes the outcome
`EXECUTION_ERROR`, is recorded in `ExecutionReceipt.state_drift` (`execution.py:218`;
part of the receipt digest; never beside `PASS`), and the CLI reports the batch
**BLOCKED** (exit 2) with the receipt path; the T3 `execute` CLI does the same after its
`RECEIPT_DIGEST`/`OUTCOME` lines. A drifted T3 receipt is non-`PASS` and never enters a
bundle. Per batch, never per batch group: each batch is its own process with its own
before/after, so a write is attributed to exactly the batch that made it. There is no off
switch. `ProviderOutcome` is closed: `PASS` / `FAIL` / `EXECUTION_ERROR`
(`contracts.py:318-321`).

**Member coverage.** Every pytest-family batch runs with the `os_devinfra.quality.os_node_trace` plugin
(`TRACE_OPTION = --os-node-trace`, `TRACE_SCHEMA = gepetto-node-trace-v4`). The v4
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
  **development** gate by `tools\lane-exec.ps1`: timing closure becomes eligible
  only after the authorized provider child returns, including non-PASS results.
  Early admission refusals still print the gate total and original verdict without
  launching the timing-close child. Closure failure does not change the verdict.
  A T3 batch writes its receipt,
  `<receipt>.output.txt` and the timing sidecar, but no closure report
  (`integration.py` calls `record_timing` and `close_run` only).

**Canonical bytes.** Every digest and every written payload goes through `canonical_json`
— sorted keys, no NaN, no whitespace — and **floats are refused outright**
(`identity.py:35-36`, `identity.py:49-57`). Digests are domain-separated
(`identity.py:60-65`); `digest_content` hashes exact bytes, so LF and CRLF are
deliberately different identities (`identity.py:68-72`).

---

## 6. Configuration and dependencies

**Markers.** `DESELECTABLE_MARKERS = ("live", "process", "tier_b")` (`contracts.py`) — the only
three a member may declare. Product registers them in its root `pytest.ini`
(`strict_markers = true`); the DevInfra self-test packages register `process` in
`tests/devtools/conftest.py` and `tests/drills/conftest.py`. `-m "not process"` selects
against the marker either way.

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

**The one temp root (BL-203).** The gate and support data DevInfra keeps — the wrapper's
basetemps, node traces, the T3 archive, the timing store — live under one root, resolved by one rule in one place — `os_devinfra/quality/temp_root.py`
`resolve_temp_root` (`:103`) — and restated for the wrapper, which runs before any
interpreter is proven, as `Resolve-DevInfraTempRoot` (`tools/lane-exec.ps1:619`, admission
twin `Test-DevInfraTempRootValue` `:573`, link walk `Resolve-PhysicalPath` `:544`). In this
order: an **explicit call argument** (`lane-exec -BasetempRoot`, an executor's
`state_temp_base`), else the environment variable **`OS_DEVINFRA_TEMP_ROOT`**, else the
**system temp directory**. A configured value — argument or variable — is admitted only
when it is non-empty, absolute, an existing directory, and outside the DevInfra tool root,
every `.git` directory and every Git checkout (a lane is a worktree), judged on the
spelling given and on the link-resolved path, so a junction cannot smuggle a worktree past
it; anything else is refused with one `TEMP_ROOT_REFUSED: …` line before any write or
delete (`temp_root.py:81`, `tools/lane-exec.ps1:798`). No `~` expansion on either side. The
variable is checked even when an explicit argument wins, because the children a call
starts inherit the environment and resolve from it. The system temp fallback is taken as
is (Python `tempfile.gettempdir()`: the first writable of `TMPDIR`, `TEMP`, `TMP`; the
wrapper: the first existing of the three, then `GetTempPath()` — the same answer unless a
temp directory is read-only; the wrapper's leaf reaches Python through `PYTEST_ADDOPTS`
either way). Still on the system temp: process-private scratch deleted on exit (the
provider output spool, the consumer collection directories) and the stdlib-only
`test_justification` reports.

An explicit argument governs its own call only. `-BasetempRoot` moves the wrapper's own
leaves; it is not exported, so the wrapper's Python children (node traces, T3 archive,
timing store) follow the variable or system temp — set the variable to move everything.
(Exporting it would put every wrapper self-test's real T1/T3 children on the one shared
`-BasetempRoot` those tests pass, `tests/devtools/test_lane_exec.py` `_BASETEMP_ROOT`, where
parallel tests' traces would meet in one `lane-1` subtree.)
In Python, `execute_plan_batch` and `execute_integration_batch` resolve `state_temp_base`
once at entry and pin it for the call (`temp_root.binds_temp_root`), so that call's
bracket, node trace, T3 basetemp, timing store and basetemp refusal share one root.
Windows `TEMP`/`TMP` are never changed. The self-tests remove the variable for themselves
and their children (root `tests/conftest.py` `no_configured_temp_root`, and
`tests/quality/conftest.py` `isolated_temp_root`), so they resolve their redirected temp
and never touch the configured root; only a test that asks for `real_temp_root` sees it.

**`PYTEST_ADDOPTS` is wrapper-owned.** The wrapper writes `--basetemp="<path>"` — quoted,
because pytest reads the variable through POSIX `shlex.split`, where an unquoted
`<TempRoot>\…` such as `X:\dir\…` arrives as `X:dir…`.
`resolve_provider_basetemp` (`execution.py:993`) takes an explicit caller basetemp,
otherwise the wrapper's, otherwise **refuses** rather than falling back to pytest's shared
root. Refused as a basetemp (`execution.py:959`): a relative path, and — for the system
temp root and for the resolved `<TempRoot>` alike — the root itself or any ancestor of
it, and `<root>/pytest-of-<user>`, the trees pytest rotates. The configured root is never
a basetemp and is never removed recursively; only the producers' own leaves below it are.

**Basetemp map** (`tools/lane-exec.ps1`, section 5), one leaf per gate, lane and privilege:

| gate | leaf under `<TempRoot>` |
|---|---|
| `T0` | `pytest-scoped-lane-<Lane>` |
| `T1` | `pytest-exec-t1-lane-<Lane>` |
| `T2` | `pytest-exec-t2-lane-<Lane>` |
| `NoTest` | none; `PYTEST_ADDOPTS` untouched |

An elevated caller gets the same name with `-elevated` appended
(`tools/lane-exec.ps1:956`). The wrapper **deletes the leaf before the run**
(`tools/lane-exec.ps1:969-984`), which is why T1 and T2 must not share one.

**xdist.** T1/T2 get `-n auto` from the wrapper unless `-Serialized`
(`tools/lane-exec.ps1:743-744`, `:990`). T0 is caller-selected, so its policy is the
heuristic `Get-T0ParallelDecision` (`tools/lane-exec.ps1:332`) and the wrapper **says
which way it went** on a line of its own (`tools/lane-exec.ps1:994-1000`):

| `-Command` targets | `-n auto`? |
|---|---|
| no path at all — pytest collects the whole rootdir | yes (`:393`) |
| more than one path | yes (`:396`) |
| a directory | yes |
| a single file or node id | no |
| an explicit `-n` / `--numprocesses` / `--dist` / `-p no:xdist` | no (`:370-374`) |
| not a pytest command | no (`:359-362`) |

`-Command` is never rewritten; the wrapper only appends to a variable it already owns
(`tools/lane-exec.ps1:342-345`).

**Child environment.** `provider_environment` (`member_coverage.py:858`) drops
`PYTEST_ADDOPTS` unless inherited deliberately and sweeps every `PYTEST_XDIST_*` key, so a
child never inherits an outer worker id; `PYTHONPATH` is product-root-first/tool-root-second. The fully qualified tool trace
plugin is loaded explicitly; provider startup and finish verify both namespaces and world.
Runtime locks come from the explicit product candidate; central canonical anchors require
identical world locks. The engine CLI canonical-interpreter equality check remains unchanged.

**Temp roots**, each with one producer and one class, all under the one `<TempRoot>` above:

| root | class | cleanup point | retention |
|---|---|---|---|
| `<TempRoot>\gepetto-node-trace\lane-<id>[-elevated]\<plan16>-<batch>.nodeids` (+ companions) — `member_coverage.node_trace_path` | TRANSIENT on PASS / RETAINED_ON_FAIL | retired after durable PASS publication; the next run of the lane key prunes older FAIL traces (`prune_retained_traces`) | newest `RETAINED_FAIL_TRACES = 3` per lane key |
| `<TempRoot>\gepetto-t3\lane-<id>[-elevated]\<plan16>-<batch>` — `integration.t3_basetemp` | TRANSIENT on PASS / RETAINED_ON_FAIL | removed after PASS publication (`retire_t3_basetemp`); the next T3 batch of the lane key prunes (`prune_retained_basetemps`) | newest `RETAINED_FAIL_BASETEMPS = 3` per lane key |
| `<TempRoot>\gepetto-gate-timing\gate-timing.sqlite3` (+ sidecars) | DECLARED_PERSISTENT | window of 3 rows per basis | the store |
| `…\gate-timing.sqlite3.corrupt-<ts>` — `gate_timing.quarantine` | DECLARED_PERSISTENT | none by design: the only evidence of what corrupted the store | all |
| `<TempRoot>\pytest-{scoped,exec-t1,exec-t2}-lane-<n>[-elevated]` — `lane-exec.ps1` | TRANSIENT on PASS / RETAINED_ON_FAIL | removed at gate close after PASS; after any other result kept until the next same-leaf run removes it before starting | the one leaf (N=1) |

Cleanup is producer-owned and exact: only entries shaped like the producer's are pruned
(`<hex16>-<hex20>` batch dirs, `<x>.nodeids` groups), anything else in a subtree is left,
and an entry this privilege cannot remove is left and reported, never an error. Proved by
`tests/quality/test_transient_roots.py` (AC11) and `test_lane_exec.py::TestBasetempOwnership`.

**Dependencies** (root `pyproject.toml`): Python `>=3.14,<3.15` (`:4`); runtime
dependencies `:5-14`, of which only `psutil>=6` (`:13`) is used by Test Center code, and
only by its test harnesses (`os_organism/E3/tests/drill_harness.py`,
`quality/tests/test_quality_execution.py`); the quality engine itself imports no
third-party package. The dev group (`[dependency-groups]` `:16`, `dev` `:17` ff.) carries
`pytest>=9.0`, `pytest-asyncio>=1.0`, `pytest-xdist>=3.8.0` and `ruff>=0.16.1` among the
pinned tooling. The Assessment world declares its own
(`os_organism/E3/assessment/pyproject.toml`, §5 *Dependency worlds*). `drill_harness` imports
`psutil` defensively so it stays importable if `psutil` is ever dropped
(`tests/drills/drill_harness.py:35-37`).

---

## 7. Failure and recovery

**The result block.** Every terminal path emits four lines —
`RESULT=` / `EXIT_CODE=` / `RUN_ID=` / `RECEIPT_PATH=` (`execution.py:460-485`,
`tools/lane-exec.ps1:463`, `:537`). `EXIT_ERROR = 3` exists so a crash is never mistaken
for a red batch (`execution.py:437`). The gate total is printed **above** the block,
never inside it (`tools/lane-exec.ps1:517`).

| Symptom | What it means | What to do |
|---|---|---|
| `bound pytest-family members reported no pytest node` | A bound member's selector matched nothing in the trace (`member_coverage.py:591`). | The selector is wrong, or the node was deselected. Fix the member, not the gate. |
| `bound pytest-family members reported only SKIPPED pytest nodes` | Every node of a member skipped; pytest still exits 0 (`member_coverage.py:592`). | The rule is deliberately coarse — **one** non-skipped node settles a member (`member_coverage.py:560-561`). Narrowing needs plan-time applicability, not a stricter count. |
| catalog digest mismatch | Either an argument differs or the catalog content moved. `catalog_digest_causes` (`execution.py:521`) separates the two; `DEVELOPMENT_CONTEXT_ARGUMENTS` (`execution.py:443`) names the CLI flag behind each context field. | Read the named cause before re-planning. |
| `T3 plan is stale before provider execution` | The candidate fingerprint moved between planning and execution (`integration.py:800`). | Re-prepare; never re-point an old plan. |
| `provider … has no owned basetemp` | Run outside the wrapper (`execution.py:1009-1013`). | Run through `tools\lane-exec.ps1`, or pass `pytest_basetemp` explicitly. |
| `Basetemp removal failed` | Something still holds the leaf open. Names are privilege- and lane-separated, so this is **not** a foreign owner (`tools/lane-exec.ps1:977-982`). | Close the holder. The command is not executed. |
| `PYTEST_ADDOPTS is not parseable` | Inherited garbage in the variable (`execution.py:930-956`). | Clear it and re-run through the wrapper. |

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

**DevInfra self-tests.** They run in parallel by default (`-n auto` in `addopts`). Pass `-n 0` for a single node or a handful of tests: worker start-up costs several times more than it saves there. `--pdb` forces zero workers by itself. `OS_DEVINFRA_PYTEST_TEMP` is not required. Run directly under the DevInfra environment, never recursively through the productive gate controller. `OS_DEVINFRA_PYTEST_TEMP` may point to an absolute antivirus-excluded self-test root: `tests/conftest.py` redirects only the default basetemp, never an explicit `--basetemp`, and does not change `TEMP`/`TMP`. Child bytecode output is disabled to protect verified exports. Self-test timing files live outside basetemp: complete suite runs advance `current.xml`/`previous.xml`; partial runs update `partial.xml`. `OS_DEVINFRA_TIMING_ORDER=off` disables longest-first scheduling. Source: `tests/conftest.py`.

**Self-test admission:** permanent tests are admitted and retired by the project test strategy (optional PM pointer: `<GEPETTO_PM_HOME>\Core\Test_Strategy.md`). It forbids permanent tests of tests and handwritten catalog mirrors; Engine refusal tests use malformed inputs to prove Engine behavior. The existing DevInfra self-test inventory is subject to the same first-fail criteria, without special protection or committed counter-tests.

**Independent guards.** `consumer_nodes.collect_consumers` collects per interpreter world and verifies source identity against concurrent edits. Catalog structure is refused by the engine at build time (`EvidenceCatalog` construction, `require_structural_ownership`), not by committed tests that restate catalog content. Export completeness: `tests/devtools/test_mirror_parity.py`. State write-boundary proofs: `tests/drills/test_write_boundary.py` and `tests/quality/test_state_bracket.py`. These self-tests do not replace approved product evidence.

**Process-marked drills.** A WO changing T3 orchestration/planning runs `-m process` during its permitted inner loop: `tests/drills/test_t3_orchestration_drills.py` is marked `process`, which development Full pytest deselects. Inner-loop evidence never substitutes for the terminal acceptance gate.

**Disposable harness.** `tests/drills/drill_harness.py` and `tests/process_support.py` build test-owned Git/product universes; they must never modify operator Git configuration, actual product state or live control state.

---

## 9. Documented limits and hard-won rules

Real limits, so nobody rediscovers them under a red gate — and beside them the rules
that were bought by discovering one: what remains is the invariant and the test that
holds it.

- **T0 makes no completeness claim and no plan.** It is a wrapper label with a basetemp
  and a heuristic, nothing more. It cannot satisfy T1/T2.
- **`peer_family_ids` is populated for `S1` and `E3.DevTools` only.** `planner.py:2164` unions
  a contained owner's peers into the selection. The S1 boundary names M2 and E3 Families whose
  evidence lives under its prefix (`catalog.py:580`, `S1_BOUNDARY_PEERS`; boundary `:715-718`);
  the `E3.DevTools` boundary names `cross.world_lock_parity` and `dev.release_tooling`, E3-owned
  evidence in the devtools folder (`:781-785`). Every other `OwnerBoundary` passes `()`
  (`catalog.py:673-682` for the nine capability boundaries; M2 `:740-743`, E3 `:767-777`,
  `E3.CommsHarness` `:789-793`, `EC.Bootstrap` `:800-803`, `EC.UI` `:806-808`). A peer is
  evidence located in the owner, never borrowed coverage — `TestS1CompletenessPartition`
  asserts it for S1.
- **A prefix trigger can never satisfy the introduced-completeness check**, which demands
  an *exact* trigger (`planner.py:499-505`, `:1917-1921`). A new **structural** file under
  a complete capability prefix is contained by its owner (T2); under
  `os_organism/EC/contracts/` it broadens to GLOBAL, since `contracts` is itself a structural
  component (`planner.py:1907-1914`, `catalog_capabilities.py:55-63`).
- **The Test Center bounds a change to itself only outside its machinery and catalog**
  (§4 refinement). The four machinery modules, the catalog and every unclassified module
  still plan GLOBAL (machinery and catalog with the D26 sweep); tests (except
  `conftest.py`), fixtures, the two documents, `gate_timing.py` and a digest-neutral
  `worlds.py` plan bounded. Budget a sweep for any AP that touches the machinery or the
  catalog.
- **`live` is deselected from every development and integration gate**
  (`execution.py::full_pytest_deselected`). Evidence that only runs under `live` is asserted
  by no gate; no Product test carries the marker (§2).
- **The state bracket watches the three `<TempRoot>` roots too, in both directions.**
  `gepetto-node-trace`, `gepetto-t3` and `gepetto-gate-timing` are machine-global and
  outside every worktree. The machinery writes only into `lane-<id>[-elevated]` subtrees
  and the bracket excludes other lanes' subtrees by rule. Accepted residual: a TEST that
  writes into another lane's subtree goes unseen; a top-level entry is still drift.
- **T3 brackets the primary worktree.** A T3 batch snapshots the candidate worktree's
  `os_organism/**/data`, where the services run from; a service writing there during a T3
  batch BLOCKS it, exactly as another lane's gate does on the `<TempRoot>` roots. Re-run, or
  stop the writer, rather than widen the bracket.
- **The `tempfile.tempdir` redirect covers all three E3 test packages, environment
  included.** `E3/quality/tests/`, `E3/tests/` and `devtools/tests/` import the same
  fixture. Patching `tempfile.tempdir` alone redirects the interpreter and nothing it
  spawns: a test that drives real gate batches would have its children resolve the true
  `%TEMP%`, writing node traces and rows into the operator's timing store and evicting
  real rows from its window of 3. The fixture sets `TMPDIR`/`TEMP`/`TMP` as well, and
  removes `OS_DEVINFRA_TEMP_ROOT` (BL-203), which would otherwise outrank the redirect;
  `OS_DEVINFRA_PYTEST_TEMP` only places the session basetemp. A test whose subject is
  the true root opts out by requesting `real_temp_root` (the production-resolved root; it
  computes paths there and writes nothing).
- **A Family's declared fallback owner must be an owner `owner_for_path` can return for
  the subtree it claims.** The E3 boundary names `os_organism/Epoptis/`, `os_organism/persistence/`,
  `os_organism/E3/tests/` and `os_organism/E3/comms_harness/` for that reason; `complete` is
  unchanged by it, because every such path is bound by a Family trigger, which
  `owner_for_path` is never reached for — the reason code and the owner are true if a
  binding ever narrows. A surface with no owner declares `fallback=GLOBAL`, which is how
  `os_organism/E3/quality/` stays deliberately unmapped without an exemption list. Held by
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
  `tests/quality/test_consumer_containment.py`:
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
- **`epoptis.dependency_reporting` selects its whole test directory.** A file-level member
  of a module that mixed `live` and offline tests would be credited with evidence the gate
  never runs; the package holds no `live` node, so its `tests/` directory is claimed by one
  member the way the persistence and drill trees are, and a test written later is covered
  the day it lands. Held at run time by E4 (a `live` node added inside that directory is a
  silent deselection under `-m "not live"`) and at T3 by the ownership census.
- **`PYTEST_XDIST_AUTO_NUM_WORKERS` is not guarded by the wrapper**, and it overrides
  `-n auto`. Provider children are protected only incidentally, by the `PYTEST_XDIST_`
  prefix sweep in `provider_environment` (`member_coverage.py:864`), whose stated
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

It is **generated, never written** — `os_devinfra/quality/catalog_map.py` renders it and
`tests/quality/test_catalog_map.py` regenerates it and refuses any difference — and it is
therefore machine-consumed, so an edit to it is gated:

    python -m os_devinfra.quality.catalog_map --product-root <product> --product-python <canonical-python> --write

It lives in its own file so that this sheet can stay documentation-only
(`planner.documentation_only`): a machine-consumed document keeps a dedicated oracle
Family and earns a gate (§4 rule 1), and a map embedded here would make every line of
prose cost one.

## Repository-world and tool-oracle binding

Catalog v2 requires a declared repository world and physical selector for each trigger/member. Candidate-facing DevInfra oracles run from the verified selected export against the explicit product root/interpreter, using `devinfra/`-qualified node IDs. Product Full pytest cannot replace required Tool-world oracle evidence; an absent or skipped-only required selector refuses acceptance. Direct DevInfra self-tests are separate from candidate-bound product proof. Tool-world oracle batches pass `--rootdir <product root>`, so pytest loads the product root `pytest.ini` (including its `strict_markers`) and not the DevInfra `pyproject.toml`. Every marker a DevInfra test uses must therefore be registered there or by a DevInfra conftest (`process`: `tests/devtools/conftest.py`, `tests/drills/conftest.py`). The authoritative mapping, counts and obligations live in `REPOSITORY_WORLDS.md`, the generated `CATALOG_MAP.md`, the catalog and receipt validators, not prior WO measurements.
