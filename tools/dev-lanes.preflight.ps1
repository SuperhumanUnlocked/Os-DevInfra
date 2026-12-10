# Internal sibling of tools/dev-lanes.ps1. Dot-sourced into the facade
# script scope so $script:* is shared. Not a public entry point.

function Test-HookActivation {
    $configured = Invoke-Git @('config', '--get', 'core.hooksPath') -AllowFail
    if ($script:LastGitExit -ne 0 -or ([string]$configured).Trim() -cne '.githooks') {
        Write-Bad 'master guards inactive: core.hooksPath must equal .githooks'
        return $false
    }
    foreach ($name in @('prepare-commit-msg', 'pre-push')) {
        $relative = '.githooks/' + $name
        $path = Join-Path $script:Root ('.githooks\' + $name)
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
            Write-Bad "master guard missing: $relative"
            return $false
        }
        $first = @(Get-Content -LiteralPath $path -TotalCount 1 -ErrorAction SilentlyContinue)
        if ($first.Count -ne 1 -or ([string]$first[0]).Trim() -cne '#!/bin/sh') {
            Write-Bad "master guard unusable: $relative must be POSIX sh"
            return $false
        }
        $stage = Invoke-Git @('ls-files', '--stage', '--', $relative) -AllowFail
        if ($script:LastGitExit -ne 0 -or ([string]$stage) -notmatch '^100755\s') {
            Write-Bad "master guard not versioned executable: $relative"
            return $false
        }
    }
    <# D12: hooks run only in their side-effect-free self-test mode. The previous
       smoke executed real policy code, which on master + break-glass appends the
       audit log - a write out of a read-only preflight. The marker line is
       required, so a hook that ignored the mode cannot pass as activated. #>
    $hadSelfTest = Test-Path Env:\OS_DEVINFRA_HOOK_SELFTEST
    $previousSelfTest = ''
    if ($hadSelfTest) { $previousSelfTest = $env:OS_DEVINFRA_HOOK_SELFTEST }
    $env:OS_DEVINFRA_HOOK_SELFTEST = '1'
    try {
        $probes = @(
            @{ Name = 'prepare-commit-msg'
               Call = @('hook', 'run', 'prepare-commit-msg', '--', 'NUL') },
            @{ Name = 'pre-push'
               Call = @('hook', 'run', '--to-stdin=NUL', 'pre-push', '--', 'origin', $Remote) }
        )
        foreach ($probe in $probes) {
            $reported = Invoke-Git $probe.Call -AllowFail
            if ($script:LastGitExit -ne 0) {
                Write-Bad "master guard unusable: $($probe.Name) self-test failed"
                return $false
            }
            $marker = 'OS_DEVINFRA_HOOK_SELFTEST ok hook=' + $probe.Name + ' guard=refs/heads/master'
            <# Windows PowerShell surfaces git's hook output as an ErrorRecord and
               Out-String hard-wraps it at the console width, so the marker arrives
               split across lines. Whitespace is normalised before matching; the
               whole marker is still required. #>
            $flat = ([string]$reported) -replace '\s+', ' '
            if ($flat -notmatch [regex]::Escape($marker)) {
                Write-Bad "master guard unusable: $($probe.Name) reported no self-test marker"
                return $false
            }
        }
    } finally {
        if ($hadSelfTest) { $env:OS_DEVINFRA_HOOK_SELFTEST = $previousSelfTest }
        else { Remove-Item Env:\OS_DEVINFRA_HOOK_SELFTEST -ErrorAction SilentlyContinue }
    }
    Write-Ok 'master guards active (.githooks, self-test mode)'
    return $true
}


