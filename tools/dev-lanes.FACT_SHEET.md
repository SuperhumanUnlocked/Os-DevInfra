# dev-lanes.ps1 â€” operating and recovery reference

## Scope, authority and entry point

This sheet describes executable **behaviour**, not authorization policy. `<GEPETTO_PM_HOME>\master.md` governs who may operate and what constitutes acceptable evidence; the controller's live run state, selected immutable export and Git facts determine the technical outcome. `status` is only a projection.

**Product operator entry:** `<LaneRoot>\tools\dev-lanes.ps1` verifies and delegates to the activated or run-bound DevInfra export. Never execute the mutable DevInfra checkout as the product controller. `-RepoRoot` binds the product repository and `-CanonicalPython` its interpreter; product-root-first, DevInfra-root-second imports are verified against the selected export. PL-controlled activation and cleanup are specified by the DevInfra root `FACT_SHEET.md`.

Read the task-relevant controller sections (§1–9); §9 owns the T3 operator path. Actual selected-revision command syntax is available from the controller help.

---

## 1. Command surface

    & <LaneRoot>\tools\dev-lanes.ps1 <command> [<action>] -RepoRoot <product> -CanonicalPython <canonical-product-python> [...]

`-RepoRoot` is explicit and required. `-Branch` defaults to the branch checked
out in `-RepoRoot`; a parked worktree defaults to the branch it returns to, and any other
detached HEAD has no default. `retire` takes no default at all: the branch it deletes must
be named with `-Branch`, because it never guesses what it deletes.

| Command | Purpose |
|---|---|
| `status` | Read-only projection of every worktree: observed git facts, derived verdicts, and the active run. Always safe unless `-Fetch`. |
| `selfcheck` | Read-only cross-check of the status derivation against an independent plain-Git oracle. Structured facts, never console scraping. Agreement is `PASS`; a disagreement is `BLOCKED` and names the first differing fact. Never fetches, never mutates, never asserts assignment or Maintenance authority. |
| `preflight` | The integration preconditions, without starting anything; its dependency-surface verdict is advisory. `prepare` runs the same preflight before its fetch, then after it re-checks the return position, target integrity (exact upstream, level with it, contains `origin/master`), the binding dependency-surface verdict and the return-branch freshness. |
| `assign` | Create a lane branch (`-NewBranch`) from `origin/master` and push it with upstream. |
| `sync prepare` | Fetch and merge `origin/master` into the lane branch, without committing. A branch that already contains `origin/master` is `SYNC_NOT_REQUIRED` (`PASS`, no run). |
| `sync finalize` | Commit and push exactly the sync that `sync prepare` staged. |
| `retire` | Delete a landed lane branch: leased remote delete, then local `branch -d`. |
| `park` | Detach a registered worktree at freshly proven `<Remote>/<MasterRef>` (default `origin/master`). Releases occupancy; does not delete the branch. |
| `recover lock` | Re-own a run whose owner is provably gone, and stop there. |
| `recover resume` | Prove the owner gone and the run's state-hash binding, re-own, then **print** its continuation. |
| `recover abort` | Re-own, then restore the recorded pre-run state. |
| `integrate start` | The whole T3 ladder from a STANDARD shell: prepare, run every STANDARD batch, hand off the rest. An elevated shell is refused. |
| `integrate elevated` | Run the handed-off batches in the shell that holds the privilege. Needs only `-RunId`. |
| `integrate continue` | From a STANDARD shell: fetch for the state-hash re-read, then resume orchestration: remaining standard batches, elevated handoff if still owed, or assemble and verify. |
| `prepare` | Create the merge candidate and its candidate-bound T3 plan, hand-driven. |
| `verify` | Validate the exact bundle against the exact candidate; promote to `VERIFIED`. |
| `abort` | Undo a run that has published nothing, and prove the undo. |
| `release` | Confirm the operator's merge commit is the tested candidate; leave `master` (re-park at the new master, or switch to the recorded return branch); close the run. |

`prepare` / `verify` / `abort` / `release` are the hand-driven T3 path of `master.md`
Â§6.4. `integrate start|continue|elevated` drives the same ladder end to end. A run
records which entry point opened it, and only offers the matching continuation:
`integrate continue|elevated` refuse a run opened by `prepare`.

### Parameters

| Parameter | Used by | Rule |
|---|---|---|
| `-RepoRoot` | all | explicit product root; must exist and be a git repository |
| `-Branch` | lane commands | defaults as above; ignored by commands that do not use it |
| `-NewBranch` | `assign` only | must not exist yet; grammar `Lane<n>_<Feature\|Maintenance>_BL<number>_<Name>`, `[A-Za-z0-9_]` only |
| `-Remote`, `-MasterRef` | all | defaults `origin`, `master`; together they name the integration target (`park`, sync, preflight) |
| `-CanonicalPython` | all | controller requires an interpreter; the product launcher supplies the product-root default when omitted |
| `-EvidencePlanPath` | `prepare` (required), `verify` (optional; must match the recorded path) | outside the worktree |
| `-OutputRoot` | `prepare`, `integrate start` | stands in for the plan path as `<OutputRoot>\<run-id>\evidence-plan.json`; outside the worktree |
| `-EvidenceBundlePath` | `verify` only | |
| `-ExecutionOwner` | `prepare`, `integrate start` (required); `verify` falls back to the recorded owner | |
| `-RunId` | `integrate elevated` (required), `integrate continue` (optional; must name the active run) | refused on any other command and on `integrate start` |
| `-Fetch` | `status` | ignored elsewhere |
| `-Apply` | `assign`, `sync`, `retire`, `park`, `recover` | refused elsewhere |

