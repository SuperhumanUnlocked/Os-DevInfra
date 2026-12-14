# DevInfra Update

PL activates an explicitly approved, committed 40-hex revision from a product repository:

```powershell
& <DevInfraRoot>\tools\devinfra-revision.ps1 -Action Update -Revision <40-hex-approved-revision> -PL
```

## Context

| Input | Contract |
|---|---|
| Product root | Without `-RepoRoot`: the nearest directory holding `.git`, walking up from the (filesystem) invocation directory. It must be the exact repository root, contain `os_organism/__init__.py`, `pyproject.toml` and `uv.lock`, and differ from the DevInfra tool root; anything else, including a pre-M2 `Gepetto` tree, refuses `PRODUCT_ROOT_INVALID`. |
| Interpreter | Default `<product root>\.venv\Scripts\python.exe`; refuses `CANONICAL_PYTHON_MISSING` when `.venv\pyvenv.cfg` is absent. |
| Source and binaries | The script's own installation supplies the DevInfra source root and its `tools\bin` payload directory. |
| Overrides | Explicit `-RepoRoot`, `-CanonicalPython`, `-SourceRoot` and `-BinarySource` remain available for nondefault installations. `-Artifact` refuses `UPDATE_ARGUMENT_INVALID`. |
| Authority | `-PL` is required (`PL_AUTHORIZATION_REQUIRED`) and asserts the operator's existing PL authority. Update does not infer approval from HEAD, config or remote state; approval of the exact revision and its qualification remains the PL's responsibility. |

`Activate`, `Status` and `Cleanup` keep their explicit context arguments and result contracts (root [FACT_SHEET.md](../FACT_SHEET.md), "Verified revision exports and PL activation").

## Checks and result

Update refuses while anything could still write or bind: `UPDATE_CONFLICT` (common `gepetto-run-state.json`, `gepetto-integration.lock`, `config.lock`, `gepetto-devinfra/control.lock`, or a run archive that is not a directory of regular `.json` records), `UPDATE_WRITER_CONFLICT` (`index.lock`, `HEAD.lock`, `packed-refs.lock`, `shallow.lock` in the common or worktree git dir), `UPDATE_RECOVERABLE_RUN` (an archived run in a non-terminal phase). It repeats the control checks under the same publication lock used by activation, cleanup and run acquisition, then uses the existing verified export/binary publication and atomic common-config commit. Existing run bindings and export integrity contracts are unchanged; Update refuses an occupied control slot rather than rebinding it.

Success is reported only after the selected source/revision/export identity and the complete binary store are verified again under the control lock:

```text
[PASS] DevInfra Update — <revision> — Export VERIFIED — Binaries VERIFIED
```

| Exit | Meaning |
|---|---|
| `0` | Update succeeded. |
| `2` | Governed refusal: `[BLOCK] DevInfra Update — <specific reason>`. |
| other nonzero | Child launch/runtime failure, with `[BLOCK] DevInfra Update — child execution failed (exit <n>)`. |

JSON administrative results stay on stdout; the human verdict is on stderr, so stdout can be consumed as JSON. It is an operational verdict, not an EvidencePlan or receipt.

## Recovery

- A refusal before the config commit leaves the prior activation config intact. Verified immutable export/binary artifacts may remain and are reusable.
- A failed final post-commit status check is explicitly BLOCKED (`UPDATE_FINAL_VERIFICATION_FAILED`); inspect `Status` before any other operation, because selection may already have changed. Update does not silently roll back or remove recovery evidence.
- Eligible unused artifacts are removed only by PL Cleanup.
- Known-file checks do not prove that arbitrary external writers are absent. The PL still coordinates shared writers; existing locks and the config compare-and-swap detect cooperating/concurrent config operations. There is no authorization service and no productive runtime dependency on DevInfra.
