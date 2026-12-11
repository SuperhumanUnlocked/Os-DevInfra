# Internal sibling of tools/dev-lanes.ps1. Dot-sourced into the facade
# script scope so $script:* is shared. Not a public entry point.

function Get-Worktrees {
    <# Every worktree of this repository, in git's own order.

       `git worktree list` is the enumeration source (master.md 2.10.5): there is
       no lane-state document, and a lane IS a worktree. Reading it means a lane
       added or removed outside this tool appears without anyone updating a list. #>
    $raw = Invoke-Git @('worktree', 'list', '--porcelain')
    $items = @()
    $current = $null
    foreach ($line in ($raw -split "`n")) {
        $t = $line.Trim()
        if ($t.StartsWith('worktree ')) {
            if ($null -ne $current) { $items += $current }
            # git prints forward slashes even on Windows; normalise so the
            # block header and ROOT are visibly the same kind of path.
            $reported = $t.Substring(9)
            try { $reported = [System.IO.Path]::GetFullPath($reported) } catch { }
            $current = [pscustomobject]@{
                Path = $reported; Branch = ''; Detached = $false; Bare = $false
            }
        } elseif ($null -ne $current) {
            if ($t -ceq 'bare') { $current.Bare = $true }
            elseif ($t -ceq 'detached') { $current.Detached = $true }
            elseif ($t.StartsWith('branch refs/heads/')) {
                $current.Branch = $t.Substring(18)
            }
        }
    }
    if ($null -ne $current) { $items += $current }
    return $items
}

function Get-FetchEvidence {
    <# What this repository can actually PROVE about its own freshness.

       FETCH_HEAD's mtime is the only local record that a fetch ran at all. It
       does not prove WHICH refs were fetched, and nothing local can - so the
       field is named after the evidence rather than after the conclusion, and a
       missing FETCH_HEAD reports UNPROVEN instead of implying currency
       (concept 2.10, IST honesty). #>
    $path = Join-Path (Get-CommonDir) 'FETCH_HEAD'
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        return [pscustomobject]@{ Proven = $false; Stamp = ''; Age = '' }
    }
    $written = (Get-Item -LiteralPath $path).LastWriteTimeUtc
    $span = ([DateTime]::UtcNow - $written)
    $age = '{0}h{1:00}m' -f [int]$span.TotalHours, $span.Minutes
    return [pscustomobject]@{
        Proven = $true
        Stamp  = $written.ToString('yyyy-MM-ddTHH:mm:ssZ')
        Age    = $age
    }
}

function Get-AheadBehind([string]$branch, [string]$other) {
    <# "<behind> <ahead>" measured with the symmetric range, so one call answers
       both directions and neither is inferred from the other. #>
    $raw = Invoke-Git @('rev-list', '--left-right', '--count', ($other + '...' + $branch)) -AllowFail
    if ($script:LastGitExit -ne 0) { return $null }
    $parts = ([string]$raw).Trim() -split '\s+'
    if ($parts.Count -lt 2) { return $null }
    return [pscustomobject]@{ Behind = [int]$parts[0]; Ahead = [int]$parts[1] }
}

function Get-ExclusiveCount([string]$base, [string]$branch) {
    $raw = Invoke-Git @('rev-list', '--count', ($base + '..' + $branch)) -AllowFail
    if ($script:LastGitExit -ne 0) { return -1 }
    return [int](([string]$raw).Trim())
}

function Get-BranchType([string]$branch) {
    <# Lane<n>_<Type>_BL<number>_<name>; the type segment and nothing else. This
       is a NAME token, never an authorization - see the DECLARED line. #>
    if (-not $branch) { return 'NONE' }
    if ($branch -ceq $MasterRef) { return 'master' }
    $segments = $branch -split '_'
    if ($segments.Count -lt 2) { return 'UNSTRUCTURED' }
    return $segments[1]
}