A missing or mismatched action, a second token on a single-token command, or a
parameter on a command that refuses it is `BLOCKED` / 2.

---

## 2. Preview and `-Apply`

`assign`, `sync`, `retire`, `park` and `recover` default to a **preview**: they print the exact
command list and one verdict per precondition (`PREVIEW OK` / `PREVIEW BLOCKED`), and mutate
nothing. `status`, `selfcheck` and `preflight` take no `-Apply`.

**`-Apply` re-proves every precondition itself.** The preview's verdict is never carried
over â€” a preview is a statement about the repository a moment ago. For `retire`,
`-Apply` *is* the operator's confirmation of intent.

The integration commands (`prepare`, `verify`, `abort`, `release`, `integrate â€¦`) take
no `-Apply`: a merge preview is the merge, and the phase model is their safety mechanism
instead.

Mutations before run acquisition: every `-Apply` fetch and the integration fetch run
before the run is acquired, `sync prepare` restores a parked worktree (switch, park record
removed) before it acquires, and the only other one on the integration path is the
return-branch fast-forward: when the return branch is stale, `prepare` / `integrate start`
fast-forward it (`merge --ff-only origin/master`, not pushed) and refuse with
`RETRY REQUIRED`.

---

## 3. Result contract

**Every terminal path** of every command that gets past PowerShell parameter binding ends
with four lines:

```text
RESULT=PASS|FAIL|BLOCKED|ERROR
EXIT_CODE=<n>
RUN_ID=<run:...>
RECEIPT_PATH=<path-or-empty>
```

| RESULT | EXIT_CODE | Meaning |
|---|---|---|
| `PASS` | **0** | The command did what it said. |
| `FAIL` | **1** | Reserved. This tool renders no verdict, so it never returns 1. |
| `BLOCKED` | **2** | A refusal â€” whichever guard produced it. |
| `ERROR` | **3** | The controller itself failed; the verdict is about the tool, not the repository. |

Console colour of the `RESULT=` line (operator glance only):

| RESULT | Colour |
|---|---|
| `PASS` | Green |
| `FAIL` | Red |
| `BLOCKED` | Red |
| `ERROR` | Yellow |

Colour is console state, never result bytes. Redirected or piped runs capture the same four lines they always did.

One code per verdict, the same mapping `tools\lane-exec.ps1` speaks. **A refusal is a
refusal whichever guard caught it** â€” a completed preview with a blocking verdict, a
failed precondition, a wrong phase, a malformed invocation and a merge conflict all read
`BLOCKED` / `2`. An unknown command or action, or an unknown parameter, fails in
PowerShell's own parameter binding before the script runs: no result block, and the exit
code is pwsh's.

**Read the block, not the shell.** `pwsh -Command "& script.ps1 â€¦"` collapses any
non-zero exit to `1`. The four lines survive that; the exit code does not.

`RUN_ID` names the **run** once one exists â€” the same id across every command of that
run â€” and otherwise a fresh invocation id, so a refusal is always correlatable. A missing
controller sibling file prints `RUN_ID=run:uninitialized` with `ERROR` / 3.

---

## 4. Phase model

One active run per repository, in the git common dir (`gepetto-run-state.json`), acquired
by exclusive create. Terminal runs are archived to `gepetto-run-archive/<run-id>.json`.

```text
IDLE â”€â”¬â”€ INTEGRATING â”€â”€ VERIFIED â”€â”€ RELEASED
      â”œâ”€ ASSIGNING â”€â”€â”€â”€ ASSIGN_LOCAL_CREATED_PENDING_PUSH â”€â”€â”€â”€ ASSIGNED
      â”œâ”€ SYNC_PREPARING â”€â”¬â”€ SYNC_PREPARED â”€ SYNC_COMMITTED_PENDING_PUSH â”€ SYNCED
      â”‚                  â””â”€ SYNC_CONFLICT â”€â”€ (resolved) â”€â”€ SYNC_PREPARED
      â”œâ”€ RETIRING â”€â”€â”€â”€â”€â”€ RETIRE_REMOTE_DELETED_PENDING_LOCAL_DELETE â”€â”€ RETIRED
      â””â”€ PARKING â”€â”€â”€â”€â”€â”€â”€ PARK_DETACHED_PENDING_CLOSE â”€â”€ PARKED
                  â””â”€â”€â”€â”€â”€ PARKED (idempotent re-park)

  INTEGRATING Â· VERIFIED Â· SYNC_PREPARING Â· SYNC_PREPARED Â· SYNC_CONFLICT Â· PARKING
       â””â”€â”€ abort â”€â”€> ABORTED â”€â”€> IDLE
  ASSIGNING, RETIRING (lease refused / nothing published) â”€â”€> ABORTED
```

