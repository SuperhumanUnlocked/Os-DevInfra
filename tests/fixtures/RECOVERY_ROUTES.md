# Frozen recovery route reference

The expected matrix comes only from product commit
`19172a1513cdffeab3973f8d16da9f5e0fe77887`, never the moved implementation.
Its 285 cases are the Cartesian product of all original `KIND_*` values,
all original `PHASE_*` values and every original `ENTRY_*` value plus `manual`.
The test enumerates current values independently, requires the identical complete
combination set, and compares every route field (including refusals, abort availability,
hash fields and continuation). Only executable/root/interpreter path syntax is normalized.

| Original source | Git blob | SHA256 of original bytes |
|---|---|---|
| tools/dev-lanes.core.ps1 | 7144f3955825e2e31cf10ce283cb3881f1f51487 | 39fd5220797a9bc3dd1474b7c5101d522c74142d08f966140e18e6957207c21d |
| tools/dev-lanes.recover.ps1 | b60d5c81217fc1bc74b2ff429b6314671738a75e | 60db3a10416fa1f75d79d3b9df998b8131cd7b9c920f2326a49632fe1ba7b4ff |

Derivation performed: read loose/packed Git objects directly from the read-only Product
object store; reconstruct OFS/REF deltas; verify Git SHA1 type/length/content identities
for the commit, each traversed tree and each blob. Materialize only the two verified
original blobs into disposable scratch. Run `recovery_routes.ps1` against those original
files under PowerShell 7, supplying a disposable product root and the Lane-9 interpreter.
Normalize that machine root to `<PRODUCT_ROOT>` and serialize sorted-key JSON with two-space
indentation and LF. Source identities and the generation-driver hash are embedded.
No live Git command was used. Original scratch sources were not retained.

Frozen JSON SHA256:
`24aaccce45ccd6729663c96f2e3317c800d0e1e8da2b2f30935b130479fa4ab5`.
Both JSON and driver hashes are checked by the comparator; changing expectations is an
explicit reference-oracle change, not automatic regeneration from the current controller.

Operator reproduction may obtain the two blobs with read-only `git show` at the exact
commit (preserving raw bytes), verify the hashes above, then invoke:

```powershell
& pwsh -NoProfile -File tests/fixtures/recovery_routes.ps1 -Core $originalCore -Recover $originalRecover -ProductRoot $disposableProductRoot -Controller $toolControllerPath -Python $canonicalPython
```

The original implementation does not use the controller/Python binding arguments; the
current implementation does. Normalize only the printed machine bindings, never route
availability, reasons, required fields or the state domain.
