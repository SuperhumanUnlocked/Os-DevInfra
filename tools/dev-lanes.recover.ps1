# Internal sibling of tools/dev-lanes.ps1. Dot-sourced into the facade
# script scope so $script:* is shared. Not a public entry point.

function Get-RecoveryRoute($state) {
    <#
        What this run's OWN continuation is, per operation kind and phase (D6).

        `recover` re-owns and routes; it never performs the routed operation. That
        is not timidity, it is the D17 matrix: `recover` may touch the control
        state and (for abort) restore a worktree, and nothing else - so a resume
        that pushed would be `recover` publishing under another command's name,
        and the "full normal guard pass" D6 requires after every recovery would be
        the one this process had just skipped. The route is therefore the exact
        command line, and the operator runs it with every guard it owns.

        Fields are the state-hash fields THAT continuation binds. Copying them
        here rather than demanding all five is deliberate: `assign`'s continuation
        does not bind origin/master (the branch is already cut from its recorded
        base), and a resume that refused where the continuation itself would
        proceed would make recovery useless in exactly the common case - a run
        that sat still while master moved.
    #>
    $payload = Get-StatePayload $state
    $kind = [string]$state.operation_kind
    $phase = [string]$state.phase
    $branch = [string]$payload.branch
    $route = [pscustomobject]@{
        ResumeAvailable = $false
        ResumeReason    = ''
        ResumeCommand   = ''
        Fields          = @()
        AbortAvailable  = ($ABORTABLE_PHASES -ccontains $phase)
        AbortReason     = ''
    }
    if (-not $route.AbortAvailable) {
        if ($PENDING_PHASES -ccontains $phase) {
            $route.AbortReason = "'$phase' published a mutation; D18 allows continuation or escalation only"
        } else {
            $route.AbortReason = "abort is not defined from '$phase'"
        }
    }

    $tool = "& '$($script:ToolPath.Replace("'", "''"))'"
    $root = " -RepoRoot '$($script:Root.Replace("'", "''"))' -CanonicalPython '$((Resolve-CanonicalPython).Replace("'", "''"))'"
    if ($kind -ceq $KIND_INTEGRATE) {
        if ($phase -ceq $PHASE_INTEGRATING) {
            $route.ResumeAvailable = $true
            $route.Fields = @('head', 'target_tip', 'return_tip', 'origin_master', 'index_state')
            <# The continuation is the one the run's OWN entry point defines. An
               orchestrated run resumes through `integrate continue`, which re-runs
               whatever batches are still missing and assembles from the run's own
               payload convention; a hand-driven run has no such convention, so
               offering it that command would promise receipts nobody wrote. #>
            if ((Get-PayloadField $payload 'entry') -ceq $ENTRY_INTEGRATE) {
                $route.ResumeCommand = "$tool integrate continue$root"
            } else {
                $route.ResumeCommand = "$tool verify$root -EvidenceBundlePath <the exact T3 bundle>"
            }
        } elseif ($phase -ceq $PHASE_VERIFIED) {
            $route.ResumeAvailable = $true
            $route.Fields = @('head', 'target_tip', 'return_tip', 'origin_master', 'index_state')
            $route.ResumeCommand = "$tool release$root"
        } else {
            $route.ResumeReason = "no continuation is defined from '$phase'"
        }
    } elseif ($kind -ceq $KIND_ASSIGN) {
        if ($phase -ceq $PHASE_ASSIGN_PENDING_PUSH) {
            $route.ResumeAvailable = $true
            $route.Fields = @('head', 'target_tip', 'return_tip', 'index_state')
            $route.ResumeCommand = "$tool assign -NewBranch $([string]$payload.new_branch)$root -Apply"
        } else {
            $route.ResumeReason = ("'$phase' is a transient phase of a run that died before it " +
                                   'published or recorded anything continuable')
        }
    } elseif ($kind -ceq $KIND_SYNC) {
        if ($phase -ceq $PHASE_SYNC_CONFLICT) {
            $route.ResumeAvailable = $true
            $route.Fields = @('head', 'target_tip', 'return_tip', 'origin_master')
            $route.ResumeCommand = "$tool sync prepare$root -Apply"
        } elseif ($phase -ceq $PHASE_SYNC_PREPARED) {
            $route.ResumeAvailable = $true
            $route.Fields = @('head', 'target_tip', 'return_tip', 'origin_master', 'index_state')
            $route.ResumeCommand = "$tool sync finalize$root -Apply"
        } elseif ($phase -ceq $PHASE_SYNC_PENDING_PUSH) {
            <# The committed sync's continuation re-proves the tip, the merge state
               and the worktree itself rather than the recorded hash set; target_tip
               is the one recorded SHA it depends on. #>
            $route.ResumeAvailable = $true
            $route.Fields = @('target_tip')
            $route.ResumeCommand = "$tool sync finalize$root -Apply"
        } else {
            $route.ResumeReason = ("'$phase' is a transient phase of a run that died before it " +
                                   'staged anything continuable')
        }
    } elseif ($kind -ceq $KIND_RETIRE) {
        if ($phase -ceq $PHASE_RETIRE_PENDING_LOCAL -or $phase -ceq $PHASE_RETIRING) {
            $route.ResumeAvailable = $true
            $route.Fields = @('target_tip')
            $route.ResumeCommand = "$tool retire -Branch $branch$root -Apply"
        } else {
            $route.ResumeReason = "no continuation is defined from '$phase'"
        }
    } elseif ($kind -ceq $KIND_PARK) {
        $parkRoot = [string]$payload.lane
        if (-not $parkRoot) { $parkRoot = $script:Root }
        if ($phase -ceq $PHASE_PARK_PENDING_CLOSE) {
            $route.ResumeAvailable = $true
            $route.Fields = @('head', 'index_state')
            $route.ResumeCommand = "$tool park -RepoRoot '$parkRoot' -CanonicalPython '$(Resolve-CanonicalPython)' -Apply"
        } elseif ($phase -ceq $PHASE_PARKING) {
            $route.ResumeAvailable = $true
            $route.Fields = @('head', 'index_state')
            $route.ResumeCommand = "$tool park -RepoRoot '$parkRoot' -CanonicalPython '$(Resolve-CanonicalPython)' -Apply"
            <# PARKING is abortable only while HEAD has not detached; the abort
               command itself re-proves that and refuses if the detach already
               landed. #>
        } else {
            $route.ResumeReason = "no continuation is defined from '$phase'"
        }
    } else {
        $route.ResumeReason = "operation_kind '$kind' has no continuation in this build"
    }
    if (-not $route.ResumeAvailable -and -not $route.ResumeReason) {
        $route.ResumeReason = "no continuation is defined from '$phase'"
    }
    return $route
}