A command invoked in an illegal phase is refused and **leaves the control state
untouched**. Terminal runs are archived out of the active slot, so the next run can
acquire while the closed one stays readable.

A paused `integrate start` returns `PASS` / 0 with `RECEIPT_PATH` naming the last standard
receipt (empty when the plan has no standard batch) and one `ELEVATED_BATCH=` line per
handed-off batch. Batch status values:
`PENDING`, `AWAITING_ELEVATED`, `PASS`, `RECEIVED`, `FAIL`.

### Pending states, and `SYNC_CONFLICT`

A pending state means a mutation has been performed that **may already have reached the
remote**. There is no pre-run state to return to, so there is no rollback â€” only a
verified continuation, or escalation.

| Phase | What happened | The only way out |
|---|---|---|
| `ASSIGN_LOCAL_CREATED_PENDING_PUSH` | Branch created locally, push unproven | `assign -NewBranch <name> -Apply` again |
| `SYNC_COMMITTED_PENDING_PUSH` | Sync committed, push unproven | `sync finalize -Apply` again |
| `RETIRE_REMOTE_DELETED_PENDING_LOCAL_DELETE` | Remote branch deleted, local `-d` outstanding | `retire -Branch <name> -Apply` again |
| `PARK_DETACHED_PENDING_CLOSE` | Worktree already detached at the recorded SHA, run not yet archived | `park -RepoRoot <target> -Apply` again |
| `SYNC_CONFLICT` | The merge left conflicts for a human | Resolve by hand, then `sync prepare -Apply` â€” or `abort` |

`abort` is refused from the pending states and says so. `SYNC_CONFLICT` is *not*
pending â€” nothing is published â€” so it can also be aborted. A run interrupted at
`RETIRING` is continued by `retire -Branch <name> -Apply` (or `recover resume`), which asks
the remote and either finishes the local half or closes `ABORTED`; a run interrupted at
`PARKING` is continued by `park -Apply`.

### Transitions between lanes

Every terminal state of one command is a valid start state for the next supported one,
without hand-run git. The link is the **return position** of a worktree: the branch it is
on, or â€” after `park` â€” the SHA it is parked at plus the branch it returns to, recorded in
`gepetto-park-record.json` in *that* worktree's git dir (outside the worktree; written by
`park` and by a re-parking `release`, removed when `assign` or `sync prepare` leaves the
parked position). A detached HEAD without a record, or not at the recorded SHA, is never
adopted. What moved since the park â€” the return branch locally, or its upstream on the
remote â€” is reported as `RETURN_STALE` with its recovery command and never repaired.
`-Branch` defaults to the checked-out branch, else the parked return branch, never the
literal `HEAD`.

| | From (terminal state) | Command | Ends in | Drill |
|---|---|---|---|---|
| A | `park` â€” parked primary | `integrate start` / `prepare` | the run records `return_position=parked`; `abort` goes back to the parked SHA, `release` re-parks at the merge commit | `test_t3_orchestration_drills::test_a_parked_primary_integrates_releases_and_retires_without_hand_run_git`, `::test_abort_from_a_parked_run_returns_to_the_parked_position`, `test_park_drills::test_a_parked_primary_is_integration_eligible` |
| B | `park` | `assign` | new lane branch; park record consumed, the run records the parked-from branch | `test_assign_sync_drills::test_assign_from_a_parked_worktree_consumes_the_park_record` |
| C | `park`, or any detached HEAD | `sync prepare` | parked + record's branch: restored (`switch`) and synced; otherwise refused with one reason (`SYNC_REASON`, below) | `test_assign_sync_drills::test_a_parked_worktree_is_restored_and_synced_without_hand_run_git`, `::test_a_refused_sync_names_one_distinct_reason`, `::test_a_return_branch_that_moved_on_the_remote_is_reported_not_repaired` |
| D | `park`, then `origin/master` advances | `retire` | retired: containment **and** `branch -d` measure one basis, `origin/master` (`branch --set-upstream-to=origin/master` before `-d`); not contained â†’ refused, never `-D` | `test_park_drills::test_park_then_master_advances_then_retire_needs_no_hand_run_git`, `test_retire_recover_drills::test_a_stale_head_no_longer_refuses_a_proven_retirement` |
| E | `release` | `integrate` / `retire` | `master` is never left checked out, so the next preflight is free and the integrated lane retires from the re-parked worktree | `test_t3_orchestration_drills::test_a_parked_primary_integrates_releases_and_retires_without_hand_run_git` |
| F | `release` onto a return branch that is not the target | â€” | back on that branch; `RETURN_SYNC: REQUIRED` and the `sync prepare` command when it lacks the new master (`RETURN_SYNC: NOT_REQUIRED` otherwise) â€” reported, not repaired | `test_t3_orchestration_drills::test_release_returns_to_a_foreign_return_branch_and_reports_it_stale` |
| G | `park` from a detached HEAD | `abort` (from `PARKING`) | closed where it stood; no branch reoccupied, no record written | `test_park_drills::test_park_from_detached_then_abort_closes_where_it_stood`, `::test_abort_from_parking_closes_without_moving_head` |

