# DevInfra Update

PL activates an explicitly approved, committed 40-hex revision from a product repository:

```powershell
& <DevInfraRoot>\tools\devinfra-revision.ps1 -Action Update -Revision <40-hex-approved-revision> -PL
```

`Update` discovers the nearest Git repository from the invocation directory and requires a product root (`os_organism/__init__.py`, `pyproject.toml`, `uv.lock`; a pre-M2 `Gepetto` tree is refused). Its default interpreter is that root's `.venv/Scripts/python.exe`; the venv must be configured. The absolute script installation supplies the DevInfra source root and `tools/bin` payload directory. It does not infer approval from HEAD, config or remote state. `-PL` asserts the operator's existing PL authority; approval of the exact revision and its qualification remains PL's responsibility.

Explicit `-RepoRoot`, `-CanonicalPython`, `-SourceRoot` and `-BinarySource` remain available for nondefault installations. Update rejects `-Artifact`. Existing `Activate`, `Status` and `Cleanup` retain explicit context arguments and their existing result contracts.

Update checks known Git writer locks, the active/legacy control slot, and nonterminal or ambiguous archived runs. It repeats control checks under the same publication lock used by activation, cleanup and run acquisition. It uses the existing verified export/binary publication and atomic common-config commit. Existing run bindings and export integrity contracts are unchanged; Update refuses an occupied control slot rather than rebinding it.

Success is reported only after the selected source/revision/export identity and complete binary store are verified again under the control lock:

```text
[PASS] DevInfra Update — <revision> — Export VERIFIED — Binaries VERIFIED
```

A governed refusal returns exit code 2 and `[BLOCK] DevInfra Update — <specific reason>`. Child launch/runtime failures remain nonzero with a BLOCK verdict. Successful Update returns exit code 0. JSON administrative results remain on stdout; the human verdict is on stderr, allowing stdout to be consumed as JSON. It is an operational verdict, not an EvidencePlan or receipt.

Pre-commit refusal leaves the prior activation config intact. Verified immutable export/binary artifacts may remain reusable after a refusal. A failure of the final post-commit status check is explicitly BLOCKED; inspect `Status` before another operation because selection may already have changed. Update does not silently roll back or remove recovery evidence. Existing PL Cleanup handles eligible unused artifacts.

Known-file checks do not prove that arbitrary external writers are absent. PL must still coordinate shared writers; existing locks and config compare-and-swap detect cooperating/concurrent config operations. There is no new authorization service or productive runtime dependency on DevInfra.