function Show-RecoveryOptions($route) {
    <# D6 names exactly three recoveries and this block shows which of them this
       phase actually has, with the reason attached to the ones it does not. An
       option list that offered `abort` from a published state would be offering
       a rollback that cannot happen. #>
    Write-Host ''
    Write-Host '  -- recoveries available from this phase --' -ForegroundColor DarkGray
    if ($route.ResumeAvailable) {
        Write-Host "    resume: $($route.ResumeCommand)" -ForegroundColor White
        Write-Host "            (requires state-hash match on: $($route.Fields -join ', '))" -ForegroundColor Gray
    } else {
        Write-Host "    resume: NOT AVAILABLE - $($route.ResumeReason)" -ForegroundColor Yellow
    }
    if ($route.AbortAvailable) {
        Write-Host "    abort:  & '$script:ToolPath' recover abort -RepoRoot '$script:Root' -CanonicalPython '$(Resolve-CanonicalPython)' -Apply" -ForegroundColor White
        Write-Host '            (D16: merge --abort, restore the recorded return branch, prove it)' -ForegroundColor Gray
    } else {
        Write-Host "    abort:  NOT AVAILABLE - $($route.AbortReason)" -ForegroundColor Yellow
    }
}

function Test-RecordedOwner($owner) {
    <#
        Is the process that acquired this run still running? Three fields decide
        it and elapsed time decides nothing: a run that paused overnight is not
        abandoned, and a run whose PID was recycled ten seconds ago is.

        Decided=$false means "cannot prove either way", which is a refusal, not a
        default. Alive=$true is the other refusal. Only a PROVEN dead owner opens
        the door, and even then the Git inspection still has to agree.
    #>
    $mine = Get-OwnerIdentity
    $recordedHost = [string]$owner.host
    if ($recordedHost -ine $mine.host) {
        return [pscustomobject]@{
            Decided = $false; Alive = $false
            Reason  = "owner recorded on host '$recordedHost'; liveness is not inspectable from '$($mine.host)'"
        }
    }
    $recordedPid = 0
    if (-not [int]::TryParse([string]$owner.pid, [ref]$recordedPid) -or $recordedPid -le 0) {
        return [pscustomobject]@{
            Decided = $false; Alive = $false
            Reason  = "owner pid '$($owner.pid)' is not a pid"
        }
    }
    $process = Get-Process -Id $recordedPid -ErrorAction SilentlyContinue
    if ($null -eq $process) {
        return [pscustomobject]@{
            Decided = $true; Alive = $false
            Reason  = "pid $recordedPid is not running"
        }
    }
    $recordedStart = [string]$owner.process_start_time
    $liveStart = ''
    try {
        $liveStart = $process.StartTime.ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ss.fffZ')
    } catch {
        $liveStart = ''
    }
    if (-not $liveStart) {
        return [pscustomobject]@{
            Decided = $false; Alive = $false
            Reason  = "pid $recordedPid is running but its start time is not readable"
        }
    }
    $parsedRecorded = [datetime]::MinValue
    $culture = [System.Globalization.CultureInfo]::InvariantCulture
    $styles = [System.Globalization.DateTimeStyles]::AdjustToUniversal -bor
              [System.Globalization.DateTimeStyles]::AssumeUniversal
    if (-not [datetime]::TryParse($recordedStart, $culture, $styles, [ref]$parsedRecorded)) {
        return [pscustomobject]@{
            Decided = $false; Alive = $false
            Reason  = "recorded process_start_time '$recordedStart' is unreadable, so pid $recordedPid cannot be identified"
        }
    }
    $parsedLive = [datetime]::Parse($liveStart, $culture, $styles)
    <# Two clocks and two APIs wrote these stamps; a second of slack keeps a
       formatting difference from being reported as a different process, and a
       recycled PID is never a second old. #>
    if ([math]::Abs(($parsedLive - $parsedRecorded).TotalSeconds) -le 1.5) {
        return [pscustomobject]@{
            Decided = $true; Alive = $true
            Reason  = "pid $recordedPid is running and started at $liveStart, as recorded"
        }
    }
    return [pscustomobject]@{
        Decided = $true; Alive = $false
        Reason  = ("pid $recordedPid is running but started at $liveStart, not the recorded " +
                   "$recordedStart - the recorded process is gone and its pid was reused")
    }
}