function Write-Field([string]$key, [string]$value) {
    <# One short KEY: value per line. A console that hard-wraps long output
       mid-phrase must never be able to merge or split a fact, so no two facts
       ever share a line. #>
    Write-Host ("  {0}: {1}" -f $key, $value)
}

function Write-LaneBlock($worktree, $fresh, $state) {
    Write-Host ""
    Write-Host ("=== worktree " + $worktree.Path + " ===") -ForegroundColor Cyan

    # D7 in the output, not just in the code: a reader must be able to see which
    # lines git asserted and which ones this tool concluded.
    Write-Host "  -- observed (git) --" -ForegroundColor DarkGray
    $branch = $worktree.Branch
    if ($worktree.Bare) {
        Write-Field 'BRANCH' '(bare)'
        return
    }
    if ($worktree.Detached -or -not $branch) {
        Write-Field 'BRANCH' 'DETACHED'
        Write-Field 'HEAD_SHA' (Invoke-Git @('rev-parse', 'HEAD') -At $worktree.Path)
        Write-Field 'NOTE' 'detached HEAD carries no lane verdicts'
        return
    }

    Write-Field 'BRANCH' $branch
    Write-Field 'BRANCH_TYPE' (Get-BranchType $branch)

    $porcelain = Invoke-Git @('--no-optional-locks', 'status', '--porcelain') -At $worktree.Path
    if ([string]::IsNullOrWhiteSpace($porcelain)) {
        Write-Field 'WORKTREE_STATE' 'CLEAN'
    } else {
        $count = @($porcelain -split "`n" | Where-Object { $_.Trim() }).Count
        Write-Field 'WORKTREE_STATE' ("DIRTY ($count entr" + $(if ($count -eq 1) { 'y' } else { 'ies' }) + ")")
    }

    $head = Get-RefSha ('refs/heads/' + $branch)
    Write-Field 'HEAD_SHA' $head

    $upstream = Invoke-Git @('rev-parse', '--abbrev-ref', ($branch + '@{upstream}')) -AllowFail
    if ($script:LastGitExit -ne 0) { $upstream = '' }
    $upstream = ([string]$upstream).Trim()
    if (-not $upstream) {
        Write-Field 'UPSTREAM' 'NONE'
    } else {
        Write-Field 'UPSTREAM' $upstream
        $upstreamSha = Get-RefSha $upstream
        if (-not $upstreamSha) {
            Write-Field 'UPSTREAM_SHA' 'UNRESOLVABLE'
        } else {
            Write-Field 'UPSTREAM_SHA' $upstreamSha
        }
        $expected = $Remote + '/' + $branch
        if ($upstream -cne $expected) {
            Write-Field 'UPSTREAM_EXPECTED' ($expected + ' (MISMATCH)')
        }
    }

    # Local master is never a base: a stale local master silently rewrites every
    # verdict below (concept 2.3); a skipped sync is how that went wrong before.
    $originMaster = $Remote + '/' + $MasterRef
    $originMasterSha = Get-RefSha $originMaster
    Write-Field 'ORIGIN_MASTER' $originMaster
    if (-not $originMasterSha) {
        Write-Field 'ORIGIN_MASTER_SHA' 'UNRESOLVABLE'
    } else {
        Write-Field 'ORIGIN_MASTER_SHA' $originMasterSha
    }

    Write-Host "  -- derived (computed here) --" -ForegroundColor DarkGray
    # Every verdict from here down is remote-relative, so each one carries the
    # freshness qualifier rather than trusting the reader to remember it.
    $qualifier = ''
    if (-not $fresh.Proven) { $qualifier = ' (UNVERIFIED_FRESHNESS)' }

    if ($branch -ceq $MasterRef) {
        Write-Field 'LANE_VERDICTS' 'n/a (master is not a lane branch)'
    } elseif (-not $originMasterSha) {
        Write-Field 'LANE_VERDICTS' ('UNDERIVABLE (no ' + $originMaster + ')' + $qualifier)
    } else {
        if ($upstream) {
            $tracking = Get-AheadBehind $branch $upstream
            if ($null -eq $tracking) {
                Write-Field 'UPSTREAM_STATE' ('UNMEASURABLE' + $qualifier)
            } elseif ($tracking.Ahead -eq 0 -and $tracking.Behind -eq 0) {
                Write-Field 'UPSTREAM_STATE' ('LEVEL' + $qualifier)
            } else {
                Write-Field 'UPSTREAM_STATE' (
                    ('AHEAD {0} BEHIND {1}' -f $tracking.Ahead, $tracking.Behind) + $qualifier)
            }
        }

        $exclusiveLocal = Get-ExclusiveCount $originMaster $branch
        Write-Field 'EXCLUSIVE_COMMITS' ([string]$exclusiveLocal + $qualifier)

        $contains = Test-Ancestor $originMaster ('refs/heads/' + $branch)
        if ($contains) {
            Write-Field 'CONTAINS_ORIGIN_MASTER' ('yes' + $qualifier)
        } else {
            Write-Field 'CONTAINS_ORIGIN_MASTER' ('no' + $qualifier)
        }

        # A branch that is behind origin/master but carries no unmerged work is
        # exempt from the sync and goes straight to retirement (master.md 2.10.5,
        # retirement-pending exemption). The two verdicts are therefore exclusive.
        if ((-not $contains) -and $exclusiveLocal -gt 0) {
            Write-Field 'SYNC_REQUIRED' ('yes' + $qualifier)
        } else {
            Write-Field 'SYNC_REQUIRED' ('no' + $qualifier)
        }

        # Retirement needs the double containment proof of master.md 2.10.6:
        # the local tip AND the remote tip each carry zero commits outside
        # origin/master. An unpushed local-only branch is deliberately not
        # eligible - there is no remote tip to prove anything about.
        $remoteRef = $Remote + '/' + $branch
        $remoteSha = Get-RefSha $remoteRef
        if ($exclusiveLocal -ne 0) {
            Write-Field 'RETIREMENT_ELIGIBLE' ('no (local carries ' + $exclusiveLocal + ' exclusive)' + $qualifier)
        } elseif (-not $remoteSha) {
            Write-Field 'RETIREMENT_ELIGIBLE' ('no (no ' + $remoteRef + ' to prove)' + $qualifier)
        } else {
            $exclusiveRemote = Get-ExclusiveCount $originMaster $remoteRef
            if ($exclusiveRemote -eq 0) {
                Write-Field 'RETIREMENT_ELIGIBLE' ('yes' + $qualifier)
            } else {
                Write-Field 'RETIREMENT_ELIGIBLE' ('no (remote carries ' + $exclusiveRemote + ' exclusive)' + $qualifier)
            }
        }

        $dep = Get-DepSurfaceVerdict -branch $branch -base $originMaster -Quiet
        Write-Field 'DEP_SURFACE' ($dep + $qualifier)
    }

    $payload = Get-StatePayload $state
    if ($null -eq $state) {
        Write-Field 'PHASE' $PHASE_IDLE
    } elseif ($null -eq $payload) {
        Write-Field 'PHASE' ([string]$state.phase + ' (kind ' + [string]$state.operation_kind + ', not interpretable here)')
    } elseif ([string]$payload.branch -ceq $branch) {
        Write-Field 'PHASE' ([string]$state.phase + ' (this branch)')
    } else {
        Write-Field 'PHASE' ([string]$state.phase + ' (holder: ' + [string]$payload.branch + ')')
    }
}

