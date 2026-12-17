# Internal sibling of tools/dev-lanes.ps1. Dot-sourced into the facade
# script scope so $script:* is shared. Not a public entry point.

function Get-PlanBatchRecord($plan) {
    <# What the run needs to remember about the plan it locked: enough to name a
       batch later without re-reading a file the operator may have moved, and
       enough for `status` to say where each one stands. The status starts PENDING
       for every batch including the elevated ones - `AWAITING_ELEVATED` is a
       statement about a handoff that has actually been printed, and a run that
       never reached the handoff must not claim it did. #>
    $records = @()
    if ($null -eq $plan.PSObject.Properties['batches']) { return , $records }
    foreach ($batch in $plan.batches) {
        $privilege = ''
        if ($null -ne $batch.PSObject.Properties['required_context']) {
            $privilege = [string]$batch.required_context.privilege
        }
        $records += [pscustomobject]@{
            id        = [string]$batch.id
            provider  = [string]$batch.provider
            privilege = $privilege
            status    = $BATCH_PENDING
            receipt   = ''
        }
    }
    return , $records
}

function Get-BatchField($batch, [string]$name) {
    if ($null -eq $batch) { return '' }
    if ($null -eq $batch.PSObject.Properties[$name]) { return '' }
    return [string]$batch.$name
}

function Set-BatchField($batch, [string]$name, [string]$value) {
    if ($null -eq $batch.PSObject.Properties[$name]) {
        Add-Member -InputObject $batch -NotePropertyName $name -NotePropertyValue $value
    } else {
        $batch.$name = $value
    }
}

function Invoke-T3Plan($state) {
    $payload = Get-StatePayload $state
    <# D8: the controller speaks last and owns the block, so the child is handed
       this run's id and stays quiet - two blocks read as two runs. #>
    $run = Invoke-CanonicalPython @(
        '-c', $INTEGRATION_ENTRY, '--run-id', $state.run_id, 'plan',
        '--repo-root', $script:Root,
        '--candidate', $payload.candidate,
        '--execution-owner', $ExecutionOwner,
        '--policy', $PRODUCTION_T3_POLICY,
        '--master-ref', $MasterRef,
        '--output', $script:PlanPath
    )
    if ($run.Code -eq -1) {
        Write-Host '        T3 plan NOT created' -ForegroundColor Cyan
        return $false
    }
    if ($run.Code -ne 0) {
        Write-Host ("  [BLOCK] " + ("candidate-bound T3 plan creation failed (exit $($run.Code))")) -ForegroundColor Red
        return $false
    }
    <# Two failures with nothing in common, so two boundaries. Reading the plan
       is a statement about the file the child just wrote; recording the run is a
       statement about this repository's control state. They were one try block,
       and a control-state rewrite that failed was therefore reported as a plan
       that could not be read - a diagnosis pointing at the wrong file, the wrong
       process and the wrong remedy. #>
    try {
        $plan = Get-Content -LiteralPath $script:PlanPath -Raw | ConvertFrom-Json
        $payload.plan = [pscustomobject]@{
            path           = $script:PlanPath
            plan_digest    = $plan.plan_digest
            catalog_digest = $plan.catalog_digest
        }
        $payload.policy = $PRODUCTION_T3_POLICY
        $payload.batches = (Get-PlanBatchRecord $plan)
    } catch {
        Write-Host ("  [BLOCK] " + ("created T3 plan is unreadable: $($_.Exception.Message)")) -ForegroundColor Red
        return $false
    }
    try {
        Write-ControlState $state
    } catch {
        Write-Host ("  [BLOCK] " + ("T3 plan created but the run could not record it: $($_.Exception.Message)")) -ForegroundColor Red
        Write-Host "        The plan itself is intact at $script:PlanPath." -ForegroundColor Cyan
        return $false
    }
    Write-Host ("  [OK] " + ("fresh T3 plan $($payload.plan.plan_digest.Substring(0,19))")) -ForegroundColor Green
    return $true
}

function Invoke-T3Validation($state, [string]$candidate, [string]$owner) {
    $payload = Get-StatePayload $state
    if (-not (Test-Path -LiteralPath $script:PlanPath -PathType Leaf)) {
        Write-Host ("  [BLOCK] " + ("T3 EvidencePlan not found: $script:PlanPath")) -ForegroundColor Red
        return $false
    }
    if (-not (Test-Path -LiteralPath $script:BundlePath -PathType Leaf)) {
        Write-Host ("  [BLOCK] " + ("T3 evidence bundle not found: $script:BundlePath")) -ForegroundColor Red
        return $false
    }
    try {
        $plan = Get-Content -LiteralPath $script:PlanPath -Raw | ConvertFrom-Json
    } catch {
        Write-Host ("  [BLOCK] " + ("T3 EvidencePlan is unreadable: $($_.Exception.Message)")) -ForegroundColor Red
        return $false
    }
    if ($plan.plan_digest -ne $payload.plan.plan_digest) {
        Write-Host ("  [BLOCK] " + ('T3 EvidencePlan does not match the plan recorded at prepare')) -ForegroundColor Red
        return $false
    }
    if ($plan.catalog_digest -ne $payload.plan.catalog_digest) {
        Write-Host ("  [BLOCK] " + ('T3 EvidencePlan catalog does not match the catalog recorded at prepare')) -ForegroundColor Red
        return $false
    }
    $run = Invoke-CanonicalPython @(
        '-c', $INTEGRATION_ENTRY, '--run-id', $state.run_id, 'validate',
        '--repo-root', $script:Root,
        '--candidate', $candidate,
        '--execution-owner', $owner,
        '--policy', $payload.policy,
        '--plan', $script:PlanPath,
        '--bundle', $script:BundlePath
    )
    if ($run.Code -eq -1) {
        Write-Host '        T3 bundle NOT validated' -ForegroundColor Cyan
        return $false
    }
    if ($run.Code -ne 0) {
        Write-Host ("  [BLOCK] " + ("candidate-bound T3 bundle validation failed (exit $($run.Code))")) -ForegroundColor Red
        return $false
    }
    Write-Host ("  [OK] " + ('candidate-bound T3 evidence bundle PASS')) -ForegroundColor Green
    return $true
}

function Test-ReturnPositionHeld([string]$returnBranch, [string]$parkedSha) {
    if ($parkedSha) {
        return ((-not (Get-CheckedOutBranch)) -and (Get-RefSha 'HEAD') -ceq $parkedSha)
    }
    return ([bool]$returnBranch -and (Get-CheckedOutBranch) -ceq $returnBranch)
}

function Test-T3GateEnvironment([string]$Label) {
    <# BL-206 AP-A3. `prepare` and `integrate start` admit the caller's
       environment before they change anything - before the controller's first
       Git call, the fetch, the sweep of earlier runs' diagnostics and the
       acquisition; the facade asks, before Get-ControlStatePath. The rule is the
       engine's own (os_devinfra.quality.gate_environment), asked once in a child
       that inherits this environment unchanged; the T3 `plan` child admits again
       later, as before. abort, release and recover never ask: an exit must not
       be blocked by the environment that made the run worth leaving. #>
    $run = Invoke-CanonicalPython @(
        '-m', 'os_devinfra.quality.gate_environment', '--entry', "T3 $Label"
    ) -Quiet
    if ($run.Code -eq 0) { return $true }
    foreach ($line in @($run.Lines)) {
        if (([string]$line).Trim()) { Write-Host ("  [BLOCK] " + ([string]$line).Trim()) -ForegroundColor Red }
    }
    if ($run.Code -ne 2) {
        Write-Host ("  [BLOCK] " + ("gate environment admission did not answer (exit $($run.Code))")) -ForegroundColor Red
    }
    Write-Host '        Nothing was fetched, acquired or removed.' -ForegroundColor Cyan
    return $false
}

function Write-T3CleanupLines($lines) {
    foreach ($line in @($lines)) {
        $text = ([string]$line).Trim()
        if (-not $text) { continue }
        if ($text.StartsWith('T3_CLEANUP_RESIDUE=') -or $text.StartsWith('T3_CLEANUP=INCOMPLETE') -or
            $text.StartsWith('T3_CLEANUP_ERROR=')) {
            Write-Host $text -ForegroundColor Yellow
        } else {
            Write-Host $text
        }
    }
}

function Invoke-T3Cleanup($state) {
    <# BL-206 AP-A3. AFTER the run's lifecycle records are written (archive, and
       the park record of a re-parking release). What the run can own was
       registered by its producers before they produced anything
       (os_devinfra.quality.t3_cleanup), so nothing has to be recorded here. The
       child proves the run terminal from its archive before it deletes anything;
       RELEASED removes all the run owns; ABORTED removes nothing here, and the
       next T3's sweep (Invoke-T3PendingCleanup) removes all of it. It
       never changes the run: a failure is T3_CLEANUP=INCOMPLETE with its residue. #>
    if ([string]$state.operation_kind -cne $KIND_INTEGRATE) { return }
    $run = Invoke-CanonicalPython @('-m', 'os_devinfra.quality.t3_cleanup', 'run',
        '--repo-root', $script:Root, '--run-id', [string]$state.run_id) -Quiet
    Write-T3CleanupLines $run.Lines
    if ($run.Code -ne 0) {
        Write-Warn "T3 cleanup of run $($state.run_id) is not complete (exit $($run.Code)); the run stays $($state.phase)"
    }
}

