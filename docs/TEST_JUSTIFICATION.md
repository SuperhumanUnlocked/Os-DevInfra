# DevInfra Test Justification Reporter

Observation only; no gate, evidence admission, necessity verdict or removal authority.
Independent stdlib package. Epoptis token counts and AST suspicion logic were adapted
from product revision `cb2ab0c8`; no runtime imports between the reporters.

From `D:\Gepetto_DevInfra`:

```powershell
& .\.venv\Scripts\python.exe -B -m gepetto_devinfra.test_justification.report `
    --reports-dir D:\Temp\devinfra-justification
```

Produces `latest.json` and `latest.md`, each atomically replaced. Default output is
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
    --reports-dir D:\Temp\devinfra-justification-collected `
    --collect --collect-timeout 90
```

`--python PATH` overrides the default repository .venv interpreter. Collection runs
only tracked Python source-test files, with repository config, `--collect-only`,
no cache/bytecode, external basetemp and a process-tree timeout. It executes pytest
configuration/import hooks, not test bodies; resulting source drift refuses output.
Failed, partial, foreign or silently deselected collections yield UNKNOWN cases,
never a partial count disguised as a complete total. This is not gate attestation.

Source taxonomy: `tests/.../fixtures/` assets, other test-support files and conftest
→ HARNESS; conventional test-source filenames outside fixture trees → SELF_TEST;
DevInfra implementation/tools/hooks → ENGINE; the
reporter and other source → OTHER_CODE. Docs/config/assets remain separate.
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
Execution timing, archives, historical comparison and human dispositions are UNKNOWN
or deferred. CLI exit 0 means a diagnostic was written, not a test or gate PASS;
exit 2 means observation/output refused (no new output on detected source drift).

The BL-176 baseline remains **20,165 eligible SELF-TEST LOC / 2,282 nodes**.
Reconcile source universe, module-local support, exclusions and counting rules before
comparing reporter numbers with it. No automatic savings calculation is made.