function Show-GitResidue {
    <# The second half of D6's proof. A dead owner says the run has no process; it
       says nothing about what the run left in the worktree, and recovering a lock
       without looking would hand the next command a repository mid-merge. #>
    $indexState = Get-IndexStateClass
    Write-Field 'LIVE_BRANCH' (Get-CheckedOutBranch)
    Write-Field 'LIVE_HEAD' (Get-RefSha 'HEAD')
    Write-Field 'LIVE_INDEX_STATE' $indexState
    if (Test-CleanWorktree) {
        Write-Field 'LIVE_WORKTREE' 'CLEAN'
    } else {
        Write-Field 'LIVE_WORKTREE' 'DIRTY'
    }
    return $indexState
}

function Test-RecoveryEligibility($state) {
    <#
        May this run's control state change hands at all? Both halves of D6 -
        the owner triple AND live Git - and neither of them is a timeout. Shared
        by all three recoveries, because "the owner is gone" is the same question
        whichever one the operator picked.
    #>
    $problems = @()
    $verdict = Test-RecordedOwner $state.owner
    Write-Field 'OWNER_PID' ([string]$state.owner.pid)
    Write-Field 'OWNER_HOST' ([string]$state.owner.host)
    Write-Field 'OWNER_STARTED' ([string]$state.owner.process_start_time)
    Write-Field 'OWNER_VERDICT' $verdict.Reason
    $indexState = Show-GitResidue

    if (-not $verdict.Decided) {
        Write-Bad 'the recorded owner cannot be PROVEN gone - the lock does not change hands'
        Write-Host '        Elapsed time is never evidence here (D6).' -ForegroundColor Yellow
        $problems += 'the recorded owner cannot be proven gone'
    } elseif ($verdict.Alive) {
        <# The live-PID case, and the reason the triple exists in both directions:
           a recorded pid that is running AND started when the record says it did
           is the owner itself, not a collision, so recovery is refused rather than
           taking a lock out from under a working process. #>
        Write-Bad 'the recorded owner is still running - the lock does not change hands'
        Write-Host '        Let that run finish, or stop it, before recovering.' -ForegroundColor Yellow
        $problems += 'the recorded owner is still running'
    }

    $recordedIndex = ''
    if ($null -ne $state.state_hashes.PSObject.Properties['index_state']) {
        $recordedIndex = [string]$state.state_hashes.index_state
    }
    if ($indexState -cne $recordedIndex) {
        Write-Bad "live merge/index state '$indexState' is not the '$recordedIndex' this run recorded"
        Write-Host '        The owner is gone but the repository is not where the run left it;' -ForegroundColor Yellow
        Write-Host '        that is out-of-band Git and is never adopted (D5). Resolve by hand.' -ForegroundColor Yellow
        $problems += "live merge/index state '$indexState' is not the recorded '$recordedIndex'"
    }
    return $problems
}