function Invoke-T3PendingCleanup {
    <# BL-206 AP-A3. The next T3, after it holds the control state: every
       registered earlier run that its archive proves terminal is swept, its
       diagnostics included. Never blocks the new run. #>
    $run = Invoke-CanonicalPython @('-m', 'os_devinfra.quality.t3_cleanup', 'run',
        '--repo-root', $script:Root, '--pending') -Quiet
    Write-T3CleanupLines $run.Lines
    if ($run.Code -ne 0) {
        Write-Warn "earlier T3 runs left residue (exit $($run.Code)); this run continues"
    }
}

function Invoke-IntegrateAbort($state) {
    <# The D16 abort contract for an integrate run, then its cleanup once the run
       is archived. Other kinds call Invoke-AbortContract directly; it carries no
       cleanup of its own. #>
    if (-not (Invoke-AbortContract $state)) { return $false }
    Invoke-T3Cleanup $state
    return $true
}

function Cmd-Prepare {
    <# -Orchestrated is `integrate start` standing here: the ladder is identical
       (D4 gives the integration commands no dry-run layer and no second dialect),
       and the switch changes only what the run RECORDS about itself and who
       prints the next step. A separate copy of this ladder would be the second
       set of guards D2 rejected. #>
    param([string]$branch, [switch]$Orchestrated)
    $label = 'prepare'
    if ($Orchestrated) { $label = 'integrate start' }
    Assert-NoLegacyLock
    $state = Read-ControlState
    Assert-Phase $state @($PHASE_IDLE) | Out-Null

    if (-not $ExecutionOwner) {
        Write-Host ("  [BLOCK] " + ("$label requires -EvidencePlanPath and -ExecutionOwner")) -ForegroundColor Red
        return $EXIT_ILLEGAL
    }
    $script:PlanPath = Resolve-PlanPath
    if (-not $script:PlanPath) {
        Write-Host ("  [BLOCK] " + ("$label requires -EvidencePlanPath and -ExecutionOwner")) -ForegroundColor Red
        Write-Host '        (-OutputRoot may stand in for -EvidencePlanPath)' -ForegroundColor Gray
        return $EXIT_ILLEGAL
    }
    if ($EvidenceBundlePath) {
        Write-Host ("  [BLOCK] " + ('-EvidenceBundlePath is valid only for verify')) -ForegroundColor Red
        return $EXIT_ILLEGAL
    }
    if (-not (Test-ExternalOutput $script:PlanPath 'T3 EvidencePlan')) { return $EXIT_ILLEGAL }

    <# BL-147 AP-5d (PL R3): the return position is the branch this worktree is
       on, or - for a parked worktree - the SHA it is parked at. Either one is
       recorded, re-proven after the preflight and after the fetch, and is where
       abort and release put the worktree back. #>
    $position = Get-ReturnPosition
    $returnBranch = ''
    $parkedSha = ''
    if ($position.Kind -ceq $RETURN_KIND_BRANCH) { $returnBranch = $position.Branch }
    elseif ($position.Kind -ceq $RETURN_KIND_PARKED) { $parkedSha = $position.ParkedSha }
    if (-not (Invoke-Preflight -branch $branch)) { return $EXIT_BLOCKED }
    if (-not (Test-ReturnPositionHeld $returnBranch $parkedSha)) {
        Write-Host ("  [BLOCK] " + ('integration return position changed during preflight')) -ForegroundColor Red
        return $EXIT_BLOCKED
    }

    $where = "return branch '$returnBranch'"
    if ($parkedSha) { $where = "the parked position $parkedSha" }
    Write-Step "fetch $Remote while at $where"
    Invoke-Git @('fetch', $Remote) -AllowFail | Out-Null
    if ($script:LastGitExit -ne 0) {
        Write-Host ("  [BLOCK] " + ("fetch $Remote failed; still at $where")) -ForegroundColor Red
        return $EXIT_BLOCKED
    }
    if (-not (Test-ReturnPositionHeld $returnBranch $parkedSha)) {
        Write-Host ("  [BLOCK] " + ('integration return position changed during fetch')) -ForegroundColor Red
        return $EXIT_BLOCKED
    }
    <# D14 + concept 2.3: the last point at which nothing has been mutated yet and
       origin/master is already fresh. Both checks are read-only, so a block here
       leaves the worktree exactly as the fetch found it. #>
    if (-not (Test-TargetIntegrity $branch)) {
        return $EXIT_BLOCKED
    }
    if (Get-DepSurfaceProblem -branch $branch -base ($Remote + '/' + $MasterRef)) {
        return $EXIT_BLOCKED
    }
    <# Runs BEFORE acquisition on purpose: this is the one gate that may still
       fast-forward the return branch, and a run must not record a pre-run SHA it
       is about to move itself. On a ff it blocks and demands a retry, so the
       acquiring run always sees a settled return branch. #>
    if ($parkedSha) {
        Write-Ok "return position is parked at $parkedSha - no return branch to freshen"
    } elseif (-not (Test-ReturnBranchFreshness $returnBranch)) {
        return $EXIT_BLOCKED
    }

    <# D3 acquisition, placed at the mutation boundary: from here the run owns the
       lane, and D16 has a recorded return branch and pre-run SHA to restore to.
       The legacy lock was created only AFTER a successful merge, which left
       every failure between switch and fingerprint with no record at all. #>
    <# A parked run still names a return BRANCH in its payload - the branch the
       park returns to, else the target - because the T3 CLI proves the prepared
       state's return tip against refs/heads/<return_branch>. Where the worktree
       goes back to is `return_position`/`return_sha`; that branch is only bound. #>
    $stateReturnBranch = $returnBranch
    if ($parkedSha) {
        $stateReturnBranch = $position.ReturnBranch
        if (-not $stateReturnBranch) { $stateReturnBranch = $branch }
    }
    Write-Step 'acquire control state'
    $state = New-ControlState -Kind $KIND_INTEGRATE -Phase $PHASE_INTEGRATING `
        -Lane $script:Root -Branch $branch -ReturnBranch $stateReturnBranch `
        -Hashes (New-StateHashes $branch $stateReturnBranch) -Extra (New-IntegratePayload)
    $state.run_id = $script:InvocationRunId
    if (-not (New-ControlStateAcquisition $state)) {
        Write-Host ("  [BLOCK] " + ("another run acquired the control state first: $script:StatePath")) -ForegroundColor Red
        return $EXIT_BLOCKED
    }
    Set-BoundRunId $state
    $payload = Get-StatePayload $state
    <# Recorded at acquisition, not at the pause: every later step of the run reads
       the owner and the payload directory from here instead of being handed them,
       and a run that died between here and the pause must still be readable. #>
    if ($Orchestrated) { Set-PayloadField $payload 'entry' $ENTRY_INTEGRATE }
    else { Set-PayloadField $payload 'entry' $ENTRY_PREPARE }
    if ($parkedSha) {
        Set-PayloadField $payload 'return_position' $RETURN_KIND_PARKED
        Set-PayloadField $payload 'return_sha' $parkedSha
    } else {
        Set-PayloadField $payload 'return_position' $RETURN_KIND_BRANCH
        Set-PayloadField $payload 'return_sha' ''
    }
    Set-PayloadField $payload 'execution_owner' $ExecutionOwner
    Set-PayloadField $payload 'payload_root' (Split-Path -Parent $script:PlanPath)
    if ($parkedSha) {
        Write-Host ("  [OK] " + ("run $($state.run_id) acquired (return position parked at $parkedSha)")) -ForegroundColor Green
    } else {
        Write-Host ("  [OK] " + ("run $($state.run_id) acquired (return branch $returnBranch at $($state.state_hashes.return_tip))")) -ForegroundColor Green
    }
    Invoke-T3PendingCleanup
    <# BL-206 AP-A3: after the sweep, so a terminal predecessor's files are gone
       first. Whatever is still at this run's plan path is another run's. #>
    $occupants = Get-T3PayloadOccupants $script:PlanPath
    if ($occupants.Count -gt 0) {
        Write-Host ("  [BLOCK] " + ("the T3 plan path is occupied by an earlier run; nothing was produced: $($script:PlanPath)")) -ForegroundColor Red
        foreach ($path in ($occupants | Select-Object -First 5)) { Write-Host "        occupied: $path" -ForegroundColor Yellow }
        Write-Host '        Use a fresh -EvidencePlanPath or -OutputRoot.' -ForegroundColor Gray
        if (-not (Invoke-IntegrateAbort $state)) { return $EXIT_BLOCKED }
        return $EXIT_BLOCKED
    }

    Write-Step "switch to $MasterRef"
    $switched = Invoke-Git @('switch', $MasterRef) -AllowFail
    if ($script:LastGitExit -ne 0) {
        Write-Host ("  [BLOCK] " + ("could not switch to $MasterRef")) -ForegroundColor Red
        Write-GitDetail $switched
        if (-not (Invoke-IntegrateAbort $state)) { return $EXIT_BLOCKED }
        return $EXIT_BLOCKED
    }

    Write-Step "fast-forward $MasterRef"
    $ff = Invoke-Git @('merge', '--ff-only', ($Remote + '/' + $MasterRef)) -AllowFail
    if ($script:LastGitExit -ne 0) {
        Write-Host ("  [BLOCK] " + ("$MasterRef could not be fast-forwarded - diverged from $Remote")) -ForegroundColor Red
        Write-GitDetail $ff
        if (-not (Invoke-IntegrateAbort $state)) { return $EXIT_BLOCKED }
        return $EXIT_BLOCKED
    }
    $masterSha = Invoke-Git @('rev-parse', $MasterRef)
    Write-Host ("  [OK] " + ("$MasterRef at $masterSha")) -ForegroundColor Green

    Write-Step "merge $branch --no-ff --no-commit"
    $merged = Invoke-Git @('merge', '--no-ff', '--no-commit', $branch) -AllowFail
    if ($script:LastGitExit -ne 0) {
        <# D14 makes a content conflict structurally unreachable here, but a merge
           can still fail for reasons that are not conflicts - a held index lock,
           an untracked file in the way. Both land here and both are restored by
           the same D16 contract, which is why it tolerates "no merge to abort". #>
        Write-Host ("  [BLOCK] " + ("merge $branch failed - restoring $where")) -ForegroundColor Red
        Write-GitDetail $merged
        if (-not (Invoke-IntegrateAbort $state)) { return $EXIT_BLOCKED }
        Write-Host "phase: $PHASE_ABORTED (run closed)" -ForegroundColor Cyan
        return $EXIT_BLOCKED
    }

    $candidate = Get-CandidateFingerprint
    if (-not $candidate) {
        if (-not (Invoke-IntegrateAbort $state)) { return $EXIT_BLOCKED }
        Write-Host "phase: $PHASE_ABORTED (run closed)" -ForegroundColor Cyan
        return $EXIT_BLOCKED
    }
    $payload.candidate = $candidate
    # Admission reads the existing policy field before Python may mint a plan.
    $payload.policy = $PRODUCTION_T3_POLICY
    $state.state_hashes = New-StateHashes $branch $stateReturnBranch
    Write-ControlState $state
    Write-Host ("  [OK] " + ("candidate fingerprint $($candidate.Substring(0,12))")) -ForegroundColor Green

    Write-Step 'create fresh candidate-bound T3 EvidencePlan'
    if (-not (Invoke-T3Plan $state)) {
        if (-not (Invoke-IntegrateAbort $state)) { return $EXIT_BLOCKED }
        Write-Host "phase: $PHASE_ABORTED (run closed)" -ForegroundColor Cyan
        return $EXIT_BLOCKED
    }

    <# The pause point: what the next command binds to is re-read here, after the
       last mutation, not inherited from the acquisition snapshot (D5). #>
    $state.state_hashes = New-StateHashes $branch $stateReturnBranch
    Write-ControlState $state
    $script:RunState = $state
    if ($Orchestrated) { return $EXIT_OK }
    Write-Host "phase: $PHASE_INTEGRATING" -ForegroundColor Cyan
    Write-Host ""
    Write-Host "Next: execute each printed T3 batch with 'python -m os_devinfra.quality.integration execute'," -ForegroundColor Gray
    Write-Host "      assemble receipts with the integration 'assemble' command, then verify the bundle." -ForegroundColor Gray
    return $EXIT_OK
}