function Test-TargetIntegrity([string]$branch) {
    <# D14. Three conditions on the INTEGRATION TARGET, proven after the fetch and
       before any further mutation. Every command here is read-only: rev-parse,
       rev-list, merge-base. The target was never tested before - the two
       Test-Ancestor call sites both measure the RETURN branch (concept 2.1). #>
    $originMaster = $Remote + '/' + $MasterRef
    $expectedUpstream = $Remote + '/' + $branch
    Write-Step "target integrity ($branch)"

    if (-not (Get-RefSha ('refs/heads/' + $branch))) {
        Write-Bad "target branch '$branch' does not resolve to a local branch"
        Write-Host "        Operator command: git -C $script:Root fetch $Remote ; git -C $script:Root branch $branch $expectedUpstream" -ForegroundColor Yellow
        return $false
    }

    $upstream = Invoke-Git @('rev-parse', '--abbrev-ref', '--symbolic-full-name', ($branch + '@{upstream}')) -AllowFail
    if ($script:LastGitExit -ne 0 -or -not $upstream) {
        Write-Bad "target '$branch' has no upstream; expected '$expectedUpstream'"
        Write-Host "        Operator command: git -C $script:Root push -u $Remote $branch" -ForegroundColor Yellow
        return $false
    }
    $upstream = ([string]$upstream).Trim()
    if ($upstream -cne $expectedUpstream) {
        Write-Bad "target '$branch' tracks '$upstream'; expected '$expectedUpstream'"
        if (Get-RefSha ('refs/remotes/' + $expectedUpstream)) {
            Write-Host "        Operator command: git -C $script:Root branch --set-upstream-to=$expectedUpstream $branch" -ForegroundColor Yellow
        } else {
            Write-Host "        Operator command: git -C $script:Root push -u $Remote $branch" -ForegroundColor Yellow
        }
        return $false
    }
    Write-Ok "target upstream: $upstream"

    $counts = Invoke-Git @('rev-list', '--left-right', '--count', ($branch + '...' + $upstream)) -AllowFail
    if ($script:LastGitExit -ne 0) {
        Write-Bad "cannot measure target '$branch' against '$upstream'"
        Write-Host "        Operator command: git -C $script:Root fetch $Remote" -ForegroundColor Yellow
        return $false
    }
    $parts = @(-split ([string]$counts))
    if ($parts.Count -ne 2) {
        Write-Bad "unreadable ahead/behind measurement for target '$branch' against '$upstream'"
        return $false
    }
    $ahead = [int]$parts[0]
    $behind = [int]$parts[1]
    if ($ahead -ne 0 -or $behind -ne 0) {
        Write-Bad "target '$branch' is not level with '$upstream' (ahead $ahead, behind $behind)"
        if ($ahead -gt 0) {
            Write-Host "        Operator command: git -C $script:Root push $Remote $branch" -ForegroundColor Yellow
        }
        if ($behind -gt 0) {
            Write-Host "        Operator command: git -C $script:Root fetch $Remote ${branch}:${branch}" -ForegroundColor Yellow
        }
        return $false
    }
    Write-Ok "target level with $upstream (ahead 0, behind 0)"

    if (-not (Get-RefSha ('refs/remotes/' + $originMaster))) {
        Write-Bad "cannot resolve $originMaster after fetch"
        Write-Host "        Operator command: git -C $script:Root fetch $Remote" -ForegroundColor Yellow
        return $false
    }
    if (-not (Test-Ancestor $originMaster $branch)) {
        $missing = Invoke-Git @('rev-list', '--count', ($branch + '..' + $originMaster)) -AllowFail
        if ($script:LastGitExit -ne 0) { $missing = '?' }
        Write-Bad "target '$branch' does not contain $originMaster ($missing commit(s) missing) - SYNC REQUIRED"
        Write-Host "        Operator command (master.md 2.10.6, in the worktree holding '$branch'):" -ForegroundColor Yellow
        Write-Host "          git fetch $Remote ; git merge --no-ff --no-commit $originMaster ; git commit --no-edit ; git push" -ForegroundColor Yellow
        return $false
    }
    Write-Ok "target contains $originMaster"
    return $true
}

