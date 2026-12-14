# DevInfra Test Justification Reporter

## Boundary and truth

Read-only, source-bound observations of maintained DevInfra files and tests:
inventory, line/function/case metrics, heuristic suspicions, history and eligibility.
Observation only: no KEEP/RETIRE decision, necessity verdict, evidence admission,
mandatory evidence, gate verdict, removal or optimization authority.

| Item | Contract |
|---|---|
| Canonical owner | This sheet owns the reporter's methodology and operational contracts. `docs/TEST_JUSTIFICATION.md` is only a forwarding reference for external links. |
| Implementation | Owns executable behaviour; a discrepancy with this sheet requires investigation, never a weakened check. |
| Environment, tool entry points | [Root FACT_SHEET](../../FACT_SHEET.md). Operating authority comes from the issued work order. |
| Product independence | Product-free diagnostic. Product runtime and the Product reporter do not depend on this reporter; no cross-repository reporter imports. Epoptis token counts and AST suspicion logic were adapted from Product revision `cb2ab0c8` (`report.py` records it). |
| Catalog authority | Default observation uses the standard library only. Optional current eligibility reads the same checkout's existing DevInfra catalog APIs; it does not replace or copy them. |

| Component | Source of truth / responsibility |
|---|---|
| [report.py](report.py) | `main`, `generate`, `render_markdown`, `check_output`: CLI, report assembly, external-output checks and latest-file publication. |
| [observe.py](observe.py) | `snapshot`, `category`, `collect`: tracked bytes, source guard, taxonomy and optional pytest collection. |
| [lines.py](lines.py) / [suspicion.py](suspicion.py) | Line definitions and the established AST suspicion heuristics. |
| [history.py](history.py) | `record`, `compare`: create-only, content-checked snapshots and previous-distinct-source comparison. |
| [baseline.py](baseline.py) | `reconcile`, `measure`: frozen AP-2 inputs, Git-object replay and accounting bridge. |
| [eligibility.py](eligibility.py) | `load`, `resolve`: current source/world-bound catalog observations; no new policy register. |

## Invocation

PowerShell 7, existing locked DevInfra environment, from `<DevInfraRoot>`. Commands are
usage entry points, not authorization to run collection or acceptance outside the
current WO; reruns remain subject to the WO's execution budget.

Static observation (collection off, the default):

```powershell
Set-Location -LiteralPath <DevInfraRoot>
& .\.venv\Scripts\python.exe -B -m os_devinfra.test_justification.report `
    --reports-dir <TempRoot>\devinfra-justification
```

Observe actual cases (opt-in collection):

```powershell
& .\.venv\Scripts\python.exe -B -m os_devinfra.test_justification.report `
    --reports-dir <TempRoot>\devinfra-justification-collected `
    --collect --collect-timeout 90
```

Frozen AP-2 baseline and reproducible source-volume comparison:

```powershell
& .\.venv\Scripts\python.exe -B -m os_devinfra.test_justification.report `
    --reports-dir <TempRoot>\devinfra-justification-history `
    --ap2-census <TempRoot>\bl176-ap2\census.json --collect --collect-timeout 90
```

Current eligibility plus the historical comparison (fresh process, from the observed DevInfra checkout):

```powershell
& .\.venv\Scripts\python.exe -B -m os_devinfra.test_justification.report `
    --reports-dir <TempRoot>\devinfra-eligibility `
    --collect --current-eligibility --collect-timeout 90 `
    --ap2-census <TempRoot>\bl176-ap2\census.json
```