function Cmd-Verify {
    <# -BundlePath is how `integrate continue` hands over the bundle it just
       assembled. It defaults to the operator's -EvidenceBundlePath, so the
       hand-driven path (master.md 6.4) is byte for byte the one it always was and
       the orchestrated path proves the candidate through the same function rather
       than through a second, shorter one. #>
    param([string]$BundlePath = $EvidenceBundlePath)
    Assert-NoLegacyLock
    $state = Read-ControlState
    Assert-Phase $state @($PHASE_INTEGRATING) | Out-Null
    Set-BoundRunId $state
    $payload = Get-StatePayload $state
    $problems = @()
    if ($null -eq (Get-RunReturnTarget $state)) {
        Write-Host ("  [BLOCK] " + ('control state has no valid return position (non-master return branch or parked SHA)')) -ForegroundColor Red
        return $EXIT_ILLEGAL
    }
    if ($null -eq $payload.plan -or -not $payload.plan.plan_digest -or -not $payload.plan.catalog_digest) {
        Write-Host ("  [BLOCK] " + ('control state has no candidate-bound T3 EvidencePlan')) -ForegroundColor Red
        return $EXIT_ILLEGAL
    }
    if ($payload.policy -ne $PRODUCTION_T3_POLICY) {
        Write-Host ("  [BLOCK] " + ('control state does not carry the mandatory production T3 policy')) -ForegroundColor Red
        return $EXIT_ILLEGAL
    }
    <# X-7f F2: a batch this controller ran and recorded FAIL has no evidence in
       this run, whatever file sits at its receipt path, so no bundle proves the
       candidate. The hand-driven path never runs batches here, so it never has
       a FAIL batch and is unchanged. #>
    $failed = @(Get-FailedBatchIds $state)
    if ($failed.Count -gt 0) {
        Write-Host ("  [BLOCK] " + ("$($failed.Count) batch(es) of this run are FAIL; no bundle can verify it")) -ForegroundColor Red
        foreach ($id in $failed) { Write-Host "        $id" -ForegroundColor Cyan }
        return $EXIT_BLOCKED
    }
    <# The owner is a RECORDED fact of the run, so verify asks for it only when
       the run never wrote one - a state an older build opened, or one this build
       did not open at all. An explicitly given owner still wins, and still has to
       match what the catalog context was built with, or the T3 CLI refuses. #>
    $owner = $ExecutionOwner
    if (-not $owner) { $owner = Get-PayloadField $payload 'execution_owner' }
    if (-not $BundlePath -or -not $owner) {
        Write-Host ("  [BLOCK] " + ('verify requires -EvidenceBundlePath and -ExecutionOwner')) -ForegroundColor Red
        Write-Host '        (-EvidencePlanPath is optional: the run recorded its plan path)' -ForegroundColor Gray
        return $EXIT_ILLEGAL
    }
    $script:BundlePath = [System.IO.Path]::GetFullPath($BundlePath)
    <# The plan path is a RECORDED fact of the run, so verify does not need it
       retyped - and if it is retyped it must agree. Re-pointing verify at a
       different plan file would reopen the transcription vector D9 closed. #>
    $recordedPlan = [string]$payload.plan.path
    if ($EvidencePlanPath) {
        $given = [System.IO.Path]::GetFullPath($EvidencePlanPath)
        if ($given -ne $recordedPlan) {
            Write-Host ("  [BLOCK] " + ('-EvidencePlanPath does not match the plan this run locked')) -ForegroundColor Red
            Write-Host "        recorded: $recordedPlan" -ForegroundColor Cyan
            Write-Host "        given:    $given" -ForegroundColor Cyan
            return $EXIT_BLOCKED
        }
    }
    $script:PlanPath = $recordedPlan

    Write-Step 'verify staged candidate'

    $current = Get-CandidateFingerprint
    if ($current -ne $payload.candidate) {
        $problems += 'candidate fingerprint changed since prepare'
        Write-Host ("  [BLOCK] " + ('candidate fingerprint changed since prepare')) -ForegroundColor Red
    } else {
        Write-Host ("  [OK] " + ('candidate fingerprint unchanged')) -ForegroundColor Green
    }

    $unmerged = Invoke-Git @('diff', '--name-only', '--diff-filter=U')
    if ($unmerged) {
        $problems += 'unresolved index entries'
        Write-Host ("  [BLOCK] " + ('unresolved index entries')) -ForegroundColor Red
    } else {
        Write-Host ("  [OK] " + ('index fully resolved')) -ForegroundColor Green
    }

    $unstaged = Invoke-Git @('diff', '--name-only')
    if ($unstaged) {
        $problems += 'unstaged changes to tracked files'
        Write-Host ("  [BLOCK] " + ('unstaged changes to tracked files')) -ForegroundColor Red
    } else {
        Write-Host ("  [OK] " + ('no unstaged tracked changes')) -ForegroundColor Green
    }

    $untracked = Invoke-Git @('ls-files', '--others', '--exclude-standard')
    if ($untracked) {
        $problems += 'new non-ignored untracked file(s)'
        Write-Host ("  [BLOCK] " + ('new non-ignored untracked file(s)')) -ForegroundColor Red
    } else {
        Write-Host ("  [OK] " + ('no new untracked files')) -ForegroundColor Green
    }

    <# D5: the fetch comes first so the comparison is against the real remote, and
       every ref the run bound to is re-read - not just origin/master. An
       out-of-band commit on HEAD or on the target moves proofs this run already
       recorded just as surely as a race on master does. #>
    Write-Step "fetch $Remote (state-hash re-read)"
    Invoke-Git @('fetch', $Remote) -AllowFail | Out-Null
    if (-not (Test-StateHashBinding $state 'verify' @('head', 'target_tip', 'origin_master'))) {
        $problems += 'state-hash binding broken'
    }

    if ($problems.Count -gt 0) {
        Write-Host ""
        Write-Host "VERIFY FAILED ($($problems.Count)):" -ForegroundColor Red
        foreach ($problem in $problems) { Write-Host "  - $problem" -ForegroundColor Red }
        Write-Host "Run stays at $PHASE_INTEGRATING. Fix, or run 'abort'." -ForegroundColor Gray
        return $EXIT_BLOCKED
    }

    Write-Step 'validate candidate-bound T3 evidence bundle'
    if (-not (Invoke-T3Validation $state $current $owner)) {
        Write-Host "Run stays at $PHASE_INTEGRATING. Fix evidence, or run 'abort'." -ForegroundColor Gray
        return $EXIT_BLOCKED
    }

    $state.phase = $PHASE_VERIFIED
    $state.state_hashes = New-StateHashes ([string]$payload.branch) ([string]$payload.return_branch)
    Write-ControlState $state
    $script:ReceiptPath = $script:BundlePath
    Write-Host "phase: $PHASE_VERIFIED" -ForegroundColor Cyan
    Write-Host ""
    Write-Host "Operator commands (this tool never runs them):" -ForegroundColor Gray
    Write-Host "  git -C $script:Root commit --no-edit" -ForegroundColor White
    Write-Host "  git -C $script:Root push $Remote $MasterRef" -ForegroundColor White
    Write-Host "  & '$script:ToolPath' -CanonicalPython '$(Resolve-CanonicalPython)' -RepoRoot '$script:Root' release -Branch $($payload.branch)" -ForegroundColor White
    return $EXIT_OK
}