Every row above ends in a phase of the diagram, and every pending state keeps its only
way out.

**`SYNC_REASON`.** Refusals: `DETACHED`, `DIRTY`, `BEHIND_UPSTREAM`, `NOT_CHECKED_OUT`,
`RETURN_STALE`, `MASTER`, `NO_BRANCH`, `NO_UPSTREAM`, `FOREIGN_UPSTREAM`, `UNMEASURABLE`,
`DIVERGED_FROM_UPSTREAM`, `UNPUSHED`, `NO_BASE`; non-refusals: `SYNC_REQUIRED`,
`SYNC_NOT_REQUIRED`. A classification left `UNDERIVABLE` has always recorded a refusal
first.

---

## 5. Freshness

Remote-relative verdicts (`SYNC_REQUIRED`, `RETIREMENT_ELIGIBLE`, `UPSTREAM_STATE`,
`CONTAINS_ORIGIN_MASTER`, `EXCLUSIVE_COMMITS`, `DEP_SURFACE`) are only as good as the last
fetch.

- `FETCH_EVIDENCE` reports `FETCH_HEAD`'s stamp and age; `REMOTE_BASIS` is `PROVEN` or
  `UNPROVEN`.
- With no fetch evidence, every remote-relative verdict is printed
  **`(UNVERIFIED_FRESHNESS)`**. The verdict is still computed; it is simply not trusted.
- In an `assign` / `sync` / `retire` / `park` preview every remote-relative verdict is
  printed `(UNVERIFIED_FRESHNESS)` even with a `FETCH_HEAD`; only the fetch the `-Apply`
  performs clears it.
- `status -Fetch` performs exactly one mutation, `fetch --prune <remote>`, and stamps it.
- **`-Fetch` is refused while a run is non-IDLE** and the refusal is the answer
  (`BLOCKED`/2): a fetch would move `origin/master` under proofs the run already
  recorded. The run-bound state is shown instead.
- `park -Apply` also fetches, so **a non-IDLE run blocks park** before that fetch â€” except
  park's own `PARKING` / `PARK_DETACHED_PENDING_CLOSE` runs, which `park -Apply`
  continues. Policy refusals before the fetch (unregistered worktree, dirty porcelain, an
  in-progress MERGE, REBASE, CHERRY_PICK, REVERT or BISECT, non-IDLE) are `BLOCKED` and
  mutate nothing; the policy re-check after the fetch is `BLOCKED` with the run already
  held at `PARKING` and the fetch done, so `abort` closes it. Fetch/resolve/checkout
  operational failure is `ERROR`.

Freshness is never implied. A fetch that ran is evidence; elapsed time is not.

---

## 6. Recovery

`recover` re-owns a run and **routes**; it never performs the routed operation. The
continuation is printed and run separately, so it keeps its own full guard pass.

**When to reach for it:** the run's owning process is gone (crash, closed window,
reboot) and a command refuses because a run is already active.

| Entry point | What it proves before acting |
|---|---|
| `recover lock -Apply` | Owner triple (pid + host + process start time) proven gone **and** live git matches the recorded merge/index class. |
| `recover resume -Apply` | The above, plus the run's own state-hash binding still holds. Prints the continuation. |
| `recover abort -Apply` | The above, and the run has published nothing (Â§4) â€” refused once the integration target contains the verified candidate (Â§7). Then the `abort` contract. |

Elapsed time is **never** evidence. An owner that cannot be proven gone is a refusal,
not a default â€” and so is an owner that is still running.

Run `recover lock` with no `-Apply` first: it prints the owner verdict, the live git
residue, and which recoveries this phase actually has.

A legacy flat lock file (`gepetto-integration.lock`) has no immutable executable
binding. `recover lock`, in preview and Apply, refuses `LEGACY_UNBOUND_RUN` and
leaves its exact bytes untouched, including a legacy VERIFIED lock. No current
activation is assigned and no legacy evidence is converted. Other recovery
actions remain blocked; already-bound recovery routes are unchanged.

**Manual break-glass (PL only):** inspect the legacy file and Git residue, then
resolve the old operation with its original tools/evidence or establish a clean
IDLE candidate. Only an explicit PL decision may manually archive the old file
after that resolution. Never synthesize its binding or reuse its VERIFIED proof;
start a fresh bound run. This command provides no automated bypass. Cutover is
performed with no active run.

---

## 7. `abort`

`abort` is not journal deletion. For integrate/sync it runs `git merge --abort` (tolerated
when no merge is open), switches to the **recorded** return branch, then **proves** the
tip equals the recorded pre-run SHA and the worktree is clean. Only then is the run
closed and archived. An integrate run opened from a parked worktree returns to the
**parked SHA**, detached, and proves that instead.

**After the merge commit, `abort` and `recover abort -Apply` are refused.** A `VERIFIED`
integrate run whose integration target already contains the verified candidate (the
target tip the run merged) has published: both check the local `master` and, as last
fetched, `origin/master` (read-only, no fetch); `recover abort` checks before it
re-owns the run. If either ref contains it, the command returns `BLOCKED` / 2 with no
Git mutation, no worktree change and the control state byte-for-byte unchanged, names
the ref, and names `release` as the next step. Before the merge commit both behave as
described above.