function Write-RunStateFields($state) {
    <# The control state, one fact per line. Field names say RUN, not LOCK:
       the artifact is a run's control state (concept 2.11). #>
    Write-Field 'RUN_STATE_FILE' $script:StatePath
    $legacy = Get-LegacyLockPath
    if (Test-Path -LiteralPath $legacy) {
        Write-Field 'LEGACY_LOCK' ('PRESENT - migration required: ' + $legacy)
    }
    if ($null -eq $state) {
        Write-Field 'PHASE_SOURCE' 'control state (absent)'
        return
    }
    Write-Field 'PHASE_SOURCE' 'control state'
    Write-Field 'RUN_ID' ([string]$state.run_id)
    Write-Field 'OPERATION' ([string]$state.operation_kind)
    Write-Field 'RUN_PHASE' ([string]$state.phase)
    Write-Field 'RUN_OWNER_PID' ([string]$state.owner.pid)
    Write-Field 'RUN_OWNER_HOST' ([string]$state.owner.host)
    Write-Field 'RUN_OWNER_STARTED' ([string]$state.owner.process_start_time)
    Write-Field 'RUN_CREATED' (Format-StoredStamp $state.timestamps.created)
    Write-Field 'RUN_UPDATED' (Format-StoredStamp $state.timestamps.updated)
    foreach ($field in @('head', 'target_tip', 'return_tip', 'origin_master', 'index_state')) {
        if ($null -ne $state.state_hashes.PSObject.Properties[$field]) {
            Write-Field ('RUN_BOUND_' + $field.ToUpperInvariant()) ([string]$state.state_hashes.$field)
        }
    }
    $payload = Get-StatePayload $state
    if ($null -eq $payload) {
        Write-Field 'RUN_PAYLOAD' ('not interpretable by this build (kind ' + [string]$state.operation_kind + ')')
        return
    }
    Write-Field 'RUN_LANE' ([string]$payload.lane)
    Write-Field 'RUN_BRANCH' ([string]$payload.branch)
    Write-Field 'RUN_RETURN_BRANCH' ([string]$payload.return_branch)
    $kind = [string]$state.operation_kind
    if ($kind -ceq $KIND_ASSIGN) {
        Write-Field 'RUN_NEW_BRANCH' ([string]$payload.new_branch)
        Write-Field 'RUN_UPSTREAM' ([string]$payload.upstream)
        Write-Field 'RUN_BASE' ([string]$payload.base)
        return
    }
    if ($kind -ceq $KIND_RETIRE) {
        Write-Field 'RUN_LOCAL_TIP' ([string]$payload.local_tip)
        Write-Field 'RUN_REMOTE_TIP' ([string]$payload.remote_tip)
        Write-Field 'RUN_LEASE' ([string]$payload.lease)
        return
    }
    if ($kind -ceq $KIND_PARK) {
        Write-Field 'RUN_PARK_WORKTREE' ([string]$payload.worktree)
        Write-Field 'RUN_PARKED_SHA' ([string]$payload.parked_sha)
        return
    }
    if ($kind -ceq $KIND_SYNC) {
        Write-Field 'RUN_BASE' ([string]$payload.base)
        if ($null -ne $payload.index) {
            Write-Field 'RUN_SYNC_TREE' ([string]$payload.index.tree)
            Write-Field 'RUN_SYNC_MERGE_HEAD' ([string]$payload.index.merge_head)
        }
        if ($null -ne $payload.evidence) {
            Write-Field 'RUN_SYNC_VERIFICATION' ([string]$payload.evidence.verification)
        }
        if ($payload.commit) { Write-Field 'RUN_SYNC_COMMIT' ([string]$payload.commit) }
        return
    }
    if ($payload.candidate) { Write-Field 'RUN_CANDIDATE' ([string]$payload.candidate) }
    if ($payload.policy) { Write-Field 'RUN_POLICY' ([string]$payload.policy) }
    if ($payload.plan) {
        Write-Field 'RUN_PLAN_PATH' ([string]$payload.plan.path)
        Write-Field 'RUN_PLAN_DIGEST' ([string]$payload.plan.plan_digest)
        Write-Field 'RUN_CATALOG_DIGEST' ([string]$payload.plan.catalog_digest)
    }
    if (Get-PayloadField $payload 'entry') {
        Write-Field 'RUN_ENTRY' (Get-PayloadField $payload 'entry')
    }
    if (Get-PayloadField $payload 'execution_owner') {
        Write-Field 'RUN_EXECUTION_OWNER' (Get-PayloadField $payload 'execution_owner')
    }
    if (Get-PayloadField $payload 'payload_root') {
        Write-Field 'RUN_PAYLOAD_ROOT' (Get-PayloadField $payload 'payload_root')
    }
    if (Get-PayloadField $payload 'bundle') {
        Write-Field 'RUN_BUNDLE' (Get-PayloadField $payload 'bundle')
    }
    <# Per batch, not per run: during an elevated pause the run is INTEGRATING and
       the only thing that distinguishes "still running" from "waiting for a
       different shell" is this line. #>
    foreach ($batch in @($payload.batches)) {
        if ($null -eq $batch) { continue }
        Write-Field 'RUN_BATCH' ("{0} {1} {2} {3}" -f
            (Get-BatchField $batch 'id'), (Get-BatchField $batch 'provider'),
            (Get-BatchField $batch 'privilege'), (Get-BatchField $batch 'status'))
    }
}