function Test-ReturnBranchFreshness([string]$returnBranch) {
    $originMaster = $Remote + '/' + $MasterRef
    Write-Step "classify return branch against $originMaster"
    $old = Invoke-Git @('rev-parse', $returnBranch) -AllowFail
    if ($script:LastGitExit -ne 0) {
        Write-Bad "cannot resolve return branch '$returnBranch'"
        return $false
    }
    Invoke-Git @('rev-parse', '--verify', $originMaster) -AllowFail | Out-Null
    if ($script:LastGitExit -ne 0) {
        Write-Bad "cannot resolve $originMaster after fetch"
        return $false
    }
    if (Test-Ancestor $originMaster $returnBranch) {
        Write-Ok "return branch contains $originMaster (ancestry A)"
        return $true
    }
    if (-not (Test-Ancestor $returnBranch $originMaster)) {
        Write-Bad "return branch '$returnBranch' diverges from $originMaster - SYNC REQUIRED"
        Write-Host "        Operator command: git -C $script:Root merge --no-ff --no-commit $originMaster" -ForegroundColor Yellow
        return $false
    }

    Write-Step "fast-forward stale return branch '$returnBranch'"
    Invoke-Git @('merge', '--ff-only', $originMaster) -AllowFail | Out-Null
    if ($script:LastGitExit -ne 0) {
        Write-Bad 'return branch fast-forward failed; no recovery mutation attempted'
        Write-Host "        Operator command: git -C $script:Root merge --ff-only $originMaster" -ForegroundColor Yellow
        return $false
    }
    $new = Invoke-Git @('rev-parse', $returnBranch)
    Write-Warn "return branch fast-forwarded $old -> $new (not pushed)"
    Write-Bad 'RETRY REQUIRED - integration did not continue in this PowerShell process'
    return $false
}

function Get-ValidatedReturnBranch($state) {
    $payload = Get-StatePayload $state
    if ($null -eq $payload) { return '' }
    if ($null -eq $payload.PSObject.Properties['return_branch']) { return '' }
    $candidate = ([string]$payload.return_branch).Trim()
    if (-not (Test-LocalBranch $candidate)) { return '' }
    return $candidate
}

function Get-RunReturnTarget($state) {
    <# Where an integrate run goes back to, as the run RECORDED it (BL-147 AP-5d).
       A run opened from a branch returns to that branch; a run opened from a
       parked worktree returns to the parked SHA, detached. $null means the state
       names neither - a refusal, never a guess. #>
    $payload = Get-StatePayload $state
    if ($null -eq $payload) { return $null }
    if ((Get-PayloadField $payload 'return_position') -ceq $RETURN_KIND_PARKED) {
        $sha = Get-PayloadField $payload 'return_sha'
        if ($sha -cnotmatch '^[0-9a-f]{40}$') { return $null }
        return [pscustomobject]@{ Kind = $RETURN_KIND_PARKED; Branch = ''; Sha = $sha }
    }
    $branch = Get-ValidatedReturnBranch $state
    if (-not $branch) { return $null }
    return [pscustomobject]@{ Kind = $RETURN_KIND_BRANCH; Branch = $branch; Sha = '' }
}