| Argument | Contract |
|---|---|
| `--repo-root PATH` | Exact observed Git worktree root; default is the reporter installation's repository root. |
| `--reports-dir PATH` | External diagnostic destination; default `<system TEMP>\devinfra-test-justification\<12-hex hash of the observed root>`. |
| `--collect` | Opt in to actual pytest collection; default is static observation only. |
| `--python PATH` | Collection interpreter; default is the observed repository's `.venv` Python. |
| `--collect-timeout SECONDS` | Finite positive child collection timeout; default 90 seconds. |
| `--ap2-census PATH` | Explicit read-only AP-2 census; no implicit historical input discovery. |
| `--current-eligibility` | Read current catalog eligibility; requires complete collection in the same interpreter/source world. |
| `--print-md` | Also print Markdown; output files are still produced. |
| `-h`, `--help` | Argparse usage. |

## Modes and inputs

| Mode | Contract |
|---|---|
| Static | Inventory is the tracked files, including tracked missing files as UNKNOWN. Untracked files are excluded from counts and listed; their bytes still participate in the before/after mutation guard. HEAD, branch, index and file hashes plus reporter-source hashes must remain unchanged. |
| Collection | Tracked Python SELF_TEST files only; serial `--collect-only` with the repository's pytest config (its addopts cleared), no pytest cache or bytecode writes, external disposable basetemp, bounded process-tree termination. Configuration and import hooks execute, test bodies do not; resulting source drift refuses output. Failed, partial, foreign or silently deselected collections yield UNKNOWN cases, never a partial count disguised as a complete total. Observation, not execution coverage or gate attestation. |
| AP-2 | Census plus immutable Git objects at the frozen commit (below). Source bytes and arithmetic are replayed without running old tests. |
| Current eligibility | Below. Generic observation of another repository still works; its catalog is never implicitly imported. |
| History | Every successful CLI observation records or reuses a snapshot (below). |

## Measurement definitions

| Measure | Definition |
|---|---|
| Source taxonomy (first match) | Excluded environment/vendor/generated/build paths → EXCLUDED (out of maintained totals); fixture assets under `tests/` → HARNESS; reporter implementation → OTHER_CODE; DevInfra implementation/tools/hooks → ENGINE (before generic filename matching); remaining conventional test-source filenames → SELF_TEST; other test support and `conftest.py` → HARNESS; docs/config/assets stay separate categories. Classification is not Family ownership, evidence audience or a necessity decision. Module-local helpers remain part of their source-test file, not a hidden transfer. |
| Python lines | Physical lines partition into code / comment-only / AST-docstring-only / blank. Inline comments and AST-docstring spans overlap and are not additive. Assigned multiline strings remain code. The original Epoptis lexical counts are retained separately; its standalone-string rule can differ. Non-Python code/comment semantics are UNKNOWN, while readable physical/blank lines remain measured. |
| Test functions | Physical Python test-function counts include all AST definitions named `test*`, including nested definitions. The suspicion scan covers direct module/class functions; `analyzed_test_functions` exposes that narrower scope. Neither count is a parametrized or imported case count. |
| Suspicions | Duplicate, never-fail and example-series suspicions keep the Epoptis thresholds and helper/alias heuristics: pointers only, with possible false positives and missed dynamic behaviour, never permission to delete a test. |
| JSON fact classes | OBSERVED / DERIVED / DECLARED / DISPOSITION. UNKNOWN is null with a reason, never missing evidence recast as zero. Incomplete totals remain UNKNOWN and expose known subtotals and unknown-input counts. |
| Not measured | Execution timing, execution archives, recurring portfolio savings and human dispositions remain UNKNOWN or deferred; there is no execution-archive ingestion or benchmark. Collection/diagnostic elapsed is not suite execution cost. The whole-portfolio comparable runtime remains UNKNOWN. |

## Frozen AP-2 denominator

The BL-176 baseline is **20,165 eligible SELF-TEST LOC / 2,282 nodes**, at exact commit
`4940b937b52a5c0ab03bb6353df9668024317429` (`baseline.py` `AP2`). The frozen denominator is
never rewritten; current eligibility and the accounting bridge do not change it. Reconcile
source universe, module-local support, exclusions and counting rules before comparing
reporter numbers with it. No automatic savings calculation is made.

