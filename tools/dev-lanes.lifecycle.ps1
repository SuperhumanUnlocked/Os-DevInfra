# Internal sibling of tools/dev-lanes.ps1. Dot-sourced into the facade
# script scope so $script:* is shared. Not a public entry point.

function Get-AssignPlan([string]$newBranch) {
    $originMaster = $Remote + '/' + $MasterRef
    return @(
        "git -C $script:Root fetch --prune $Remote",
        "git -C $script:Root switch -c $newBranch --no-track $originMaster",
        "git -C $script:Root push -u $Remote $newBranch",
        ("git -C $script:Root rev-parse --abbrev-ref --symbolic-full-name " + '"@{u}"')
    )
}

function Test-AssignPreconditions {
    <#
        Every precondition of a fresh assignment, evaluated in one pass so the
        operator sees all of them rather than the first one. -Apply calls this
        after its own fetch; preview calls it without one and says so.
    #>
    param([string]$NewBranch, [switch]$Fresh)
    $problems = @()
    $qualifier = ''
    if (-not $Fresh) { $qualifier = ' (UNVERIFIED_FRESHNESS)' }
    $originMaster = $Remote + '/' + $MasterRef
    $expectedUpstream = $Remote + '/' + $NewBranch

    Write-FetchEvidenceField -Fresh:$Fresh

    $grammar = Test-BranchGrammar -Name $NewBranch
    if ($grammar.Problem) {
        $problems += $grammar.Problem
        Write-Verdict -Key 'GRAMMAR' -Ok $false -Detail $grammar.Problem
    } else {
        Write-Verdict -Key 'GRAMMAR' -Ok $true -Detail (
            "lane $($grammar.Lane), type $($grammar.Type), BL $($grammar.BL), name $($grammar.BLName)")
    }

    if (Test-CleanWorktree) {
        Write-Verdict -Key 'WORKTREE' -Ok $true -Detail 'clean'
    } else {
        $problems += 'worktree has uncommitted changes'
        Write-Verdict -Key 'WORKTREE' -Ok $false -Detail 'has uncommitted changes'
    }

    <# Local and remote are named SEPARATELY. They fail for different reasons and
       are repaired differently - a local leftover is the operator's to remove, a
       remote one means the branch is already assigned somewhere - so they must
       not collapse into a single "branch exists" line. #>
    $localSha = Get-RefSha ('refs/heads/' + $NewBranch)
    if ($localSha) {
        $problems += "local branch '$NewBranch' already exists"
        Write-Verdict -Key 'BRANCH_LOCAL' -Ok $false -Detail "refs/heads/$NewBranch already exists at $localSha"
    } else {
        Write-Verdict -Key 'BRANCH_LOCAL' -Ok $true -Detail "refs/heads/$NewBranch absent"
    }

    $remoteSha = Get-RefSha ('refs/remotes/' + $expectedUpstream)
    if ($remoteSha) {
        $problems += "remote branch '$expectedUpstream' already exists"
        Write-Verdict -Key 'BRANCH_REMOTE' -Ok $false -Detail "$expectedUpstream already exists at $remoteSha$qualifier"
    } else {
        Write-Verdict -Key 'BRANCH_REMOTE' -Ok $true -Detail "$expectedUpstream absent$qualifier"
    }

    $baseSha = Get-RefSha ('refs/remotes/' + $originMaster)
    if (-not $baseSha) {
        $problems += "cannot resolve $originMaster"
        Write-Verdict -Key 'BASE' -Ok $false -Detail "$originMaster does not resolve"
    } else {
        Write-Verdict -Key 'BASE' -Ok $true -Detail "$originMaster at $baseSha$qualifier"
    }

    <# BL-147 AP-5d (PL R3, composition B). Assign may start from a parked
       worktree - it cuts a fresh branch from origin/master, so where the park
       would have returned is validated and reported, not required. The record is
       consumed once the new branch is published. #>
    Write-ReturnPosition (Get-ReturnPosition)

    return $problems
}

function Invoke-AssignPush($state, [string]$newBranch) {
    <# The published half of assign, reached by a first attempt and by a verified
       continuation alike - one code path, so a retry cannot become a weaker check
       than the original. #>
    $payload = Get-StatePayload $state
    $expectedUpstream = [string]$payload.upstream

    Write-Step "push -u $Remote $newBranch"
    $pushed = Invoke-Git @('push', '-u', $Remote, $newBranch) -AllowFail
    if ($script:LastGitExit -ne 0) {
        Write-Bad "push -u $Remote $newBranch failed - run stays at $PHASE_ASSIGN_PENDING_PUSH"
        Write-GitDetail $pushed
        <# D18. The local branch is NOT deleted, and that is not caution: a push
           that failed after the remote accepted the ref is indistinguishable from
           one that never arrived, so deleting on this evidence would be a guess
           about published state. branch -D is forbidden outright (D17); even -d
           would be a rollback of a possibly-published mutation. #>
        Write-Host '        The local branch is kept: a push that failed after the remote' -ForegroundColor Yellow
        Write-Host '        accepted the ref looks exactly like one that never arrived, so' -ForegroundColor Yellow
        Write-Host '        deleting it would be a guess about published state (D18).' -ForegroundColor Yellow
        Write-Host "        Verified continuation (re-proves the run's SHAs, then re-pushes):" -ForegroundColor Yellow
        Write-Host "          & '$script:ToolPath' -CanonicalPython '$(Resolve-CanonicalPython)' assign -NewBranch $newBranch -RepoRoot '$script:Root' -Apply" -ForegroundColor White
        Write-Host "        Otherwise escalate; the run is recorded at $script:StatePath" -ForegroundColor Yellow
        return $EXIT_BLOCKED
    }

    Write-Step 'prove the assignment'
    $problems = @()
    $upstream = Invoke-Git @('rev-parse', '--abbrev-ref', '--symbolic-full-name',
                             ($newBranch + '@{upstream}')) -AllowFail
    if ($script:LastGitExit -ne 0) { $upstream = '' }
    $upstream = ([string]$upstream).Trim()
    <# Echoed, not assumed: an upstream of origin/master inherited from the start
       point is the exact failure --no-track exists to prevent, and the one
       master.md 2.10.6 asked the operator to eyeball by hand. #>
    Write-Field 'ASSIGNED_UPSTREAM' $upstream
    if ($upstream -cne $expectedUpstream) {
        $problems += "upstream is '$upstream'; expected '$expectedUpstream'"
        Write-Verdict -Key 'UPSTREAM' -Ok $false -Detail "'$upstream' is not '$expectedUpstream'"
    } else {
        Write-Verdict -Key 'UPSTREAM' -Ok $true -Detail $upstream
    }

    $tip = Get-RefSha ('refs/heads/' + $newBranch)
    $base = [string]$payload.base
    Write-Field 'ASSIGNED_TIP' $tip
    if ($tip -cne $base) {
        $problems += "'$newBranch' is at $tip, not the $Remote/$MasterRef tip $base this run cut from"
        Write-Verdict -Key 'TIP' -Ok $false -Detail "$tip is not the recorded base $base"
    } else {
        Write-Verdict -Key 'TIP' -Ok $true -Detail "$tip == $Remote/$MasterRef at cut time"
    }

    $remoteTip = Get-RefSha ('refs/remotes/' + $expectedUpstream)
    if ($remoteTip -cne $tip) {
        $problems += "'$expectedUpstream' is at '$remoteTip', not the local tip $tip"
        Write-Verdict -Key 'PUBLISHED' -Ok $false -Detail "$expectedUpstream is at '$remoteTip', not $tip"
    } else {
        Write-Verdict -Key 'PUBLISHED' -Ok $true -Detail "$expectedUpstream == $tip"
    }

    $checkedOut = Get-CheckedOutBranch
    if ($checkedOut -cne $newBranch) {
        $problems += "'$newBranch' is not the checked-out branch (worktree is on '$checkedOut')"
        Write-Verdict -Key 'CHECKED_OUT' -Ok $false -Detail "worktree is on '$checkedOut'"
    } else {
        Write-Verdict -Key 'CHECKED_OUT' -Ok $true -Detail $checkedOut
    }

    if (Test-CleanWorktree) {
        Write-Verdict -Key 'WORKTREE' -Ok $true -Detail 'clean'
    } else {
        $problems += 'worktree is not clean after the assignment'
        Write-Verdict -Key 'WORKTREE' -Ok $false -Detail 'not clean'
    }

    if ($problems.Count -gt 0) {
        Write-Host ''
        Write-Host "ASSIGN POSTCONDITIONS FAILED ($($problems.Count)):" -ForegroundColor Red
        foreach ($problem in $problems) { Write-Host "  - $problem" -ForegroundColor Red }
        Write-Host "Run stays at ${PHASE_ASSIGN_PENDING_PUSH}: the push was published and is not" -ForegroundColor Yellow
        Write-Host 'rolled back (D18). Repair, then re-run with -Apply, or escalate.' -ForegroundColor Yellow
        return $EXIT_BLOCKED
    }

    Close-ControlState $state $PHASE_ASSIGNED | Out-Null
    <# The worktree has left the parked position through this tool, so the park
       record no longer describes it. #>
    Remove-ParkRecord
    Write-Host "phase: $PHASE_ASSIGNED (run closed and archived)" -ForegroundColor Green
    return $EXIT_OK
}

function Invoke-AssignContinuation($state, [string]$newBranch) {
    <#
        D18's only forward exit. Not a retry: the run re-proves that the
        repository is still exactly where it left it before it touches the remote
        again, and refuses on any drift.

        origin/master is deliberately NOT part of the binding here. The branch is
        already cut from the SHA the run recorded as its base, and master moving
        afterwards changes nothing about what has to be pushed - the postcondition
        compares the tip against that recorded base, never against a live ref.
    #>
    Set-BoundRunId $state
    $payload = Get-StatePayload $state
    $recorded = [string]$payload.new_branch
    if ($newBranch -and $newBranch -cne $recorded) {
        Write-Bad "the pending run created '$recorded', not '$newBranch'"
        Write-Host '        A continuation continues its own run; it never adopts another name.' -ForegroundColor Yellow
        return $EXIT_ILLEGAL
    }
    if (-not $Apply) {
        Write-Step "assign $recorded (preview - continuation of $($state.run_id))"
        Write-Field 'RUN_PHASE' $PHASE_ASSIGN_PENDING_PUSH
        Write-Field 'RUN_BASE' ([string]$payload.base)
        Write-PlannedCommands @("git -C $script:Root push -u $Remote $recorded")
        return (Complete-Preview @())
    }

    Write-Step "continue $($state.run_id) from $PHASE_ASSIGN_PENDING_PUSH"
    Write-Step "fetch --prune $Remote"
    Invoke-Git @('fetch', '--prune', $Remote) -AllowFail | Out-Null
    if (-not (Test-StateHashBinding $state 'assign' @('head', 'target_tip', 'return_tip', 'index_state'))) {
        return $EXIT_BLOCKED
    }
    if (-not (Test-CleanWorktree)) {
        Write-Bad 'worktree is not clean - the pending push is not re-attempted'
        return $EXIT_BLOCKED
    }
    Write-Ok 'worktree clean'
    return (Invoke-AssignPush $state $recorded)
}