function Invoke-AbortContract($state) {
    <#
        D16 in one place, so the explicit `abort` command and every failure path
        of `prepare` restore identically instead of two dialects drifting apart.

        (1) merge --abort, TOLERATED when no merge is open: a merge that failed
            before git recorded MERGE_HEAD (an index lock, an untracked file in
            the way) leaves nothing to abort, and treating that as a failure
            would strand the run one step short of a clean restore.
        (2) switch to the RECORDED return branch - never the branch that happens
            to be checked out, never the integration target.
        (3) prove it: tip == the pre-run SHA the run recorded, worktree clean.
            Abort is not journal deletion; without this it would only be a claim.
        (4) only then close and archive.

        Any failure returns $false with the control state PRESERVED, because a
        worktree that could not be proven restored is exactly the state a
        recovery needs to still be able to read. No reset --hard (D17).
    #>
    $target = Get-RunReturnTarget $state
    if ($null -eq $target) {
        Write-Bad 'control state has no valid return position (non-master return branch or parked SHA)'
        Write-Host "        Control state retained: $script:StatePath" -ForegroundColor Yellow
        return $false
    }
    $returnBranch = $target.Branch

    if (Test-Path -LiteralPath (Join-Path (Get-WorktreeGitDir) 'MERGE_HEAD')) {
        $aborted = Invoke-Git @('merge', '--abort') -AllowFail
        if ($script:LastGitExit -ne 0) {
            Write-Bad 'merge --abort failed; control state retained for recovery'
            foreach ($line in ($aborted -split "`n")) {
                if ($line.Trim()) { Write-Host "        $($line.Trim())" -ForegroundColor Gray }
            }
            Write-Host "        Manual recovery required in $script:Root" -ForegroundColor Yellow
            return $false
        }
        Write-Ok 'merge aborted'
    } else {
        Write-Ok 'no merge in progress (merge --abort not required)'
    }

    if ($target.Kind -ceq $RETURN_KIND_PARKED) {
        <# BL-147 AP-5d: a run opened from a parked worktree goes back to being
           parked - detached at the SHA it was parked at - and never onto a branch
           it did not start on. The same proof shape: position, then clean. #>
        Invoke-Git @('switch', '--detach', $target.Sha) -AllowFail | Out-Null
        $problems = @()
        if ($script:LastGitExit -ne 0 -or -not (Test-DetachedAt $target.Sha)) {
            $problems += "HEAD is not detached at the recorded park SHA $($target.Sha)"
        }
        if (-not (Test-CleanWorktree)) { $problems += 'worktree is not clean after restore' }
        if ($problems.Count -gt 0) {
            Write-Bad 'abort could not PROVE the parked position was restored'
            foreach ($problem in $problems) { Write-Host "        $problem" -ForegroundColor Red }
            Write-Host "        Control state retained for recovery: $script:StatePath" -ForegroundColor Yellow
            return $false
        }
        Write-Ok "back at the parked position $($target.Sha), worktree clean"
        Close-ControlState $state $PHASE_ABORTED | Out-Null
        return $true
    }

    Invoke-Git @('switch', $returnBranch) -AllowFail | Out-Null
    if ($script:LastGitExit -ne 0 -or (Get-CheckedOutBranch) -cne $returnBranch) {
        Write-Bad "could not restore return branch '$returnBranch'"
        Write-Host "        Control state retained for recovery: $script:StatePath" -ForegroundColor Yellow
        Write-Host "        Manual recovery required: git -C $script:Root switch $returnBranch" -ForegroundColor Yellow
        return $false
    }
    Write-Ok "back on $returnBranch"

    $recorded = ''
    if ($null -ne $state.state_hashes.PSObject.Properties['return_tip']) {
        $recorded = [string]$state.state_hashes.return_tip
    }
    $problems = @()
    if (-not $recorded) {
        $problems += 'the run recorded no pre-run SHA for the return branch'
    } else {
        $live = Get-RefSha ('refs/heads/' + $returnBranch)
        if ($live -cne $recorded) {
            $problems += "'$returnBranch' is at $live, not the recorded pre-run SHA $recorded"
        }
    }
    if (-not (Test-CleanWorktree)) { $problems += 'worktree is not clean after restore' }

    if ($problems.Count -gt 0) {
        Write-Bad 'abort could not PROVE the pre-run state was restored'
        foreach ($problem in $problems) { Write-Host "        $problem" -ForegroundColor Red }
        Write-Host "        Control state retained for recovery: $script:StatePath" -ForegroundColor Yellow
        return $false
    }
    Write-Ok "return branch verified at pre-run SHA $recorded, worktree clean"

    Close-ControlState $state $PHASE_ABORTED | Out-Null
    return $true
}

function Test-MaintenanceBranch {
    <# Branch naming: Lane<n>_<Type>_BL<number>_<BL_name>. Authorization comes
       from the <Type> segment only, so a BL whose name happens to contain
       "Maintenance" cannot self-authorize. #>
    param([string]$branch)
    $segments = $branch -split '_'
    if ($segments.Count -lt 2) { return $false }
    return ($segments[1] -ceq 'Maintenance')
}

function Invoke-DepSurface {
    param([string]$branch, [string]$base, [switch]$Quiet)
    $py = Resolve-CanonicalPython
    if (-not (Test-Path -LiteralPath $py)) {
        if (-not $Quiet) {
            Write-Warn "canonical python not found ($py) - dependency surface NOT checked"
        }
        return 'UNKNOWN'
    }
    <# Diff the branch under integration, never the worktree HEAD - the primary
       worktree usually holds a different branch while integrating a foreign lane.
       The base is supplied by the caller and is never local master: a stale local
       master attributes master's own dependency commits to the lane (concept 2.3). #>
    $run = Invoke-CanonicalPython -Quiet -Arguments @('-m', 'os_devinfra.devtools.dep_surface', '--repo-root', $script:Root,
                     '--ref-range', "$base..$branch")
    $code = $run.Code
    if (-not $Quiet) {
        foreach ($l in $run.Lines) { Write-Host "      $l" -ForegroundColor Gray }
    }
    if ($code -eq 0) { return 'CLEAN' }
    if ($code -eq 1) { return 'UNDECLARED' }
    return 'UNKNOWN'
}