Park abort is the exception: it is valid only from `PARKING`, before the detach, and it
closes the run **without** switching back onto the vacated branch. After detach,
`PARK_DETACHED_PENDING_CLOSE` is pending â€” `abort` is refused; `park -Apply` on the same
`-RepoRoot` proves clean detached HEAD at the recorded SHA and closes.

Any failure of that proof leaves the control state in place and returns `BLOCKED` â€” the
state a recovery needs to still be able to read.

---

## 8. Documented boundaries

Real limits, so nobody discovers them at 2 a.m.

- **A run whose owner dies after the merge commit cannot be recovered by the controller.**
  `verify` records the index class `MERGING`; after the operator's `git commit --no-edit`
  the live class is `CLEAN`, so `recover lock`, `recover resume` and `recover abort` all
  refuse ("Resolve by hand") and the run cannot be re-owned. `release` itself checks no
  owner and can still close the run while its own bindings hold (phase `VERIFIED`, merge
  commit on the tested master carrying the verified target tip, candidate fingerprint);
  when they do not, the controller has no automatic continuation and requires manual PL resolution.
- **`park` detaches; it does not delete.** `-RepoRoot` must be a registered non-bare
  worktree. The target is `<Remote>/<MasterRef>` (default `origin/master`); park takes no
  target or worktree parameter of its own and has no `-ForceActive`. Re-parking a
  worktree already detached at the freshly fetched target is idempotent `PASS` and keeps
  the recorded return branch. A parked primary is integration-eligible (Â§4, A); a
  detached HEAD the tool did not park is not, and `park -Apply` is the fix. `retire`
  stays occupancy-detection-only and never auto-parks.
- **A WO that changes T3 planning runs `-m process` in its inner loop.** The drills that
  exercise the orchestration this controller drives â€”
  `Gepetto/E3/tests/test_t3_orchestration_drills.py`, the `integrate start | elevated |
  continue` paths of Â§9 â€” are `process`-marked, and neither a module-scoped T0 loop nor
  a development Full-pytest batch (which runs `-m "not live and not process"`) reaches
  them; they run on their own standard batch only when their Family is triggered (its
  own triggers, or the D26 sweep any planner/execution/integration/contracts edit
  forces), so without the inner loop the first thing that executes them is the
  acceptance gate. Left there, a T3 planning defect surfaces late, and during an
  integration run recovery costs a controller abort.
- **`retire` is grammar-only.** It refuses any branch that does not match
  `Lane<n>_<Feature|Maintenance>_BL<number>_<Name>` (`[A-Za-z0-9_]` only), a branch checked
  out in any worktree, a missing local branch, or a branch with no remote tip. A
  non-grammar branch is **explicit PL manual work** â€” the tool will not delete it, by
  design.
- **Development-gate elevated batches still carry their values.** `tools\lane-exec.ps1`
  needs `-LaneRoot -Gate -Lane -CanonicalPython -EvidencePlanPath -BatchId
  -AttestationOutput -ExecutionOwner`, and `-NonPrimary` for a non-primary lane. The
  elevated handoff removes transported values from the **T3 integrate** path only,
  because it is bound to a run's control state and a development gate has no run.
- **The wrapper owns the basetemp, and the map is separated per gate, lane and
  privilege** (`tools\lane-exec.ps1`):

  | gate | basetemp |
  |---|---|
  | `T0` | `<TempRoot>\pytest-scoped-lane-<Lane>` |
  | `T1` | `<TempRoot>\pytest-exec-t1-lane-<Lane>` |
  | `T2` | `<TempRoot>\pytest-exec-t2-lane-<Lane>` |
  | `NoTest` | none; `PYTEST_ADDOPTS` untouched |

  An **elevated** caller gets the same name with `-elevated` appended. T1 and T2 have
  separate leaves because the wrapper *deletes* the leaf before the run: a shared name
  would let a T1 child delete the tmp tree of a suite running under T2.
  `<TempRoot>` is the one DevInfra temp root (BL-203): `-BasetempRoot` when given, else
  `GEPETTO_DEVINFRA_TEMP_ROOT`, else the system temp directory. A configured value that is
  empty, relative, not an existing directory, or inside a Git checkout or the DevInfra tool
  root is refused with one `TEMP_ROOT_REFUSED` line before anything is written or deleted;
  the variable is checked even beside `-BasetempRoot`, junctions are followed, and the
  root itself is never a basetemp and never removed. Details:
  `docs/quality/FACT_SHEET.md`, *The one temp root*.
- **T0 gets `-n auto` when the command targets a whole tree.** A serial T0 over a whole
  tree measures several times the gate's parallel wall, and no receipt records a T0.
  T0 is caller-selected, so its policy is a heuristic over `-Command` and the wrapper
  **says which way it went** on a line of its own:

  | `-Command` targets | `-n auto`? |
  |---|---|
  | a directory (`â€¦ pytest Gepetto\M2 -q`) | **yes** |
  | more than one path | **yes** |
  | no path at all (`â€¦ pytest -q`) â€” pytest collects the whole rootdir | **yes** |
  | a single file | no |
  | a single node id (`file.py::TestX::test_y`) | no |
  | an explicit `-n` / `--numprocesses` / `--dist` / `-p no:xdist` | no â€” the caller has decided |
  | not a pytest command | no |

  **`-Command` is never rewritten.** The wrapper already owns `PYTEST_ADDOPTS` for T0
  (that is where the basetemp goes), so this adds one token to a variable the script
  already writes. A path is resolved against the lane root when it exists on disk and
  read lexically when it does not, so one command decides the same way in a full lane
  and in a disposable one. T1/T2 are untouched: they forbid `-Command` outright, so
  their xdist policy still has exactly one authority.
