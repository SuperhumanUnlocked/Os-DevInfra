# DevInfra Test Justification Reporter

Observation only; no gate, evidence admission, necessity verdict or removal authority.
Independent product-free diagnostic. Default observation uses stdlib only;
optional current eligibility reads the same checkout's existing catalog APIs.
Epoptis token counts and AST suspicion logic were adapted
from product revision `cb2ab0c8`; no runtime imports between the reporters.

From `<DevInfraRoot>`:

```powershell
& .\.venv\Scripts\python.exe -B -m gepetto_devinfra.test_justification.report `
    --reports-dir <TempRoot>\devinfra-justification
```

Produces `latest.json` and `latest.md`, each atomically replaced, plus create-only
content-checked JSON observations under `snapshots/`. Default output is
an external per-repository directory under TEMP. Output inside any repository,
release or export is refused. No source files, activation, receipts or Git state
are written. Git use is read-only, optional index locks and fsmonitor disabled.

`--repo-root PATH` observes another exact Git worktree. Inventory is tracked files,
including tracked missing files as UNKNOWN. Untracked files are excluded and listed;
their bytes still participate in the before/after mutation guard. HEAD, branch,
index and file hashes plus reporter-source hashes must remain unchanged.

Collection is **off by default**. To observe actual cases:

```powershell
& .\.venv\Scripts\python.exe -B -m gepetto_devinfra.test_justification.report `
    --reports-dir <TempRoot>\devinfra-justification-collected `
    --collect --collect-timeout 90
```

`--python PATH` overrides the default repository .venv interpreter. Collection runs
only tracked Python source-test files, with repository config, `--collect-only`,
no cache/bytecode, external basetemp and a process-tree timeout. It executes pytest
configuration/import hooks, not test bodies; resulting source drift refuses output.
Failed, partial, foreign or silently deselected collections yield UNKNOWN cases,
never a partial count disguised as a complete total. This is not gate attestation.

Source taxonomy: fixture assets → HARNESS; reporter implementation → OTHER_CODE;
DevInfra implementation/tools/hooks → ENGINE before generic filename matching;
remaining conventional test-source filenames → SELF_TEST; test support/conftest
→ HARNESS. Docs/config/assets remain separate.
Environment/vendor/generated/build directories and generated CATALOG_MAP.md are
excluded from maintained totals.
Classification is not Family ownership, evidence audience or a necessity decision.
Module-local helpers remain part of their source-test file, not a hidden transfer.

Python physical lines partition into code/comment-only/AST-docstring-only/blank.
Inline comments and AST-docstring spans overlap and are not additive. Assigned
multiline strings remain code. The original Epoptis lexical counts are retained
separately; its standalone-string rule can differ. Non-Python code/comment semantics
are UNKNOWN, while readable physical/blank lines remain measured.

Physical Python test-function counts include all AST definitions named `test*`,
including nested definitions. The proven suspicion scan covers direct module/class
functions; `analyzed_test_functions` exposes that narrower scope. Neither count is
parametrized case count. Duplicate, never-fail and example-series suspicions retain
the Epoptis thresholds and helper/alias heuristics: pointers only, possible false
positives and missed dynamic behavior, never permission to delete a test.

JSON facts use OBSERVED / DERIVED / DECLARED / DISPOSITION. UNKNOWN is null with a
reason. Incomplete totals remain UNKNOWN and expose known subtotals/unknown-input
counts. Markdown is a lossy summary; JSON retains source hashes and full pointers.
Execution timing, execution archives and human dispositions remain UNKNOWN
or deferred. CLI exit 0 means a diagnostic was written, not a test or gate PASS;
exit 2 means observation/output refused (no new output on detected source drift).

The BL-176 baseline remains **20,165 eligible SELF-TEST LOC / 2,282 nodes**.
Reconcile source universe, module-local support, exclusions and counting rules before
comparing reporter numbers with it. No automatic savings calculation is made.

## History and AP-2 reconciliation

Snapshots preserve the full diagnostic, HEAD, fingerprint, measurement definitions,
reporter hashes and interpreter identity. A source/method/collection identity is
written once with exclusive creation; repeating it reuses its first snapshot.
Changed metrics for the same identity refuse. Incomplete or hash-altered snapshots
refuse; interrupted writes need operator inspection, never automatic repair.
`latest.*` can change, snapshots are never overwritten. These hashes detect local
corruption; they are not signatures or gate attestation.

JSON `historical.archive.previous_distinct` compares the newest stored different
source identity; repeated observations never compare themselves. No prior distinct
source yields UNKNOWN. Definition, reporter-code or interpreter differences make
metric deltas UNKNOWN conservatively. Missing observations propagate UNKNOWN;
percentages with a zero denominator are UNKNOWN. Snapshot paths are local diagnostics,
not a database or execution archive. Each CLI run checks all stored snapshot hashes.

For the declared frozen baseline and reproducible source-volume comparison:

```powershell
& .\.venv\Scripts\python.exe -B -m gepetto_devinfra.test_justification.report `
    --reports-dir <TempRoot>\devinfra-justification-history `
    --ap2-census <TempRoot>\bl176-ap2\census.json --collect --collect-timeout 90