function Get-RecoverPlan([string]$action, $route) {
    $mine = Get-OwnerIdentity
    if ($action -ceq 'abort') {
        return @(
            "(re-own the control state as pid $($mine.pid) on $($mine.host))",
            "git -C $script:Root merge --abort   (tolerated when no merge is open)",
            "git -C $script:Root switch <the recorded return branch>",
            '(prove tip == the recorded pre-run SHA and the worktree clean, then archive)'
        )
    }
    if ($action -ceq 'resume') {
        return @(
            "(re-own the control state as pid $($mine.pid) on $($mine.host))",
            '(prove the state-hash binding this run''s continuation requires)',
            "(print the continuation; it is run separately and proves everything itself)"
        )
    }
    return @("(re-own the control state as pid $($mine.pid) on $($mine.host))")
}

function Convert-LegacyLock {
    <# The named migration Assert-NoLegacyLock points at. Everything the legacy
       file actually recorded is carried over; everything it never recorded is
       re-derived from live Git and PRINTED, so no hash is adopted silently
       (D5). The legacy file is archived, never deleted. #>
    $legacy = Get-LegacyLockPath
    Write-Step 'migrate legacy integration lock'
    try {
        $old = Get-Content -LiteralPath $legacy -Raw | ConvertFrom-Json
    } catch {
        Write-Bad "legacy lock is unreadable/corrupt: $legacy"
        Write-Host '        Nothing can be migrated from it. Inspect it by hand.' -ForegroundColor Yellow
        return $EXIT_BLOCKED
    }
    if (Test-Path -LiteralPath $script:StatePath) {
        Write-Bad 'both a legacy lock and an active control state exist'
        Write-Host "        legacy:  $legacy" -ForegroundColor Red
        Write-Host "        control: $script:StatePath" -ForegroundColor Red
        Write-Host '        Two runs cannot be active. Resolve by hand; nothing was changed.' -ForegroundColor Yellow
        return $EXIT_BLOCKED
    }
    $branch = ''
    $returnBranch = ''
    if ($null -ne $old.PSObject.Properties['branch']) { $branch = ([string]$old.branch).Trim() }
    if ($null -ne $old.PSObject.Properties['return_branch']) { $returnBranch = ([string]$old.return_branch).Trim() }
    $phase = ''
    if ($null -ne $old.PSObject.Properties['phase']) { $phase = ([string]$old.phase).Trim() }
    if (@($PHASE_INTEGRATING, $PHASE_VERIFIED) -notcontains $phase) {
        Write-Bad "legacy lock is in phase '$phase', which is not a continuable run"
        Write-Host "        Remove it by hand once you have checked the worktree: $legacy" -ForegroundColor Yellow
        return $EXIT_BLOCKED
    }
    if (-not (Test-LocalBranch $returnBranch)) {
        Write-Bad "legacy lock's return branch '$returnBranch' is not a valid local branch"
        return $EXIT_BLOCKED
    }

    $hashes = New-StateHashes $branch $returnBranch
    Write-Warn 'the legacy lock recorded no state hashes; these are RE-DERIVED from live Git now:'
    foreach ($field in @('head', 'target_tip', 'return_tip', 'origin_master', 'index_state')) {
        Write-Field ('MIGRATED_' + $field.ToUpperInvariant()) ([string]$hashes.$field)
    }
    Write-Warn 'the pre-run SHA D16 restores to is therefore the CURRENT return-branch tip, not a recorded one'

    if (-not $Apply) {
        <# D4. The re-derivation above is read-only and is shown in full, because a
           migration the operator cannot inspect before it happens is the silent
           adoption D5 forbids - the preview IS where those hashes get read. #>
        Write-PlannedCommands @(
            "(write a schema $CONTROL_SCHEMA_VERSION control state at phase $phase from the fields above)",
            "(archive $LEGACY_LOCK_NAME beside it; it is never deleted)"
        )
        return (Complete-Preview @())
    }

    $state = New-ControlState -Kind $KIND_INTEGRATE -Phase $phase -Lane $script:Root `
        -Branch $branch -ReturnBranch $returnBranch -Hashes $hashes `
        -Extra (New-IntegratePayload)
    $state.run_id = $script:InvocationRunId
    $payload = Get-StatePayload $state
    if ($null -ne $old.PSObject.Properties['candidate']) { $payload.candidate = $old.candidate }
    if ($null -ne $old.PSObject.Properties['t3_policy']) { $payload.policy = $old.t3_policy }
    if ($null -ne $old.PSObject.Properties['t3_plan_digest'] -and $old.t3_plan_digest) {
        $payload.plan = [pscustomobject]@{
            path           = ''
            plan_digest    = $old.t3_plan_digest
            catalog_digest = $old.t3_catalog_digest
        }
        Write-Warn 'the legacy lock recorded no plan PATH; pass -EvidencePlanPath to verify'
    }
    if (-not (New-ControlStateAcquisition $state)) {
        Write-Bad "another run acquired the control state during migration: $script:StatePath"
        return $EXIT_BLOCKED
    }
    Set-BoundRunId $state

    $archiveDir = Join-Path (Get-CommonDir) $CONTROL_ARCHIVE_DIR
    if (-not (Test-Path -LiteralPath $archiveDir)) {
        New-Item -ItemType Directory -Path $archiveDir -Force | Out-Null
    }
    $archived = Join-Path $archiveDir ($LEGACY_LOCK_NAME + '.migrated-' + ($script:InvocationRunId -replace '[^0-9A-Za-z._-]', '-'))
    Move-Item -LiteralPath $legacy -Destination $archived -Force
    Write-Ok "legacy lock archived: $archived"
    Write-Ok "run $($state.run_id) now holds the lane at phase $phase"
    Show-GitResidue | Out-Null
    return $EXIT_OK
}