function Get-IntegratedTargetRefs($state) {
    <# F168-19. The integration-target refs that already contain the candidate this
       run verified - the merge commit exists, locally or (as last fetched) on the
       remote. Read-only: two rev-parses and merge-base, never a fetch, so asking
       costs abort nothing it could not undo.

       The candidate in git terms is the target tip the run merged. A tip the
       tested master already contained proves nothing about THIS run's merge, so it
       answers "none" and abort keeps its pre-merge contract unchanged. #>
    $candidate = [string]$state.state_hashes.target_tip
    $base = [string]$state.state_hashes.head
    if ($candidate -cnotmatch '^[0-9a-f]{40}$' -or $base -cnotmatch '^[0-9a-f]{40}$') { return @() }
    if (Test-Ancestor $candidate $base) { return @() }
    $found = @()
    foreach ($ref in @(('refs/heads/' + $MasterRef), ('refs/remotes/' + $Remote + '/' + $MasterRef))) {
        $sha = Get-RefSha $ref
        if ($sha -and (Test-Ancestor $candidate $sha)) {
            $found += [pscustomobject]@{ Ref = $ref; Sha = $sha }
        }
    }
    return , $found
}

function Test-AbortAfterMerge($state) {
    <# F168-19. A verified integration whose merge commit exists is no longer a
       run that "has published nothing": restoring the return branch would close
       it ABORTED while the merge stays on the target (maybe already pushed). The
       only continuation is release. One refusal for `abort` and `recover abort`,
       printed before either touches anything; $true = refused. #>
    if ([string]$state.operation_kind -cne $KIND_INTEGRATE -or [string]$state.phase -cne $PHASE_VERIFIED) {
        return $false
    }
    $integrated = Get-IntegratedTargetRefs $state
    if ($integrated.Count -eq 0) { return $false }
    Write-Host ("  [BLOCK] " + ("abort is not valid once the integration target contains the verified candidate")) -ForegroundColor Red
    foreach ($hit in $integrated) {
        Write-Host "        $($hit.Ref) at $($hit.Sha) contains the verified target tip $($state.state_hashes.target_tip)" -ForegroundColor Cyan
    }
    Write-Host '        The merge commit exists, so aborting would archive a published' -ForegroundColor Cyan
    Write-Host '        integration as ABORTED; no integration is ever rolled back here.' -ForegroundColor Cyan
    Write-Host "        Next step: & '$script:ToolPath' -CanonicalPython '$(Resolve-CanonicalPython)' -RepoRoot '$script:Root' release -Branch $((Get-StatePayload $state).branch)" -ForegroundColor White
    return $true
}