function Cmd-Assign {
    param([string]$newBranch)
    Assert-NoLegacyLock
    $state = Read-ControlState
    if ($null -ne $state -and [string]$state.operation_kind -ceq $KIND_ASSIGN -and
        [string]$state.phase -ceq $PHASE_ASSIGN_PENDING_PUSH) {
        return (Invoke-AssignContinuation $state $newBranch)
    }
    if (-not $newBranch) {
        Write-Bad 'assign requires -NewBranch <Lane<n>_<Type>_BL<number>_<BL_name>>'
        return $EXIT_ILLEGAL
    }
    Assert-Phase $state @($PHASE_IDLE) | Out-Null

    if (-not $Apply) {
        Write-Step "assign $newBranch (preview - nothing is mutated)"
        $problems = @(Test-AssignPreconditions -NewBranch $newBranch)
        Write-PlannedCommands (Get-AssignPlan $newBranch)
        return (Complete-Preview $problems)
    }

    Write-Step "assign $newBranch (-Apply)"
    Write-Step "fetch --prune $Remote"
    $fetched = Invoke-Git @('fetch', '--prune', $Remote) -AllowFail
    if ($script:LastGitExit -ne 0) {
        Write-Bad "fetch --prune $Remote failed - no branch was created"
        Write-GitDetail $fetched
        return $EXIT_BLOCKED
    }
    $problems = @(Test-AssignPreconditions -NewBranch $newBranch -Fresh)
    if ($problems.Count -gt 0) {
        Write-Host ''
        Write-Host "ASSIGN BLOCKED ($($problems.Count)):" -ForegroundColor Red
        foreach ($problem in $problems) { Write-Host "  - $problem" -ForegroundColor Red }
        return $EXIT_BLOCKED
    }

    $originMaster = $Remote + '/' + $MasterRef
    $baseSha = Get-RefSha ('refs/remotes/' + $originMaster)
    $position = Get-ReturnPosition
    $returnBranch = $position.Branch
    if ($position.Kind -ceq $RETURN_KIND_PARKED) { $returnBranch = $position.ReturnBranch }

    <# Acquisition at the mutation boundary, as prepare does: from here the run
       owns the lane, and every failure after this point is a RECORDED one. #>
    Write-Step 'acquire control state'
    $state = New-ControlState -Kind $KIND_ASSIGN -Phase $PHASE_ASSIGNING `
        -Lane $script:Root -Branch $newBranch -ReturnBranch $returnBranch `
        -Hashes (New-StateHashes $newBranch $returnBranch) `
        -Extra ([ordered]@{
            new_branch = $newBranch
            base       = $baseSha
            upstream   = ($Remote + '/' + $newBranch)
        })
    $state.run_id = $script:InvocationRunId
    if (-not (New-ControlStateAcquisition $state)) {
        Write-Bad "another run acquired the control state first: $script:StatePath"
        return $EXIT_BLOCKED
    }
    Set-BoundRunId $state
    Write-Ok "run $($state.run_id) acquired"

    Write-Step "create $newBranch from $originMaster (--no-track)"
    $created = Invoke-Git @('switch', '-c', $newBranch, '--no-track', $originMaster) -AllowFail
    if ($script:LastGitExit -ne 0) {
        <# Nothing was created and nothing published, so this run holds no partial
           mutation open - it closes itself instead of leaving behind a phase the
           next command would have to reason about. #>
        Write-Bad "could not create '$newBranch' from $originMaster - nothing was created or published"
        Write-GitDetail $created
        Close-ControlState $state $PHASE_ABORTED | Out-Null
        return $EXIT_BLOCKED
    }
    Write-Ok "$newBranch created at $(Get-RefSha ('refs/heads/' + $newBranch))"

    $state.phase = $PHASE_ASSIGN_PENDING_PUSH
    $state.state_hashes = New-StateHashes $newBranch $returnBranch
    Write-ControlState $state
    return (Invoke-AssignPush $state $newBranch)
}

# --- sync ------------------------------------------------------------------

function Get-SyncPreparePlan {
    $originMaster = $Remote + '/' + $MasterRef
    return @(
        "git -C $script:Root fetch $Remote",
        "git -C $script:Root merge --no-ff --no-commit $originMaster"
    )
}

function Get-SyncFinalizePlan([string]$branch) {
    return @(
        "git -C $script:Root commit --no-edit",
        "git -C $script:Root push $Remote $branch"
    )
}

function Test-SyncPreconditions {
    <#
        The preconditions of `sync prepare`, plus the classification that decides
        whether there is anything to do at all.

        Two of D14's three target conditions are reused verbatim - the upstream is
        exactly <remote>/<branch>, and the branch is level with it. The third
        (contains origin/master) is deliberately NOT a precondition here: it is
        what sync exists to establish, so it becomes the classification instead.

        Classification: SYNC_NOT_REQUIRED (origin/master already contained - a
        named no-op, not a failure) | SYNC_REQUIRED (behind origin/master, the
        merge proceeds) | UNDERIVABLE (a ref did not resolve).
    #>
    param([string]$Branch, [switch]$Fresh)
    $problems = @()
    $classification = 'UNDERIVABLE'
    $qualifier = ''
    if (-not $Fresh) { $qualifier = ' (UNVERIFIED_FRESHNESS)' }
    $originMaster = $Remote + '/' + $MasterRef
    $expectedUpstream = $Remote + '/' + $Branch

    Write-FetchEvidenceField -Fresh:$Fresh
    <# R5: every refusal names ONE reason code, the first that applies, so a
       detached worktree, a dirty one and a branch behind its upstream are three
       different answers rather than one "not the checked-out branch". #>
    $reasons = New-Object System.Collections.Generic.List[string]
    $restore = ''

    if (-not $Branch -or $Branch -ceq $MasterRef) {
        if (-not $Branch) {
            $problems += 'SYNC_DETACHED: HEAD is detached, no -Branch was given and no park record names a return branch'
            Write-Verdict -Key 'TARGET' -Ok $false -Detail 'no branch to sync'
            $reasons.Add('DETACHED')
        } else {
            $problems += "'$MasterRef' is not a lane branch and is never synced"
            Write-Verdict -Key 'TARGET' -Ok $false -Detail "'$MasterRef' is integration state, not a lane branch"
            $reasons.Add('MASTER')
        }
        Write-SyncReason $reasons $classification
        return [pscustomobject]@{ Problems = @($problems); Classification = $classification; Base = ''; Restore = ''; Reason = $reasons[0] }
    }

    <# The merge lands in THIS worktree, so the branch it lands on is the one
       checked out here. Accepting a -Branch that is not checked out would name
       one branch and mutate a different one.

       BL-147 AP-5d (PL R3/R5). A PARKED worktree is the one exception, and only
       for the branch its park record says it returns to: sync restores that
       branch (`switch`) and then syncs it. Any other detached HEAD is named as
       exactly that, with the command that gets it out. #>
    $position = Get-ReturnPosition
    if ($position.Kind -ceq $RETURN_KIND_BRANCH) {
        if ($position.Branch -cne $Branch) {
            $problems += "SYNC_NOT_CHECKED_OUT: '$Branch' is not the branch checked out in $script:Root (that is '$($position.Branch)')"
            Write-Verdict -Key 'CHECKED_OUT' -Ok $false -Detail "worktree is on '$($position.Branch)', not '$Branch'"
            $reasons.Add('NOT_CHECKED_OUT')
        } else {
            Write-Verdict -Key 'CHECKED_OUT' -Ok $true -Detail $position.Branch
        }
    } elseif ($position.Kind -ceq $RETURN_KIND_PARKED -and $position.ReturnBranch -ceq $Branch) {
        if (@($position.Stale).Count -gt 0) {
            foreach ($stale in @($position.Stale)) {
                $problems += "SYNC_RETURN_STALE: $stale"
                Write-Verdict -Key 'RESTORE' -Ok $false -Detail $stale
            }
            $reasons.Add('RETURN_STALE')
        } else {
            $restore = $Branch
            Write-Verdict -Key 'RESTORE' -Ok $true -Detail (
                "parked at $($position.ParkedSha); -Apply switches back to '$Branch' before the merge")
        }
    } else {
        $detail = "HEAD is detached at $($position.Head)"
        if ($position.Kind -ceq $RETURN_KIND_PARKED) {
            if ($position.ReturnBranch) {
                $detail += "; this worktree was parked from '$($position.ReturnBranch)' - sync -Branch $($position.ReturnBranch) restores it"
            } else {
                $detail += '; it was parked with no return branch - assign a lane branch here, or sync in the worktree that holds it'
            }
        } else {
            $detail += ' with no valid park record - assign a lane branch here, or sync in the worktree that holds it'
        }
        $problems += "SYNC_DETACHED: $detail"
        Write-Verdict -Key 'CHECKED_OUT' -Ok $false -Detail $detail
        $reasons.Add('DETACHED')
        Write-SyncReason $reasons $classification
        return [pscustomobject]@{ Problems = @($problems); Classification = $classification; Base = ''; Restore = ''; Reason = $reasons[0] }
    }

    if (Test-CleanWorktree) {
        Write-Verdict -Key 'WORKTREE' -Ok $true -Detail 'clean'
    } else {
        $problems += 'SYNC_DIRTY: worktree has uncommitted changes'
        Write-Verdict -Key 'WORKTREE' -Ok $false -Detail 'has uncommitted changes'
        $reasons.Add('DIRTY')
    }

    if (-not (Get-RefSha ('refs/heads/' + $Branch))) {
        $problems += "target branch '$Branch' does not resolve to a local branch"
        Write-Verdict -Key 'TARGET' -Ok $false -Detail "refs/heads/$Branch does not resolve"
        $reasons.Add('NO_BRANCH')
        Write-SyncReason $reasons $classification
        return [pscustomobject]@{ Problems = @($problems); Classification = $classification; Base = ''; Restore = ''; Reason = $reasons[0] }
    }

    $upstream = Invoke-Git @('rev-parse', '--abbrev-ref', '--symbolic-full-name',
                             ($Branch + '@{upstream}')) -AllowFail
    if ($script:LastGitExit -ne 0) { $upstream = '' }
    $upstream = ([string]$upstream).Trim()
    if (-not $upstream) {
        $problems += "SYNC_ANOMALY_NO_UPSTREAM: '$Branch' has no upstream; expected '$expectedUpstream'"
        Write-Verdict -Key 'UPSTREAM' -Ok $false -Detail "none; expected '$expectedUpstream'"
        $reasons.Add('NO_UPSTREAM')
    } elseif ($upstream -cne $expectedUpstream) {
        <# Fatal rather than cosmetic: finalize pushes to the upstream, and a lane
           branch tracking origin/master would push a lane merge onto master. #>
        $problems += "SYNC_ANOMALY_FOREIGN_UPSTREAM: '$Branch' tracks '$upstream'; expected '$expectedUpstream'"
        Write-Verdict -Key 'UPSTREAM' -Ok $false -Detail "'$upstream'; expected '$expectedUpstream'"
        $reasons.Add('FOREIGN_UPSTREAM')
    } else {
        Write-Verdict -Key 'UPSTREAM' -Ok $true -Detail $upstream
        $tracking = Get-AheadBehind $Branch $upstream
        if ($null -eq $tracking) {
            $problems += "cannot measure '$Branch' against '$upstream'"
            Write-Verdict -Key 'UPSTREAM_STATE' -Ok $false -Detail 'unmeasurable'
            $reasons.Add('UNMEASURABLE')
        } elseif ($tracking.Ahead -gt 0 -and $tracking.Behind -gt 0) {
            $problems += ("SYNC_ANOMALY_DIVERGED_FROM_UPSTREAM: '$Branch' is ahead $($tracking.Ahead) " +
                          "and behind $($tracking.Behind) of '$upstream'")
            Write-Verdict -Key 'UPSTREAM_STATE' -Ok $false -Detail (
                "DIVERGED (ahead $($tracking.Ahead), behind $($tracking.Behind))$qualifier")
            $reasons.Add('DIVERGED_FROM_UPSTREAM')
        } elseif ($tracking.Ahead -gt 0) {
            $problems += ("SYNC_ANOMALY_UNPUSHED: '$Branch' carries $($tracking.Ahead) commit(s) " +
                          "not on '$upstream'")
            Write-Verdict -Key 'UPSTREAM_STATE' -Ok $false -Detail "AHEAD $($tracking.Ahead)$qualifier"
            $reasons.Add('UNPUSHED')
        } elseif ($tracking.Behind -gt 0) {
            $problems += ("SYNC_ANOMALY_BEHIND_UPSTREAM: '$Branch' is behind '$upstream' by " +
                          "$($tracking.Behind) commit(s)")
            Write-Verdict -Key 'UPSTREAM_STATE' -Ok $false -Detail "BEHIND $($tracking.Behind)$qualifier"
            $reasons.Add('BEHIND_UPSTREAM')
        } else {
            Write-Verdict -Key 'UPSTREAM_STATE' -Ok $true -Detail "LEVEL$qualifier"
        }
    }

    $baseSha = Get-RefSha ('refs/remotes/' + $originMaster)
    if (-not $baseSha) {
        $problems += "cannot resolve $originMaster"
        Write-Verdict -Key 'BASE' -Ok $false -Detail "$originMaster does not resolve"
        $reasons.Add('NO_BASE')
        Write-SyncReason $reasons $classification
        return [pscustomobject]@{ Problems = @($problems); Classification = $classification; Base = ''; Restore = ''; Reason = $reasons[0] }
    }
    Write-Verdict -Key 'BASE' -Ok $true -Detail "$originMaster at $baseSha$qualifier"

    if (Test-Ancestor $originMaster ('refs/heads/' + $Branch)) {
        $classification = 'SYNC_NOT_REQUIRED'
    } else {
        $classification = 'SYNC_REQUIRED'
    }
    Write-Field 'SYNC_CLASSIFICATION' ($classification + $qualifier)
    if ($classification -ceq 'SYNC_REQUIRED') {
        $missing = Get-ExclusiveCount ('refs/heads/' + $Branch) ('refs/remotes/' + $originMaster)
        Write-Field 'BEHIND_ORIGIN_MASTER' ([string]$missing + $qualifier)
        $exclusive = Get-ExclusiveCount ('refs/remotes/' + $originMaster) ('refs/heads/' + $Branch)
        if ($exclusive -eq 0) {
            <# master.md 2.10.5 retirement-pending exemption: such a lane carries
               no unmerged work, and its sync would merge an already-verified
               master into a branch that is deleted at retirement. Stated, not
               enforced - the exemption is the PL's call, not the tool's (D7). #>
            Write-Warn ("'$Branch' carries no commits outside $originMaster - master.md 2.10.5 " +
                        'exempts a retirement-pending lane from the sync')
        }
    }
    Write-SyncReason $reasons $classification
    $reason = $classification
    if ($reasons.Count -gt 0) { $reason = $reasons[0] }
    return [pscustomobject]@{ Problems = @($problems); Classification = $classification; Base = $baseSha; Restore = $restore; Reason = $reason }
}

function Write-SyncReason($reasons, [string]$classification) {
    <# The one line an orchestrator reads to tell the refusals apart (R5). #>
    if ($reasons.Count -gt 0) { Write-Field 'SYNC_REASON' $reasons[0] }
    else { Write-Field 'SYNC_REASON' $classification }
}

function Complete-SyncPrepare($state, [string]$branch) {
    <# The pause point: the exact uncommitted state is measured and recorded, so
       finalize can prove it is still the one the operator verified (D5). #>
    $payload = Get-StatePayload $state
    $unmerged = Invoke-Git @('diff', '--name-only', '--diff-filter=U') -AllowFail
    if ($script:LastGitExit -ne 0 -or -not [string]::IsNullOrWhiteSpace($unmerged)) {
        Write-Bad 'the index still carries unmerged entries - the staged sync has no single tree'
        Write-GitDetail $unmerged
        return $EXIT_BLOCKED
    }
    $tree = Get-IndexDigest
    if (-not $tree) {
        Write-Bad 'git write-tree refused - the staged sync cannot be bound to a digest'
        return $EXIT_BLOCKED
    }
    $mergeHead = Get-MergeHead
    if (-not $mergeHead) {
        Write-Bad 'no MERGE_HEAD after a merge that reported success'
        return $EXIT_BLOCKED
    }
    $residue = Get-WorktreeResidue
    $payload.index = [pscustomobject]@{
        tree       = $tree
        merge_head = $mergeHead
        unstaged   = @($residue.Unstaged)
        untracked  = @($residue.Untracked)
    }
    <# D7. The tool records that a verification is OWED and what it is owed
       against; it never records that one happened. Whether the operator ran the
       master.md 6.3 procedure is organizational fact, and a tool that stored a
       verdict for it would be inventing evidence. #>
    $payload.evidence = [pscustomobject]@{
        verification = 'DECLARED - not asserted by this tool (master.md 6.3, D7)'
        bound_tree   = $tree
        bound_at     = (Get-UtcStamp)
    }
    $state.phase = $PHASE_SYNC_PREPARED
    $state.state_hashes = New-StateHashes $branch $branch
    Write-ControlState $state

    Write-Ok "staged sync bound to tree $tree"
    Write-Field 'SYNC_TREE' $tree
    Write-Field 'SYNC_MERGE_HEAD' $mergeHead
    Write-Host "phase: $PHASE_SYNC_PREPARED" -ForegroundColor Green
    Write-Host ''
    Write-Host 'The merge is staged and uncommitted. Run the required development verification' -ForegroundColor Gray
    Write-Host 'against exactly this state; this tool never asserts that you did.' -ForegroundColor Gray
    Write-Host 'After PASS:' -ForegroundColor Gray
    Write-Host "  & '$script:ToolPath' -CanonicalPython '$(Resolve-CanonicalPython)' sync finalize -RepoRoot '$script:Root' -Apply" -ForegroundColor White
    return $EXIT_OK
}

function Invoke-SyncResolution($state) {
    <#
        Re-entry from SYNC_CONFLICT. The human resolution is this operation's
        declared decision point - D2 leaves judgment with people, and D14 removed
        conflicts from `prepare` precisely because they belong to lane sync -
        so without this path the phase would be a dead end with only `abort` out
        of it, and the tool would stop one step short of what it exists for.

        It is a verified continuation, not an adoption: every SHA the run bound to
        must still hold, the open merge must still be the merge it started, and
        only the index class may have moved - MERGING_CONFLICTED -> MERGING.
    #>
    Set-BoundRunId $state
    $payload = Get-StatePayload $state
    $branch = [string]$payload.branch
    if (-not $Apply) {
        Write-Step "sync prepare $branch (preview - resolution of $($state.run_id))"
        Write-Field 'RUN_PHASE' $PHASE_SYNC_CONFLICT
        Write-Field 'RUN_MERGE_HEAD' ([string]$state.state_hashes.origin_master)
        Write-Field 'LIVE_INDEX_STATE' (Get-IndexStateClass)
        Write-Host ''
        Write-Host "  -- yours, not this tool's --" -ForegroundColor DarkGray
        Write-Host '    resolve the conflicted paths and git add them' -ForegroundColor White
        Write-PlannedCommands @(
            "git -C $script:Root fetch $Remote",
            "(re-prove the run's SHAs and the open merge, then record the tree digest)"
        )
        return (Complete-Preview @())
    }

    Write-Step "adopt the resolution of $($state.run_id) (-Apply)"
    Write-Step "fetch $Remote"
    Invoke-Git @('fetch', $Remote) -AllowFail | Out-Null
    if (-not (Test-StateHashBinding $state 'sync prepare' @('head', 'target_tip', 'return_tip', 'origin_master'))) {
        return $EXIT_BLOCKED
    }
    $mergeHead = Get-MergeHead
    $expected = [string]$state.state_hashes.origin_master
    if ($mergeHead -cne $expected) {
        Write-Bad "the open merge is merging '$mergeHead', not the '$expected' this run started"
        Write-Host '        A resolution belongs to the merge that produced the conflict.' -ForegroundColor Yellow
        Write-Host "        Exit: & '$script:ToolPath' -CanonicalPython '$(Resolve-CanonicalPython)' abort -RepoRoot '$script:Root'" -ForegroundColor Yellow
        return $EXIT_BLOCKED
    }
    Write-Ok "open merge still carries $mergeHead"
    $indexState = Get-IndexStateClass
    if ($indexState -cne 'MERGING') {
        Write-Bad "merge/index state is '$indexState'; the resolution is not staged"
        $unmerged = Invoke-Git @('diff', '--name-only', '--diff-filter=U') -AllowFail
        Write-GitDetail $unmerged
        Write-Host '        Resolve every conflicted path and git add it, then re-run.' -ForegroundColor Yellow
        return $EXIT_BLOCKED
    }
    Write-Ok 'conflict resolved and staged'
    return (Complete-SyncPrepare $state $branch)
}

function Cmd-SyncPrepare {
    param([string]$branch)
    Assert-NoLegacyLock
    $state = Read-ControlState
    if ($null -ne $state -and [string]$state.operation_kind -ceq $KIND_SYNC -and
        [string]$state.phase -ceq $PHASE_SYNC_CONFLICT) {
        return (Invoke-SyncResolution $state)
    }
    Assert-Phase $state @($PHASE_IDLE) | Out-Null
    $originMaster = $Remote + '/' + $MasterRef

    if (-not $Apply) {
        Write-Step "sync prepare $branch (preview - nothing is mutated)"
        $verdict = Test-SyncPreconditions -Branch $branch
        if ($verdict.Classification -ceq 'SYNC_NOT_REQUIRED') {
            Write-PlannedCommands @("(none - '$branch' already contains $originMaster)")
        } elseif ($verdict.Restore) {
            Write-PlannedCommands (@("git -C $script:Root switch $($verdict.Restore)   (restore the parked worktree)") +
                                   (Get-SyncPreparePlan))
        } else {
            Write-PlannedCommands (Get-SyncPreparePlan)
        }
        return (Complete-Preview $verdict.Problems)
    }

    Write-Step "sync prepare $branch (-Apply)"
    Write-Step "fetch $Remote"
    $fetched = Invoke-Git @('fetch', $Remote) -AllowFail
    if ($script:LastGitExit -ne 0) {
        Write-Bad "fetch $Remote failed - nothing was merged"
        Write-GitDetail $fetched
        return $EXIT_BLOCKED
    }
    $verdict = Test-SyncPreconditions -Branch $branch -Fresh
    if ($verdict.Problems.Count -gt 0) {
        Write-Host ''
        Write-Host "SYNC BLOCKED ($($verdict.Problems.Count)):" -ForegroundColor Red
        foreach ($problem in $verdict.Problems) { Write-Host "  - $problem" -ForegroundColor Red }
        return $EXIT_BLOCKED
    }
    if ($verdict.Classification -ceq 'SYNC_NOT_REQUIRED') {
        <# A named no-op, not a refusal and not a merge: the branch already
           contains origin/master, so there is nothing to stage, no run to acquire
           and nothing for anyone to verify. #>
        Write-Ok "SYNC_NOT_REQUIRED - '$branch' already contains $originMaster; no run was started"
        return $EXIT_OK
    }

    if ($verdict.Restore) {
        <# Before acquisition, like prepare's fast-forward of a stale return
           branch: the restore is what makes the preconditions true, and the run
           that follows binds to the restored worktree, so its abort returns to
           the branch - the worktree has left the parked position on purpose. #>
        Write-Step "switch $($verdict.Restore) (restore the parked worktree)"
        $restored = Invoke-Git @('switch', $verdict.Restore) -AllowFail
        if ($script:LastGitExit -ne 0 -or (Get-CheckedOutBranch) -cne $verdict.Restore) {
            Write-Bad "could not restore '$($verdict.Restore)' - the worktree stays parked, nothing was merged"
            Write-GitDetail $restored
            return $EXIT_BLOCKED
        }
        Remove-ParkRecord
        Write-Ok "restored to '$($verdict.Restore)' at $(Get-RefSha ('refs/heads/' + $verdict.Restore))"
    }

    $returnBranch = $branch
    Write-Step 'acquire control state'
    <# Acquired at SYNC_PREPARING, not at SYNC_PREPARED: nothing is staged yet,
       and a phase that named the pause point before the merge reached it would
       tell `status` something untrue for exactly as long as the merge takes. #>
    $state = New-ControlState -Kind $KIND_SYNC -Phase $PHASE_SYNC_PREPARING `
        -Lane $script:Root -Branch $branch -ReturnBranch $returnBranch `
        -Hashes (New-StateHashes $branch $returnBranch) `
        -Extra ([ordered]@{
            base     = [string]$verdict.Base
            index    = $null
            evidence = $null
            commit   = $null
        })
    $state.run_id = $script:InvocationRunId
    if (-not (New-ControlStateAcquisition $state)) {
        Write-Bad "another run acquired the control state first: $script:StatePath"
        return $EXIT_BLOCKED
    }
    Set-BoundRunId $state
    Write-Ok "run $($state.run_id) acquired ('$branch' at $($state.state_hashes.return_tip))"

    Write-Step "merge --no-ff --no-commit $originMaster"
    $merged = Invoke-Git @('merge', '--no-ff', '--no-commit', $originMaster) -AllowFail
    $mergeExit = $script:LastGitExit
    $indexState = Get-IndexStateClass

    if ($mergeExit -ne 0 -and $indexState -ceq 'MERGING_CONFLICTED') {
        <# Reachable BY DESIGN. D14 made conflicts structurally impossible in
           `prepare` - once origin/master is contained in the target and master is
           fast-forwarded, the merge base IS master - and D20 recorded that they
           belong here instead. This is the mission decision point: the tool stops,
           keeps the MERGING state, and leaves the resolution to a person. #>
        $state.phase = $PHASE_SYNC_CONFLICT
        $state.state_hashes = New-StateHashes $branch $returnBranch
        Write-ControlState $state
        Write-Bad "merge conflict - run held at $PHASE_SYNC_CONFLICT"
        Write-GitDetail $merged
        Write-Field 'RUN_PRE_SYNC_TIP' ([string]$state.state_hashes.return_tip)
        Write-Field 'RUN_MERGE_HEAD' (Get-MergeHead)
        Write-Host ''
        Write-Host 'The MERGING state is left in place: resolving it is a human decision' -ForegroundColor Yellow
        Write-Host 'this tool does not make (master.md 2.10.6).' -ForegroundColor Yellow
        Write-Host '  resolve the conflicted paths, then stage them:' -ForegroundColor Gray
        Write-Host "    git -C $script:Root add <paths>" -ForegroundColor White
        Write-Host '  then continue:' -ForegroundColor Gray
        Write-Host "    & '$script:ToolPath' -CanonicalPython '$(Resolve-CanonicalPython)' sync prepare -RepoRoot '$script:Root' -Apply" -ForegroundColor White
        Write-Host '  or give up on this sync:' -ForegroundColor Gray
        Write-Host "    & '$script:ToolPath' -CanonicalPython '$(Resolve-CanonicalPython)' abort -RepoRoot '$script:Root'" -ForegroundColor White
        return $EXIT_BLOCKED
    }

    if ($mergeExit -ne 0) {
        <# Not a conflict: a held index lock, an untracked file in the way. The D16
           contract restores identically for both, which is exactly why it
           tolerates "no merge to abort". #>
        Write-Bad "merge $originMaster failed without a conflict - restoring '$branch'"
        Write-GitDetail $merged
        if (-not (Invoke-AbortContract $state)) { return $EXIT_BLOCKED }
        Write-Host "phase: $PHASE_ABORTED (run closed)" -ForegroundColor Yellow
        return $EXIT_BLOCKED
    }

    return (Complete-SyncPrepare $state $branch)
}