- **The gate total is printed above the result block, never inside it.**
  `[*] Gate total: <n> s` is the wrapper's own wall clock â€” it also covers provenance,
  shell resolution and basetemp removal, which no batch owns, so it is deliberately not
  any batch's time. It is uncoloured and wrapped in `try`, because the exit path it
  lives on is reachable from the very first argument refusal: a gate total that cannot
  be taken is simply not taken, and the four block lines are unaffected. For a
  plan-bound run it is also persisted against the `RUN_ID`; for T0/NoTest it is printed
  only.
- **`PYTEST_XDIST_AUTO_NUM_WORKERS` is not guarded by the wrapper.** The wrapper refuses
  an inherited `PYTEST_ADDOPTS`, but nothing refuses this variable, and it overrides
  `-n auto` outright. Provider children are protected only **incidentally**, by the
  `PYTEST_XDIST_` prefix sweep in `member_coverage.provider_environment`, whose stated
  purpose is a different one (never inheriting an outer worker id). A T0 `-Command`
  child is not protected at all. Clear it if a run's worker count ever looks wrong.
- **`release` leaves master itself.** A parked run, or one whose return branch is the
  integrated target, is re-parked detached at the merge commit; any other run returns
  to its recorded return branch. The switch precedes the close, so a refused switch
  leaves the run `VERIFIED` and `release` can simply run again.
- **Every external call is bounded** (`$DRIVER_TIMEOUTS`, `dev-lanes.core.ps1`): local
  git 120 s, network git (`fetch`, `push`, `ls-remote`, `pull`) 300 s, python children 600 s,
  one T3 batch 5400 s (its provider bound of 3600 s fires inside the child first).
  Expiry kills the whole process tree and prints `TIMEOUT:` naming the phase the run is
  still in, with `status` / `recover resume` as the way on. The timeout path writes no
  control state; the step that made the call then fails exactly as for a non-zero exit
  (exit 124), under that step's own contract: a T3 batch is recorded `FAIL` and the run
  stays `INTEGRATING`; a failed push leaves its pending state (Â§4); a failed park fetch
  leaves `PARKING`; only steps that close on failure (e.g. `assign`'s `switch -c`, the
  retire lease) close the run `ABORTED`.
- **`selfcheck` is a cross-check, not an authority.** It compares the production status
  derivation with an independent plain-Git derivation and stops at technical Git/controller
  facts. It does not fetch, does not mutate, and does not infer or assert PM assignment,
  BL ownership, Maintenance authorization, or operating-mode policy. A named disagreement
  is `BLOCKED` / 2, never `FAIL`. Output fields: `MODE`, `FETCH`, `WORKTREES`, `FACTS`,
  `DISAGREED`, `VERDICT` (`AGREE` / `DISAGREEMENT`), `FACT`, `PRODUCTION`, `ORACLE`,
  `FURTHER_DISAGREEMENTS`. `GEPETTO_DEV_LANES_SELFCHECK_INJECT` is a drill-only injection
  variable.
- **The dependency guard follows each world's declared `maintenance_required`.**
  `preflight`/`prepare` refuse `UNDECLARED_DEPENDENCY_MAINTENANCE` when a
  non-`Maintenance` branch touches a contract file of a world that requires it: root
  `pyproject.toml`, `uv.lock` and `.python-version`, and the same three under
  `Gepetto/EC/device_agents/`; an `UNKNOWN` dependency surface (could not be determined)
  refuses too. The Assessment world (`Gepetto/E3/assessment/`) declares
  `maintenance_required=False` (`dep_surface.DEPENDENCY_WORLDS`, restated independently
  in the `selfcheck` oracle). Its contract files still show as touched (`~`) but never
  refuse, so an Assessment-only dependency change is an ordinary BL. What keeps a
  shared-package move MX is the lock-parity tripwire
  (`test_dep_surface.py::TestWorldLockParity`): a shared package moved in either lock
  alone is red until both worlds agree.
  Rust provisioning also requires the exact `Maintenance` branch type token:
  any file named `rust-toolchain.toml` in any directory (including the root),
  every descendant of `tools/rust/seed/`, `tools/rust/tool-pins.toml` and
  `tools/Invoke-RustProvision.ps1`. The selfcheck oracle declares these rules
  independently. Observer `Cargo.toml`, `Cargo.lock` and Rust sources outside
  the seed tree stay CLEAN unless another guarded rule matches. Similar names
  do not match. Hits retain diff order; a path matching two rules is listed once.
  This is a branch-authority guard, not a Cargo provider or bounded Rust impact
  declaration; Rust paths retain GLOBAL planning.