function Format-StoredStamp($value) {
    <# ConvertFrom-Json turns a stored ISO stamp into a DateTime, which then
       renders in the operator's locale - a UTC fact displayed as local text.
       Put it back in the form it was written in. #>
    if ($value -is [DateTime]) {
        return $value.ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
    }
    return [string]$value
}

function New-StatusLaneModel([string]$Path) {
    <# Structured production-status facts for one worktree. Empty string means
       the projection omitted that field (bare, detached, or not derived). #>
    return [pscustomobject]@{
        Path                 = $Path
        Kind                 = ''
        Branch               = ''
        HeadSha              = ''
        Note                 = ''
        BranchType           = ''
        WorktreeState        = ''
        Upstream             = ''
        UpstreamSha          = ''
        UpstreamExpected     = ''
        OriginMaster         = ''
        OriginMasterSha      = ''
        LaneVerdicts         = ''
        UpstreamState        = ''
        ExclusiveCommits     = ''
        ContainsOriginMaster = ''
        SyncRequired         = ''
        RetirementEligible   = ''
        DepSurface           = ''
        Phase                = ''
    }
}

function Get-ProductionLaneModel($worktree, $fresh, $state) {
    <# The production status derivation as structured values, using the same
       helpers Write-LaneBlock uses. Compared by selfcheck before any render. #>
    $lane = New-StatusLaneModel $worktree.Path
    $branch = $worktree.Branch
    if ($worktree.Bare) {
        $lane.Kind = 'bare'
        $lane.Branch = '(bare)'
        return $lane
    }
    if ($worktree.Detached -or -not $branch) {
        $lane.Kind = 'detached'
        $lane.Branch = 'DETACHED'
        $lane.HeadSha = Invoke-Git @('rev-parse', 'HEAD') -At $worktree.Path
        $lane.Note = 'detached HEAD carries no lane verdicts'
        return $lane
    }

    $lane.Kind = 'named'
    $lane.Branch = $branch
    $lane.BranchType = Get-BranchType $branch

    $porcelain = Invoke-Git @('--no-optional-locks', 'status', '--porcelain') -At $worktree.Path
    if ([string]::IsNullOrWhiteSpace($porcelain)) {
        $lane.WorktreeState = 'CLEAN'
    } else {
        $count = @($porcelain -split "`n" | Where-Object { $_.Trim() }).Count
        $lane.WorktreeState = ("DIRTY ($count entr" + $(if ($count -eq 1) { 'y' } else { 'ies' }) + ")")
    }

    $lane.HeadSha = Get-RefSha ('refs/heads/' + $branch)

    $upstream = Invoke-Git @('rev-parse', '--abbrev-ref', ($branch + '@{upstream}')) -AllowFail
    if ($script:LastGitExit -ne 0) { $upstream = '' }
    $upstream = ([string]$upstream).Trim()
    if (-not $upstream) {
        $lane.Upstream = 'NONE'
    } else {
        $lane.Upstream = $upstream
        $upstreamSha = Get-RefSha $upstream
        if (-not $upstreamSha) {
            $lane.UpstreamSha = 'UNRESOLVABLE'
        } else {
            $lane.UpstreamSha = $upstreamSha
        }
        $expected = $Remote + '/' + $branch
        if ($upstream -cne $expected) {
            $lane.UpstreamExpected = ($expected + ' (MISMATCH)')
        }
    }

    $originMaster = $Remote + '/' + $MasterRef
    $originMasterSha = Get-RefSha $originMaster
    $lane.OriginMaster = $originMaster
    if (-not $originMasterSha) {
        $lane.OriginMasterSha = 'UNRESOLVABLE'
    } else {
        $lane.OriginMasterSha = $originMasterSha
    }

    if ($branch -ceq $MasterRef) {
        $lane.LaneVerdicts = 'n/a (master is not a lane branch)'
    } elseif (-not $originMasterSha) {
        $lane.LaneVerdicts = ('UNDERIVABLE (no ' + $originMaster + ')')
    } else {
        if ($upstream) {
            $tracking = Get-AheadBehind $branch $upstream
            if ($null -eq $tracking) {
                $lane.UpstreamState = 'UNMEASURABLE'
            } elseif ($tracking.Ahead -eq 0 -and $tracking.Behind -eq 0) {
                $lane.UpstreamState = 'LEVEL'
            } else {
                $lane.UpstreamState = ('AHEAD {0} BEHIND {1}' -f $tracking.Ahead, $tracking.Behind)
            }
        }

        $exclusiveLocal = Get-ExclusiveCount $originMaster $branch
        $lane.ExclusiveCommits = [string]$exclusiveLocal

        $contains = Test-Ancestor $originMaster ('refs/heads/' + $branch)
        if ($contains) {
            $lane.ContainsOriginMaster = 'yes'
        } else {
            $lane.ContainsOriginMaster = 'no'
        }

        if ((-not $contains) -and $exclusiveLocal -gt 0) {
            $lane.SyncRequired = 'yes'
        } else {
            $lane.SyncRequired = 'no'
        }

        $remoteRef = $Remote + '/' + $branch
        $remoteSha = Get-RefSha $remoteRef
        if ($exclusiveLocal -ne 0) {
            $lane.RetirementEligible = ('no (local carries ' + $exclusiveLocal + ' exclusive)')
        } elseif (-not $remoteSha) {
            $lane.RetirementEligible = ('no (no ' + $remoteRef + ' to prove)')
        } else {
            $exclusiveRemote = Get-ExclusiveCount $originMaster $remoteRef
            if ($exclusiveRemote -eq 0) {
                $lane.RetirementEligible = 'yes'
            } else {
                $lane.RetirementEligible = ('no (remote carries ' + $exclusiveRemote + ' exclusive)')
            }
        }

        $lane.DepSurface = Get-DepSurfaceVerdict -branch $branch -base $originMaster -Quiet
    }

    $payload = Get-StatePayload $state
    if ($null -eq $state) {
        $lane.Phase = $PHASE_IDLE
    } elseif ($null -eq $payload) {
        $lane.Phase = ([string]$state.phase + ' (kind ' + [string]$state.operation_kind + ', not interpretable here)')
    } elseif ([string]$payload.branch -ceq $branch) {
        $lane.Phase = ([string]$state.phase + ' (this branch)')
    } else {
        $lane.Phase = ([string]$state.phase + ' (holder: ' + [string]$payload.branch + ')')
    }
    return $lane
}