```

`historical.ap2` reads the census and Git objects at exact `4940b937b52a5c0ab03bb6353df9668024317429`.
It checks the complete Python inventory, blob/SHA256 identity, recorded collection
uniqueness, protected ownership and eligible arithmetic. It does not execute old
source or regenerate a historical collection. Census ownership and case counts
remain DECLARED historical evidence with the input hash, not current catalog truth.
No original reporter fingerprint is fabricated.

AP-2's rule counts token-bearing physical rows minus entire AST-docstring rows.
On a mixed protected module, eligible LOC includes only unprotected test-function
ranges (decorators included), excluding module/class/helper shared code. Other test
modules include their whole code count. Thus 23,338 total test-code LOC comprises
20,165 eligible + 689 protected-function + 2,484 reserved shared LOC. Harness 2,033
is separate. Among 2,391 recorded cases, 109 protected cases are excluded, leaving
2,282; unowned-but-unprotected cases were included by that historical rule.
Physical functions and imported/parametrized collected cases are distinct.

Current total test-file/harness LOC is remeasured with that exact token rule.
The ordinary reporter partition can differ on inline docstrings and multiline
string whitespace; JSON lists affected files. Added/removed/retained source volumes
are separated. No rename, transfer, reclassification or deletion is called savings.
Without the opt-in current catalog adapter, eligible/protected LOC and nodes remain
UNKNOWN. Old selectors cannot authorize a current boundary, and filenames do not
establish gate audience.
The whole-portfolio comparable runtime remains UNKNOWN.

## Current eligibility — read-only catalog observation

Run this reporter from the observed DevInfra checkout, in a fresh process:

```powershell
& .\.venv\Scripts\python.exe -B -m gepetto_devinfra.test_justification.report `
    --reports-dir <TempRoot>\devinfra-eligibility `
    --collect --current-eligibility --collect-timeout 90 `
    --ap2-census <TempRoot>\bl176-ap2\census.json
```

`eligibility.load` builds `catalog.policy_catalog` with a diagnostic process context:
the maintained catalog with every DYNAMIC cohort (BL-182 C1) built from the export's
slot policy alone, since its real members are a Product candidate's tagged tests and
this reporter reads no Product. `eligibility.resolve` uses `maintained_declarations`
(DYNAMIC members as the catalog projects them), existing declaration validation and
`selector_matches_nodeid`; DYNAMIC cohorts are reported at policy level only
(`dynamic_cohorts`: cohort, owner, slots, Families; no members). No catalog policy is copied or persisted separately.
Only the optional adapter imports reviewed DevInfra quality interfaces. No Product
reporter/runtime import, plan, receipt, activation or gate admission is introduced.

The complete catalog -- including its DYNAMIC policy view, a pure function of the
observed source -- and collection are bound to the observed HEAD/fingerprint,
canonical interpreter/version/binary SHA256 and loaded implementation hashes. Foreign, untracked
catalog code and unattested preloaded engine modules refuse. Subsequent loads can
reuse only byte-identical attested modules. Collection must be complete and from
that exact source/world. Missing collection stays UNKNOWN; incomplete/foreign/stale
collection, missing declarations, contradictory projections, unresolved members and
empty source-test modules refuse eligibility. Generic observation of another repo
still works; its catalog is never implicitly imported.

For each collected DevInfra node: record physical member matches, self owners and
product projection owners. Any product projection protects the node even when self
ownership overlaps. Multiple explicit owners are legitimate fan-out; count the node
once. Unowned-but-unprotected cases remain included by AP-2, explicitly listed with
empty owners; do not invent ownership or silently exclude them. This is a census,
not a replacement for the gate's ownership/completeness enforcement.

Per file, exact AP-2 function spans and protected function keys determine eligible,
protected-function and reserved shared LOC. A protected parameter row reserves its
whole source function; case eligibility stays per node. Unprotected imported cases
add collected cases, never local physical functions. Protected imported evidence
without a local source-function leg refuses rather than guessing an alias or LOC.
Unsupported/mismatched physical universes also refuse.

JSON `eligibility` retains catalog digest, implementation hashes, all per-node owners,
resolved declarations and per-file arithmetic. With an AP-2 census, its totals must
agree with the independent source replay. `historical.ap2.eligibility_bridge` splits
raw source/node changes from historical protected/shared release and current reserved
protection. Numeric eligibility differences are observations, not savings or removal
verdicts. Added/removed file volumes and implementation overhead remain separate.
The frozen denominator is never rewritten. Histories keep old snapshots readable;
new optional metrics absent from them remain UNKNOWN.
