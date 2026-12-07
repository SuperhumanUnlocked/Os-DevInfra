# DevInfra Test Justification Reporter

## Boundary and truth

Read-only, source-bound observations of maintained DevInfra files and tests:
inventory, line/function/case metrics, heuristic suspicions, history and eligibility.
No KEEP/RETIRE decision, mandatory evidence, gate verdict or optimization authority.
Product runtime and the Product reporter must not depend on this reporter; there
are no cross-repository reporter imports. Optional eligibility reads existing
DevInfra catalog authority; it does not replace it.

[Technical reference](../../docs/TEST_JUSTIFICATION.md) owns detailed methodology.
Implementation owns executable behavior; discrepancies require investigation, not
a weakened check. [Repository overview](../../FACT_SHEET.md) owns environment and
tool entry points; `<GEPETTO_PM_HOME>/master.md` owns PL/PM/EX authority.

| Component | Source of truth / responsibility |
|---|---|
| [report.py](report.py) | `main`, `generate`, `render_markdown`: CLI, report assembly, external-output checks and latest-file publication. |
| [observe.py](observe.py) | `snapshot`, `category`, `collect`: tracked bytes, source guard, taxonomy and optional pytest collection. |
| [lines.py](lines.py) / [suspicion.py](suspicion.py) | Line definitions and established AST suspicion heuristics; no necessity verdict. |
| [history.py](history.py) | `record`, `compare`: create-only, content-checked snapshots and previous-distinct-source comparison. |
| [baseline.py](baseline.py) | `reconcile`, `measure`: frozen AP-2 inputs, Git-object replay and accounting bridge. |
| [eligibility.py](eligibility.py) | `load`, `resolve`: current source/world-bound catalog observations; no new policy register. |

## Invocation

PowerShell 7, existing locked DevInfra environment. Commands are usage entry points,
not authorization to run collection or acceptance outside the current WO.

```powershell
Set-Location -LiteralPath <DevInfraRoot>
& .\.venv\Scripts\python.exe -B -m gepetto_devinfra.test_justification.report `
    --reports-dir <TempRoot>\devinfra-justification
```

| Argument | Contract |
|---|---|
| `--repo-root PATH` | Exact observed Git worktree root; default is the reporter installation's repository root. |
| `--reports-dir PATH` | External diagnostic destination; default is a per-root hash directory under system TEMP. |
| `--collect` | Opt in to actual pytest collection; default is static observation only. |
| `--python PATH` | Collection interpreter; default is the observed repository's `.venv` Python. |
| `--collect-timeout SECONDS` | Finite positive child collection timeout; default 90 seconds. |
| `--ap2-census PATH` | Explicit read-only AP-2 census; no implicit historical input discovery. |
| `--current-eligibility` | Read current catalog eligibility when complete collection exists in the same interpreter/source world. |
| `--print-md` | Also print Markdown; output files are still produced. |
| `-h`, `--help` | Argparse usage. |

For current eligibility plus the historical comparison:

```powershell
& .\.venv\Scripts\python.exe -B -m gepetto_devinfra.test_justification.report `
    --reports-dir <TempRoot>\devinfra-eligibility `
    --collect --current-eligibility --collect-timeout 90 `
    --ap2-census <TempRoot>\bl176-ap2\census.json
```

## Modes and inputs

- Static: tracked source inventory, metrics and suspicions. Untracked files are
  excluded from counts but listed and included in the source mutation guard.
- Collection: tracked Python SELF_TEST files only; serial `--collect-only`, no
  pytest cache or bytecode writes, external disposable basetemp. Configuration and
  import hooks execute; test bodies do not. The child has bounded process-tree
  termination. This is observation, not execution coverage or gate attestation.
