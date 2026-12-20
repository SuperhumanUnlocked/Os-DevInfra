# dev-lanes.ps1 — operating and recovery reference

## Scope, authority and entry point

This sheet describes executable **behaviour**, not authorization. Who may operate and what counts as acceptable evidence is set by the issued work order (optional PM pointer: `<PMRoot>\master.md`). The technical outcome is decided by the controller's live run state, the selected immutable export and Git facts; `status` is only a projection. Exact syntax of the selected revision: the controller's help.

| Topic | Owner |
|---|---|
| Lane operations (`assign`, `sync`, `retire`, `park`, `recover`) | §§1–8 |
| Candidate-bound T3 operator path | §9 (recovery: §§4, 6–8) |
| Selection, providers, basetemp, xdist, timing, evidence | `docs/quality/FACT_SHEET.md` |
| Activation, immutable exports, cleanup, launcher dispatch | root `FACT_SHEET.md`: "Verified revision exports and PL activation", "Immutable run and evidence binding", "Product launchers"; Update: `docs/DEVINFRA_UPDATE.md` |
| Repository-world bindings | `docs/quality/REPOSITORY_WORLDS.md` |

**Product operator entry:** `<LaneRoot>\tools\dev-lanes.ps1`. It verifies and delegates to the run-bound export, or else the PL-activated one; never run the mutable DevInfra checkout as the Product controller.

---

## 1. Command surface

    & <LaneRoot>\tools\dev-lanes.ps1 <command> [<action>] -RepoRoot <LaneRoot> -CanonicalPython <LaneRoot>\.venv\Scripts\python.exe [...]

Placeholders in `<…>` must be substituted.

**Defaults.**
- `-Branch` defaults to the branch checked out in `-RepoRoot`.
- In a parked worktree it defaults to the branch the park returns to.
- Any other detached HEAD has no default, and it is never the literal `HEAD`.
- `retire` takes no default: the branch it deletes must be named.

| Command | Purpose |
|---|---|
| `status` | Read-only projection of every worktree: observed Git facts, derived verdicts, the active run. Mutates only with `-Fetch` (§5). |
| `selfcheck` | Read-only cross-check of the status derivation against an independent plain-Git oracle. It compares structured facts and never fetches, mutates, or asserts assignment or Maintenance authority. Outcomes: agreement `PASS`; disagreement `BLOCKED`, naming the first differing fact. |
| `preflight` | The integration preconditions without starting anything. Its dependency-surface verdict is advisory. |
| `assign` | Create a lane branch (`-NewBranch`) from `origin/master` and push it with upstream. |
| `sync prepare` | Fetch and merge `origin/master` into the lane branch, without committing. A branch already containing `origin/master` is `SYNC_NOT_REQUIRED` (`PASS`, no run). |
| `sync finalize` | Commit and push exactly the sync `sync prepare` staged. |
| `retire` | Delete a landed lane branch: leased remote delete, then local `branch -d`. |
| `park` | Detach a registered worktree at freshly proven `<Remote>/<MasterRef>`. Releases occupancy; deletes nothing. |
| `recover lock` / `resume` / `abort` | Re-own a run whose owner is provably gone; `resume` **prints** the continuation, `abort` restores the pre-run state (§6). |
| `integrate start` | The whole T3 ladder from a STANDARD shell: prepare, run every STANDARD batch, hand off the rest. An elevated shell is refused. |
| `integrate elevated` | Run the handed-off batches in the shell holding the privilege. Needs only `-RunId`. |
| `integrate continue` | From a STANDARD shell: fetch for the state-hash re-read, then resume with any remaining standard batches, the elevated handoff if still owed, or assemble and verify. |
| `prepare` | Create the merge candidate and its candidate-bound T3 plan, hand-driven. |
| `verify` | Validate the exact bundle against the exact candidate; promote to `VERIFIED`. |
| `abort` | Undo a run that has published nothing, and prove the undo (§7). |
| `release` | Confirm the operator's merge commit is the tested candidate, leave `master` (§8), close the run. |

`prepare` / `verify` / `abort` / `release` are the hand-driven T3 path; `integrate start|continue|elevated` drives the same ladder end to end. A run records its entry point: `integrate continue|elevated` refuse a run opened by `prepare`.

`prepare` runs preflight, fetches, then re-checks four things:
- the return position;
- target integrity (exact upstream, level with it, contains `origin/master`);
- the **binding** dependency-surface verdict;
- return-branch freshness.

### Parameters

| Parameter | Used by | Rule |
|---|---|---|
| `-RepoRoot` | all | explicit; an existing Git repository |
| `-CanonicalPython` | all | required by the controller; the Product launcher supplies `<RepoRoot>\.venv\Scripts\python.exe` when omitted. An explicit invalid value refuses |
| `-Branch` | lane commands | defaults as above |
| `-NewBranch` | `assign` only | must not exist; grammar `Lane<n>_<Feature\|Maintenance>_BL<number>_<Name>`, `[A-Za-z0-9_]` only |
| `-Remote`, `-MasterRef` | all | defaults `origin`, `master`; together the integration target |
| `-EvidencePlanPath` | `prepare` (required), `verify` (optional; must match the recorded path) | outside the worktree |
| `-OutputRoot` | `prepare`, `integrate start` | stands in for the plan path as `<OutputRoot>\<run-id>\evidence-plan.json`; outside the worktree |
| `-EvidenceBundlePath` | `verify` only | |
| `-ExecutionOwner` | `prepare`, `integrate start` (required); `verify` falls back to the recorded owner | |
| `-RunId` | `integrate elevated` (required), `integrate continue` (optional; must name the active run) | |
| `-Fetch` | `status` | ignored elsewhere |
| `-Apply` | `assign`, `sync`, `retire`, `park`, `recover` | |