function Cmd-Abort {
    Assert-NoLegacyLock
    $state = Read-ControlState
    <# D18. Named before the phase gate, because "illegal phase" would be the
       wrong answer: these runs are perfectly legal, they simply have no pre-run
       state left to return to, and the operator has to be told that rather than
       shown a list of phases abort happens to accept. #>
    if ($null -ne $state -and $PENDING_PHASES -ccontains [string]$state.phase) {
        Write-Host ("  [BLOCK] " + ("abort is not valid from '$($state.phase)' (D18)")) -ForegroundColor Red
        Write-Host '        This run performed a mutation that may already have reached the' -ForegroundColor Cyan
        Write-Host '        remote, so there is no pre-run state to restore and no published' -ForegroundColor Cyan
        Write-Host '        mutation is ever rolled back automatically.' -ForegroundColor Cyan
        Write-Host '        Exits: verified continuation (re-run the command with -Apply), or escalation.' -ForegroundColor Cyan
        return $EXIT_ILLEGAL
    }
    Assert-Phase $state $ABORTABLE_PHASES | Out-Null
    Set-BoundRunId $state

    if (Test-AbortAfterMerge $state) {
        Write-Host "        Control state untouched: $script:StatePath" -ForegroundColor Gray
        return $EXIT_BLOCKED
    }

    <# Park abort is not the merge-restore contract: before detach it only
       closes, and after detach it is not abortable at all. Switching back onto
       the vacated branch would silently reoccupy it. #>
    if ([string]$state.operation_kind -ceq $KIND_PARK) {
        Write-Step 'abort park run'
        return (Invoke-ParkAbort $state)
    }

    <# D16/D18: neither `integrate` nor `sync prepare` publishes anything - D17
       permits them fetch, switch, fast-forward and merge, and no commit, push or
       delete - so abort's domain runs right up to `release` and to `sync
       finalize`. No state-hash gate here: abort is the exit from a diverged
       state, not another step that needs one.

       For a sync the recorded return branch IS the lane branch, so the same
       contract that restores an integration worktree restores a conflicted sync:
       merge --abort, prove the tip is the pre-run SHA, prove the tree is clean. #>
    Write-Step 'abort run'
    if ([string]$state.operation_kind -ceq $KIND_INTEGRATE) {
        if (-not (Invoke-IntegrateAbort $state)) { return $EXIT_BLOCKED }
    } elseif (-not (Invoke-AbortContract $state)) { return $EXIT_BLOCKED }
    Write-Host "phase: $PHASE_ABORTED (run closed and archived)" -ForegroundColor Cyan
    return $EXIT_OK
}

function Cmd-Release {
    Assert-NoLegacyLock
    $state = Read-ControlState
    Assert-Phase $state @($PHASE_VERIFIED) | Out-Null
    Set-BoundRunId $state
    $payload = Get-StatePayload $state
    $target = Get-RunReturnTarget $state
    if ($null -eq $target) {
        Write-Host ("  [BLOCK] " + ('control state has no valid return position (non-master return branch or parked SHA)')) -ForegroundColor Red
        return $EXIT_ILLEGAL
    }

    Write-Step 'release'
    $head = Invoke-Git @('rev-parse', 'HEAD')
    $parents = (Invoke-Git @('rev-list', '--parents', '-n', '1', 'HEAD')) -split "\s+"
    if ($parents.Count -lt 3) {
        Write-Host ("  [BLOCK] " + ("HEAD is not a merge commit - the operator's merge commit is missing")) -ForegroundColor Red
        Write-Host "        Run 'git commit --no-edit' first, then release." -ForegroundColor Gray
        return $EXIT_BLOCKED
    }
    <# D5 at the one pause point where HEAD is SUPPOSED to have moved: the
       operator's commit is the expected mutation, so the binding is proven
       through the merge commit's parents instead of through HEAD itself. Both
       recorded SHAs are checked - a merge of the right master with the wrong
       target tip is exactly as wrong as the reverse. #>
    if ($parents[1] -ne $state.state_hashes.head) {
        Write-Host ("  [BLOCK] " + ("merge commit's first parent $($parents[1]) != the master this run tested $($state.state_hashes.head)")) -ForegroundColor Red
        return $EXIT_BLOCKED
    }
    if ($parents[2] -ne $state.state_hashes.target_tip) {
        Write-Host ("  [BLOCK] " + ("merge commit's second parent $($parents[2]) != the target tip this run merged $($state.state_hashes.target_tip)")) -ForegroundColor Red
        return $EXIT_BLOCKED
    }
    Write-Host ("  [OK] " + ("merge commit $head on top of the tested master, carrying the verified target tip")) -ForegroundColor Green

    $current = Get-CandidateFingerprint
    if ($current -ne $payload.candidate) {
        Write-Host ("  [BLOCK] " + ('released tree does not match the verified candidate fingerprint')) -ForegroundColor Red
        return $EXIT_BLOCKED
    }
    Write-Host ("  [OK] " + ('candidate fingerprint matches')) -ForegroundColor Green

    <# BL-147 AP-5d (PL R4). Release ends OFF master, in the lane's canonical
       post-release position, instead of printing a switch for someone to run:
       a master left checked out blocked the next preflight until they did.

         parked run, or the return branch IS the integrated target
             -> detached at the merge commit (the new master), re-parked: the
                target is now retirement-pending, not a place to return to
         any other return branch (integrating a foreign lane from here)
             -> back on that branch, with its staleness against the new master
                reported, never repaired (composition F)

       The switch happens BEFORE the run closes, so a refused switch leaves the
       run VERIFIED and release can simply be run again. #>
    $targetBranch = [string]$payload.branch
    $reparks = ($target.Kind -ceq $RETURN_KIND_PARKED) -or ($target.Branch -ceq $targetBranch)
    if ($reparks) {
        Write-Step "switch --detach $head (leave $MasterRef; the lane is re-parked at the new master)"
        $moved = Invoke-Git @('switch', '--detach', $head) -AllowFail
        if ($script:LastGitExit -ne 0 -or -not (Test-DetachedAt $head)) {
            Write-Host ("  [BLOCK] " + ("could not leave $MasterRef - run stays $PHASE_VERIFIED; re-run release")) -ForegroundColor Red
            Write-GitDetail $moved
            return $EXIT_BLOCKED
        }
    } else {
        Write-Step "switch $($target.Branch) (the recorded return branch)"
        $moved = Invoke-Git @('switch', $target.Branch) -AllowFail
        if ($script:LastGitExit -ne 0 -or (Get-CheckedOutBranch) -cne $target.Branch) {
            Write-Host ("  [BLOCK] " + ("could not return to '$($target.Branch)' - run stays $PHASE_VERIFIED; re-run release")) -ForegroundColor Red
            Write-GitDetail $moved
            return $EXIT_BLOCKED
        }
    }

    Close-ControlState $state $PHASE_RELEASED | Out-Null
    Write-Host "phase: $PHASE_RELEASED (run closed and archived)" -ForegroundColor Cyan

    $published = Get-RefSha ($Remote + '/' + $MasterRef)
    if ($published -cne $head) {
        Write-Warn "$Remote/$MasterRef is $published, not the merge commit $head - the merge is not published yet"
    }
    if ($reparks) {
        <# The re-park keeps the previous park's return branch unless that branch is
           the one just integrated: a retirement-pending lane is not somewhere to
           return to. #>
        $returnTo = ''
        if ($target.Kind -ceq $RETURN_KIND_PARKED) {
            $prior = Read-ParkRecord
            if ($null -ne $prior) { $returnTo = ([string]$prior.return_branch).Trim() }
        }
        if ($returnTo -ceq $targetBranch) { $returnTo = '' }
        Write-ParkRecord $head $returnTo ([string]$state.run_id)
        Invoke-T3Cleanup $state
        Write-Field 'RETURN_POSITION' "parked at $head (the new $MasterRef)"
        Write-Host ""
        Write-Host "Next (both run from this parked worktree):" -ForegroundColor Gray
        Write-Host "  & '$script:ToolPath' -CanonicalPython '$(Resolve-CanonicalPython)' retire -Branch $targetBranch -RepoRoot '$script:Root' -Apply" -ForegroundColor White
        Write-Host "  & '$script:ToolPath' -CanonicalPython '$(Resolve-CanonicalPython)' assign -NewBranch <next lane branch> -RepoRoot '$script:Root' -Apply" -ForegroundColor White
        return $EXIT_OK
    }
    Invoke-T3Cleanup $state
    Write-Field 'RETURN_POSITION' "on '$($target.Branch)'"
    if (Test-Ancestor $head ('refs/heads/' + $target.Branch)) {
        Write-Field 'RETURN_SYNC' 'NOT_REQUIRED'
    } else {
        Write-Field 'RETURN_SYNC' 'REQUIRED'
        Write-Warn ("RETURN_STALE - '$($target.Branch)' does not contain the new $MasterRef $head; " +
                    'it is reported, never repaired here')
        Write-Host "        Sync it: & '$script:ToolPath' -CanonicalPython '$(Resolve-CanonicalPython)' sync prepare -Branch $($target.Branch) -RepoRoot '$script:Root' -Apply" -ForegroundColor White
    }
    return $EXIT_OK
}

# ============================================================================
# T3 orchestration - integrate start | elevated | continue (D9)
# ============================================================================

function Get-ShellPrivilege {
    <#
        The privilege THIS shell actually holds, measured the way
        integration.py::_actual_privilege measures it: an administrator token,
        never a claim and never an argument. '' means the measurement failed, a
        refusal - a controller that guessed here would be choosing the execution
        context master.md 6.2 says is a binding provider property.
    #>
    try {
        $identity = [System.Security.Principal.WindowsIdentity]::GetCurrent()
        $principal = New-Object System.Security.Principal.WindowsPrincipal($identity)
        if ($principal.IsInRole([System.Security.Principal.WindowsBuiltInRole]::Administrator)) {
            return $PRIVILEGE_ELEVATED
        }
        return $PRIVILEGE_STANDARD
    } catch {
        Write-Host ("  [BLOCK] " + ("cannot determine this shell's execution privilege: $($_.Exception.Message)")) -ForegroundColor Red
        Write-Host '        A batch run in an unproven context is not evidence (master.md 6.2).' -ForegroundColor Cyan
        return ''
    }
}

function Test-ShellPrivilege([string]$Required, [string]$Command) {
    <# One refusal for both directions. A STANDARD batch run from an elevated
       shell is exactly as worthless as an ELEVATED batch run from a standard one
       - master.md 6.2 makes execution authority a property of the BATCH - so the
       controller refuses before it spends a provider run finding out. #>
    $actual = Get-ShellPrivilege
    if (-not $actual) { return $false }
    if ($actual -ceq $Required) { return $true }
    Write-Host ("  [BLOCK] " + ("'$Command' must run at $($Required.ToUpperInvariant()) privilege; this shell holds $($actual.ToUpperInvariant())")) -ForegroundColor Red
    Write-Host '        Execution authority belongs to the batch, not to the gate (master.md 6.2):' -ForegroundColor Cyan
    Write-Host '        a batch executed in the wrong context does not count as evidence.' -ForegroundColor Cyan
    return $false
}

function Get-PayloadDirectory($state) {
    <# The one directory a run's payload lives in (D3): plan, receipts, bundle.
       Recorded at acquisition; derived from the plan path for a run opened by an
       older build, so a state written by an older build is still readable. #>
    $payload = Get-StatePayload $state
    $recorded = Get-PayloadField $payload 'payload_root'
    if ($recorded) { return $recorded }
    if ($null -eq $payload.PSObject.Properties['plan'] -or $null -eq $payload.plan) { return '' }
    $planPath = [string]$payload.plan.path
    if (-not $planPath) { return '' }
    return (Split-Path -Parent $planPath)
}

function Get-BatchReceiptPath($state, $batch) {
    <# The receipt path is a CONVENTION, not an argument: derived from the run's
       payload directory and the batch's own id, so the same path is computed by
       the shell that writes it and by the shell that reads it, and neither of them
       ever asks anyone to type it. #>
    $directory = Get-PayloadDirectory $state
    if (-not $directory) { return '' }
    $safe = (Get-BatchField $batch 'id') -replace '[^0-9A-Za-z._-]', '-'
    if (-not $safe) { return '' }
    return [System.IO.Path]::GetFullPath((Join-Path $directory ($RECEIPT_NAME_PREFIX + $safe + '.json')))
}

function Get-RunBundlePath($state) {
    $directory = Get-PayloadDirectory $state
    if (-not $directory) { return '' }
    return [System.IO.Path]::GetFullPath((Join-Path $directory $BUNDLE_NAME))
}

function Get-ElevatedCommand($state) {
    <# D9, the whole point: the only value in this line is the run id. No
       fingerprint, no digest, no plan path, no receipt path, no batch id, no
       owner - the run holds all of them and the elevated shell reads them from
       it. The script and the worktree are named because an elevated shell starts
       in neither, and both are printed resolved, so nothing is composed. #>
    return ("& '{0}' integrate elevated -RepoRoot '{1}' -RunId {2} -CanonicalPython '{3}'" -f
        $script:ToolPath, $script:Root, [string]$state.run_id, (Resolve-CanonicalPython))
}

function Get-ContinueCommand {
    <# Same shape and the same claim: a continuation carries no value at all,
       because the repository is holding exactly one run and that run knows the
       rest. #>
    return ("& '{0}' integrate continue -RepoRoot '{1}' -CanonicalPython '{2}'" -f $script:ToolPath, $script:Root, (Resolve-CanonicalPython))
}

function Test-OrchestratedRun($state, [string]$command) {
    $payload = Get-StatePayload $state
    if ([string]$state.operation_kind -cne $KIND_INTEGRATE) {
        Write-Host ("  [BLOCK] " + ("'$command' acts only on an integrate run; this one is '$($state.operation_kind)'")) -ForegroundColor Red
        return $false
    }
    if ((Get-PayloadField $payload 'entry') -cne $ENTRY_INTEGRATE) {
        Write-Host ("  [BLOCK] " + ("'$command' continues a run opened by 'integrate start'; this one was opened by 'prepare'")) -ForegroundColor Red
        Write-Host '        A hand-driven run has no recorded payload convention, so there are no' -ForegroundColor Cyan
        Write-Host '        receipts to find. Finish it the way it was started (master.md 6.4):' -ForegroundColor Cyan
        Write-Host '        execute each printed batch, assemble, then run verify with the bundle.' -ForegroundColor Cyan
        return $false
    }
    return $true
}

function Write-BatchLine($batch) {
    <# ELEVATED_BATCH, not BATCH: the T3 `plan` subcommand already prints a BATCH=
       line with a different field set, and two different records under one key is
       how a parser starts guessing. #>
    Write-Host ("ELEVATED_BATCH={0} PROVIDER={1} PRIVILEGE={2} STATUS={3}" -f
        (Get-BatchField $batch 'id'), (Get-BatchField $batch 'provider'),
        (Get-BatchField $batch 'privilege'), (Get-BatchField $batch 'status'))
}

function Write-ElevatedHandoff($state, $pending) {
    <#
        D9. Two things, and the line between them is the contract:

        ELEVATED_COMMAND is what the operator RUNS. It is one line and it carries
        one value.

        The echo under each batch is what the run RESOLVED that line to. It exists
        so the handoff stays auditable - so a reader can see which candidate and
        which plan the elevated shell will bind to - and it is display-only,
        because every value in it is one the operator would otherwise have had to
        transport. --powershell is absent by construction: the elevated shell is
        the only process that can name its own executable, so that argument is
        structurally unknowable here and is resolved there.
    #>
    Write-Host ''
    Write-Host "  -- elevated handoff (D9): $($pending.Count) batch(es) this shell may not run --" -ForegroundColor Cyan
    Write-Host '     Open an ELEVATED PowerShell and run exactly this one line.' -ForegroundColor Gray
    Write-Host ''
    Write-Host ("ELEVATED_COMMAND=" + (Get-ElevatedCommand $state)) -ForegroundColor White
    Write-Host ''
    $payload = Get-StatePayload $state
    foreach ($batch in $pending) {
        Write-BatchLine $batch
        Write-Host '     -- display only: what the run id above already resolves to --' -ForegroundColor DarkGray
        $echo = [ordered]@{
            '--repo-root'       = $script:Root
            '--candidate'       = (Get-PayloadField $payload 'candidate')
            '--execution-owner' = (Get-PayloadField $payload 'execution_owner')
            '--policy'          = (Get-PayloadField $payload 'policy')
            '--plan'            = ([string]$payload.plan.path)
            '--batch'           = (Get-BatchField $batch 'id')
            '--output'          = (Get-BatchReceiptPath $state $batch)
            '--powershell'      = '(resolved by the elevated shell itself)'
        }
        foreach ($key in $echo.Keys) {
            Write-Host ("       {0,-18} {1}" -f $key, $echo[$key]) -ForegroundColor DarkGray
        }
    }
}

function Test-ReceiptUsable($state, $batch) {
    <#
        X-7f F2. Whether the file at a batch's receipt path may be consumed as that
        batch's evidence: it must be there, and the batch must not be FAIL. A FAIL
        batch is one this controller ran and saw fail - a non-zero exit, or a
        watchdog kill whose published receipt could not be set aside - so the
        recorded status, not the file's presence, decides. Every consumer goes
        through here: the standard loop, the elevated receipt intake, `integrate
        elevated`, Complete-Integration and verify. Nothing new is recorded: the
        status field already says FAIL, and a later PASS by this controller
        replaces it.
    #>
    $receipt = Get-BatchReceiptPath $state $batch
    if (-not $receipt -or -not (Test-Path -LiteralPath $receipt -PathType Leaf)) { return $false }
    return ((Get-BatchField $batch 'status') -cne $BATCH_FAIL)
}

function Get-FailedBatchIds($state) {
    $payload = Get-StatePayload $state
    if ($null -eq $payload -or $null -eq $payload.PSObject.Properties['batches']) { return @() }
    return @(@($payload.batches) | Where-Object { (Get-BatchField $_ 'status') -ceq $BATCH_FAIL } |
             ForEach-Object { Get-BatchField $_ 'id' })
}

function Get-ReceiptSnapshot([string]$Path) {
    <# X-7f F2. The bytes at a receipt path as '<length>:<sha256>', or '' when no
       file is there. #>
    if (-not $Path -or -not (Test-Path -LiteralPath $Path -PathType Leaf)) { return '' }
    $item = Get-Item -LiteralPath $Path
    return ('{0}:{1}' -f $item.Length, (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash)
}

function Remove-KilledBatchReceipt([string]$Receipt, [string]$Before) {
    <#
        X-7f F2. The watchdog killed the executor, possibly after it had published
        its receipt and before it exited. Such a file is not evidence of a batch
        that completed under the controller's bound, and the receipt path is the
        only thing the orchestration loops and Complete-Integration look at - left
        in place, the next `continue` would skip the batch as "already receipted".
        So a file this invocation produced is set aside, beside the receipt, under
        a name no loop reads; it is kept for diagnosis until the run's T3 cleanup
        (BL-206 AP-A3). Its name ends in the run's id, which is what makes it this
        run's when that cleanup removes it. Returns $false only when such a file
        exists and could not be set aside.

        BL-206 AP-A3 (WO-206-A3b4): the move runs under the receipt's claim
        (os_devinfra.quality.t3_cleanup set-aside, given the lane root so it reads
        the run's note: a claim whose kind or batch differs from it is refused,
        WO-206-A3b6). It is refused while the claim
        is held or while a recorded process of the killed attempt still exists,
        and then nothing is moved.
    #>
    $after = Get-ReceiptSnapshot $Receipt
    if (-not $after -or $after -ceq $Before) { return $true }
    $move = Invoke-CanonicalPython @('-m', 'os_devinfra.quality.t3_cleanup', 'set-aside',
        '--repo-root', $script:Root, '--run-id', $script:BoundRunId, '--receipt', $Receipt) -Quiet
    $aside = ''
    $refusal = 'the set-aside gave no answer'
    foreach ($line in @($move.Lines)) {
        $text = [string]$line
        if ($text.StartsWith('T3_SET_ASIDE=')) { $aside = $text.Substring('T3_SET_ASIDE='.Length) }
        elseif ($text.StartsWith('T3_SET_ASIDE_REFUSED=')) { $refusal = $text.Substring('T3_SET_ASIDE_REFUSED='.Length) }
    }
    if ($move.Code -ne 0 -or -not $aside) {
        Write-Host ("  [BLOCK] " + ("the killed executor's receipt could not be set aside: $refusal")) -ForegroundColor Red
        Write-Host "        $Receipt is NOT evidence of this batch. The batch stays FAIL, and continue," -ForegroundColor Red
        Write-Host "        elevated, assembly and verify refuse it until the file is removed or the run is aborted." -ForegroundColor Red
        return $false
    }
    Write-Host ("  [*] " + ("receipt published before the kill set aside as $aside; it is not this batch's evidence")) -ForegroundColor Yellow
    return $true
}

function Get-BatchTimeoutDecision($state, $batch) {
    <#
        E1. The ONE timeout decision of this batch invocation, from the bound
        export's gate_timing. It must be exactly one TIMEOUT_DECISION= line naming
        this run's plan digest, this batch and T3, with a positive provider bound
        below the child bound. Returns Text (handed to the T3 CLI unchanged, which
        validates it again) and Child, or $null after printing why. A query that
        cannot answer never falls back to a fixed bound: nothing runs.
    #>
    $payload = Get-StatePayload $state
    $id = Get-BatchField $batch 'id'
    $planPath = [string]$payload.plan.path
    $query = Invoke-CanonicalPython @(
        '-m', 'os_devinfra.quality.gate_timing', '--timeout-for',
        '--plan', $planPath, '--batch', $id, '--gate', 'T3',
        '--product-root', $script:Root
    ) -Quiet
    $why = ''
    $value = $null
    $text = ''
    $answers = @(@($query.Lines) | Where-Object { ([string]$_).StartsWith('TIMEOUT_DECISION=') })
    if ($query.Code -ne 0) {
        $why = "query exit $($query.Code)"
    } elseif ($answers.Count -ne 1) {
        $why = "expected one TIMEOUT_DECISION line, got $($answers.Count)"
    } else {
        $text = ([string]$answers[0]).Substring('TIMEOUT_DECISION='.Length)
        $planDigest = ''
        try {
            $value = $text | ConvertFrom-Json -ErrorAction Stop
            $planDigest = [string]((Get-Content -LiteralPath $planPath -Raw | ConvertFrom-Json -ErrorAction Stop).plan_digest)
        } catch {
            $why = "unreadable decision or plan: $($_.Exception.Message)"
            $value = $null
        }
        if ($null -ne $value) {
            $provider = $value.provider_seconds
            $child = $value.child_seconds
            if ([string]$value.batch -cne $id -or [string]$value.gate -cne 'T3' -or
                [string]$value.plan_digest -cne $planDigest) {
                $why = 'decision names another plan, batch or gate'
            } elseif (-not ($provider -is [long] -or $provider -is [int]) -or
                      -not ($child -is [long] -or $child -is [int]) -or
                      $provider -le 0 -or $child -le $provider) {
                $why = 'decision bounds are not positive integers with child > provider'
            }
        }
    }
    if ($why) {
        Write-Host ("  [BLOCK] " + ("TIMEOUT_DECISION_REFUSED for batch ${id}: $why; nothing was executed")) -ForegroundColor Red
        foreach ($line in @(@($query.Lines) | Select-Object -Last 5)) { Write-Host "        $line" -ForegroundColor Gray }
        return $null
    }
    Write-Host ("  [OK] " + ("timeout decision: provider bound $($value.provider_seconds) s ($($value.source)); child bound $($value.child_seconds) s")) -ForegroundColor Green
    return [pscustomobject]@{ Text = $text; Child = [long]$value.child_seconds }
}

function Invoke-IntegrateBatch($state, $batch) {
    <# One authorized batch, through the unchanged T3 CLI. Every argument comes
       from the run; the only value this function contributes is the executable of
       the shell it is standing in, which is the one thing the run cannot know. #>
    $payload = Get-StatePayload $state
    $id = Get-BatchField $batch 'id'
    $receipt = Get-BatchReceiptPath $state $batch
    if (-not $receipt) {
        Write-Host ("  [BLOCK] " + ("the run records no payload directory, so batch $id has no receipt path")) -ForegroundColor Red
        return $false
    }
    if (-not (Test-ExternalOutput $receipt 'T3 receipt')) { return $false }
    $directory = Split-Path -Parent $receipt
    if (-not (Test-Path -LiteralPath $directory)) {
        New-Item -ItemType Directory -Path $directory -Force | Out-Null
    }
    $shell = ''
    try { $shell = [string](Get-Process -Id $PID).Path } catch { $shell = '' }
    if (-not $shell) {
        Write-Host ("  [BLOCK] " + ('cannot resolve this PowerShell executable for the provider context')) -ForegroundColor Red
        return $false
    }
    Write-Step ("execute {0} ({1}, {2})" -f $id, (Get-BatchField $batch 'provider'), (Get-BatchField $batch 'privilege'))
    <# E1: decided before the launch and used on both sides - this child is
       bounded by the decision's child bound, the provider inside it by the same
       decision's provider bound. A refusal leaves the batch as it was: nothing
       ran, so there is nothing to record as FAIL. #>
    $decision = Get-BatchTimeoutDecision $state $batch
    if ($null -eq $decision) { return $false }
    <# X-7f F2: both loops execute only a batch with no file at its receipt path,
       so whatever is there after the launch was produced by this invocation. A
       file that is already there is not overwritten on trust: nothing runs. #>
    $before = Get-ReceiptSnapshot $receipt
    if ($before) {
        Write-Host ("  [BLOCK] " + ("a file already sits at batch ${id}'s receipt path; nothing was executed")) -ForegroundColor Red
        Write-Host "        $receipt" -ForegroundColor Cyan
        if ((Get-BatchField $batch 'status') -ceq $BATCH_FAIL) {
            Write-Host "        batch $id is FAIL: that file is not its evidence. Remove it to re-run the batch, or abort." -ForegroundColor Cyan
        }
        return $false
    }
    $run = Invoke-CanonicalPython @(
        '-c', $INTEGRATION_ENTRY, '--run-id', [string]$state.run_id, 'execute',
        '--repo-root', $script:Root,
        '--candidate', (Get-PayloadField $payload 'candidate'),
        '--execution-owner', (Get-PayloadField $payload 'execution_owner'),
        '--policy', (Get-PayloadField $payload 'policy'),
        '--plan', ([string]$payload.plan.path),
        '--batch', $id,
        '--powershell', $shell,
        '--output', $receipt,
        '--timeout-decision', $decision.Text
    ) -Site 'python-t3-batch' -TimeoutSeconds $decision.Child
    if ($run.TimedOut) {
        <# The outer watchdog killed the executor: no receipt is claimed, and one
           it published before the kill is set aside, so the batch is FAIL with
           no receipt and runs again on the next continuation; the run stays
           INTEGRATING. #>
        Set-BatchField $batch 'status' $BATCH_FAIL
        Set-BatchField $batch 'receipt' ''
        Write-Host ("  [BLOCK] " + ("T3 batch $id exceeded its child bound $($decision.Child) s; executor killed, no receipt")) -ForegroundColor Red
        if (-not (Remove-KilledBatchReceipt $receipt $before)) {
            Write-Host ("  [BLOCK] " + ("batch $id is FAIL; the file at its receipt path is refused, not reused")) -ForegroundColor Red
        }
        return $false
    }
    if ($run.Code -ne 0) {
        Set-BatchField $batch 'status' $BATCH_FAIL
        Set-BatchField $batch 'receipt' ''
        Write-Host ("  [BLOCK] " + ("T3 batch $id did not PASS (exit $($run.Code))")) -ForegroundColor Red
        return $false
    }
    if (-not (Get-ReceiptSnapshot $receipt)) {
        # X-7f F2: an exit 0 is credited only with the receipt it published.
        Set-BatchField $batch 'status' $BATCH_FAIL
        Set-BatchField $batch 'receipt' ''
        Write-Host ("  [BLOCK] " + ("T3 batch $id exited 0 without publishing its receipt")) -ForegroundColor Red
        return $false
    }
    Set-BatchField $batch 'status' $BATCH_PASS
    Set-BatchField $batch 'receipt' $receipt
    <# D8: this invocation's evidence artifact. A `start` that pauses at the
       handoff, and every `integrate elevated`, produce a receipt and no bundle -
       naming nothing there would lose the only file the invocation wrote. #>
    $script:ReceiptPath = $receipt
    Write-Host ("  [OK] " + ("batch $id PASS")) -ForegroundColor Green
    Write-Host "        receipt: $receipt" -ForegroundColor Gray
    return $true
}

function Complete-Integration($state) {
    <#
        The receipts are LOCATED, never handed over: each batch's path is the run's
        own convention, so a wrong paste cannot reach this step and a receipt that
        is present but foreign is refused by the unchanged assemble - which
        re-derives the candidate, re-validates the plan and re-checks that every
        attestation belongs to the batch it claims. Nothing here trusts a file for
        sitting in the right place.
    #>
    $payload = Get-StatePayload $state
    $failed = @(Get-FailedBatchIds $state)
    if ($failed.Count -gt 0) {
        Write-Host ("  [BLOCK] " + ("$($failed.Count) batch(es) of this run are FAIL; their receipt paths are not assembled")) -ForegroundColor Red
        foreach ($id in $failed) { Write-Host "        $id" -ForegroundColor Cyan }
        return $EXIT_BLOCKED
    }
    $receipts = @()
    $missing = @()
    foreach ($batch in @($payload.batches)) {
        $receipt = Get-BatchReceiptPath $state $batch
        if (-not (Test-ReceiptUsable $state $batch)) {
            $missing += (Get-BatchField $batch 'id')
            continue
        }
        $receipts += $receipt
    }
    if ($missing.Count -gt 0) {
        Write-Host ("  [BLOCK] " + ("this run has no receipt for $($missing.Count) of its batches")) -ForegroundColor Red
        foreach ($id in $missing) { Write-Host "        $id" -ForegroundColor Cyan }
        return $EXIT_BLOCKED
    }
    $bundle = Get-RunBundlePath $state
    if (-not $bundle) {
        Write-Host ("  [BLOCK] " + ('the run records no payload directory, so it has no bundle path')) -ForegroundColor Red
        return $EXIT_ILLEGAL
    }
    if (-not (Test-ExternalOutput $bundle 'T3 evidence bundle')) { return $EXIT_ILLEGAL }

    Write-Step 'assemble the exact candidate-bound T3 bundle'
    $assembleArgs = @(
        '-c', $INTEGRATION_ENTRY, '--run-id', [string]$state.run_id, 'assemble',
        '--repo-root', $script:Root,
        '--candidate', (Get-PayloadField $payload 'candidate'),
        '--execution-owner', (Get-PayloadField $payload 'execution_owner'),
        '--policy', (Get-PayloadField $payload 'policy'),
        '--plan', ([string]$payload.plan.path)
    )
    foreach ($receipt in $receipts) { $assembleArgs += @('--receipt', $receipt) }
    $assembleArgs += @('--output', $bundle)
    $run = Invoke-CanonicalPython $assembleArgs
    if ($run.Code -ne 0) {
        Write-Host ("  [BLOCK] " + ("candidate-bound T3 bundle assembly failed (exit $($run.Code))")) -ForegroundColor Red
        Write-Host "Run stays at $PHASE_INTEGRATING. Fix the evidence, or run 'abort'." -ForegroundColor Gray
        return $EXIT_BLOCKED
    }
    Set-PayloadField $payload 'bundle' $bundle
    Write-ControlState $state
    Write-Host ("  [OK] " + ("bundle assembled: $bundle")) -ForegroundColor Green

    <# Verify is not re-implemented here. The candidate check, the mutation
       sentinels, the D5 re-read and the independent bundle validation are the
       same function the hand-driven path calls, so the orchestrated run cannot
       reach VERIFIED on a shorter proof than the manual one. #>
    return (Cmd-Verify -BundlePath $bundle)
}

function Invoke-IntegrateOrchestration($state) {
    <#
        The body `integrate start` and `integrate continue` share, so re-entry is
        the same code as first entry: a run interrupted between two batches
        continues instead of restarting.

        The recorded state hashes are NOT refreshed at the pause. Nothing between
        the prepared candidate and here is allowed to move a ref, so re-reading
        them would only ever absorb an out-of-band move the next step exists to
        catch - the D5 rule is that drift surfaces, never that it settles.
    #>
    $payload = Get-StatePayload $state
    $batches = @($payload.batches)
    if ($batches.Count -eq 0) {
        Write-Host ("  [BLOCK] " + ('the run recorded no T3 provider batches')) -ForegroundColor Red
        return $EXIT_BLOCKED
    }

    Write-Step "run the batches this shell is authorized for ($($batches.Count) in the plan)"
    foreach ($batch in $batches) {
        if ((Get-BatchField $batch 'privilege') -cne $PRIVILEGE_STANDARD) { continue }
        if (Test-ReceiptUsable $state $batch) {
            Write-Host ("  [OK] " + ("batch $(Get-BatchField $batch 'id') already receipted by this run")) -ForegroundColor Green
            continue
        }
        if (-not (Invoke-IntegrateBatch $state $batch)) {
            Write-ControlState $state
            Write-Host "Run stays at $PHASE_INTEGRATING. Fix, or run 'abort'." -ForegroundColor Gray
            return $EXIT_BLOCKED
        }
        Write-ControlState $state
    }

    <# What is left is what this shell's privilege cannot execute. A receipt that
       is already present is counted as present and nothing more: whether it is
       ACCEPTABLE is assemble's verdict, not this loop's. #>
    $pending = @()
    foreach ($batch in $batches) {
        if ((Get-BatchField $batch 'privilege') -ceq $PRIVILEGE_STANDARD) { continue }
        $receipt = Get-BatchReceiptPath $state $batch
        if (Test-ReceiptUsable $state $batch) {
            if ((Get-BatchField $batch 'status') -cne $BATCH_PASS) {
                Set-BatchField $batch 'status' $BATCH_RECEIVED
                Set-BatchField $batch 'receipt' $receipt
            }
            continue
        }
        # X-7f F2: a FAIL elevated batch is handed off again and KEEPS its FAIL
        # status - reset to AWAITING, a file left at its path would be received.
        if ((Get-BatchField $batch 'status') -cne $BATCH_FAIL) {
            Set-BatchField $batch 'status' $BATCH_AWAITING
        }
        $pending += $batch
    }

    if ($pending.Count -gt 0) {
        Write-ControlState $state
        Write-Host ''
        Write-Host "phase: $PHASE_INTEGRATING (paused - $($pending.Count) elevated batch(es) awaited)" -ForegroundColor Cyan
        Write-ElevatedHandoff $state $pending
        Write-Host ''
        Write-Host 'When the elevated run has finished, continue in THIS shell:' -ForegroundColor Gray
        Write-Host ("  " + (Get-ContinueCommand)) -ForegroundColor White
        return $EXIT_OK
    }

    Write-ControlState $state
    return (Complete-Integration $state)
}

function Read-LockedRunState($before, [string]$Label) {
    <# WO-206-A3c: what an invocation read before it held the T3 batch-loop lock
       is not what it selects batches from. Read again under the lock; a run
       that changed meanwhile is not this invocation's to continue. #>
    $state = Read-ControlState
    if ($null -eq $state -or [string]$state.run_id -cne [string]$before.run_id) {
        Write-Host ("  [BLOCK] " + ("the control state no longer holds run $($before.run_id); '$Label' launched nothing")) -ForegroundColor Red
        return $null
    }
    Assert-Phase $state @($PHASE_INTEGRATING) | Out-Null
    if (-not (Test-OrchestratedRun $state $Label)) { return $null }
    return $state
}

function Cmd-IntegrateStart {
    param([string]$branch)
    if (-not (Test-ShellPrivilege $PRIVILEGE_STANDARD 'integrate start')) { return $EXIT_ILLEGAL }
    <# WO-206-A3c: taken before the run is acquired, so no continuation can enter
       the batch loop between the acquisition and this invocation's own loop. #>
    if (-not (Enter-T3BatchLoop 'integrate start')) { return $EXIT_BLOCKED }
    try {
        $code = Cmd-Prepare -branch $branch -Orchestrated
        if ($code -ne $EXIT_OK) { return $code }
        $state = Read-LockedRunState $script:RunState 'integrate start'
        if ($null -eq $state) { return $EXIT_BLOCKED }
        $script:RunState = $state
        Write-Host "phase: $PHASE_INTEGRATING" -ForegroundColor Cyan
        return (Invoke-IntegrateOrchestration $state)
    } finally {
        Exit-T3BatchLoop
    }
}

function Cmd-IntegrateContinue {
    Assert-NoLegacyLock
    $state = Read-ControlState
    Assert-Phase $state @($PHASE_INTEGRATING) | Out-Null
    Set-BoundRunId $state
    if (-not (Test-OrchestratedRun $state 'integrate continue')) { return $EXIT_ILLEGAL }
    if ($RunId -and $RunId -cne [string]$state.run_id) {
        Write-Host ("  [BLOCK] " + ('-RunId does not name the run this repository is holding')) -ForegroundColor Red
        Write-Host "        given:  $RunId" -ForegroundColor Cyan
        Write-Host "        active: $($state.run_id)" -ForegroundColor Cyan
        return $EXIT_BLOCKED
    }
    if (-not (Test-ShellPrivilege $PRIVILEGE_STANDARD 'integrate continue')) { return $EXIT_ILLEGAL }
    # WO-206-A3c: one batch loop per run at a time; refused before anything runs.
    if (-not (Enter-T3BatchLoop 'integrate continue')) { return $EXIT_BLOCKED }
    try {
        $state = Read-LockedRunState $state 'integrate continue'
        if ($null -eq $state) { return $EXIT_BLOCKED }
        <# D5, before anything is assembled. The wait is a pause point: the fetch
           makes the comparison against the real remote, and every ref the run bound
           to is re-read, not just the one that usually moves. #>
        Write-Step "fetch $Remote (state-hash re-read)"
        Invoke-Git @('fetch', $Remote) -AllowFail | Out-Null
        if (-not (Test-StateHashBinding $state 'integrate continue' `
                  @('head', 'target_tip', 'return_tip', 'origin_master', 'index_state'))) {
            return $EXIT_BLOCKED
        }
        return (Invoke-IntegrateOrchestration $state)
    } finally {
        Exit-T3BatchLoop
    }
}