function Cmd-Recover {
    <#
        D6: recovery, not override. One inspection - the owner triple plus live
        Git, never a timeout - and then exactly the three recoveries D6 names:

          lock    re-own the control state and stop there.
          resume  re-own only after the run's own state-hash binding still holds,
                  then print that run's continuation for the operator to run.
          abort   re-own, then the D16 contract, and only where the run has
                  published nothing (D18).

        `resume` prints instead of executes on purpose: the D17 matrix lets
        `recover` touch the control state and restore a worktree, nothing else, so
        a resume that pushed would be this command publishing under another
        command's name - and the full normal guard pass D6 requires after every
        recovery would be exactly the one it had skipped.
    #>
    param([string]$action)
    if (Test-Path -LiteralPath (Get-LegacyLockPath)) {
        if ($action -cne 'lock') {
            Write-Bad "a legacy integration lock is present; only 'recover lock' can migrate it"
            Write-Host "        $(Get-LegacyLockPath)" -ForegroundColor Yellow
            return $EXIT_ILLEGAL
        }
        return (Convert-LegacyLock)
    }
    $state = Read-ControlState
    if ($null -eq $state) {
        Write-Bad "no active run to recover: $script:StatePath"
        return $EXIT_ILLEGAL
    }
    Set-BoundRunId $state
    if ($null -eq (Get-StatePayload $state)) {
        Write-Bad "active run has operation_kind '$($state.operation_kind)', which this build cannot act on"
        return $EXIT_ILLEGAL
    }

    Write-Step "inspect run $($state.run_id) (phase $($state.phase))"
    $problems = @(Test-RecoveryEligibility $state)
    $route = Get-RecoveryRoute $state
    Show-RecoveryOptions $route

    if ($action -ceq 'resume') {
        if (-not $route.ResumeAvailable) {
            Write-Bad "resume is not available from '$($state.phase)' - $($route.ResumeReason)"
            $problems += "resume is not available from '$($state.phase)'"
        } else {
            <# The gate resume adds on top of the shared eligibility (D6): the
               repository must still be where the run left it, or the continuation
               would re-enter on proofs taken against SHAs that have since moved. #>
            Write-Step 'prove the resume binding'
            if (-not (Test-StateHashBinding $state 'recover resume' $route.Fields)) {
                $problems += 'state-hash binding broken'
            }
        }
    } elseif ($action -ceq 'abort') {
        if (-not $route.AbortAvailable) {
            Write-Bad "abort is not available from '$($state.phase)' - $($route.AbortReason)"
            $problems += "abort is not available from '$($state.phase)'"
        } elseif (Test-AbortAfterMerge $state) {
            <# F168-19: the same refusal `abort` gives, proven before the re-own
               below, so a refused recovery leaves the run exactly as it was. #>
            $problems += 'the integration target already contains the verified candidate'
        }
    }

    if (-not $Apply) {
        Write-PlannedCommands (Get-RecoverPlan $action $route)
        return (Complete-Preview $problems)
    }
    if ($problems.Count -gt 0) {
        Write-Host ''
        Write-Host "RECOVER $($action.ToUpperInvariant()) BLOCKED ($($problems.Count)):" -ForegroundColor Red
        foreach ($problem in $problems) { Write-Host "  - $problem" -ForegroundColor Red }
        Write-Host 'The control state is untouched and still holds the lane.' -ForegroundColor Gray
        return $EXIT_BLOCKED
    }

    $state.owner = Get-OwnerIdentity
    Write-ControlState $state
    Write-Ok "owner proven gone; run $($state.run_id) re-owned by pid $($state.owner.pid)"

    if ($action -ceq 'abort') {
        Write-Step 'abort run'
        if ([string]$state.operation_kind -ceq $KIND_PARK) {
            return (Invoke-ParkAbort $state)
        }
        if (-not (Invoke-AbortContract $state)) { return $EXIT_BLOCKED }
        Write-Host "phase: $PHASE_ABORTED (run closed and archived)" -ForegroundColor Yellow
        return $EXIT_OK
    }
    if ($action -ceq 'resume') {
        Write-Ok "resume authorized for $($state.operation_kind) at phase $($state.phase)"
        Write-Field 'RESUME_ROUTE' $route.ResumeCommand
        Write-Host ''
        Write-Host 'Recovery is not a decision. This run continues through its own command,' -ForegroundColor Gray
        Write-Host 'which proves every precondition again (D6):' -ForegroundColor Gray
        Write-Host "  $($route.ResumeCommand)" -ForegroundColor White
        return $EXIT_OK
    }
    Write-Host ''
    Write-Host 'Recovery is not a decision. Choose one, and it runs the full guard pass:' -ForegroundColor Gray
    if ($route.ResumeAvailable) {
        Write-Host "  & '$script:ToolPath' -CanonicalPython '$(Resolve-CanonicalPython)' recover resume -RepoRoot '$script:Root' -Apply" -ForegroundColor White
    }
    if ($route.AbortAvailable) {
        Write-Host "  & '$script:ToolPath' -CanonicalPython '$(Resolve-CanonicalPython)' recover abort -RepoRoot '$script:Root' -Apply" -ForegroundColor White
    }
    return $EXIT_OK
}