**Refused with `BLOCKED` / 2:**
- `-Apply` on any other command;
- `-RunId` outside `integrate elevated|continue`, and on `integrate start`;
- T3 evidence parameters outside `prepare`/`verify`/`integrate start`;
- `-EvidenceBundlePath` on any `integrate`;
- `-NewBranch` outside `assign`;
- a missing or mismatched action (`recover lock|resume|abort`, `sync prepare|finalize`, `integrate start|continue|elevated`);
- a second token on a single-token command.

An unknown command, action or parameter fails in PowerShell parameter binding instead: there is no result block, and the exit code is pwsh's.

---

## 2. Preview and `-Apply`

`assign`, `sync`, `retire`, `park` and `recover` default to a **preview**. It prints the exact command list and one verdict per precondition (`PREVIEW OK` / `PREVIEW BLOCKED`), and mutates nothing. `status`, `selfcheck` and `preflight` take no `-Apply`.

**`-Apply` re-proves every precondition itself**; a preview verdict is never carried over. For `retire`, `-Apply` *is* the operator's confirmation of intent. The integration commands take no `-Apply`: a merge preview is the merge, and the phase model is their safety mechanism.

**Git mutations by the controller:**

| Command | Mutations |
|---|---|
| `status -Fetch` | `fetch --prune <remote>` |
| `assign -Apply` | fetch, `switch -c`, push with upstream |
| `sync prepare -Apply` | fetch, restore a parked worktree (`switch`, park record removed), merge without commit |
| `sync finalize -Apply` | commit, push |
| `retire -Apply` | fetch, leased remote delete, `branch --set-upstream-to=origin/master`, `branch -d` |
| `park -Apply` | fetch, `switch --detach`, park record |
| `prepare`, `integrate start` | fetch; return-branch fast-forward (below); `switch <MasterRef>`, `merge --ff-only <Remote>/<MasterRef>` (local only), `merge --no-ff --no-commit <branch>` |
| `verify`, `integrate continue` | `fetch <remote>` (state-hash re-read of `head`, `target_tip`, `origin_master` against the real remote) |
| `abort`, `recover abort` | `merge --abort`, switch to the recorded return position |
| `release` | switch: re-park detached at the merge commit, or the recorded return branch |

**The controller never commits, pushes or tags on the integration path.** The merge commit, the `master` push and the tag are operator commands (§9): that is the accountability point.

**Mutations before run acquisition:** every `-Apply` fetch and the integration fetch, and `sync prepare`'s restore of a parked worktree. One more on the integration path: when the return branch is stale, `prepare` / `integrate start` fast-forward it (`merge --ff-only origin/master`, not pushed) and refuse with `RETRY REQUIRED`, so the acquiring run always records a settled pre-run SHA.

---

## 3. Result contract

**Every terminal path** past PowerShell parameter binding ends with four lines:

```text
RESULT=PASS|FAIL|BLOCKED|ERROR
EXIT_CODE=<n>
RUN_ID=<run:...>
RECEIPT_PATH=<path-or-empty>
```

| RESULT | EXIT_CODE | Meaning | Console colour |
|---|---|---|---|
| `PASS` | **0** | The command did what it said. | Green |
| `FAIL` | **1** | Reserved; the controller renders no verdict, so it never returns 1. | Red |
| `BLOCKED` | **2** | A refusal, whichever guard produced it: blocking preview, failed precondition, wrong phase, malformed invocation, merge conflict. | Red |
| `ERROR` | **3** | The controller itself failed; the verdict is about the tool, not the repository. | Yellow |

The colour is console state only; redirected output carries the same four lines. The mapping is the one `tools\lane-exec.ps1` uses.

**Read the block, not the shell.** `pwsh -Command "& script.ps1 …"` collapses any non-zero exit to `1`; the four lines survive.

`RUN_ID` names the run once one exists, the same id across every command of it; otherwise it is a fresh invocation id, so a refusal is always correlatable. A missing controller sibling file prints `RUN_ID=run:uninitialized` with `ERROR` / 3.

---

## 4. Phase model

One active run per repository: `gepetto-run-state.json` in the Git common dir, acquired by exclusive create. Terminal runs are archived to `gepetto-run-archive/<run-id>.json`, so the next run can acquire while the closed one stays readable.

```text
IDLE ─┬─ INTEGRATING ── VERIFIED ── RELEASED
      ├─ ASSIGNING ──── ASSIGN_LOCAL_CREATED_PENDING_PUSH ──── ASSIGNED
      ├─ SYNC_PREPARING ─┬─ SYNC_PREPARED ─ SYNC_COMMITTED_PENDING_PUSH ─ SYNCED
      │                  └─ SYNC_CONFLICT ── (resolved) ── SYNC_PREPARED
      ├─ RETIRING ────── RETIRE_REMOTE_DELETED_PENDING_LOCAL_DELETE ── RETIRED
      └─ PARKING ─────── PARK_DETACHED_PENDING_CLOSE ── PARKED
                  └───── PARKED (idempotent re-park)

  INTEGRATING · VERIFIED · SYNC_PREPARING · SYNC_PREPARED · SYNC_CONFLICT · PARKING
       └── abort ──> ABORTED ──> IDLE
  ASSIGNING, RETIRING (lease refused / nothing published) ──> ABORTED
```

A command invoked in an illegal phase is refused and **leaves the control state untouched**.