function Get-ProductionStatusModel {
    <# Side A of selfcheck: existing production status derivation, structured. #>
    $state = Read-ControlState
    Set-BoundRunId $state
    $fresh = Get-FetchEvidence
    $lanes = New-Object System.Collections.ArrayList
    foreach ($wt in @(Get-Worktrees)) {
        [void]$lanes.Add((Get-ProductionLaneModel $wt $fresh $state))
    }
    $fetchProven = 'no'
    $stamp = ''
    $remoteBasis = 'UNPROVEN'
    if ($fresh.Proven) {
        $fetchProven = 'yes'
        $stamp = [string]$fresh.Stamp
        $remoteBasis = 'PROVEN'
    }
    $phaseSource = 'control state (absent)'
    $runPhase = $PHASE_IDLE
    $operation = ''
    $runId = ''
    if ($null -ne $state) {
        $phaseSource = 'control state'
        $runPhase = [string]$state.phase
        $operation = [string]$state.operation_kind
        $runId = [string]$state.run_id
    }
    return [pscustomobject]@{
        Root         = $script:Root
        Remote       = $Remote
        FetchThisRun = 'no (read-only)'
        FetchProven  = $fetchProven
        FetchStamp   = $stamp
        RemoteBasis  = $remoteBasis
        PhaseSource  = $phaseSource
        RunPhase     = $runPhase
        Operation    = $operation
        RunId        = $runId
        Lanes        = @($lanes.ToArray())
    }
}