- **The controller never commits or pushes on the integration path.** The merge commit,
  the master push and `release` stay human â€” that is the accountability point.

---

## 9. Candidate-bound integration, end to end

Operators invoke the **product launcher** `<LaneRoot>\tools\dev-lanes.ps1`; it verifies and delegates to the activated (or run-bound) DevInfra export. Never run the controller from the mutable `<DevInfraRoot>` checkout for product integration.

The order matters: **after `integrate start` no file may change, of any kind.** The
candidate is a fingerprint of the staged tree, and every receipt is bound to it.

**1 â€” commit and push the last change**

```powershell
cd <LaneRoot>
git add -A
git commit -m "<type>(<scope>): <subject>"
git push
```

**2 â€” confirm `status` projection: clean, level, idle**

```powershell
cd <LaneRoot>
& <LaneRoot>\tools\dev-lanes.ps1 status -RepoRoot <LaneRoot> -CanonicalPython <LaneRoot>\.venv\Scripts\python.exe
```

On the lane branch's block: `WORKTREE_STATE: CLEAN`, `UPSTREAM_STATE: LEVEL` (with
`(UNVERIFIED_FRESHNESS)` until a fetch), `PHASE: IDLE`. A parked primary's block shows only
`BRANCH: DETACHED`, `HEAD_SHA` and `NOTE`; read the lane branch's own block. `status`
derives WORKTREE_STATE; there is no separate `git status --porcelain` Golden-Path step.
`integrate start` independently re-proves a clean worktree in binding preflight.

Provenance, the candidate fingerprint and the T3 CLI are launched through
`Invoke-CanonicalPython`, which prepends the lane root on the child's PYTHONPATH and
restores caller cwd/environment afterwards. The DevInfra root follows the product root;
`dep_surface` uses the same bounded canonical child convention. No manual `$env:PYTHONPATH` bootstrap.

**3 â€” start the run**

```powershell
cd <LaneRoot>
& <LaneRoot>\tools\dev-lanes.ps1 integrate start -RepoRoot <LaneRoot> -CanonicalPython <LaneRoot>\.venv\Scripts\python.exe `
    -Branch <lane branch> `
    -OutputRoot <TempRoot>\gepetto-integrate `
    -ExecutionOwner "PL/Operator"