- Current eligibility: start a fresh reporter process from the observed DevInfra
  checkout. Catalog and collection interpreter must match; `--python` cannot bypass
  that binding. The catalog is `catalog.policy_catalog`: the maintained catalog with
  each DYNAMIC cohort (BL-182 C1) built from the export's slot policy, never from a
  Product candidate, so no Product is read. DYNAMIC cohorts are reported at policy
  level only (`dynamic_cohorts`: slots and Families, no members). Maintained
  declarations, declaration validation (DYNAMIC members as the catalog projects
  them) and selector matching remain the only ownership authority.
  Product projections protect cases; explicit overlap is counted once. AP-2 includes
  unowned-but-unprotected cases, reported with empty owners, never invented Families.
- AP-2: census plus immutable Git objects at
  `4940b937b52a5c0ab03bb6353df9668024317429`. Historical ownership/cases remain
  DECLARED evidence; source bytes and arithmetic are replayed without running old
  tests. Ordinary reporter LOC is not automatically AP-2-eligible LOC.
- History: every successful CLI observation records/reuses a snapshot. The previous
  distinct source in the same repository is compared only under compatible
  definitions; repeating an identity does not fabricate a change. No prior source,
  incompatible methodology or a zero percentage denominator yields UNKNOWN.

The frozen denominator is **20,165 eligible SELF-TEST LOC / 2,282 nodes**.
Current eligibility and the source/ownership accounting bridge do not rewrite it.
Reclassification, relocation, exclusions and added implementation are not savings.
Detailed mixed-module, parameter and imported-case rules belong to the technical
reference, not a second policy in this document.

## Identities and artifacts

Preserve HEAD, branch, index hash, observed byte fingerprint, reporter implementation
hashes and measurement definitions. HEAD alone does not identify dirty working bytes.
Collection records interpreter/version/binary identity. Eligibility additionally
binds loaded DevInfra implementation, catalog digest and exact source/world;
foreign/stale code, collection or ownership cannot supply a value.

Writes are confined to external diagnostics and disposable scratch: `latest.json`,
`latest.md`, `snapshots/<identity>.json`. Output within an observed/other repository,
release or export is refused. Git access is read-only; no repository, Git state,
activation, run binding, plan or receipt is intentionally written.
Collection hooks are not a filesystem sandbox; source drift refuses publication,
not an automatic undo of the hook's effects.

JSON retains provenance, hashes, per-module facts, node ownership and unknown reasons.
Markdown is the human summary. Latest files are individually atomic, not an atomic
pair. Snapshots are exclusively created and hash-checked, never overwritten by the
reporter; they are local diagnostic integrity records, not signatures or receipts.

## Refusal, UNKNOWN and recovery

`0` means diagnostic output written, not all metrics known or tests PASS. Collection
failure/timeout can produce output with UNKNOWN cases/eligibility. `2` with
`OBSERVATION_REFUSED` means observation/output was refused. Inspect source identity
and timestamps before trusting existing `latest.*`; an older file or partial latest
pair may remain after failure. A newly created snapshot can precede a write failure.

UNKNOWN is null with a reason, never missing evidence recast as zero. Missing
collection or absent optional census does not invent eligibility/history. Source
drift, malformed/stale inputs, contradictory declarations, unresolved/empty required
collection and ambiguous protected physical provenance refuse the relevant operation.

Restore verified inputs/consistent source and a writable external TEMP/output;
use a fresh process for namespace/world mismatch. Preserve corrupt/interrupted
snapshots for inspection; do not edit hashes, delete evidence to manufacture a trend,
or weaken guards. An explicitly chosen fresh output directory starts a new history,
with previous comparison UNKNOWN. Reruns remain subject to the WO's execution budget.

## Verification and limits

[Focused regressions](../../tests/quality/test_test_justification.py) own reporter
verification. Run them or a real diagnostic only under an approved test envelope;
documentation closure uses source/CLI/reference/diff checks without execution.

Source taxonomy is not gate ownership. Physical definitions are not parametrized or
imported case counts. Suspicions have false positives and dynamic blind spots; they
never authorize removal. Non-Python code/comment semantics remain UNKNOWN.
**Execution timing and recurring portfolio savings remain UNKNOWN**: there is no
execution-archive ingestion or benchmark. Collection/diagnostic elapsed is not suite
execution cost. Canonical interpreter/source binding is not a full installed-package
audit or VERIFIED productive export attestation.