| Rule | Contract |
|---|---|
| Replay | `historical.ap2` reads the census and the Git objects at the frozen commit. It checks the complete Python inventory, blob/SHA256 identity, recorded collection uniqueness, protected ownership and eligible arithmetic. It does not execute old source or regenerate a historical collection. No original reporter fingerprint is fabricated. |
| Declared evidence | Census ownership and case counts remain DECLARED historical evidence with the input hash, not current catalog truth. Old selectors cannot authorize a current boundary; filenames do not establish gate audience. |
| Counting rule | Token-bearing physical rows minus entire AST-docstring rows. On a mixed protected module, eligible LOC includes only unprotected test-function ranges (decorators included), excluding module/class/helper shared code. Other test modules include their whole code count. |
| Totals | 23,338 total test-code LOC = 20,165 eligible + 689 protected-function + 2,484 reserved shared LOC. Harness 2,033 is separate. Of 2,391 recorded cases, 109 protected cases are excluded, leaving 2,282; unowned-but-unprotected cases were included by that historical rule. Physical functions and imported/parametrized collected cases are distinct. |
| Current remeasure | Current total test-file/harness LOC is remeasured with the exact AP-2 token rule. The ordinary reporter partition can differ on inline docstrings and multiline-string whitespace; JSON lists the affected files. Ordinary reporter LOC is not automatically AP-2-eligible LOC. |
| Volumes | Added, removed and retained source volumes are separated. No rename, transfer, reclassification, relocation, exclusion, deletion or added implementation is called savings. Without the opt-in current-eligibility adapter, current eligible/protected LOC and nodes remain UNKNOWN. |

## Current eligibility

Start a fresh reporter process from the observed DevInfra checkout. Only this optional
adapter imports reviewed DevInfra quality interfaces; no Product reporter/runtime import,
plan, receipt, activation or gate admission is introduced.

| Step | Contract |
|---|---|
| Catalog | `eligibility.load` builds `catalog.policy_catalog` with a diagnostic process context: the maintained catalog with every DYNAMIC cohort (BL-182 C1) built from the export's slot policy alone, never from a Product candidate, so no Product is read. DYNAMIC cohorts are reported at policy level only (`dynamic_cohorts`: cohort, owner, slots, Families; no members). No catalog policy is copied or persisted separately. |
| Resolution | `eligibility.resolve` uses `maintained_declarations` (DYNAMIC members as the catalog projects them), existing declaration validation and `selector_matches_nodeid`; these remain the only ownership authority. |
| Binding | The complete catalog (its DYNAMIC policy view is a pure function of the observed source) and the collection are bound to the observed HEAD/fingerprint, canonical interpreter/version/binary SHA256 and loaded implementation hashes. Catalog and collection interpreter must be the same (`catalog and collection interpreter worlds differ` otherwise); `--python` cannot bypass that binding. Foreign or untracked catalog code and unattested preloaded engine modules refuse; later loads can reuse only byte-identical attested modules. |
| Collection | Must be complete and from that exact source/world. Missing collection stays UNKNOWN; incomplete/foreign/stale collection, missing declarations, contradictory projections, unresolved members and empty source-test modules refuse eligibility. |
| Per node | Record physical member matches, self owners and product-projection owners. Any product projection protects the node even when self ownership overlaps. Multiple explicit owners are legitimate fan-out; count the node once. Unowned-but-unprotected cases remain included by AP-2, listed with empty owners; ownership is never invented and such cases are never silently excluded. This is a census, not a replacement for the gate's ownership/completeness enforcement. |
| Per file | Exact AP-2 function spans and protected function keys determine eligible, protected-function and reserved shared LOC. A protected parameter row reserves its whole source function; case eligibility stays per node. Unprotected imported cases add collected cases, never local physical functions. Protected imported evidence without a local source-function leg refuses rather than guessing an alias or LOC. Unsupported or mismatched physical universes refuse. |
| Output | JSON `eligibility` keeps catalog digest, implementation hashes, all per-node owners, resolved declarations and per-file arithmetic. With an AP-2 census its totals must agree with the independent source replay; `historical.ap2.eligibility_bridge` splits raw source/node changes from historically released protected/shared LOC and currently reserved protection. Numeric eligibility differences are observations, not savings or removal verdicts; added/removed file volumes and implementation overhead remain separate. |