function Get-DepSurfaceVerdict {
    <# The dependency-surface classification, with no output and no policy.

       Extracted so `status` and `prepare` cannot drift into two opinions: the
       gate below and the projection in Cmd-Status both read THIS verdict.
       CLEAN | DECLARED_MAINTENANCE | UNDECLARED | UNKNOWN - the Maintenance
       token is what separates the second from the third. #>
    param([string]$branch, [string]$base, [switch]$Quiet)
    $verdict = Invoke-DepSurface -branch $branch -base $base -Quiet:$Quiet
    if ($verdict -eq 'UNDECLARED' -and (Test-MaintenanceBranch -branch $branch)) {
        return 'DECLARED_MAINTENANCE'
    }
    return $verdict
}

function Get-DepSurfaceProblem {
    <# One decision shared by the advisory preflight run and the binding
       post-fetch run. Maintenance-token semantics are unchanged. Returns '' when
       the surface is acceptable, otherwise the problem text. #>
    param([string]$branch, [string]$base)
    $range = $base + '..' + $branch
    $verdict = Get-DepSurfaceVerdict -branch $branch -base $base
    if ($verdict -eq 'CLEAN') {
        Write-Ok "dependency surface CLEAN ($range)"
        return ''
    }
    if ($verdict -eq 'DECLARED_MAINTENANCE') {
        Write-Ok "dependency surface UNDECLARED but branch is a Maintenance lane ($range)"
        return ''
    }
    if ($verdict -eq 'UNDECLARED') {
        Write-Bad "UNDECLARED_DEPENDENCY_MAINTENANCE on $range (use a Lane<n>_Maintenance_... branch)"
        return 'UNDECLARED_DEPENDENCY_MAINTENANCE'
    }
    Write-Bad "dependency surface could not be determined on $range"
    return 'dependency surface could not be determined'
}

function Invoke-Provenance {
    <# Provenance runs as a controller-owned Python child: the central
       invoker prepends the lane root on PYTHONPATH for the child and
       restores the parent environment afterwards. Quiet so a PASS stays
       silent; failure lines are relayed here, matching the previous
       non-PASS visibility. Missing canonical Python is already Write-Bad
       inside the invoker (Code -1) and remains non-PASS. #>
    $run = Invoke-CanonicalPython @(
        '-m', 'os_devinfra.devtools.provenance',
        '--lane-root', $script:Root, '--tool-root', $script:ToolRoot
    ) -Quiet
    if ($run.Code -ne 0) {
        foreach ($l in $run.Lines) { Write-Host "      $l" -ForegroundColor Gray }
        return $false
    }
    return $true
}

# ============================================================================
# preflight
# ============================================================================