**T3 run cleanup (BL-206).** An integrate run that ends `RELEASED` or `ABORTED` takes its transient T3 data with it. It applies on every path that ends one: `release`, `abort`, `recover abort -Apply`, and the failure branches of `prepare` and `integrate start`. It never applies to other run kinds, to `recover lock` or `recover resume`, or to a run that is still open.
- **Run-specific paths.** Every T3 path is the run's own. Basetemps and node traces carry the run token, `gepetto-t3/<lane>/<run16>-<batch>[.nodeids]`; the plan, receipts and bundle lie in the run's payload directory. `--run-id` is required by the `integration` CLI's `plan`, `execute` and `assemble` and compared with the control state at every authorization: a late command of an earlier run is refused (`RUN_BINDING_MISMATCH`) and produces nothing. After acquisition and the sweep of earlier runs, `prepare` and `integrate start` refuse a run whose plan path, or its directory, still holds a plan, claim, receipt or bundle (`the T3 plan path is occupied by an earlier run`), abort it and produce nothing. An `-EvidencePlanPath` an aborted run used is therefore free again once the next T3's sweep removed that run's files.
- **Before anything is produced**, each T3 producer (the plan, every batch, the bundle) takes a claim on its path, `<artifact>.t3claim`, re-proves the run's control state while holding it, and writes a durable note to `gepetto-devinfra/t3-cleanup/<run-id>/` in the Git common dir. The notes are the run's cleanup obligation: they exist before its artifacts do, so no terminal command has to record anything, and an interrupted cleanup stays discoverable.
- **After the archive** (and after a re-park's park record), `os_devinfra.quality.t3_cleanup` checks that the archive shows the run terminal and that the run no longer holds the control state. Only then does it delete, and only while it holds the path's claim.
  - `RELEASED`: everything of the run.
  - `ABORTED`: nothing (`DIAGNOSTICS_KEPT`). Every artifact stays to be read until the next T3.
  - **The next T3** sweeps every registered earlier run that has become terminal and unowned, all of it. It runs after it holds the control state and before the plan-path check, and never blocks.
- **Exact ownership.** A path is the run's when the run's own producer registered it, the archive agrees (run token and batch, receipt batch, recorded plan and bundle path) and its claim still names the run. A registered path whose claim names another run is kept and printed as `T3_CLEANUP_KEPT=`. Within a group, a partial write (`.<pid>.tmp`) is the run's only if written under its claim: its file time is not before the claim file's own file time (both stamped by the file system's clock, never compared with the claim's recorded `acquired_ns`). The one case this cannot judge right is a backward step of the system clock between the claim and the write: the run's partial write then looks older than the claim and stays beside the group, outside the cleanup's evidence. A receipt set aside after a watchdog kill only by the run id its name ends in. Files beside them that are not of the group stay. The run-named directory under `-OutputRoot` goes when empty; one that holds anything else stays and is printed as `T3_CLEANUP_KEPT=`. A caller-named directory (`-EvidencePlanPath`) always stays.
- **Exclusion.** The cleaner never waits for a claim: one held by a running producer is residue, "in use". No producer takes a path over: a claim naming another run, or unclaimed files at the path, refuse it and nothing is produced.
- **Earlier writers** (WO-206-A3b4). Each T3 `execute` runs in its own kill-on-close attempt job, so its processes end with it, also after the watchdog's kill. The one named exception: processes started through a packaged (Store, `WindowsApps`) pwsh leave the job; each batch then prints `[WARN] T3_PACKAGED_POWERSHELL run=<id> batch=<id>: …` (`docs/quality/FACT_SHEET.md`, *Earlier writers*). A retry of the batch, the cleanup and the set-aside below refuse while a recorded process of an earlier attempt still exists (`process <pid> of an earlier attempt … still exists`). Claims are crash-consistent: a producer killed at any point leaves its claim absent or whole, never a state that refuses its run's retry. The note is written before the claim, and the path is the run's only once an attempt confirmed it (`<claim>.owned`, naming the claim it confirms); until then every attempt checks occupancy again (WO-206-A3b5, A3b6). A claim is reused only for the same run, kind and batch. Permanent named residual (PL ruling E20): retry, cleanup and set-aside wait 2 s once after the earlier executor is observed ended, for the job members Windows is still ending (measured 6 to 11 ms, up to 26 ms with heavy members). No completion proof is built (`docs/quality/FACT_SHEET.md`, *Earlier writers*).
- **Observed, never assumed.** `COMPLETE` needs every registered group observed gone, and a note goes only when its claim and everything beside the claim are gone too. A group present beside an absent, empty, damaged or foreign claim, an unreadable note and an unreadable registration are `INCOMPLETE` with their reason and come back on every later sweep.
- **Timing is no condition.** Cleanup never waits on the timing store. A batch whose timing was not stored says so as it runs: `[WARN] T3_TIMING_STORE_UNAVAILABLE run=<id> batch=<id>: <reason>`, or `T3_TIMING_NOT_CAPTURED` when no observation was produced.
- **Result.** Each deletion is verified. The line is `T3_CLEANUP=COMPLETE|DIAGNOSTICS_KEPT|INCOMPLETE|PENDING`, with one `T3_CLEANUP_RESIDUE=<path> (<reason>)` line per path the run owns that stays. A cleanup that fails before it reaches a result (no Git common directory for the repository, or an `OSError` no group handles) prints `T3_CLEANUP_ERROR=<type>: <message>` instead and exits 2; the controller shows it as a warning, and the run's phase stays as it is. `COMPLETE` is printed only when every registered artifact is proven gone. On residue the registration stays for the next attempt. A retry is idempotent and never reopens the run. A failed cleanup never changes the run's phase or result: a released run stays `RELEASED`/`PASS`.

A paused `integrate start` returns `PASS` / 0. `RECEIPT_PATH` names the last standard receipt (empty when the plan has none), and it prints one `ELEVATED_BATCH=` line per handed-off batch. Batch status values: `PENDING`, `AWAITING_ELEVATED`, `PASS`, `RECEIVED`, `FAIL`.

### Pending states, and `SYNC_CONFLICT`

A pending state means a mutation **may already have reached the remote**. There is no pre-run state to return to, so there is no rollback: only a verified continuation, or escalation.

| Phase | What happened | The only way out |
|---|---|---|
| `ASSIGN_LOCAL_CREATED_PENDING_PUSH` | branch created locally, push unproven | `assign -NewBranch <name> -Apply` again |
| `SYNC_COMMITTED_PENDING_PUSH` | sync committed, push unproven | `sync finalize -Apply` again |
| `RETIRE_REMOTE_DELETED_PENDING_LOCAL_DELETE` | remote branch deleted, local `-d` outstanding | `retire -Branch <name> -Apply` again |
| `PARK_DETACHED_PENDING_CLOSE` | detached at the recorded SHA, run not archived | `park -RepoRoot <target> -Apply` again |
| `SYNC_CONFLICT` | the merge left conflicts for a human | resolve by hand, then `sync prepare -Apply`, or `abort` |

`abort` is refused from the pending states and says so. `SYNC_CONFLICT` is *not* pending (nothing is published), so it can be aborted.

Interrupted runs:
- **`RETIRING`.** Continued by `retire -Branch <name> -Apply` (or `recover resume`). It asks the remote, then either finishes the local half or closes `ABORTED`.
- **`PARKING`.** Continued by `park -Apply`.

### Transitions between lanes

Every terminal state of one command is a valid start state for the next, without hand-run Git. The link is the worktree's **return position**:
- the branch it is on; or
- after `park`, the SHA it is parked at plus the branch it returns to.

The park record is `gepetto-park-record.json`, kept in *that* worktree's Git dir, outside the worktree.
- Written by `park` and by a re-parking `release`.
- Removed when `assign` or `sync prepare` leaves the parked position.

A detached HEAD without a record, or not at the recorded SHA, is never adopted. If the return branch moved since the park (locally, or its upstream on the remote), status reports `RETURN_STALE` with its recovery command and never repairs it.

| | From | Command | Ends in |
|---|---|---|---|
| A | `park` (parked primary) | `integrate start` / `prepare` | the run records `return_position=parked`; `abort` returns to the parked SHA; `release` re-parks at the merge commit |
| B | `park` | `assign` | new lane branch; the park record is consumed and the run records the parked-from branch |
| C | `park`, or any detached HEAD | `sync prepare` | parked with a record: restored (`switch`) and synced; otherwise refused with one `SYNC_REASON` |
| D | `park`, then `origin/master` advances | `retire` | retired: containment **and** `branch -d` measure one basis, `origin/master`. Not contained → refused, never `-D` |
| E | `release` | `integrate` / `retire` | `master` is never left checked out, so the next preflight is free and the lane retires from the re-parked worktree |
| F | `release` onto a return branch that is not the target | — | back on that branch. `RETURN_SYNC: REQUIRED` plus the `sync prepare` command when it lacks the new master, otherwise `RETURN_SYNC: NOT_REQUIRED`. Reported, not repaired |
| G | `park` from a detached HEAD | `abort` (from `PARKING`) | closed where it stood; no branch reoccupied, no record written |

The drills in `tests/drills/` (`test_park_drills`, `test_assign_sync_drills`, `test_retire_recover_drills`, `test_t3_orchestration_drills`) prove these rows.

**`SYNC_REASON` values.**
- Refusals: `DETACHED`, `DIRTY`, `BEHIND_UPSTREAM`, `NOT_CHECKED_OUT`, `RETURN_STALE`, `MASTER`, `NO_BRANCH`, `NO_UPSTREAM`, `FOREIGN_UPSTREAM`, `UNMEASURABLE`, `DIVERGED_FROM_UPSTREAM`, `UNPUSHED`, `NO_BASE`.
- Non-refusals: `SYNC_REQUIRED`, `SYNC_NOT_REQUIRED`.
- A classification left `UNDERIVABLE` has always recorded a refusal first.

---

## 5. Freshness

Remote-relative verdicts are only as good as the last fetch: `SYNC_REQUIRED`, `RETIREMENT_ELIGIBLE`, `UPSTREAM_STATE`, `CONTAINS_ORIGIN_MASTER`, `EXCLUSIVE_COMMITS`, `DEP_SURFACE`.

- `FETCH_EVIDENCE` reports `FETCH_HEAD`'s stamp and age; `REMOTE_BASIS` is `PROVEN` or `UNPROVEN`.
- **`(UNVERIFIED_FRESHNESS)`.** With no fetch evidence, every remote-relative verdict carries this mark; it is still computed, simply not trusted. Previews of `assign`/`sync`/`retire`/`park` print it even with a `FETCH_HEAD`; only the fetch an `-Apply` performs clears it.
- **`status -Fetch`** performs exactly one mutation, `fetch --prune <remote>`, and stamps it. It is **refused (`BLOCKED`/2) while a run is non-IDLE**, because a fetch would move `origin/master` under proofs the run already recorded. The run-bound state is shown instead.
- **`park -Apply`** also fetches, so a non-IDLE run blocks it before that fetch. The exception is park's own `PARKING` / `PARK_DETACHED_PENDING_CLOSE` runs, which it continues.
  - Policy refusals before the fetch are `BLOCKED` and mutate nothing: unregistered worktree, dirty porcelain, an in-progress MERGE, REBASE, CHERRY_PICK, REVERT or BISECT, or a non-IDLE run.
  - The policy re-check after the fetch is `BLOCKED` with the run already held at `PARKING`, so `abort` closes it.
  - A fetch, resolve or checkout operational failure is `ERROR`.

Freshness is never implied: a fetch that ran is evidence; elapsed time is not.

---

## 6. Recovery

`recover` re-owns a run and **routes**; it never performs the routed operation. The continuation is printed and run separately, with its own full guard pass. Use it when the owning process is gone (crash, closed window, reboot) and a command refuses because a run is active.

| Entry point | Proves before acting |
|---|---|
| `recover lock -Apply` | owner triple (pid + host + process start time) proven gone **and** live Git matches the recorded merge/index class |
| `recover resume -Apply` | the above, plus the run's state-hash binding still holds; prints the continuation |
| `recover abort -Apply` | the above, and the run has published nothing: refused once the integration target contains the verified candidate (§7). Then the `abort` contract, with the T3 cleanup of an integrate run (§4) |

`recover lock` and `recover resume` delete nothing: a resumable run keeps every file it owns.

Elapsed time is **never** evidence. An owner that cannot be proven gone is a refusal, and so is an owner still running. Run `recover lock` without `-Apply` first: it prints the owner verdict, the live Git residue, and which recoveries this phase has.

**Legacy flat lock** (`gepetto-integration.lock`). It has no immutable executable binding.
- `recover lock` refuses it with `LEGACY_UNBOUND_RUN`, in preview and Apply, and leaves its bytes untouched. A legacy VERIFIED lock is treated the same way.
- No activation is assigned to it and no legacy evidence is converted.
- Other recovery actions stay blocked.

**Manual break-glass (PL only).**
1. Inspect the legacy file and the Git residue.
2. Resolve the old operation with its original tools and evidence, or establish a clean IDLE candidate.
3. Only then, and only by explicit PL decision, archive the file manually.

Never synthesize a binding or reuse its VERIFIED proof; start a fresh bound run. The controller has no automated bypass.

---

## 7. `abort`

`abort` is not journal deletion. For integrate and sync it:
1. runs `git merge --abort` (tolerated when no merge is open);
2. switches to the **recorded** return branch;
3. **proves** the tip equals the recorded pre-run SHA and the worktree is clean.

Only then is the run closed and archived. An integrate run opened from a parked worktree returns to the **parked SHA**, detached, and proves that instead. An integrate run then keeps every T3 artifact (§4 *T3 run cleanup*) until the next T3 removes them.

**After the merge commit, `abort` and `recover abort -Apply` are refused.** A `VERIFIED` run whose integration target already contains the verified candidate has published.
- Both check local `master` and, as last fetched, `origin/master`, read-only with no fetch. `recover abort` checks before it re-owns.
- If either contains the candidate, the result is `BLOCKED` / 2: no Git mutation, no worktree change, control state byte-for-byte unchanged. The message names the ref, and names `release` as the next step.

**Park abort** is valid only from `PARKING`, before the detach. It closes the run **without** switching back onto the vacated branch. After the detach, `PARK_DETACHED_PENDING_CLOSE` is pending and `abort` is refused. The way out is `park -Apply` on the same `-RepoRoot`: it proves a clean detached HEAD at the recorded SHA and closes.

Any failure of an abort proof leaves the control state in place and returns `BLOCKED`, the state a recovery still needs to read.

---

## 8. Documented boundaries

- **A run whose owner dies after the merge commit cannot be re-owned.** `verify` records the index class `MERGING`; after the operator's `git commit --no-edit` the live class is `CLEAN`. So `recover lock|resume|abort` all refuse ("Resolve by hand").
  - `release` checks no owner. It can still close the run while its bindings hold: phase `VERIFIED`, a merge commit on the tested master carrying the verified target tip, and the candidate fingerprint.
  - When the bindings do not hold, there is no automatic continuation; manual PL resolution is required.
- **`park` detaches; it does not delete.**
  - `-RepoRoot` must be a registered non-bare worktree. The target is `<Remote>/<MasterRef>`; park takes no target or worktree parameter of its own and has no force option.
  - Re-parking at the freshly fetched target is an idempotent `PASS` and keeps the recorded return branch.
  - A parked primary is integration-eligible (§4 A). A detached HEAD the tool did not park is not; `park -Apply` is the fix. `retire` only detects occupancy and never auto-parks.
- **`retire` is grammar-only.** It refuses:
  - a branch outside `Lane<n>_<Feature|Maintenance>_BL<number>_<Name>`;
  - a branch checked out in any worktree;
  - a missing local branch;
  - a branch with no remote tip.

  Deleting a branch outside the grammar is explicit PL manual work.
- **`release` leaves `master` itself.** A parked run, or one whose return branch is the integrated target, is re-parked detached at the merge commit; any other run returns to its recorded return branch. The switch precedes the close, so after a refused switch the run is still `VERIFIED` and `release` can run again.
- **Controller and T3-orchestration changes need `-m process` in the inner loop.** The drills in `tests/drills/` (including `test_t3_orchestration_drills.py`) are DevInfra self-tests and `process`-marked.
  - They never enter a Product plan or Product gate: DevInfra self-test Families are tool-world.
  - Development Full pytest deselects `live`, `process` and `tier_b`.
  - A WO changing this controller or T3 orchestration runs them directly in its DevInfra inner loop (`-m process`, or the drill module). Without that, a defect surfaces only at final Lane-9 qualification, or during an integration run, where recovery costs a controller abort.
- **Development gates go through `tools\lane-exec.ps1`, not this controller.** A development elevated batch still carries its values: `-LaneRoot` (alias `-RepoRoot`), `-Gate`, `-Lane`, `-EvidencePlanPath`, `-BatchId`, `-AttestationOutput`, `-ExecutionOwner`, plus `-NonPrimary` for a non-primary lane. `-CanonicalPython` defaults in the launcher. The run-bound handoff (§9) removes transported values from the T3 path only, because a development gate has no run.
  - The Product launcher forwards only the parameters it declares.
  - **`-BasetempRoot` exists only on the export wrapper; the Product launcher does not forward it.** To move the gate's temp data from a Product lane, set `OS_DEVINFRA_TEMP_ROOT`.
  - **Gate environment (BL-206).** No caller environment is scrubbed on the way to a gate. A T0 run refuses in the wrapper, before provenance, and a T1/T2 batch or a T3 `plan`/`execute`/`assemble`/`validate` child refuses before its catalog or provider. The refusal is `GATE_ENVIRONMENT_REFUSED`, BLOCKED with exit 2 and no receipt, when the environment carries `OS_ORGANISM_INSTANCE_DIR`, `OS_ORGANISM_ROOT`, `GEPETTO_INSTANCE_DIR` or `GEPETTO_ROOT`, or a `GIT_CONFIG_*` set Git would refuse. `prepare` and `integrate start` ask the same rule first (`python -m os_devinfra.quality.gate_environment`), before their first Git call. A refusal is `BLOCKED`/2 with nothing read, fetched, acquired or removed. `abort`, `release` and `recover` never ask. Otherwise the controller passes its environment through unchanged, so a T3 child refuses that step under its own contract. `NoTest` is not admitted. Rule: `docs/quality/FACT_SHEET.md` §6 *Gate environment admission*.
  - **World environment (BL-206 AP-B6).** A T1/T2 or T3 batch that runs Python asks the candidate's `tools/Invoke-EnvironmentProvision.ps1 -Action Verify` before its provider starts and after it exits. `WORLD_ENV_UNSYNCED` means a world venv does not conform to its lock; the remedy is to provision that lane (`-Action Provision`) and rerun the batch. `WORLD_ENV_CHECK_UNAVAILABLE` means no judgeable answer (missing script or PowerShell, timeout, unreadable output). Both are BLOCKED with exit 2: before the batch nothing runs and no receipt is written; after the batch the receipt is `EXECUTION_ERROR` and never PASS. Rule: `docs/quality/FACT_SHEET.md` §5 *World environment admission*.
  - Basetemp map, temp-root admission (`TEMP_ROOT_REFUSED`), T0 xdist heuristic and pytest summary line, gate total and the unguarded `PYTEST_XDIST_AUTO_NUM_WORKERS`: `docs/quality/FACT_SHEET.md` §6 (*The one temp root*) and §9. The per-batch `WORKERS=` statement, including what `SERIALIZED=true` means at T3, and the skip list in `<receipt>.output.txt`: §5 (*Worker policy*, *Skip list*).
- **Every external call of the controller is bounded** (`$DRIVER_TIMEOUTS`, `dev-lanes.core.ps1`):

  | Site | Bound |
  |---|---|
  | local `git` | 120 s |
  | network `git` (`fetch`, `push`, `ls-remote`, `pull`) | 300 s |
  | Python children (provenance, `dep_surface`, fingerprint, timeout query, T3 plan/assemble/validate) | 600 s |
  | one T3 batch | no fixed row: the `child_seconds` of that batch's timeout decision |

  - **T3 batch versus provider bound (E1).** Before each batch `Invoke-IntegrateBatch` asks the bound export once for the batch's `TIMEOUT_DECISION` (`docs/quality/FACT_SHEET.md` §5 *Timeouts*): provider bound = max(3600 s, 3 × the slowest comparable PASS wall), uncapped; child bound = provider bound + 900 s (`batch:child_overhead`).
    - The controller bounds the batch child by the child bound (`Invoke-BoundedProcess -TimeoutSeconds`, accepted only for a site without a declared row) and passes the same decision as `--timeout-decision`; the executor bounds its provider by it. So the provider expires first, with its receipt, whatever the history.
    - A refused or inconsistent decision blocks before launch: nothing runs, the batch keeps its status, the run stays `INTEGRATING`.
  - **Receipt attribution (X-7f).** Receipts are found by path convention, but a file there is consumed only when the batch's recorded status is not `FAIL` (`Test-ReceiptUsable`). `FAIL` means this controller ran the batch and saw it fail: a non-zero exit, or a watchdog kill.
    - The status, not the file, decides for every consumer: the standard loop's "already receipted" skip, the standard shell's intake of elevated receipts, `integrate elevated`'s pending list, `Complete-Integration` and `verify`. The last two refuse outright while any batch is `FAIL`. A `FAIL` elevated batch keeps its status when handed off again; it is not reset to `AWAITING_ELEVATED`.
    - `Invoke-IntegrateBatch` refuses to launch when any file already sits at the batch's receipt path. For a `FAIL` batch it says that file is not its evidence: remove it to re-run the batch, or abort.
    - After a watchdog kill, a receipt the killed executor had already published is moved aside to `<receipt>.watchdog-killed-<UTC>-<run id>`, kept for diagnosis until the run's T3 cleanup and read by nothing. The move runs under the receipt's claim (`python -m os_devinfra.quality.t3_cleanup set-aside --repo-root <lane root>`, BL-206 AP-A3) and is refused while the claim is held, when the claim is not the run's receipt claim for the batch the run's note names (WO-206-A3b6), or while a recorded process of the killed attempt still exists (`T3_SET_ASIDE_REFUSED=`). If the move is refused or fails, the file stays at the path. The recorded `FAIL` still keeps it out of every consumer, which is an enforced refusal, not an instruction.
    - An exit 0 that left no receipt is `FAIL`. A later PASS by the controller replaces `FAIL`; no state field was added.
    - Unchanged: the hand-driven `prepare` path, which runs no batches here and so has none `FAIL`; elevated receipts that are not `FAIL`; recovery; abort; and assemble's candidate-bound validation. A normal non-zero `FAIL` with a receipt still blocks the run, as before. It now blocks at `continue` ("a file already sits…") instead of at assemble.
  - **On expiry** the controller kills the whole process tree and prints `TIMEOUT:` with the phase the run is still in and `status` / `recover resume` as the way on. The timeout path writes no control state. The calling step then fails exactly as for a non-zero exit (exit 124), under its own contract:
    - a T3 batch is recorded `FAIL` with no receipt, and the run stays `INTEGRATING`. The message says the decided child bound was exceeded. A receipt published before the kill is moved aside (above), so `continue` runs the batch again. If the move failed, `continue` refuses instead (above);
    - a failed push leaves its pending state (§4);
    - a failed park fetch leaves `PARKING`;
    - only steps that close on failure (`assign`'s `switch -c`, the retire lease) close the run `ABORTED`.
- **`selfcheck` is a cross-check, not an authority.** It stops at technical Git and controller facts. It does not infer PM assignment, BL ownership, Maintenance authorization or operating-mode policy. A disagreement is `BLOCKED` / 2, never `FAIL`.
  - Output fields: `MODE`, `FETCH`, `WORKTREES`, `FACTS`, `DISAGREED`, `VERDICT` (`AGREE` / `DISAGREEMENT`), `FACT`, `PRODUCTION`, `ORACLE`, `FURTHER_DISAGREEMENTS`.
  - `OS_DEVINFRA_DEV_LANES_SELFCHECK_INJECT` is a drill-only injection variable.
- **The dependency guard follows each world's declared `maintenance_required`.** `preflight`/`prepare` refuse `UNDECLARED_DEPENDENCY_MAINTENANCE` when a non-`Maintenance` branch touches a contract file of a world that requires it.
  - **Contract files:** root `pyproject.toml`, `uv.lock` and `.python-version`, and the same three under `os_organism/EC/device_agents/`. An `UNKNOWN` dependency surface (not determinable) refuses too.
  - **Assessment world.** `os_organism/E3/assessment/` declares `maintenance_required=False` (`os_devinfra/devtools/dep_surface.py` `DEPENDENCY_WORLDS`, restated independently in the `selfcheck` oracle). Its contract files show as touched (`~`) but never refuse, so an Assessment-only dependency change is an ordinary BL. A shared-package move stays MX through the lock-parity tripwire (`test_dep_surface.py::TestWorldLockParity`): a shared package moved in one lock alone is red until both agree.
  - **Rust provisioning** also requires the exact `Maintenance` token for any `rust-toolchain.toml` (root included), everything under `tools/rust/seed/`, `tools/rust/tool-pins.toml`, and `tools/Invoke-RustProvision.ps1`. The selfcheck oracle declares these rules independently. Observer `Cargo.toml`/`Cargo.lock` and Rust sources outside the seed tree stay CLEAN unless another rule matches, and similar names do not match. Hits keep diff order, and a path matching two rules is listed once. This is a branch-authority guard, not a Cargo provider; Rust paths plan GLOBAL.

---

## 9. Candidate-bound integration, end to end

Operators invoke the **Product launcher** `<LaneRoot>\tools\dev-lanes.ps1`. Substitute every `<…>`.

**After `integrate start`, no file may change, of any kind.** The candidate is a fingerprint of the staged tree, and every receipt is bound to it.

Provenance, the candidate fingerprint, `dep_surface` and the T3 CLI run as bounded canonical-Python children. Each child gets the lane root first on its `PYTHONPATH` and the DevInfra export second, and the caller's cwd and environment are restored afterwards. No manual `$env:PYTHONPATH` setup is needed.

**1 — commit and push the last change**

```powershell
cd <LaneRoot>
git add -A
git commit -m "<type>(<scope>): <subject>"
git push
```

**2 — confirm the `status` projection: clean, level, idle**

```powershell
& <LaneRoot>\tools\dev-lanes.ps1 status -RepoRoot <LaneRoot> -CanonicalPython <LaneRoot>\.venv\Scripts\python.exe
```

On the lane branch's block: `WORKTREE_STATE: CLEAN`, `UPSTREAM_STATE: LEVEL` (marked `(UNVERIFIED_FRESHNESS)` until a fetch), `PHASE: IDLE`. A parked primary's block shows only `BRANCH: DETACHED`, `HEAD_SHA` and `NOTE`; read the lane branch's own block. `integrate start` re-proves a clean worktree itself.

**3 — start the run** (STANDARD shell)

```powershell
cd <LaneRoot>
& <LaneRoot>\tools\dev-lanes.ps1 integrate start -RepoRoot <LaneRoot> -CanonicalPython <LaneRoot>\.venv\Scripts\python.exe `
    -Branch <lane branch> `
    -OutputRoot <TempRoot>\gepetto-integrate `
    -ExecutionOwner "<owner>"
```

It prepares, then runs every STANDARD batch. If the plan has no other batch it goes straight to `phase: VERIFIED`; skip to step 6.

**4 — the elevated handoff, if the run pauses**

It stops at `phase: INTEGRATING (paused …)` and prints one line starting `ELEVATED_COMMAND=`. Open an **elevated** PowerShell and paste everything after the `=` verbatim. Its only value is the run id; the resolved arguments printed beneath it are display-only. Shape:

```powershell
& <LaneRoot>\tools\dev-lanes.ps1 integrate elevated -RepoRoot '<LaneRoot>' -RunId run:<id> -CanonicalPython <LaneRoot>\.venv\Scripts\python.exe
```

`integrate elevated` refuses without `-RunId`, with a wrong one, with no active run, or with no elevated batch awaiting a receipt. Read `RESULT=` / `EXIT_CODE=`, not the shell (§3).

**5 — finish, back in the STANDARD shell**

```powershell
cd <LaneRoot>
& <LaneRoot>\tools\dev-lanes.ps1 integrate continue -RepoRoot <LaneRoot> -CanonicalPython <LaneRoot>\.venv\Scripts\python.exe
```

**6 — `phase: VERIFIED`, then the operator tail** (the controller does none of the Git steps)

```powershell
cd <LaneRoot>
git commit --no-edit
git push origin master
git tag -a <tag> -m "<message>"
git push origin <tag>
& <LaneRoot>\tools\dev-lanes.ps1 release -RepoRoot <LaneRoot> -CanonicalPython <LaneRoot>\.venv\Scripts\python.exe
```

**Tag before `release`**: until then `HEAD` is the merge commit on `master`. `release` moves `HEAD` itself and prints `RETURN_POSITION:` (§8). There is no `git switch` step after it, because one would undo a re-park. `release` reads the branch from the run, not from `-Branch`.

`release` refuses unless both hold:
- `HEAD` is a merge commit whose parents are the master this run tested and the target tip it merged;
- the tree still matches the verified candidate fingerprint.

**Batch order and evidence files.**
- **Order.** Every STANDARD batch runs first, serially. Only then does the controller collect the batches still without a receipt and pause with `ELEVATED_COMMAND=`; `integrate elevated` runs those serially. Standard and elevated batches never run in parallel, and starting the elevated shell early is not supported.
- **One batch loop at a time** (WO-206-A3c). `integrate start`, `integrate continue` and `integrate elevated` hold the T3 batch-loop lock from before they select a batch until they return: an exclusive handle on `gepetto-devinfra/t3-batch-loop.lock` in the Git common dir, opened delete-on-close (`Enter-T3BatchLoop`, `tools/dev-lanes.core.ps1`). The system closes it and deletes the file when the holder ends, however it ends, so the lock is never stale and is never removed by hand. It lies outside the run's `t3-cleanup/<run-id>` directory. A second invocation while it is held is refused at once: `[BLOCK] another invocation is running the T3 batch loop of this repository's run; '<command>' launched nothing`, with the lock path and the holder (pid, start time, command), `RESULT=BLOCKED`. It launched nothing and wrote nothing to the control state. `integrate start` takes the lock before it acquires the run. An invocation that obtains the lock reads the control state again and refuses if the run, its phase or its orchestration changed meanwhile.
- **Hand-driven `execute`** (operator rule). The lock does not cover a T3 `integration execute` started by hand: the executor does not take it, because it could not do so without also refusing the loop's own child. Beside a running loop, a hand-driven `execute` is stopped only where it collides: with another run, plan or candidate it is refused (`RUN_BINDING_MISMATCH`). On a batch whose paths the loop's executor holds it waits for the claims up to 120 s (`CLAIM_WAIT_SECONDS`, `os_devinfra/quality/t3_cleanup.py`). If they are still held then, it is refused. If they become free within the wait and the retry checks pass (same run, same artifact kind and batch, no process of the earlier attempt left), it is **not** stopped: it runs that batch again, after the loop's executor. On any other batch of the run it is not stopped either: it runs beside the loop, and the loop later takes its receipt as already receipted. So, while the lock is held, run no `integration execute` by hand for that repository, not even for the batch the loop is running; re-run a batch through `integrate continue` or `integrate elevated` only.
- **Files under the run's output root:** `evidence-plan.json`, `receipt-<batch>.json`, `evidence-bundle.json`. Each batch also writes `<receipt>.output.txt` and the `<receipt>.timing.json` sidecar; the run total goes to the timing store. A released run removes them; an aborted run keeps them until the next T3 (§4 *T3 run cleanup*).
- **T3 writes no closure report** (`docs/quality/FACT_SHEET.md` §5).

**If anything goes wrong before the merge commit:** `abort` (§7).
- After the merge commit the run is still `VERIFIED`, and its only continuation is `release`.
- Once local `master` or `origin/master` contains the verified candidate, `abort` and `recover abort -Apply` are refused (§7).
- Never roll a published mutation back by hand.

---

## Export binding

Product `tools/dev-lanes.ps1` and `tools/lane-exec.ps1` are thin PowerShell 7 verification and delegation launchers, not copies of the controller or the engine. Export selection:

| Situation | Selected export |
|---|---|
| T0 / T1 / T2 with no controller run in the common dir | the PL-activated revision's verified export; development plans acquire no run state |
| an active or recoverable controller run; T3; recovery | the run-bound revision's verified export; a later activation cannot redirect it |
| activation, state, export or origin missing or invalid | refuse; there is no fallback to the source checkout |

- Binding probes strip inherited `GIT_*` variables **in their children**; the caller environment is unchanged.
- Source HEAD never activates automatically. Activation, update and cleanup are PL operations of `tools/devinfra-revision.ps1` (`-Action Status|Activate|Update|Cleanup`; `Status` is read-only). The contract and commands are in the root `FACT_SHEET.md`; Update in `docs/DEVINFRA_UPDATE.md`.
- Executed revision and export identity are checked against the plan before provider work, rechecked at receipt creation, and required equal at satisfaction. A plan made under export A and executed under activated B refuses `EXECUTED_EXPORT_MISMATCH`.
- Candidate-facing DevInfra oracles run from the selected export with `devinfra/`-qualified node ids, and Product Full pytest cannot replace them (`docs/quality/REPOSITORY_WORLDS.md`).