function Cmd-IntegrateElevated {
    <#
        The other side of the D9 handoff. It is handed one value and proves
        everything else for itself: that the id names the run this repository is
        actually holding, that the shell really is elevated, and that the run is
        still bound to the Git state it recorded. Only then does it execute, and
        it executes through the same unchanged CLI every other batch goes through.
    #>
    Assert-NoLegacyLock
    if (-not $RunId) {
        Write-Host ("  [BLOCK] " + ("'integrate elevated' requires -RunId")) -ForegroundColor Red
        Write-Host '        It is the only value the handoff carries; run the printed line verbatim.' -ForegroundColor Cyan
        return $EXIT_ILLEGAL
    }
    $state = Read-ControlState
    if ($null -eq $state) {
        Write-Host ("  [BLOCK] " + ("no active run in this repository: $script:StatePath")) -ForegroundColor Red
        Write-Host "        -RunId $RunId names a run this repository is not holding." -ForegroundColor Cyan
        return $EXIT_BLOCKED
    }
    Assert-Phase $state @($PHASE_INTEGRATING) | Out-Null
    Set-BoundRunId $state
    if ($RunId -cne [string]$state.run_id) {
        Write-Host ("  [BLOCK] " + ('-RunId does not name the run this repository is holding')) -ForegroundColor Red
        Write-Host "        given:  $RunId" -ForegroundColor Cyan
        Write-Host "        active: $($state.run_id)" -ForegroundColor Cyan
        Write-Host '        Nothing was executed. Re-read the handoff line from the run that printed it.' -ForegroundColor Cyan
        return $EXIT_BLOCKED
    }
    if (-not (Test-OrchestratedRun $state 'integrate elevated')) { return $EXIT_ILLEGAL }
    if (-not (Test-ShellPrivilege $PRIVILEGE_ELEVATED 'integrate elevated')) { return $EXIT_ILLEGAL }
    # WO-206-A3c: held until this command returns; the standard shell's loop and
    # this one never run at once.
    if (-not (Enter-T3BatchLoop 'integrate elevated')) { return $EXIT_BLOCKED }
    try {
        $state = Read-LockedRunState $state 'integrate elevated'
        if ($null -eq $state) { return $EXIT_BLOCKED }
        return (Invoke-ElevatedBatches $state)
    } finally {
        Exit-T3BatchLoop
    }
}