```

From a STANDARD shell. It prepares, then runs every STANDARD batch. If the plan has no
other batch it goes straight to `phase: VERIFIED` â€” skip to step 6.

**4 â€” the elevated handoff, if the run pauses**

It stops at `phase: INTEGRATING (paused â€¦)` and prints one line starting
`ELEVATED_COMMAND=`. Open an **elevated** PowerShell and paste everything after the `=`,
verbatim. Its only value is the run id; the resolved arguments printed beneath it are
display-only.

```powershell
& <LaneRoot>\tools\dev-lanes.ps1 integrate elevated -RepoRoot '<LaneRoot>' -RunId run:<id> -CanonicalPython <LaneRoot>\.venv\Scripts\python.exe
```

Read the verdict from `RESULT=` / `EXIT_CODE=`, not from the shell (Â§3). `integrate elevated`
refuses without `-RunId`, with a wrong one, with no active run, or with no elevated batch
awaiting a receipt.

**5 â€” finish, back in the standard shell**

```powershell
cd <LaneRoot>
& <LaneRoot>\tools\dev-lanes.ps1 integrate continue -RepoRoot <LaneRoot> -CanonicalPython <LaneRoot>\.venv\Scripts\python.exe
```

**6 â€” `phase: VERIFIED`, then the human tail**

```powershell
cd <LaneRoot>
git commit --no-edit
git push origin master
git tag -a <tag> -m "<message>"
git push origin <tag>
& <LaneRoot>\tools\dev-lanes.ps1 release -RepoRoot <LaneRoot> -CanonicalPython <LaneRoot>\.venv\Scripts\python.exe
```

Tag **before** `release`: until then `HEAD` is the merge commit on `master`. `release`
moves `HEAD` itself and prints `RETURN_POSITION:` â€” re-parked detached at the merge commit
(a parked run, or one whose return branch is the integrated target), otherwise on the
recorded return branch (`dev-lanes.integrate.ps1`, `release`; Â§8). There is no `git switch`
step after it; one would undo a re-park. `release` reads the branch from the run, not from
`-Branch`.

`release` refuses unless `HEAD` is a merge commit whose parents are the master this run
tested and the target tip it merged, and unless the tree still matches the verified
candidate fingerprint.

**Batch order and evidence files.** The controller runs every STANDARD batch first, one
after another; only then does it collect the batches still without a receipt and pause
with `ELEVATED_COMMAND=`. `integrate elevated` runs those serially. Elevated and standard
batches are **not** run in parallel, and the driver does not support starting the
elevated shell early. Payload files under the run's output root: `evidence-plan.json`,
`receipt-<batch>.json`, `evidence-bundle.json`. Each T3 batch writes its receipt,
`<receipt>.output.txt` and the `<receipt>.timing.json` sidecar
(`Gepetto/E3/quality/integration.py`); the run's total is accumulated into the timing
store (`integration.py::close_run`). **T3 writes no closure report**: the
`<receipt>.closure.json` and the printed closure table come from `tools\lane-exec.ps1` at
the close of a development gate (`gate_timing --close --sidecar`) only.

**If anything goes wrong before the merge commit:** `abort` (Â§7). After it the run is
still `VERIFIED` and its only continuation is `release`. Once local `master` or
`origin/master` contains the verified candidate, the controller refuses `abort` and
`recover abort -Apply` (`BLOCKED`, nothing touched, `release` named; Â§7). Never roll a published mutation back
by hand.

## PL revision activation interface

Canonical export/activation contract and procedure: `../FACT_SHEET.md`, "Verified revision exports and PL activation". Entry file: `tools/devinfra-revision.ps1`. Required parameters: `RepoRoot` and `CanonicalPython`; `Action` is `Activate`, `Status` or PL-only `Cleanup`. Activation additionally requires `Revision` (full tested SHA) and the `PL` switch, with explicit `SourceRoot` for bootstrap and `BinarySource` only for provisioning verified payloads. Status is read-only and requires no PL switch.

The product common local config exclusively owns gepetto.devinfraRoot (source Git repository) and gepetto.devinfraRevision (PL-selected tested commit). Export: `<common>/gepetto-devinfra/<sha>/`; binaries: `<common>/gepetto-devinfra/bin-store/<manifest-asset-sha256>/`, with original bundle layout and every member hash verified. No DevInfra venv is copied. Failed verification leaves config unchanged; config.lock plus a byte-snapshot comparison and one atomic replacement publish both keys together. Acquisition stores a verified devinfra binding in common state schema 1. Later steps reverify and execute the bound export regardless of activation. EvidencePlan v3/ExecutionReceipt v2 bind the same revision/content identity; old versions refuse. Already-bound recovery routes and archive atomicity remain unchanged; legacy unbound conversion refuses LEGACY_UNBOUND_RUN. The pre-push seam selects this bound export; product launchers now use the same verified dispatch contract. Cleanup refuses activated exports, any active slot and any non-terminal, unknown or unreadable archive record. Terminal archives (RELEASED, RETIRED, ABORTED, PARKED, ASSIGNED, SYNCED) are ignored even without bindings; bindings are never fabricated. Canonical details and commands are in the root FACT_SHEET.

## Product launchers and immutable binding

Product `tools/dev-lanes.ps1` and `tools/lane-exec.ps1` are thin PowerShell 7 verification/delegation entrypoints, not copies of the controller or Test Center engine. They use a verified export bound to an active/recoverable run or otherwise the PL-activated export. Invalid/missing binding refuses without a mutable-source fallback. An explicit `-CanonicalPython` wins; omitted defaults to `<RepoRoot>/.venv/Scripts/python.exe` (lane-exec: `<LaneRoot>`). Explicit invalid/empty values refuse. Existing parameters, result codes and run identities are forwarded.

Binding probes strip inherited `GIT_*` environment variables **in their children** so foreign Git context cannot redirect discovery; the caller environment stays unchanged. Source HEAD never activates automatically. The root DevInfra `FACT_SHEET.md` owns export integrity, PL activation and cleanup.

## Repository-world execution boundary

Catalog v2 binds each logical Family to a declared repository world and physical selector; absent/unknown bindings refuse. Candidate-facing DevInfra oracles execute from the verified selected export against an explicit product root/interpreter; their node IDs carry `devinfra/` qualification and may not be replaced by product Full pytest. Pure DevInfra self-tests remain direct Lane-9 evidence. Current mapping and details: `docs/quality/REPOSITORY_WORLDS.md` and `docs/quality/FACT_SHEET.md`, not old WO acceptance records.

## Development oracle binding source

| Execution | Verified selection |
|---|---|
| T0 / T1 / T2, no common-dir controller run | PL-activated revision and verified export. Development plans do not acquire or invent controller run state. |
| Any gate with active/recoverable controller state; T3 / recovery | Immutable run-bound revision and verified export; later activation cannot redirect it. |
| Missing/invalid activation, state, export or origin | Refuse; no source-checkout fallback. |

Tool-oracle pytest guards use `revisions.selected_binding(product_root)` at both
configuration and fixture initialization. They retain explicit candidate/interpreter,
verified export origin and binary-store checks. They do not receive a plan path or
perform a second plan check. The parent `execution.execute_plan_batch` checks executed
revision/export identity against EvidencePlan v3 before provider work; receipt v2
creation rechecks it, and satisfaction requires receipt/plan identity equality.
A plan from A executed under activated B refuses `EXECUTED_EXPORT_MISMATCH`.

Repository-world coverage uses the same catalog declaration that built the invocation:
Tool nodes require their `devinfra/` identity and every projected selector needs a
non-skipped report. Missing, skipped-only or wrong-world reports refuse. The checker
receives the existing catalog argument; schemas, selection and routing are unchanged.
Synthetic proof: `tests/test_oracle_binding.py` executes a real T1 Tool-world oracle
without controller state, validates its traced receipt, and covers bound A after B,
export tamper/missing, stale plan and coverage refusals. Disposable test catalogs and
Git/config changes exist only in test-owned repositories; no productive catalog switch.