function Invoke-Preflight {
    param([string]$branch)
    $problems = @()

    Write-Step "preflight ($branch)"

    if (-not $branch) {
        $problems += 'no target branch: HEAD is detached and no -Branch was given'
        Write-Bad 'no target branch: HEAD is detached and no -Branch was given - name it: -Branch <lane branch>'
    }

    <# BL-147 AP-5d (PL R3). A parked worktree IS a valid return position: the
       park record says where it stands, and the run returns there - detached -
       on abort and on release. A detached HEAD the tool did not park is not:
       nothing says where it belongs, and the fix is a tool command, not git. #>
    $position = Get-ReturnPosition
    $returnBranch = $position.Branch
    if ($position.Kind -ceq $RETURN_KIND_PARKED) {
        $to = $position.ReturnBranch
        if (-not $to) { $to = '(no return branch recorded)' }
        Write-Ok "return position: parked at $($position.ParkedSha) (parked from $to)"
        foreach ($stale in @($position.Stale)) { Write-Warn "RETURN_STALE - $stale" }
    } elseif ($position.Kind -ceq $RETURN_KIND_DETACHED) {
        $problems += 'integration worktree is detached with no valid park record; no return position'
        Write-Bad 'integration worktree is detached with no valid park record; no return position'
        foreach ($problem in @($position.Problems)) { Write-Host "        $problem" -ForegroundColor Yellow }
        Write-Host "        Record it first: & '$script:ToolPath' -CanonicalPython '$(Resolve-CanonicalPython)' park -RepoRoot '$script:Root' -Apply" -ForegroundColor White
    } elseif ($returnBranch -ceq $MasterRef) {
        $problems += "$MasterRef is already checked out in the integration worktree"
        Write-Bad "$MasterRef is already checked out in the integration worktree"
    } elseif (-not (Test-LocalBranch $returnBranch)) {
        $problems += "return branch '$returnBranch' is not a valid local branch"
        Write-Bad "return branch '$returnBranch' is not a valid local branch"
    } else {
        Write-Ok "return branch: $returnBranch"
    }

    if (Test-CleanWorktree) { Write-Ok 'worktree clean' }
    else { $problems += 'worktree has uncommitted changes'; Write-Bad 'worktree has uncommitted changes' }

    if (-not (Test-HookActivation)) { $problems += 'master guards inactive or unusable' }

    <# A target that does not exist has no upstream either, and reporting only the
       missing upstream sends the operator to the wrong repair (concept 2.7 cause
       collapse). The real cause is named first; the same text is what the D14
       gate reports post-fetch. #>
    if (-not (Get-RefSha ('refs/heads/' + $branch))) {
        $problems += "target branch '$branch' does not resolve to a local branch"
        Write-Bad "target branch '$branch' does not resolve to a local branch"
    } else {
        $upstream = Invoke-Git @('rev-parse', '--abbrev-ref', '--symbolic-full-name', ($branch + '@{upstream}')) -AllowFail
        if ($script:LastGitExit -ne 0 -or -not $upstream) {
            $problems += "branch '$branch' has no upstream"
            Write-Bad "branch '$branch' has no upstream"
        } else {
            Write-Ok "upstream: $upstream"
            $ahead = Invoke-Git @('rev-list', '--count', ($upstream + '..' + $branch))
            if ([int]$ahead -gt 0) {
                $problems += "$ahead unpushed commit(s) on '$branch'"
                Write-Bad "$ahead unpushed commit(s) on '$branch'"
            } else {
                Write-Ok 'no unpushed commits'
            }
        }
    }

    $occupant = Get-MasterOccupant
    if ($occupant) {
        $occResolved = (Resolve-Path -LiteralPath $occupant -ErrorAction SilentlyContinue)
        $isSelf = $false
        if ($occResolved) { $isSelf = ($occResolved.Path -eq $script:Root) }
        if (-not $isSelf) {
            $problems += "$MasterRef is checked out in $occupant"
            Write-Bad "$MasterRef is checked out in $occupant"
        } else {
            $problems += "$MasterRef is already checked out in the integration worktree"
            Write-Bad "$MasterRef is already checked out in the integration worktree"
        }
    } else {
        Write-Ok "$MasterRef unoccupied"
    }

    $existing = Read-ControlState
    if ($null -ne $existing) {
        $holder = [string]$existing.operation_kind
        $existingPayload = Get-StatePayload $existing
        if ($null -ne $existingPayload) { $holder = [string]$existingPayload.lane }
        $problems += "active run '$($existing.run_id)' held by '$holder' (phase $($existing.phase))"
        Write-Bad "active run '$($existing.run_id)' held by '$holder' (phase $($existing.phase))"
    } else {
        Write-Ok 'no active run'
    }

    <# Advisory occurrence: preflight runs before the fetch, so origin/master may
       lag the real remote. prepare re-runs this as the binding verdict once the
       fetch has landed. #>
    $depProblem = Get-DepSurfaceProblem -branch $branch -base ($Remote + '/' + $MasterRef)
    if ($depProblem) { $problems += $depProblem }

    if (Invoke-Provenance) { Write-Ok 'provenance PASS' }
    else { $problems += 'provenance FAIL'; Write-Bad 'provenance FAIL' }

    if ($problems.Count -gt 0) {
        Write-Host ""
        Write-Host "PREFLIGHT BLOCKED ($($problems.Count)):" -ForegroundColor Red
        foreach ($p in $problems) { Write-Host "  - $p" -ForegroundColor Red }
        return $false
    }
    Write-Host "PREFLIGHT OK" -ForegroundColor Green
    return $true
}