function Test-SyncFinalizePreconditions($state) {
    <#
        Everything finalize has to be true before it commits, proven from live
        Git. The bound tree is the centre of it: the finalize commit is built from
        the same index, so an equal tree id is the proof that what gets committed
        is what was verified - and every deviation prints both digests, because
        "something changed" is not a diagnosis.
    #>
    $payload = Get-StatePayload $state
    $branch = [string]$payload.branch
    $problems = @()

    if (-not (Test-StateHashBinding $state 'sync finalize' `
              @('head', 'target_tip', 'return_tip', 'origin_master', 'index_state'))) {
        $problems += 'state-hash binding broken'
    }

    $checkedOut = Get-CheckedOutBranch
    if ($checkedOut -cne $branch) {
        $problems += "'$branch' is not the branch checked out in $script:Root (that is '$checkedOut')"
        Write-Verdict -Key 'CHECKED_OUT' -Ok $false -Detail "worktree is on '$checkedOut'"
    } else {
        Write-Verdict -Key 'CHECKED_OUT' -Ok $true -Detail $checkedOut
    }

    $recordedTree = ''
    $recordedMergeHead = ''
    if ($null -ne $payload.index) {
        $recordedTree = [string]$payload.index.tree
        $recordedMergeHead = [string]$payload.index.merge_head
    }
    if (-not $recordedTree) {
        $problems += 'the run recorded no index digest'
        Write-Verdict -Key 'BOUND_SYNC' -Ok $false -Detail 'the run recorded no index digest'
        return $problems
    }

    $liveMergeHead = Get-MergeHead
    if ($liveMergeHead -cne $recordedMergeHead) {
        $problems += "the open merge carries '$liveMergeHead', not the recorded '$recordedMergeHead'"
        Write-Verdict -Key 'MERGE_HEAD' -Ok $false -Detail "'$liveMergeHead' is not the recorded '$recordedMergeHead'"
    } else {
        Write-Verdict -Key 'MERGE_HEAD' -Ok $true -Detail $liveMergeHead
    }

    $liveTree = Get-IndexDigest
    Write-Field 'RECORDED_TREE' $recordedTree
    Write-Field 'LIVE_TREE' $liveTree
    if (-not $liveTree) {
        $problems += 'git write-tree refuses: the index carries unmerged entries'
        Write-Verdict -Key 'BOUND_SYNC' -Ok $false -Detail 'the index has no single tree'
    } elseif ($liveTree -cne $recordedTree) {
        $problems += ("the staged tree is $liveTree, not the $recordedTree this run bound - " +
                      'the index moved after prepare')
        Write-Verdict -Key 'BOUND_SYNC' -Ok $false -Detail "$liveTree is not the bound $recordedTree"
    } else {
        Write-Verdict -Key 'BOUND_SYNC' -Ok $true -Detail "staged tree == bound tree $recordedTree"
    }

    <# Recorded at prepare and required unchanged, for two reasons: the clean
       postcondition is unreachable if either grew, and the verification the
       operator ran covered the state as it was measured. Both digests are printed
       above whatever the deviation is, so every refusal here names them. #>
    $residue = Get-WorktreeResidue
    $recordedUnstaged = @()
    $recordedUntracked = @()
    if ($null -ne $payload.index) {
        $recordedUnstaged = @($payload.index.unstaged)
        $recordedUntracked = @($payload.index.untracked)
    }
    $unstagedNow = (@($residue.Unstaged) -join ' ')
    $unstagedThen = ($recordedUnstaged -join ' ')
    if ($unstagedNow -cne $unstagedThen) {
        $problems += "unstaged tracked changes differ from prepare (now: '$unstagedNow', then: '$unstagedThen')"
        Write-Verdict -Key 'UNSTAGED' -Ok $false -Detail "'$unstagedNow' is not the recorded '$unstagedThen'"
    } else {
        Write-Verdict -Key 'UNSTAGED' -Ok $true -Detail 'unchanged since prepare'
    }
    $untrackedNow = (@($residue.Untracked) -join ' ')
    $untrackedThen = ($recordedUntracked -join ' ')
    if ($untrackedNow -cne $untrackedThen) {
        $problems += "untracked files differ from prepare (now: '$untrackedNow', then: '$untrackedThen')"
        Write-Verdict -Key 'UNTRACKED' -Ok $false -Detail "'$untrackedNow' is not the recorded '$untrackedThen'"
    } else {
        Write-Verdict -Key 'UNTRACKED' -Ok $true -Detail 'unchanged since prepare'
    }

    return $problems
}

function Invoke-SyncPush($state) {
    <# The published half of finalize, reached by a first attempt and by a
       verified continuation alike. #>
    $payload = Get-StatePayload $state
    $branch = [string]$payload.branch
    $head = [string]$payload.commit

    Write-Step "push $Remote $branch"
    $pushed = Invoke-Git @('push', $Remote, $branch) -AllowFail
    if ($script:LastGitExit -ne 0) {
        Write-Bad "push $Remote $branch failed - run stays at $PHASE_SYNC_PENDING_PUSH"
        Write-GitDetail $pushed
        <# D18. The commit is not rolled back. Resetting it would be forbidden
           anyway (D17), but the reason is that a push which failed after the
           remote accepted the ref is indistinguishable from one that never
           arrived, and undoing the commit under that uncertainty would destroy
           the local copy of work that may already be published. #>
        Write-Host '        The commit is kept: it may already be on the remote, and undoing it' -ForegroundColor Yellow
        Write-Host '        under that uncertainty would destroy the local copy of published work (D18).' -ForegroundColor Yellow
        Write-Host '        Verified continuation (re-proves the commit, then re-pushes):' -ForegroundColor Yellow
        Write-Host "          & '$script:ToolPath' -CanonicalPython '$(Resolve-CanonicalPython)' sync finalize -RepoRoot '$script:Root' -Apply" -ForegroundColor White
        Write-Host "        Otherwise escalate; the run is recorded at $script:StatePath" -ForegroundColor Yellow
        return $EXIT_BLOCKED
    }

    Write-Step 'prove the sync'
    $problems = @()
    $base = [string]$payload.base
    <# Containment is proven against the base this run merged, not against a live
       origin/master: if master moved after the merge the state-hash binding has
       already refused, and measuring against a ref that moved would turn a
       correct sync into a false failure. #>
    if (-not (Test-Ancestor $base ('refs/heads/' + $branch))) {
        $problems += "'$branch' does not contain the $base it merged"
        Write-Verdict -Key 'CONTAINS_BASE' -Ok $false -Detail "$base is not an ancestor of '$branch'"
    } else {
        Write-Verdict -Key 'CONTAINS_BASE' -Ok $true -Detail "'$branch' contains $base"
    }

    $tip = Get-RefSha ('refs/heads/' + $branch)
    $remoteTip = Get-RefSha ('refs/remotes/' + $Remote + '/' + $branch)
    Write-Field 'SYNC_COMMIT' $tip
    if ($tip -cne $head) {
        $problems += "'$branch' is at $tip, not the $head this run committed"
        Write-Verdict -Key 'TIP' -Ok $false -Detail "$tip is not the committed $head"
    } else {
        Write-Verdict -Key 'TIP' -Ok $true -Detail $tip
    }
    if ($remoteTip -cne $tip) {
        $problems += "'$Remote/$branch' is at '$remoteTip', not the local tip $tip"
        Write-Verdict -Key 'PUBLISHED' -Ok $false -Detail "$Remote/$branch is at '$remoteTip', not $tip"
    } else {
        Write-Verdict -Key 'PUBLISHED' -Ok $true -Detail "$Remote/$branch == $tip"
    }
    if (Get-MergeHead) {
        $problems += 'a merge is still open after the commit'
        Write-Verdict -Key 'MERGE_STATE' -Ok $false -Detail 'MERGE_HEAD still present'
    } else {
        Write-Verdict -Key 'MERGE_STATE' -Ok $true -Detail 'no merge in progress'
    }
    if (Test-CleanWorktree) {
        Write-Verdict -Key 'WORKTREE' -Ok $true -Detail 'clean'
    } else {
        $problems += 'worktree is not clean after the sync'
        Write-Verdict -Key 'WORKTREE' -Ok $false -Detail 'not clean'
    }

    if ($problems.Count -gt 0) {
        Write-Host ''
        Write-Host "SYNC POSTCONDITIONS FAILED ($($problems.Count)):" -ForegroundColor Red
        foreach ($problem in $problems) { Write-Host "  - $problem" -ForegroundColor Red }
        Write-Host "Run stays at $PHASE_SYNC_PENDING_PUSH; nothing is rolled back (D18)." -ForegroundColor Yellow
        return $EXIT_BLOCKED
    }

    Close-ControlState $state $PHASE_SYNCED | Out-Null
    Write-Host "phase: $PHASE_SYNCED (run closed and archived)" -ForegroundColor Green
    return $EXIT_OK
}

function Invoke-SyncPushContinuation($state) {
    <# D18's forward exit for a commit that is published, or may be. #>
    Set-BoundRunId $state
    $payload = Get-StatePayload $state
    $branch = [string]$payload.branch
    $head = [string]$payload.commit
    if (-not $Apply) {
        Write-Step "sync finalize $branch (preview - continuation of $($state.run_id))"
        Write-Field 'RUN_PHASE' $PHASE_SYNC_PENDING_PUSH
        Write-Field 'RUN_SYNC_COMMIT' $head
        Write-PlannedCommands @("git -C $script:Root push $Remote $branch")
        return (Complete-Preview @())
    }
    Write-Step "continue $($state.run_id) from $PHASE_SYNC_PENDING_PUSH"
    Write-Step "fetch $Remote"
    Invoke-Git @('fetch', $Remote) -AllowFail | Out-Null
    $problems = @()
    $tip = Get-RefSha ('refs/heads/' + $branch)
    if ($tip -cne $head) {
        $problems += "'$branch' is at $tip, not the $head this run committed"
        Write-Verdict -Key 'TIP' -Ok $false -Detail "$tip is not the committed $head"
    } else {
        Write-Verdict -Key 'TIP' -Ok $true -Detail $tip
    }
    if (Get-MergeHead) {
        $problems += 'a merge is open; this run already committed its own'
        Write-Verdict -Key 'MERGE_STATE' -Ok $false -Detail 'MERGE_HEAD present'
    } else {
        Write-Verdict -Key 'MERGE_STATE' -Ok $true -Detail 'no merge in progress'
    }
    if (Test-CleanWorktree) {
        Write-Verdict -Key 'WORKTREE' -Ok $true -Detail 'clean'
    } else {
        $problems += 'worktree is not clean'
        Write-Verdict -Key 'WORKTREE' -Ok $false -Detail 'not clean'
    }
    if ($problems.Count -gt 0) {
        Write-Host ''
        Write-Host "CONTINUATION BLOCKED ($($problems.Count)):" -ForegroundColor Red
        foreach ($problem in $problems) { Write-Host "  - $problem" -ForegroundColor Red }
        return $EXIT_BLOCKED
    }
    return (Invoke-SyncPush $state)
}

function Cmd-SyncFinalize {
    Assert-NoLegacyLock
    $state = Read-ControlState
    if ($null -ne $state -and [string]$state.operation_kind -ceq $KIND_SYNC -and
        [string]$state.phase -ceq $PHASE_SYNC_PENDING_PUSH) {
        return (Invoke-SyncPushContinuation $state)
    }
    Assert-Phase $state @($PHASE_SYNC_PREPARED) | Out-Null
    Set-BoundRunId $state
    if ([string]$state.operation_kind -cne $KIND_SYNC) {
        Write-Bad "phase $PHASE_SYNC_PREPARED on operation_kind '$($state.operation_kind)'"
        return $EXIT_ILLEGAL
    }
    $payload = Get-StatePayload $state
    $branch = [string]$payload.branch

    if (-not $Apply) {
        <# No fetch here - a preview mutates nothing, not even a remote-tracking
           ref - so origin/master is compared as it stands and may be stale. That
           is exactly why -Apply proves it again after fetching. #>
        Write-Step "sync finalize $branch (preview - nothing is mutated)"
        Write-FetchEvidenceField
        $problems = @(Test-SyncFinalizePreconditions $state)
        Write-PlannedCommands (Get-SyncFinalizePlan $branch)
        return (Complete-Preview $problems)
    }

    Write-Step "sync finalize $branch (-Apply)"
    Write-Step "fetch $Remote"
    $fetched = Invoke-Git @('fetch', $Remote) -AllowFail
    if ($script:LastGitExit -ne 0) {
        Write-Bad "fetch $Remote failed - nothing was committed"
        Write-GitDetail $fetched
        return $EXIT_BLOCKED
    }
    $problems = @(Test-SyncFinalizePreconditions $state)
    if ($problems.Count -gt 0) {
        Write-Host ''
        Write-Host "SYNC FINALIZE BLOCKED ($($problems.Count)):" -ForegroundColor Red
        foreach ($problem in $problems) { Write-Host "  - $problem" -ForegroundColor Red }
        Write-Host "Run stays at $PHASE_SYNC_PREPARED. Restore the verified state, or run 'abort'." -ForegroundColor Gray
        return $EXIT_BLOCKED
    }

    $boundTree = [string]$payload.index.tree
    Write-Step 'commit --no-edit'
    $committed = Invoke-Git @('commit', '--no-edit') -AllowFail
    if ($script:LastGitExit -ne 0) {
        Write-Bad 'commit --no-edit failed - nothing was committed or pushed'
        Write-GitDetail $committed
        Write-Host "        Run stays at $PHASE_SYNC_PREPARED; the staged merge is untouched." -ForegroundColor Yellow
        return $EXIT_BLOCKED
    }
    $head = Get-RefSha 'HEAD'
    $payload.commit = $head
    $state.phase = $PHASE_SYNC_PENDING_PUSH
    $state.state_hashes = New-StateHashes $branch $branch
    Write-ControlState $state
    Write-Ok "committed $head"

    <# Defence in depth on the one claim finalize makes: the commit carries the
       bound tree and nothing else. It cannot fail once the checks above passed,
       which is exactly why an unexpected failure here escalates instead of
       pushing - and the commit is still not rolled back (D18). #>
    $committedTree = Invoke-Git @('rev-parse', 'HEAD^{tree}') -AllowFail
    if ($script:LastGitExit -ne 0) { $committedTree = '' }
    $committedTree = ([string]$committedTree).Trim()
    if ($committedTree -cne $boundTree) {
        Write-Bad "the commit carries tree $committedTree, not the bound $boundTree - nothing is pushed"
        Write-Host "        The commit stands (D18) and this run holds at $PHASE_SYNC_PENDING_PUSH." -ForegroundColor Yellow
        Write-Host '        Escalate: the committed state is not the verified one.' -ForegroundColor Yellow
        return $EXIT_BLOCKED
    }
    Write-Ok "commit carries the bound tree $boundTree"

    return (Invoke-SyncPush $state)
}

# ============================================================================
# retirement - master.md 2.10.6, tool-guarded (D13, D17, D18)
# ============================================================================

function Get-RemotePushUrl {
    <# The URL a push would actually go to. `git remote get-url --push` answers
       with pushurl when one is configured and with the fetch URL otherwise, which
       is the distinction that matters here: after a refused delete the only
       honest question is what the remote WE PUSHED TO holds, and asking the
       fetch URL would answer about a different endpoint whenever they differ. #>
    $url = Invoke-Git @('remote', 'get-url', '--push', $Remote) -AllowFail
    if ($script:LastGitExit -ne 0) { return '' }
    return ([string]$url).Trim()
}

function Get-PublishedBranchSha([string]$branch) {
    <# What the remote holds for refs/heads/<branch> RIGHT NOW, read from the
       remote itself rather than from a remote-tracking ref this process may have
       fetched minutes ago. Read-only: ls-remote moves nothing on either side.

       Three outcomes, and they are not collapsed: a SHA, 'ABSENT' (the remote
       answered and has no such ref), 'UNKNOWN' (the remote did not answer, so
       nothing at all is proven). A tool that reported an unreachable remote as
       "the branch is gone" would turn a network failure into a deletion claim. #>
    $url = Get-RemotePushUrl
    if (-not $url) { return 'UNKNOWN' }
    $raw = Invoke-Git @('ls-remote', $url, ('refs/heads/' + $branch)) -AllowFail
    if ($script:LastGitExit -ne 0) { return 'UNKNOWN' }
    foreach ($line in (([string]$raw) -split "`n")) {
        $parts = @(-split $line.Trim())
        if ($parts.Count -ge 2 -and $parts[1] -ceq ('refs/heads/' + $branch)) {
            return $parts[0]
        }
    }
    return 'ABSENT'
}

function New-RetireLease([string]$branch, [string]$remoteTip) {
    <#
        The lease git enforces, built from the SHA THIS RUN PROVED.

        `--force-with-lease=<ref>:<sha>` sends that sha to the receiving side as
        the expected old value, and the receiving side refuses the update unless
        the ref still holds it - a compare-and-swap performed where the ref lives,
        not a comparison this process makes and then hopes stays true until the
        push arrives.

        The bare `--force-with-lease` form is deliberately NOT used: it leases
        against the remote-tracking ref, which this command's own `fetch --prune`
        has just rewritten, so it would lease against whatever the remote said a
        moment ago instead of against the tip the containment proof was taken on.
    #>
    return ('refs/heads/' + $branch + ':' + $remoteTip)
}

function Get-RetirePlan([string]$branch, [string]$remoteTip) {
    $originMaster = $Remote + '/' + $MasterRef
    $lease = New-RetireLease $branch $remoteTip
    return @(
        "git -C $script:Root fetch --prune $Remote",
        "git -C $script:Root rev-list --count $originMaster..refs/heads/$branch (must be 0)",
        "git -C $script:Root rev-list --count $originMaster..refs/remotes/$Remote/$branch (must be 0)",
        "git -C $script:Root push --force-with-lease=$lease $Remote --delete $branch",
        "git -C $script:Root branch --set-upstream-to=$originMaster $branch",
        "git -C $script:Root branch -d $branch"
    )
}

function Test-RetirePreconditions {
    <#
        master.md 2.10.6 as a proof rather than as a reading. Every condition is
        evaluated in one pass so the operator sees all of them, and the two
        containment measurements are reported SEPARATELY: a local tip carrying
        unmerged work and a remote tip carrying unmerged work are different
        situations with different repairs, so they must not collapse into a
        single "not contained" line.
    #>
    param([string]$Branch, [switch]$Fresh)
    $problems = @()
    $qualifier = ''
    if (-not $Fresh) { $qualifier = ' (UNVERIFIED_FRESHNESS)' }
    $originMaster = $Remote + '/' + $MasterRef
    $remoteRef = $Remote + '/' + $Branch
    $verdict = [pscustomobject]@{ Problems = @(); LocalTip = ''; RemoteTip = '' }

    Write-FetchEvidenceField -Fresh:$Fresh

    if ($Branch -ceq $MasterRef) {
        $problems += "'$MasterRef' is not a retirable branch"
        Write-Verdict -Key 'TARGET' -Ok $false -Detail "'$MasterRef' is the integration target, not a lane branch"
        $verdict.Problems = $problems
        return $verdict
    }
    $grammar = Test-BranchGrammar -Name $Branch
    if ($grammar.Problem) {
        <# The same token that authorizes a branch authorizes its retirement. A
           branch this tool could never have created - `assign` refuses the same
           name - is not one it will delete on the operator's behalf: deletion is
           the one mutation with no undo, so the target is held to the naming
           grammar rather than to whatever string was typed. #>
        $problems += $grammar.Problem
        Write-Verdict -Key 'GRAMMAR' -Ok $false -Detail $grammar.Problem
    } else {
        Write-Verdict -Key 'GRAMMAR' -Ok $true -Detail (
            "lane $($grammar.Lane), type $($grammar.Type), BL $($grammar.BL), name $($grammar.BLName)")
    }

    $localTip = Get-RefSha ('refs/heads/' + $Branch)
    $verdict.LocalTip = $localTip
    if (-not $localTip) {
        $problems += "local branch '$Branch' does not exist"
        Write-Verdict -Key 'BRANCH_LOCAL' -Ok $false -Detail "refs/heads/$Branch does not resolve"
    } else {
        Write-Verdict -Key 'BRANCH_LOCAL' -Ok $true -Detail "refs/heads/$Branch at $localTip"
    }

    <# `git worktree list` is the enumeration source (master.md 2.10.5). Asking
       only this worktree would miss the lane that actually holds the branch, and
       `branch -d` would then refuse at mutation time with git's message instead
       of this command's - after the remote delete had already happened. #>
    $occupant = $null
    foreach ($worktree in (Get-Worktrees)) {
        if ($worktree.Branch -ceq $Branch) { $occupant = $worktree; break }
    }
    if ($null -ne $occupant) {
        $problems += "'$Branch' is checked out in $($occupant.Path)"
        Write-Verdict -Key 'WORKTREE_OCCUPANCY' -Ok $false -Detail "checked out in $($occupant.Path)"
    } else {
        Write-Verdict -Key 'WORKTREE_OCCUPANCY' -Ok $true -Detail 'checked out in no worktree'
    }

    $remoteTip = Get-RefSha ('refs/remotes/' + $remoteRef)
    $verdict.RemoteTip = $remoteTip
    if (-not $remoteTip) {
        <# Not a silent local-only retirement. Half the proof lives on the remote
           tip, and a branch with no remote tip has no lease to take either - so
           the one case where this is legitimate (this tool already deleted the
           remote) is a PHASE, reached by continuation, never by a fresh run. #>
        $problems += "no $remoteRef to prove or lease"
        Write-Verdict -Key 'BRANCH_REMOTE' -Ok $false -Detail "$remoteRef does not resolve$qualifier"
    } else {
        Write-Verdict -Key 'BRANCH_REMOTE' -Ok $true -Detail "$remoteRef at $remoteTip$qualifier"
    }

    $baseSha = Get-RefSha ('refs/remotes/' + $originMaster)
    if (-not $baseSha) {
        $problems += "cannot resolve $originMaster"
        Write-Verdict -Key 'BASE' -Ok $false -Detail "$originMaster does not resolve"
        $verdict.Problems = $problems
        return $verdict
    }
    Write-Verdict -Key 'BASE' -Ok $true -Detail "$originMaster at $baseSha$qualifier"

    if ($localTip) {
        $exclusiveLocal = Get-ExclusiveCount $originMaster ('refs/heads/' + $Branch)
        if ($exclusiveLocal -ne 0) {
            $problems += "local '$Branch' carries $exclusiveLocal commit(s) outside $originMaster"
            Write-Verdict -Key 'CONTAINMENT_LOCAL' -Ok $false -Detail (
                "$exclusiveLocal commit(s) in $originMaster..refs/heads/$Branch$qualifier")
        } else {
            Write-Verdict -Key 'CONTAINMENT_LOCAL' -Ok $true -Detail (
                "0 commits in $originMaster..refs/heads/$Branch$qualifier")
        }
    }
    if ($remoteTip) {
        $exclusiveRemote = Get-ExclusiveCount $originMaster ('refs/remotes/' + $remoteRef)
        if ($exclusiveRemote -ne 0) {
            $problems += "$remoteRef carries $exclusiveRemote commit(s) outside $originMaster"
            Write-Verdict -Key 'CONTAINMENT_REMOTE' -Ok $false -Detail (
                "$exclusiveRemote commit(s) in $originMaster..refs/remotes/$remoteRef$qualifier")
        } else {
            Write-Verdict -Key 'CONTAINMENT_REMOTE' -Ok $true -Detail (
                "0 commits in $originMaster..refs/remotes/$remoteRef$qualifier")
        }
    }

    $verdict.Problems = $problems
    return $verdict
}

function Invoke-RetireLocalDelete($state, [string]$branch) {
    <#
        The second half of the retirement, reached by a first attempt and by a
        verified continuation alike - one code path, so a retry cannot become a
        weaker check than the original.

        `-d` is git's own merged-ness check and it is kept even though this run
        has already proven double containment: defence in depth beats
        proof-replaces-check (D13). When it refuses anyway the answer is BLOCKED
        and escalation - never `-D`, which is forbidden outright (D17) and which
        would settle a disagreement between two safety checks by deleting.
    #>
    $payload = Get-StatePayload $state
    <# BL-147 AP-5d (PL R2, F084): ONE basis. git's `-d` checks against the
       branch's upstream when it has one and falls back to this worktree's HEAD
       otherwise - and by now the remote ref is gone, so the fallback was a stale
       master, an unsynced lane or a parked SHA, and a proven-merged branch was
       refused after its remote half was published. Pointing the upstream at
       origin/master makes git's own check measure the proof basis. It is still
       git's check, and a refusal is still never answered with -D. #>
    $proofBasis = $Remote + '/' + $MasterRef
    Write-Step "branch --set-upstream-to=$proofBasis $branch (git's -d check on the proof basis)"
    $based = Invoke-Git @('branch', ('--set-upstream-to=' + $proofBasis), $branch) -AllowFail
    if ($script:LastGitExit -ne 0) {
        Write-Bad "could not set the -d basis to $proofBasis - run stays at $PHASE_RETIRE_PENDING_LOCAL"
        Write-GitDetail $based
        Write-Host "          & '$script:ToolPath' -CanonicalPython '$(Resolve-CanonicalPython)' retire -Branch $branch -RepoRoot '$script:Root' -Apply" -ForegroundColor White
        return $EXIT_BLOCKED
    }
    Write-Step "branch -d $branch"
    $deleted = Invoke-Git @('branch', '-d', $branch) -AllowFail
    if ($script:LastGitExit -ne 0) {
        Write-Bad "branch -d $branch refused - run stays at $PHASE_RETIRE_PENDING_LOCAL"
        Write-GitDetail $deleted
        Write-Host '        The remote branch IS deleted; only the local ref is left, and it is' -ForegroundColor Yellow
        Write-Host '        not force-deleted: git refusing -d after this run proved 0/0' -ForegroundColor Yellow
        Write-Host '        containment is two safety checks disagreeing, and -D would settle' -ForegroundColor Yellow
        Write-Host '        that by deleting. -D is forbidden for every command (D17); it was' -ForegroundColor Yellow
        Write-Host '        NOT attempted here and no fallback exists.' -ForegroundColor Yellow
        Write-Host '        Verified continuation (re-proves the tip and the deleted remote):' -ForegroundColor Yellow
        Write-Host "          & '$script:ToolPath' -CanonicalPython '$(Resolve-CanonicalPython)' retire -Branch $branch -RepoRoot '$script:Root' -Apply" -ForegroundColor White
        Write-Host "        Otherwise escalate; the run is recorded at $script:StatePath" -ForegroundColor Yellow
        return $EXIT_BLOCKED
    }

    Write-Step 'prove the retirement'
    $problems = @()
    $localTip = Get-RefSha ('refs/heads/' + $branch)
    if ($localTip) {
        $problems += "refs/heads/$branch still resolves at $localTip after branch -d reported success"
        Write-Verdict -Key 'LOCAL_DELETED' -Ok $false -Detail "refs/heads/$branch is still at $localTip"
    } else {
        Write-Verdict -Key 'LOCAL_DELETED' -Ok $true -Detail "refs/heads/$branch is gone"
    }
    $published = Get-PublishedBranchSha $branch
    if ($published -cne 'ABSENT') {
        $problems += "$Remote still holds refs/heads/$branch ($published)"
        Write-Verdict -Key 'REMOTE_DELETED' -Ok $false -Detail "$Remote reports $published"
    } else {
        Write-Verdict -Key 'REMOTE_DELETED' -Ok $true -Detail "$Remote has no refs/heads/$branch"
    }
    if ($problems.Count -gt 0) {
        Write-Host ''
        Write-Host "RETIRE POSTCONDITIONS FAILED ($($problems.Count)):" -ForegroundColor Red
        foreach ($problem in $problems) { Write-Host "  - $problem" -ForegroundColor Red }
        Write-Host "Run stays at $PHASE_RETIRE_PENDING_LOCAL; nothing is recreated (D18)." -ForegroundColor Yellow
        return $EXIT_BLOCKED
    }

    Write-Field 'RETIRED_BRANCH' $branch
    Write-Field 'RETIRED_TIP' ([string]$payload.local_tip)
    Close-ControlState $state $PHASE_RETIRED | Out-Null
    Write-Host "phase: $PHASE_RETIRED (run closed and archived)" -ForegroundColor Green
    return $EXIT_OK
}

function Invoke-RetireRemoteDelete($state, [string]$branch) {
    <#
        The published half. The lease is the whole safety property here, so the
        refusal path is written first-class rather than as an error handler: when
        the push fails, what the remote holds is READ AGAIN and reported beside
        what the run proved, because "the delete was refused" without both SHAs
        does not tell the operator whether they raced a colleague or lost a
        connection.
    #>
    $payload = Get-StatePayload $state
    $lease = [string]$payload.lease
    $remoteTip = [string]$payload.remote_tip
    $returnBranch = [string]$payload.return_branch

    Write-Step "push --force-with-lease=$lease $Remote --delete $branch"
    $pushed = Invoke-Git @('push', ('--force-with-lease=' + $lease), $Remote,
                           '--delete', $branch) -AllowFail
    if ($script:LastGitExit -ne 0) {
        $actual = Get-PublishedBranchSha $branch
        Write-GitDetail $pushed
        Write-Field 'LEASE_EXPECTED' $remoteTip
        Write-Field 'LEASE_ACTUAL' $actual
        if ($actual -ceq 'ABSENT') {
            <# The delete landed and the report of it did not. Recreating the ref
               is not an option (D18: no automatic rollback of a published
               mutation) and neither is pretending nothing happened - the run
               moves to the declared partial state and finishes the local half. #>
            Write-Warn "the push reported failure but $Remote no longer holds refs/heads/$branch"
            Write-Warn 'the remote delete IS published; the run continues at the declared partial state'
            $state.phase = $PHASE_RETIRE_PENDING_LOCAL
            $state.state_hashes = New-StateHashes $branch $returnBranch
            Write-ControlState $state
            return (Invoke-RetireLocalDelete $state $branch)
        }
        if ($actual -ceq 'UNKNOWN') {
            Write-Bad "the leased remote delete failed and $Remote could not be re-read"
            Write-Host '        Whether the delete landed is therefore UNPROVEN, and this run will' -ForegroundColor Yellow
            Write-Host '        not guess: nothing local is deleted and the run is held open.' -ForegroundColor Yellow
            Write-Host "        Re-run when the remote answers: & '$script:ToolPath' -CanonicalPython '$(Resolve-CanonicalPython)' retire -Branch $branch -RepoRoot '$script:Root' -Apply" -ForegroundColor White
            Write-Host "        Otherwise escalate; the run is recorded at $script:StatePath" -ForegroundColor Yellow
            return $EXIT_BLOCKED
        }
        if ($actual -cne $remoteTip) {
            Write-Bad "lease refused: $Remote/$branch moved after this run proved it"
            Write-Host "        proved:  $remoteTip" -ForegroundColor Red
            Write-Host "        remote:  $actual" -ForegroundColor Red
            Write-Host '        Nothing was deleted, locally or remotely. The commits that arrived' -ForegroundColor Yellow
            Write-Host '        after the proof have never been shown to be contained in' -ForegroundColor Yellow
            Write-Host "        $Remote/$MasterRef, and a retirement proves that before it deletes." -ForegroundColor Yellow
            Write-Host "        Re-run to re-prove against the new tip:" -ForegroundColor Yellow
            Write-Host "          & '$script:ToolPath' -CanonicalPython '$(Resolve-CanonicalPython)' retire -Branch $branch -RepoRoot '$script:Root' -Apply" -ForegroundColor White
        } else {
            Write-Bad "the leased remote delete failed while $Remote/$branch still holds the proved tip"
            Write-Host '        The lease held; the push itself did not. Nothing was deleted.' -ForegroundColor Yellow
        }
        Close-ControlState $state $PHASE_ABORTED | Out-Null
        return $EXIT_BLOCKED
    }

    $published = Get-PublishedBranchSha $branch
    if ($published -cne 'ABSENT') {
        <# The push reported success and the ref is still there - the one claim
           this half makes is false, so it is not carried forward. Nothing local
           is deleted on a remote state that contradicts its own report. #>
        Write-Bad "push reported success but $Remote still holds refs/heads/$branch ($published)"
        Write-Host '        The local branch is NOT deleted: the remote half of the retirement' -ForegroundColor Yellow
        Write-Host '        is unproven, and a local delete on that evidence would be a guess.' -ForegroundColor Yellow
        Close-ControlState $state $PHASE_ABORTED | Out-Null
        return $EXIT_BLOCKED
    }
    Write-Ok "$Remote/$branch deleted under the lease on $remoteTip"
    $tracking = Get-RefSha ('refs/remotes/' + $Remote + '/' + $branch)
    if ($tracking) {
        Write-Warn "refs/remotes/$Remote/$branch still resolves locally at $tracking (stale tracking ref)"
    } else {
        Write-Ok "refs/remotes/$Remote/$branch pruned"
    }

    <# D18. From here the retirement is half published: the remote ref is gone and
       cannot be put back by this tool, so the run declares the partial state
       BEFORE the local delete is attempted rather than after it fails. #>
    $state.phase = $PHASE_RETIRE_PENDING_LOCAL
    $state.state_hashes = New-StateHashes $branch $returnBranch
    Write-ControlState $state
    Write-Ok "phase: $PHASE_RETIRE_PENDING_LOCAL"

    return (Invoke-RetireLocalDelete $state $branch)
}

function Invoke-RetireContinuation($state, [string]$branch) {
    <#
        D18's forward exit for a retirement whose remote half is published.

        What it re-proves is deliberately not the full state-hash set: a local
        `-d` refusal is repaired by making HEAD contain the tip - a merge or a
        fast-forward of the return branch - so binding HEAD or the return tip
        would refuse exactly the repair that unblocks the run, leaving a pending
        state with no forward exit, which is what D18 forbids.

        What must still hold is what the deletion depends on: the branch is still
        the tip this run proved, that tip is still contained in a freshly fetched
        origin/master, and the remote half is still gone.
    #>
    Set-BoundRunId $state
    $payload = Get-StatePayload $state
    $recorded = [string]$payload.branch
    if ($branch -and $branch -cne $recorded) {
        Write-Bad "the pending run is retiring '$recorded', not '$branch'"
        Write-Host '        A continuation continues its own run; it never adopts another name.' -ForegroundColor Yellow
        return $EXIT_ILLEGAL
    }
    if (-not $Apply) {
        Write-Step "retire $recorded (preview - continuation of $($state.run_id))"
        Write-Field 'RUN_PHASE' $PHASE_RETIRE_PENDING_LOCAL
        Write-Field 'RUN_LOCAL_TIP' ([string]$payload.local_tip)
        Write-Field 'RUN_REMOTE_TIP' ([string]$payload.remote_tip)
        Write-PlannedCommands @("git -C $script:Root branch -d $recorded")
        return (Complete-Preview @())
    }

    Write-Step "continue $($state.run_id) from $PHASE_RETIRE_PENDING_LOCAL"
    Write-Step "fetch --prune $Remote"
    Invoke-Git @('fetch', '--prune', $Remote) -AllowFail | Out-Null
    if (-not (Test-StateHashBinding $state 'retire' @('target_tip'))) {
        return $EXIT_BLOCKED
    }
    $problems = @()
    $originMaster = $Remote + '/' + $MasterRef
    $exclusiveLocal = Get-ExclusiveCount $originMaster ('refs/heads/' + $recorded)
    if ($exclusiveLocal -ne 0) {
        $problems += "local '$recorded' carries $exclusiveLocal commit(s) outside $originMaster"
        Write-Verdict -Key 'CONTAINMENT_LOCAL' -Ok $false -Detail (
            "$exclusiveLocal commit(s) in $originMaster..refs/heads/$recorded")
    } else {
        Write-Verdict -Key 'CONTAINMENT_LOCAL' -Ok $true -Detail (
            "0 commits in $originMaster..refs/heads/$recorded")
    }
    $published = Get-PublishedBranchSha $recorded
    if ($published -cne 'ABSENT') {
        $problems += "$Remote holds refs/heads/$recorded again ($published)"
        Write-Verdict -Key 'REMOTE_DELETED' -Ok $false -Detail "$Remote reports $published"
    } else {
        Write-Verdict -Key 'REMOTE_DELETED' -Ok $true -Detail "$Remote has no refs/heads/$recorded"
    }
    if ($problems.Count -gt 0) {
        Write-Host ''
        Write-Host "CONTINUATION BLOCKED ($($problems.Count)):" -ForegroundColor Red
        foreach ($problem in $problems) { Write-Host "  - $problem" -ForegroundColor Red }
        return $EXIT_BLOCKED
    }
    return (Invoke-RetireLocalDelete $state $recorded)
}

function Invoke-RetireInterrupted($state, [string]$branch) {
    <#
        A run whose process died between acquiring the lane and learning what its
        push did. RETIRING is the only phase where this tool does not know whether
        a published mutation happened, and the answer is not guessed from the
        phase: the remote is ASKED.

        Without this path the phase would be a dead end - `retire` refuses outside
        IDLE and `abort` refuses outside its pre-publication domain - and a dead
        end is what D18 forbids: continuation or escalation, never a run nobody
        can move.
    #>
    Set-BoundRunId $state
    $payload = Get-StatePayload $state
    $recorded = [string]$payload.branch
    $remoteTip = [string]$payload.remote_tip
    if ($branch -and $branch -cne $recorded) {
        Write-Bad "the interrupted run is retiring '$recorded', not '$branch'"
        Write-Host '        A continuation continues its own run; it never adopts another name.' -ForegroundColor Yellow
        return $EXIT_ILLEGAL
    }
    if (-not $Apply) {
        Write-Step "retire $recorded (preview - interrupted run $($state.run_id))"
        Write-Field 'RUN_PHASE' $PHASE_RETIRING
        Write-Field 'RUN_REMOTE_TIP' $remoteTip
        Write-PlannedCommands @(
            "git -C $script:Root fetch --prune $Remote",
            "git -C $script:Root ls-remote <push url> refs/heads/$recorded",
            "(gone -> finish the local half; still at $remoteTip -> close the run, nothing happened)"
        )
        return (Complete-Preview @())
    }

    Write-Step "resolve interrupted run $($state.run_id) at $PHASE_RETIRING"
    Write-Step "fetch --prune $Remote"
    Invoke-Git @('fetch', '--prune', $Remote) -AllowFail | Out-Null
    $published = Get-PublishedBranchSha $recorded
    Write-Field 'LEASE_EXPECTED' $remoteTip
    Write-Field 'LEASE_ACTUAL' $published

    if ($published -ceq 'UNKNOWN') {
        Write-Bad "$Remote could not be read, so whether the delete landed is UNPROVEN"
        Write-Host '        Nothing local is deleted and the run is held open.' -ForegroundColor Yellow
        return $EXIT_BLOCKED
    }
    if ($published -ceq 'ABSENT') {
        Write-Ok "$Remote no longer holds refs/heads/$recorded - the remote half is published"
        if (-not (Test-StateHashBinding $state 'retire' @('target_tip'))) {
            return $EXIT_BLOCKED
        }
        $state.phase = $PHASE_RETIRE_PENDING_LOCAL
        $state.state_hashes = New-StateHashes $recorded ([string]$payload.return_branch)
        Write-ControlState $state
        Write-Ok "phase: $PHASE_RETIRE_PENDING_LOCAL"
        return (Invoke-RetireLocalDelete $state $recorded)
    }
    if ($published -cne $remoteTip) {
        Write-Bad "$Remote/$recorded is at $published, not the $remoteTip this run proved"
        Write-Host '        The delete did not land and the tip has moved since; nothing this run' -ForegroundColor Yellow
        Write-Host '        proved still holds. The run is closed without any mutation.' -ForegroundColor Yellow
        Close-ControlState $state $PHASE_ABORTED | Out-Null
        return $EXIT_BLOCKED
    }
    Write-Ok "$Remote/$recorded still holds $remoteTip - nothing was deleted"
    Close-ControlState $state $PHASE_ABORTED | Out-Null
    Write-Host ''
    Write-Host 'The interrupted run published nothing. Start a fresh retirement, which' -ForegroundColor Gray
    Write-Host 'proves both containments again from a fresh fetch:' -ForegroundColor Gray
    Write-Host "  & '$script:ToolPath' -CanonicalPython '$(Resolve-CanonicalPython)' retire -Branch $recorded -RepoRoot '$script:Root' -Apply" -ForegroundColor White
    return $EXIT_OK
}

function Cmd-Retire {
    param([string]$branch)
    Assert-NoLegacyLock
    $state = Read-ControlState
    if ($null -ne $state -and [string]$state.operation_kind -ceq $KIND_RETIRE) {
        if ([string]$state.phase -ceq $PHASE_RETIRE_PENDING_LOCAL) {
            return (Invoke-RetireContinuation $state $branch)
        }
        if ([string]$state.phase -ceq $PHASE_RETIRING) {
            return (Invoke-RetireInterrupted $state $branch)
        }
    }
    <# retire never defaults to the checked-out branch. Every other command acts
       on the lane it is standing in; this one DELETES what it is given, so the
       branch has to be named out loud - and a default that could only ever name
       a branch this command refuses (a checked-out one) is a default that exists
       to be wrong. #>
    if (-not $script:BranchWasGiven) {
        Write-Bad 'retire requires -Branch <branch>; it never defaults to the checked-out branch'
        Write-Host '        The branch this command deletes is named explicitly, never inferred.' -ForegroundColor Yellow
        return $EXIT_ILLEGAL
    }
    Assert-Phase $state @($PHASE_IDLE) | Out-Null

    if (-not $Apply) {
        Write-Step "retire $branch (preview - nothing is mutated)"
        $verdict = Test-RetirePreconditions -Branch $branch
        Write-PlannedCommands (Get-RetirePlan $branch $verdict.RemoteTip)
        Write-Host ''
        Write-Host '  -Apply is the operator confirming intent. It proves all of this again' -ForegroundColor Gray
        Write-Host '  from a fresh fetch and leases the delete on the tip it proved (D13).' -ForegroundColor Gray
        return (Complete-Preview $verdict.Problems)
    }

    Write-Step "retire $branch (-Apply)"
    Write-Step "fetch --prune $Remote"
    $fetched = Invoke-Git @('fetch', '--prune', $Remote) -AllowFail
    if ($script:LastGitExit -ne 0) {
        Write-Bad "fetch --prune $Remote failed - nothing was deleted"
        Write-GitDetail $fetched
        return $EXIT_BLOCKED
    }
    <# D13's second proof. The preview's verdict is never carried in: this call
       re-measures both containments against the refs the fetch just moved, and
       the lease below is built from the tip THIS measurement saw. #>
    $verdict = Test-RetirePreconditions -Branch $branch -Fresh
    if ($verdict.Problems.Count -gt 0) {
        Write-Host ''
        Write-Host "RETIRE BLOCKED ($($verdict.Problems.Count)):" -ForegroundColor Red
        foreach ($problem in $verdict.Problems) { Write-Host "  - $problem" -ForegroundColor Red }
        Write-Host 'Nothing was deleted, locally or remotely.' -ForegroundColor Gray
        return $EXIT_BLOCKED
    }

    $returnBranch = Get-CheckedOutBranch
    $lease = New-RetireLease $branch $verdict.RemoteTip

    Write-Step 'acquire control state'
    $state = New-ControlState -Kind $KIND_RETIRE -Phase $PHASE_RETIRING `
        -Lane $script:Root -Branch $branch -ReturnBranch $returnBranch `
        -Hashes (New-StateHashes $branch $returnBranch) `
        -Extra ([ordered]@{
            local_tip  = [string]$verdict.LocalTip
            remote_tip = [string]$verdict.RemoteTip
            lease      = $lease
        })
    $state.run_id = $script:InvocationRunId
    if (-not (New-ControlStateAcquisition $state)) {
        Write-Bad "another run acquired the control state first: $script:StatePath"
        return $EXIT_BLOCKED
    }
    Set-BoundRunId $state
    Write-Ok "run $($state.run_id) acquired"
    Write-Field 'RETIRE_LOCAL_TIP' ([string]$verdict.LocalTip)
    Write-Field 'RETIRE_REMOTE_TIP' ([string]$verdict.RemoteTip)
    Write-Field 'RETIRE_LEASE' $lease

    return (Invoke-RetireRemoteDelete $state $branch)
}

# --- park ------------------------------------------------------------------

function Get-ParkPlan([string]$originMasterSha) {
    $originMaster = $Remote + '/' + $MasterRef
    $target = $originMasterSha
    if (-not $target) { $target = $originMaster }
    return @(
        "git -C $script:Root fetch --prune $Remote",
        "git -C $script:Root rev-parse --verify $originMaster",
        "git -C $script:Root switch --detach $target"
    )
}

function Test-ParkPreconditions {
    <# Remote-relative BASE plus HEAD. Policy (registered/clean/in-progress/IDLE)
       is Test-ParkPolicyBeforeFetch so a BLOCKED verdict can be claimed before
       fetch. #>
    param([switch]$Fresh)
    $problems = @()
    $qualifier = ''
    if (-not $Fresh) { $qualifier = ' (UNVERIFIED_FRESHNESS)' }
    $originMaster = $Remote + '/' + $MasterRef

    $baseSha = Get-RefSha ('refs/remotes/' + $originMaster)
    if (-not $baseSha) {
        if ($Fresh) {
            $problems += "cannot resolve $originMaster after fetch"
            Write-Verdict -Key 'BASE' -Ok $false -Detail "$originMaster does not resolve"
        } else {
            Write-Verdict -Key 'BASE' -Ok $false -Detail "$originMaster does not resolve$qualifier"
        }
    } else {
        Write-Verdict -Key 'BASE' -Ok $true -Detail "$originMaster at $baseSha$qualifier"
    }

    $head = Get-RefSha 'HEAD'
    $branch = Get-CheckedOutBranch
    if (-not $branch) {
        if ($baseSha -and $head -ceq $baseSha) {
            Write-Verdict -Key 'HEAD' -Ok $true -Detail "already detached at $originMaster ($head)"
        } else {
            Write-Verdict -Key 'HEAD' -Ok $true -Detail "detached at $head"
        }
    } else {
        Write-Verdict -Key 'HEAD' -Ok $true -Detail "on '$branch' at $head"
    }

    return [pscustomobject]@{ Problems = $problems; BaseSha = $baseSha }
}

function Test-ParkPolicyBeforeFetch {
    <# The proofs that refuse before fetch. BASE is not a pre-fetch policy
       failure: origin/master is resolved after the fetch. -SkipPhase is for a
       PARKING continuation, which is already a run. #>
    param([switch]$SkipPhase, [switch]$Fresh)
    $problems = @()
    Write-FetchEvidenceField -Fresh:$Fresh
    $registered = Get-RegisteredWorktree
    if ($null -eq $registered) {
        $problems += "RepoRoot '$script:Root' is not a registered worktree of this repository"
        Write-Verdict -Key 'REGISTERED' -Ok $false -Detail "not in git worktree list: $script:Root"
        return $problems
    }
    if ($registered.Bare) {
        $problems += "RepoRoot '$script:Root' is a bare repository, not a worktree"
        Write-Verdict -Key 'REGISTERED' -Ok $false -Detail "bare: $script:Root"
        return $problems
    }
    Write-Verdict -Key 'REGISTERED' -Ok $true -Detail $registered.Path

    if (Test-CleanWorktree) {
        Write-Verdict -Key 'WORKTREE' -Ok $true -Detail 'clean'
    } else {
        $problems += 'worktree has uncommitted changes'
        Write-Verdict -Key 'WORKTREE' -Ok $false -Detail 'has uncommitted changes'
    }

    $inProgress = Get-GitInProgressKind
    if ($inProgress) {
        $problems += "git $inProgress is in progress"
        Write-Verdict -Key 'GIT_IN_PROGRESS' -Ok $false -Detail $inProgress
    } else {
        Write-Verdict -Key 'GIT_IN_PROGRESS' -Ok $true -Detail 'none'
    }

    if (-not $SkipPhase) {
        $state = Read-ControlState
        $phase = $PHASE_IDLE
        if ($null -ne $state) { $phase = [string]$state.phase }
        if ($phase -cne $PHASE_IDLE) {
            $problems += "controller is not IDLE (phase '$phase')"
            Write-Verdict -Key 'PHASE' -Ok $false -Detail $phase
        } else {
            Write-Verdict -Key 'PHASE' -Ok $true -Detail $PHASE_IDLE
        }
    }
    return $problems
}

function Invoke-ParkDetach($state, [string]$sha) {
    <# Detach THIS worktree at the SHA this run resolved. Named-branch checkout
       is not a park mutation. On success the pending-close phase is persisted
       before any later step can crash, so abort cannot reoccupy the old branch. #>
    $payload = Get-StatePayload $state
    $returnBranch = [string]$payload.return_branch

    Write-Step "switch --detach $sha"
    $switched = Invoke-Git @('switch', '--detach', $sha) -AllowFail
    if ($script:LastGitExit -ne 0) {
        Write-Bad "switch --detach $sha failed - HEAD was not moved"
        Write-GitDetail $switched
        Write-Host "        The run stays at $PHASE_PARKING; abort may close it." -ForegroundColor Yellow
        Write-Host "        Verified continuation:" -ForegroundColor Yellow
        Write-Host "          & '$script:ToolPath' -CanonicalPython '$(Resolve-CanonicalPython)' park -RepoRoot '$script:Root' -Apply" -ForegroundColor White
        return $EXIT_ERROR
    }

    $state.phase = $PHASE_PARK_PENDING_CLOSE
    Set-PayloadField $payload 'parked_sha' $sha
    $state.state_hashes = New-StateHashes ([string]$payload.branch) $returnBranch
    $state.state_hashes.head = (Get-RefSha 'HEAD')
    Write-ControlState $state
    Write-Ok "phase: $PHASE_PARK_PENDING_CLOSE (detached at $sha)"

    return (Invoke-ParkClose $state $sha)
}

function Invoke-ParkClose($state, [string]$sha) {
    <# Prove the detach, then archive. Reached by a first attempt and by a
       verified continuation alike. Never checks out the vacated branch. #>
    $payload = Get-StatePayload $state
    $problems = @()

    Write-Step 'prove the park'
    if (-not (Test-DetachedAt $sha)) {
        $live = Get-RefSha 'HEAD'
        $branch = Get-CheckedOutBranch
        if ($branch) {
            $problems += "HEAD is on '$branch' at $live, not detached at $sha"
            Write-Verdict -Key 'DETACHED' -Ok $false -Detail "on '$branch'"
        } else {
            $problems += "HEAD is detached at $live, not the parked SHA $sha"
            Write-Verdict -Key 'DETACHED' -Ok $false -Detail "$live is not $sha"
        }
    } else {
        Write-Verdict -Key 'DETACHED' -Ok $true -Detail "HEAD $sha"
    }

    $originMaster = $Remote + '/' + $MasterRef
    $liveMaster = Get-RefSha ('refs/remotes/' + $originMaster)
    if ($liveMaster -and $liveMaster -cne $sha) {
        Write-Warn "$originMaster is now $liveMaster; this run parked $sha"
    }

    if (-not (Test-CleanWorktree)) {
        $problems += 'worktree is not clean after the park'
        Write-Verdict -Key 'WORKTREE' -Ok $false -Detail 'not clean'
    } else {
        Write-Verdict -Key 'WORKTREE' -Ok $true -Detail 'clean'
    }

    $inProgress = Get-GitInProgressKind
    if ($inProgress) {
        $problems += "git $inProgress is in progress after the park"
        Write-Verdict -Key 'GIT_IN_PROGRESS' -Ok $false -Detail $inProgress
    } else {
        Write-Verdict -Key 'GIT_IN_PROGRESS' -Ok $true -Detail 'none'
    }

    if ($problems.Count -gt 0) {
        Write-Host ''
        Write-Host "PARK POSTCONDITIONS FAILED ($($problems.Count)):" -ForegroundColor Red
        foreach ($problem in $problems) { Write-Host "  - $problem" -ForegroundColor Red }
        Write-Host "Run stays at $PHASE_PARK_PENDING_CLOSE; the vacated branch is not" -ForegroundColor Yellow
        Write-Host 'reoccupied. Re-run park -Apply to close, or escalate.' -ForegroundColor Yellow
        return $EXIT_BLOCKED
    }

    Write-Field 'PARKED_WORKTREE' $script:Root
    Write-Field 'PARKED_SHA' $sha
    Write-Field 'PARKED_FROM' ([string]$payload.return_branch)
    <# R3: written before the run closes, so a PARKED run always has its record. #>
    Write-ParkRecord $sha ([string]$payload.return_branch) ([string]$state.run_id)
    Close-ControlState $state $PHASE_PARKED | Out-Null
    Write-Host "phase: $PHASE_PARKED (run closed and archived)" -ForegroundColor Green
    return $EXIT_OK
}

function Invoke-ParkContinuation($state) {
    <# D18 forward exit after detach: prove clean detached HEAD at the recorded
       SHA and close. Never fetches (the SHA is already bound) and never checks
       out the vacated branch. #>
    Set-BoundRunId $state
    $payload = Get-StatePayload $state
    $recordedRoot = [string]$payload.lane
    $recordedSha = [string]$payload.parked_sha
    if (-not (Test-SameWorktreePath $recordedRoot $script:Root)) {
        Write-Bad "the pending run is parking '$recordedRoot', not '$script:Root'"
        Write-Host '        A continuation continues its own worktree; it never adopts another path.' -ForegroundColor Yellow
        return $EXIT_ILLEGAL
    }
    if (-not $Apply) {
        Write-Step "park $script:Root (preview - continuation of $($state.run_id))"
        Write-Field 'RUN_PHASE' $PHASE_PARK_PENDING_CLOSE
        Write-Field 'RUN_PARKED_SHA' $recordedSha
        Write-PlannedCommands @(
            "(prove HEAD is detached at $recordedSha and the worktree is clean, then archive)"
        )
        return (Complete-Preview @())
    }

    Write-Step "continue $($state.run_id) from $PHASE_PARK_PENDING_CLOSE"
    if (-not (Test-StateHashBinding $state 'park' @('head', 'index_state'))) {
        return $EXIT_BLOCKED
    }
    $problems = @()
    if (-not (Test-CleanWorktree)) {
        $problems += 'worktree is not clean'
        Write-Verdict -Key 'WORKTREE' -Ok $false -Detail 'has uncommitted changes'
    } else {
        Write-Verdict -Key 'WORKTREE' -Ok $true -Detail 'clean'
    }
    $inProgress = Get-GitInProgressKind
    if ($inProgress) {
        $problems += "git $inProgress is in progress"
        Write-Verdict -Key 'GIT_IN_PROGRESS' -Ok $false -Detail $inProgress
    } else {
        Write-Verdict -Key 'GIT_IN_PROGRESS' -Ok $true -Detail 'none'
    }
    if ($problems.Count -gt 0) {
        Write-Host ''
        Write-Host "CONTINUATION BLOCKED ($($problems.Count)):" -ForegroundColor Red
        foreach ($problem in $problems) { Write-Host "  - $problem" -ForegroundColor Red }
        return $EXIT_BLOCKED
    }
    return (Invoke-ParkClose $state $recordedSha)
}

function Invoke-ParkInterrupted($state) {
    <# PARKING: acquired, fetch/checkout may or may not have happened. Abort is
       still valid while HEAD has not detached. Continuation re-proves, fetches,
       and detaches; it never checks out the vacated branch. #>
    Set-BoundRunId $state
    $payload = Get-StatePayload $state
    $recordedRoot = [string]$payload.lane
    if (-not (Test-SameWorktreePath $recordedRoot $script:Root)) {
        Write-Bad "the interrupted run is parking '$recordedRoot', not '$script:Root'"
        Write-Host '        A continuation continues its own worktree; it never adopts another path.' -ForegroundColor Yellow
        return $EXIT_ILLEGAL
    }
    if (-not $Apply) {
        Write-Step "park $script:Root (preview - interrupted run $($state.run_id))"
        Write-Field 'RUN_PHASE' $PHASE_PARKING
        Write-PlannedCommands (Get-ParkPlan ([string]$payload.parked_sha))
        return (Complete-Preview @())
    }

    Write-Step "continue $($state.run_id) from $PHASE_PARKING"
    $policy = @(Test-ParkPolicyBeforeFetch -SkipPhase)
    if ($policy.Count -gt 0) {
        Write-Host ''
        Write-Host "PARK CONTINUATION BLOCKED ($($policy.Count)):" -ForegroundColor Red
        foreach ($problem in $policy) { Write-Host "  - $problem" -ForegroundColor Red }
        return $EXIT_BLOCKED
    }

    Write-Step "fetch --prune $Remote"
    $fetched = Invoke-Git @('fetch', '--prune', $Remote) -AllowFail
    if ($script:LastGitExit -ne 0) {
        Write-Bad "fetch --prune $Remote failed"
        Write-GitDetail $fetched
        return $EXIT_ERROR
    }
    $originMaster = $Remote + '/' + $MasterRef
    $baseSha = Get-RefSha ('refs/remotes/' + $originMaster)
    if (-not $baseSha) {
        Write-Bad "cannot resolve $originMaster after fetch"
        return $EXIT_ERROR
    }
    Set-PayloadField $payload 'parked_sha' $baseSha
    Write-ControlState $state

    if (Test-DetachedAt $baseSha) {
        Write-Ok "HEAD already detached at $baseSha"
        $state.phase = $PHASE_PARK_PENDING_CLOSE
        $state.state_hashes = New-StateHashes ([string]$payload.branch) ([string]$payload.return_branch)
        $state.state_hashes.head = $baseSha
        Write-ControlState $state
        return (Invoke-ParkClose $state $baseSha)
    }
    return (Invoke-ParkDetach $state $baseSha)
}

function Invoke-ParkAbort($state) {
    <# Close a PARKING run that has not detached. If this run already detached
       HEAD at the recorded parked SHA, abort is refused: that is pending-close,
       not restore, and the vacated branch is not reoccupied. #>
    $payload = Get-StatePayload $state
    $recordedSha = Get-PayloadField $payload 'parked_sha'
    $head = Get-RefSha 'HEAD'
    if ($recordedSha -and (Test-DetachedAt $recordedSha)) {
        Write-Bad "abort is not valid: HEAD is already detached at the parked SHA $recordedSha"
        Write-Host '        The vacated branch is not reoccupied. Continue:' -ForegroundColor Yellow
        Write-Host "          & '$script:ToolPath' -CanonicalPython '$(Resolve-CanonicalPython)' park -RepoRoot '$script:Root' -Apply" -ForegroundColor White
        return $EXIT_ILLEGAL
    }

    $recordedHead = ''
    if ($null -ne $state.state_hashes.PSObject.Properties['head']) {
        $recordedHead = [string]$state.state_hashes.head
    }
    if ($recordedHead -and $head -cne $recordedHead) {
        Write-Bad "HEAD is $head, not the recorded pre-park SHA $recordedHead"
        Write-Host '        Out-of-band Git is never adopted. Control state retained.' -ForegroundColor Yellow
        Write-Host '        Park abort never checks out the vacated branch.' -ForegroundColor Yellow
        return $EXIT_BLOCKED
    }
    if (-not (Test-CleanWorktree)) {
        Write-Bad 'worktree is not clean; park abort will not close over dirt'
        return $EXIT_BLOCKED
    }
    Close-ControlState $state $PHASE_ABORTED | Out-Null
    Write-Ok 'park aborted before detach; HEAD and the vacated branch are untouched'
    Write-Host "phase: $PHASE_ABORTED (run closed and archived)" -ForegroundColor Yellow
    return $EXIT_OK
}

function Cmd-Park {
    Assert-NoLegacyLock
    $state = Read-ControlState
    if ($null -ne $state -and [string]$state.operation_kind -ceq $KIND_PARK) {
        if ([string]$state.phase -ceq $PHASE_PARK_PENDING_CLOSE) {
            return (Invoke-ParkContinuation $state)
        }
        if ([string]$state.phase -ceq $PHASE_PARKING) {
            return (Invoke-ParkInterrupted $state)
        }
    }
    Assert-Phase $state @($PHASE_IDLE) | Out-Null

    $originMaster = $Remote + '/' + $MasterRef
    if (-not $Apply) {
        Write-Step "park $script:Root (preview - nothing is mutated)"
        $policy = @(Test-ParkPolicyBeforeFetch)
        $verdict = Test-ParkPreconditions
        Write-PlannedCommands (Get-ParkPlan $verdict.BaseSha)
        <# Missing origin/master is resolved after fetch, not a preview policy. #>
        $blocked = @($policy)
        return (Complete-Preview $blocked)
    }

    Write-Step "park $script:Root (-Apply)"
    $policy = @(Test-ParkPolicyBeforeFetch)
    if ($policy.Count -gt 0) {
        Write-Host ''
        Write-Host "PARK BLOCKED ($($policy.Count)):" -ForegroundColor Red
        foreach ($problem in $policy) { Write-Host "  - $problem" -ForegroundColor Red }
        Write-Host 'Nothing was fetched or checked out.' -ForegroundColor Gray
        return $EXIT_BLOCKED
    }

    <# Re-parking a parked worktree keeps where it returns to: its HEAD is
       detached, so the checked-out branch is empty, and the previous record is
       the only memory of the branch it came from. #>
    $returnBranch = Get-CheckedOutBranch
    if (-not $returnBranch) {
        $prior = Get-ReturnPosition
        if ($prior.Kind -ceq $RETURN_KIND_PARKED) { $returnBranch = $prior.ReturnBranch }
    }
    $branchForState = $returnBranch
    if (-not $branchForState) { $branchForState = $MasterRef }

    Write-Step 'acquire control state'
    $state = New-ControlState -Kind $KIND_PARK -Phase $PHASE_PARKING `
        -Lane $script:Root -Branch $branchForState -ReturnBranch $returnBranch `
        -Hashes (New-StateHashes $branchForState $returnBranch) `
        -Extra ([ordered]@{
            parked_sha = ''
            worktree   = $script:Root
        })
    $state.run_id = $script:InvocationRunId
    if (-not (New-ControlStateAcquisition $state)) {
        Write-Bad "another run acquired the control state first: $script:StatePath"
        return $EXIT_BLOCKED
    }
    Set-BoundRunId $state
    Write-Ok "run $($state.run_id) acquired"

    Write-Step "fetch --prune $Remote"
    $fetched = Invoke-Git @('fetch', '--prune', $Remote) -AllowFail
    if ($script:LastGitExit -ne 0) {
        Write-Bad "fetch --prune $Remote failed - HEAD was not moved"
        Write-GitDetail $fetched
        Write-Host "        The run stays at $PHASE_PARKING; abort may close it." -ForegroundColor Yellow
        return $EXIT_ERROR
    }

    $freshPolicy = @(Test-ParkPolicyBeforeFetch -SkipPhase -Fresh)
    $verdict = Test-ParkPreconditions -Fresh
    if ($freshPolicy.Count -gt 0) {
        Write-Host ''
        Write-Host "PARK BLOCKED after fetch ($($freshPolicy.Count)):" -ForegroundColor Red
        foreach ($problem in $freshPolicy) { Write-Host "  - $problem" -ForegroundColor Red }
        Write-Host "HEAD was not moved. The run stays at $PHASE_PARKING; abort may close it." -ForegroundColor Yellow
        return $EXIT_BLOCKED
    }
    $baseSha = [string]$verdict.BaseSha
    if (-not $baseSha) {
        Write-Bad "cannot resolve $originMaster after fetch"
        return $EXIT_ERROR
    }
    $payload = Get-StatePayload $state
    Set-PayloadField $payload 'parked_sha' $baseSha
    Write-ControlState $state

    if (Test-DetachedAt $baseSha) {
        Write-Ok "already detached at $originMaster ($baseSha) - park is idempotent"
        Write-ParkRecord $baseSha $returnBranch ([string]$state.run_id)
        Close-ControlState $state $PHASE_PARKED | Out-Null
        Write-Field 'PARKED_WORKTREE' $script:Root
        Write-Field 'PARKED_SHA' $baseSha
        Write-Host "phase: $PHASE_PARKED (run closed and archived)" -ForegroundColor Green
        return $EXIT_OK
    }

    return (Invoke-ParkDetach $state $baseSha)
}