function Cmd-Status {
    <# The lane-state projection: Observed git facts and Derived verdicts, one
       block per worktree, read-only unless -Fetch is given (D7, D10).

       Every value printed here is recomputed from git on this run. Nothing is
       cached, and nothing is read from a PM document - see the DECLARED line for
       the boundary this tool refuses to cross. #>
    $state = Read-ControlState
    Set-BoundRunId $state

    if ($Fetch) {
        # D10: a fetch mid-run moves origin/master under proofs the run already
        # recorded, so the mutation is refused and the run-bound state is shown
        # instead. The refusal is the answer, so it is also the exit code.
        if ($null -ne $state -and $state.phase -cne $PHASE_IDLE) {
            Write-Bad ("-Fetch refused: active run phase is " + [string]$state.phase)
            Write-Host "          A fetch would move $Remote/$MasterRef under the proofs this run" -ForegroundColor Yellow
            Write-Host "          already recorded. Showing the run-bound state instead." -ForegroundColor Yellow
            $script:FetchRefused = $true
        } else {
            Write-Step "fetch --prune $Remote"
            Invoke-Git @('fetch', '--prune', $Remote) | Out-Null
            $script:FetchPerformed = $true
        }
    }

    $fresh = Get-FetchEvidence

    Write-Host ""
    Write-Host "=== repository ===" -ForegroundColor Cyan
    Write-Field 'ROOT' $script:Root
    Write-Field 'REMOTE' $Remote
    if ($script:FetchPerformed) {
        Write-Field 'FETCH_THIS_RUN' ('yes (fetch --prune ' + $Remote + ')')
    } else {
        Write-Field 'FETCH_THIS_RUN' 'no (read-only)'
    }
    if ($fresh.Proven) {
        Write-Field 'FETCH_EVIDENCE' ('FETCH_HEAD ' + $fresh.Stamp + ' (age ' + $fresh.Age + ')')
        Write-Field 'REMOTE_BASIS' 'PROVEN (a fetch ran; which refs it covered is not recorded)'
    } else {
        Write-Field 'FETCH_EVIDENCE' 'none (no FETCH_HEAD in the common dir)'
        Write-Field 'REMOTE_BASIS' 'UNPROVEN (remote-relative verdicts marked UNVERIFIED_FRESHNESS)'
    }
    Write-RunStateFields $state
    # D7. The tool reports what git can prove and stops there. Assignment and
    # Maintenance approval are organizational authority, not technical facts, and
    # a tool that guessed at them would be inventing permission.
    Write-Field 'DECLARED' 'not asserted by this tool: lane assignment and Maintenance approval - confirm both against the issued work order (optional PM pointer: master.md 2.10)'

    foreach ($worktree in (Get-Worktrees)) {
        Write-LaneBlock $worktree $fresh $state
    }

    Write-Host ""
    if ($script:FetchRefused) { return $EXIT_BLOCKED }
    return $EXIT_OK
}