function Invoke-ElevatedBatches($state) {
    <# The body of `integrate elevated` once it holds the T3 batch-loop lock. #>
    if (-not (Test-StateHashBinding $state 'integrate elevated' `
              @('head', 'target_tip', 'return_tip', 'origin_master', 'index_state'))) {
        return $EXIT_BLOCKED
    }

    $payload = Get-StatePayload $state
    $pending = @()
    foreach ($batch in @($payload.batches)) {
        if ((Get-BatchField $batch 'privilege') -cne $PRIVILEGE_ELEVATED) { continue }
        if (Test-ReceiptUsable $state $batch) { continue }
        $pending += $batch
    }
    if ($pending.Count -eq 0) {
        Write-Host ("  [BLOCK] " + ('this run has no elevated batch awaiting a receipt')) -ForegroundColor Red
        Write-Host ("        Continue it instead: " + (Get-ContinueCommand)) -ForegroundColor Cyan
        return $EXIT_ILLEGAL
    }
    foreach ($batch in $pending) {
        if (-not (Invoke-IntegrateBatch $state $batch)) {
            Write-ControlState $state
            Write-Host "Run stays at $PHASE_INTEGRATING. Fix, or abort in the standard shell." -ForegroundColor Gray
            return $EXIT_BLOCKED
        }
        Write-ControlState $state
    }
    Write-Host "phase: $PHASE_INTEGRATING ($($pending.Count) elevated batch(es) receipted)" -ForegroundColor Cyan
    Write-Host ''
    Write-Host 'Back in the STANDARD shell, finish the run:' -ForegroundColor Gray
    Write-Host ("  " + (Get-ContinueCommand)) -ForegroundColor White
    return $EXIT_OK
}