## History and snapshots

| Item | Contract |
|---|---|
| Snapshot content | Full diagnostic, HEAD, fingerprint, measurement definitions, reporter hashes and interpreter identity. |
| Identity | A source/method/collection identity is written once with exclusive creation; repeating it reuses its first snapshot. Changed metrics for the same identity refuse. |
| Integrity | Each CLI run checks all stored snapshot hashes. Incomplete or hash-altered snapshots refuse; interrupted writes need operator inspection, never automatic repair. Snapshots are never overwritten; the hashes detect local corruption and are not signatures, receipts or gate attestation. |
| Comparison | JSON `historical.archive.previous_distinct` compares the newest stored different source identity in the same output directory; repeated observations never compare themselves. No prior distinct source yields UNKNOWN. Definition, reporter-code or interpreter differences make metric deltas UNKNOWN; missing observations propagate UNKNOWN; percentages with a zero denominator are UNKNOWN. |
| Scope | Snapshot paths are local diagnostics, not a database or execution archive. Histories keep old snapshots readable; new optional metrics absent from them remain UNKNOWN. A fresh output directory starts a new history with previous comparison UNKNOWN. |

## Identities and writes

- Identity: HEAD, branch, index hash, observed byte fingerprint, reporter implementation hashes and measurement definitions. HEAD alone does not identify dirty working bytes. Collection adds interpreter/version/binary identity; eligibility additionally binds loaded DevInfra implementation, catalog digest and exact source/world, so foreign or stale code, collection or ownership cannot supply a value.
- Writes go only to the external output directory and disposable scratch: `latest.json` and `latest.md` (each atomically replaced; individually atomic, not an atomic pair) and create-only `snapshots/<identity>.json`. Output inside the observed repository, or inside any directory holding `.git`, `release.json` or `.gepetto-export.json`, is refused.
- Git access is read-only, with optional index locks and fsmonitor disabled. No source file, Git state, activation, run binding, plan or receipt is written.
- Collection hooks are not a filesystem sandbox: source drift refuses publication; it does not undo the hooks' effects.
- JSON retains provenance, hashes, per-module facts, node ownership, full pointers and unknown reasons; Markdown is a lossy human summary.

## Exit codes, refusal and recovery

| Exit | Meaning |
|---|---|
| `0` | Diagnostic output written; prints the `latest.json` path. Not "all metrics known" and not a test or gate PASS. Collection failure or timeout can still produce output with UNKNOWN cases/eligibility. |
| `2` | `OBSERVATION_REFUSED: <reason>` on stderr: observation or output refused (no new output on detected source drift). |

- Refused: source drift, malformed or stale inputs, contradictory declarations, unresolved or empty required collection, ambiguous protected physical provenance, a non-external output path. A missing collection or absent optional census never invents eligibility or history.
- After a refusal, inspect source identity and timestamps before trusting existing `latest.*`: an older file or a partial latest pair may remain, and a newly created snapshot can precede a write failure.
- Recovery: restore verified inputs and consistent source and a writable external TEMP/output; use a fresh process for a namespace/world mismatch. Preserve corrupt or interrupted snapshots for inspection; never edit hashes, delete evidence to manufacture a trend or weaken guards.

## Verification and limits

[Focused regressions](../../tests/quality/test_test_justification.py) own reporter
verification. Run them or a real diagnostic only under an approved test envelope;
documentation closure uses source/CLI/reference/diff checks without execution.

Source taxonomy is not gate ownership; physical definitions are not parametrized or imported
case counts; suspicions never authorize removal. Canonical interpreter/source binding is
not a full installed-package audit or a VERIFIED productive export attestation.
