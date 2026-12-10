# Internal sibling of tools/dev-lanes.ps1. Dot-sourced into the facade
# script scope so $script:* is shared. Not a public entry point.
#
# Side B of `selfcheck`: an independent plain-Git derivation of the status
# fact set. This file may call Invoke-Git (the lowest raw Git invocation) and
# must not call production status derivation helpers (verdict, ahead/behind,
# ancestry, dependency-surface, lane-state, worktree/fetch evidence, ref-sha,
# or payload/control-state readers).

function New-OracleLaneModel([string]$Path) {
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

function Get-OracleRefSha([string]$ref) {
    $sha = Invoke-Git @('rev-parse', '--verify', '--quiet', $ref) -AllowFail
    if ($script:LastGitExit -ne 0) { return '' }
    return ([string]$sha).Trim()
}

function Get-OracleCommonPath {
    $common = Invoke-Git @('rev-parse', '--git-common-dir')
    if (-not [System.IO.Path]::IsPathRooted($common)) {
        $common = Join-Path $script:Root $common
    }
    return (Resolve-Path -LiteralPath $common).Path
}

function Get-OracleWorktrees {
    $raw = Invoke-Git @('worktree', 'list', '--porcelain')
    $items = New-Object System.Collections.ArrayList
    $current = $null
    foreach ($line in ($raw -split "`n")) {
        $t = $line.Trim()
        if ($t.StartsWith('worktree ')) {
            if ($null -ne $current) { [void]$items.Add($current) }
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
    if ($null -ne $current) { [void]$items.Add($current) }
    return @($items.ToArray())
}

function Get-OracleControlState {
    $path = Join-Path (Get-OracleCommonPath) $CONTROL_STATE_NAME
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { return $null }
    try {
        return (Get-Content -LiteralPath $path -Raw | ConvertFrom-Json)
    } catch {
        return $null
    }
}

function Get-OracleFetchEvidence {
    $path = Join-Path (Get-OracleCommonPath) 'FETCH_HEAD'
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        return [pscustomobject]@{ Proven = $false; Stamp = '' }
    }
    $written = (Get-Item -LiteralPath $path).LastWriteTimeUtc
    return [pscustomobject]@{
        Proven = $true
        Stamp  = $written.ToString('yyyy-MM-ddTHH:mm:ssZ')
    }
}

function Get-OracleAheadBehind([string]$branch, [string]$other) {
    $raw = Invoke-Git @('rev-list', '--left-right', '--count', ($other + '...' + $branch)) -AllowFail
    if ($script:LastGitExit -ne 0) { return $null }
    $parts = ([string]$raw).Trim() -split '\s+'
    if ($parts.Count -lt 2) { return $null }
    return [pscustomobject]@{ Behind = [int]$parts[0]; Ahead = [int]$parts[1] }
}

function Get-OracleExclusiveCount([string]$base, [string]$branch) {
    $raw = Invoke-Git @('rev-list', '--count', ($base + '..' + $branch)) -AllowFail
    if ($script:LastGitExit -ne 0) { return -1 }
    return [int](([string]$raw).Trim())
}

function Test-OracleAncestor([string]$older, [string]$newer) {
    Invoke-Git @('merge-base', '--is-ancestor', $older, $newer) -AllowFail | Out-Null
    return ($script:LastGitExit -eq 0)
}

function Get-OracleBranchType([string]$branch) {
    if (-not $branch) { return 'NONE' }
    if ($branch -ceq $MasterRef) { return 'master' }
    $segments = $branch -split '_'
    if ($segments.Count -lt 2) { return 'UNSTRUCTURED' }
    return $segments[1]
}

function Get-OracleDepSurface([string]$branch, [string]$base) {
    $raw = Invoke-Git @('diff', '--name-only', ($base + '..' + $branch)) -AllowFail
    if ($script:LastGitExit -ne 0) { return 'UNKNOWN' }
    # Restated, never read from dep_surface: an oracle that imported the rule it
    # checks would agree with it by construction. BL-147 AP-X WO-X-B (PL R1/R2):
    # whether a world requires Maintenance is a declared world attribute.
    $worlds = @(
        [pscustomobject]@{ Name = 'root'; MaintenanceRequired = $true; Files = @(
            'pyproject.toml', 'uv.lock', '.python-version') },
        [pscustomobject]@{ Name = 'device_agents'; MaintenanceRequired = $true; Files = @(
            'os_organism/EC/device_agents/pyproject.toml',
            'os_organism/EC/device_agents/uv.lock',
            'os_organism/EC/device_agents/.python-version') },
        [pscustomobject]@{ Name = 'assessment'; MaintenanceRequired = $false; Files = @(
            'os_organism/E3/assessment/pyproject.toml',
            'os_organism/E3/assessment/uv.lock',
            'os_organism/E3/assessment/.python-version') }
    )
    # Independent Rust provisioning declarations, never imported from Python.
    $rustFiles = @('tools/rust/tool-pins.toml', 'tools/Invoke-RustProvision.ps1')
    $rustPrefixes = @('tools/rust/seed/')
    $rustNames = @('rust-toolchain.toml')
    $hit = $false
    foreach ($line in ($raw -split "`n")) {
        $path = $line.Trim()
        if (-not $path) { continue }
        if ($rustFiles -ccontains $path -or $rustNames -ccontains ($path -split '/')[-1]) {
            $hit = $true
        }
        foreach ($prefix in $rustPrefixes) {
            if ($path.StartsWith($prefix, [System.StringComparison]::Ordinal)) { $hit = $true }
        }
        foreach ($world in $worlds) {
            if (-not $world.MaintenanceRequired) { continue }
            foreach ($contract in $world.Files) {
                if ($path -ceq $contract) { $hit = $true }
            }
        }
    }
    if (-not $hit) { return 'CLEAN' }
    $segments = $branch -split '_'
    $type = ''
    if ($segments.Count -ge 2) { $type = $segments[1] }
    if ($type -ceq 'Maintenance') { return 'DECLARED_MAINTENANCE' }
    return 'UNDECLARED'
}

function Get-OracleLanePayload($state) {
    if ($null -eq $state) { return $null }
    if ($null -eq $state.PSObject.Properties['operation_kind']) { return $null }
    $kind = [string]$state.operation_kind
    $known = @('integrate', 'assign', 'sync', 'retire', 'park')
    if ($known -cnotcontains $kind) { return $null }
    if ($null -eq $state.PSObject.Properties[$kind]) { return $null }
    return $state.$kind
}

function Get-OracleLaneModel($worktree, $state) {
    $lane = New-OracleLaneModel $worktree.Path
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
    $lane.BranchType = Get-OracleBranchType $branch

    $porcelain = Invoke-Git @('--no-optional-locks', 'status', '--porcelain') -At $worktree.Path
    if ([string]::IsNullOrWhiteSpace($porcelain)) {
        $lane.WorktreeState = 'CLEAN'
    } else {
        $count = @($porcelain -split "`n" | Where-Object { $_.Trim() }).Count
        $suffix = 'ies'
        if ($count -eq 1) { $suffix = 'y' }
        $lane.WorktreeState = ("DIRTY ($count entr" + $suffix + ")")
    }

    $lane.HeadSha = Get-OracleRefSha ('refs/heads/' + $branch)

    $upstream = Invoke-Git @('rev-parse', '--abbrev-ref', ($branch + '@{upstream}')) -AllowFail
    if ($script:LastGitExit -ne 0) { $upstream = '' }
    $upstream = ([string]$upstream).Trim()
    if (-not $upstream) {
        $lane.Upstream = 'NONE'
    } else {
        $lane.Upstream = $upstream
        $upstreamSha = Get-OracleRefSha $upstream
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
    $originMasterSha = Get-OracleRefSha $originMaster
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
            $tracking = Get-OracleAheadBehind $branch $upstream
            if ($null -eq $tracking) {
                $lane.UpstreamState = 'UNMEASURABLE'
            } elseif ($tracking.Ahead -eq 0 -and $tracking.Behind -eq 0) {
                $lane.UpstreamState = 'LEVEL'
            } else {
                $lane.UpstreamState = ('AHEAD {0} BEHIND {1}' -f $tracking.Ahead, $tracking.Behind)
            }
        }

        $exclusiveLocal = Get-OracleExclusiveCount $originMaster $branch
        $lane.ExclusiveCommits = [string]$exclusiveLocal

        $contains = Test-OracleAncestor $originMaster ('refs/heads/' + $branch)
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
        $remoteSha = Get-OracleRefSha $remoteRef
        if ($exclusiveLocal -ne 0) {
            $lane.RetirementEligible = ('no (local carries ' + $exclusiveLocal + ' exclusive)')
        } elseif (-not $remoteSha) {
            $lane.RetirementEligible = ('no (no ' + $remoteRef + ' to prove)')
        } else {
            $exclusiveRemote = Get-OracleExclusiveCount $originMaster $remoteRef
            if ($exclusiveRemote -eq 0) {
                $lane.RetirementEligible = 'yes'
            } else {
                $lane.RetirementEligible = ('no (remote carries ' + $exclusiveRemote + ' exclusive)')
            }
        }

        $lane.DepSurface = Get-OracleDepSurface $branch $originMaster
    }

    $payload = Get-OracleLanePayload $state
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

function Get-OracleStatusModel {
    <# Side B of selfcheck: independent plain-Git derivation, structured. #>
    $state = Get-OracleControlState
    $fresh = Get-OracleFetchEvidence
    $lanes = New-Object System.Collections.ArrayList
    foreach ($wt in @(Get-OracleWorktrees)) {
        [void]$lanes.Add((Get-OracleLaneModel $wt $state))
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
        if ($null -ne $state.PSObject.Properties['phase']) {
            $runPhase = [string]$state.phase
        }
        if ($null -ne $state.PSObject.Properties['operation_kind']) {
            $operation = [string]$state.operation_kind
        }
        if ($null -ne $state.PSObject.Properties['run_id']) {
            $runId = [string]$state.run_id
        }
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

function ConvertTo-SelfcheckFacts($model) {
    $facts = New-Object System.Collections.ArrayList
    [void]$facts.Add([pscustomobject]@{ Key = 'repo:ROOT'; Value = [string]$model.Root })
    [void]$facts.Add([pscustomobject]@{ Key = 'repo:REMOTE'; Value = [string]$model.Remote })
    [void]$facts.Add([pscustomobject]@{ Key = 'repo:FETCH_THIS_RUN'; Value = [string]$model.FetchThisRun })
    [void]$facts.Add([pscustomobject]@{ Key = 'repo:FETCH_PROVEN'; Value = [string]$model.FetchProven })
    [void]$facts.Add([pscustomobject]@{ Key = 'repo:FETCH_STAMP'; Value = [string]$model.FetchStamp })
    [void]$facts.Add([pscustomobject]@{ Key = 'repo:REMOTE_BASIS'; Value = [string]$model.RemoteBasis })
    [void]$facts.Add([pscustomobject]@{ Key = 'repo:PHASE_SOURCE'; Value = [string]$model.PhaseSource })
    [void]$facts.Add([pscustomobject]@{ Key = 'repo:RUN_PHASE'; Value = [string]$model.RunPhase })
    [void]$facts.Add([pscustomobject]@{ Key = 'repo:OPERATION'; Value = [string]$model.Operation })
    [void]$facts.Add([pscustomobject]@{
        Key = 'repo:WORKTREE_COUNT'; Value = ([string]@($model.Lanes).Count)
    })
    foreach ($lane in @($model.Lanes)) {
        $prefix = 'lane:' + [string]$lane.Path + ':'
        [void]$facts.Add([pscustomobject]@{ Key = ($prefix + 'KIND'); Value = [string]$lane.Kind })
        [void]$facts.Add([pscustomobject]@{ Key = ($prefix + 'BRANCH'); Value = [string]$lane.Branch })
        if ($lane.Kind -ceq 'bare') { continue }
        [void]$facts.Add([pscustomobject]@{ Key = ($prefix + 'HEAD_SHA'); Value = [string]$lane.HeadSha })
        if ($lane.Kind -ceq 'detached') { continue }
        [void]$facts.Add([pscustomobject]@{ Key = ($prefix + 'BRANCH_TYPE'); Value = [string]$lane.BranchType })
        [void]$facts.Add([pscustomobject]@{ Key = ($prefix + 'WORKTREE_STATE'); Value = [string]$lane.WorktreeState })
        [void]$facts.Add([pscustomobject]@{ Key = ($prefix + 'UPSTREAM'); Value = [string]$lane.Upstream })
        if ($lane.Upstream -and ($lane.Upstream -cne 'NONE')) {
            [void]$facts.Add([pscustomobject]@{ Key = ($prefix + 'UPSTREAM_SHA'); Value = [string]$lane.UpstreamSha })
        }
        if ($lane.UpstreamExpected) {
            [void]$facts.Add([pscustomobject]@{ Key = ($prefix + 'UPSTREAM_EXPECTED'); Value = [string]$lane.UpstreamExpected })
        }
        [void]$facts.Add([pscustomobject]@{ Key = ($prefix + 'ORIGIN_MASTER'); Value = [string]$lane.OriginMaster })
        [void]$facts.Add([pscustomobject]@{ Key = ($prefix + 'ORIGIN_MASTER_SHA'); Value = [string]$lane.OriginMasterSha })
        if ($lane.LaneVerdicts) {
            [void]$facts.Add([pscustomobject]@{ Key = ($prefix + 'LANE_VERDICTS'); Value = [string]$lane.LaneVerdicts })
        }
        if ($lane.UpstreamState) {
            [void]$facts.Add([pscustomobject]@{ Key = ($prefix + 'UPSTREAM_STATE'); Value = [string]$lane.UpstreamState })
        }
        if ($lane.ExclusiveCommits -ne '') {
            [void]$facts.Add([pscustomobject]@{ Key = ($prefix + 'EXCLUSIVE_COMMITS'); Value = [string]$lane.ExclusiveCommits })
        }
        if ($lane.ContainsOriginMaster) {
            [void]$facts.Add([pscustomobject]@{ Key = ($prefix + 'CONTAINS_ORIGIN_MASTER'); Value = [string]$lane.ContainsOriginMaster })
        }
        if ($lane.SyncRequired) {
            [void]$facts.Add([pscustomobject]@{ Key = ($prefix + 'SYNC_REQUIRED'); Value = [string]$lane.SyncRequired })
        }
        if ($lane.RetirementEligible) {
            [void]$facts.Add([pscustomobject]@{ Key = ($prefix + 'RETIREMENT_ELIGIBLE'); Value = [string]$lane.RetirementEligible })
        }
        if ($lane.DepSurface) {
            [void]$facts.Add([pscustomobject]@{ Key = ($prefix + 'DEP_SURFACE'); Value = [string]$lane.DepSurface })
        }
        if ($lane.Phase) {
            [void]$facts.Add([pscustomobject]@{ Key = ($prefix + 'PHASE'); Value = [string]$lane.Phase })
        }
    }
    return @($facts.ToArray())
}

function Invoke-SelfcheckInject($facts) {
    <# Drill-only: overwrite one production fact after both sides have derived.
       Not an operator switch; independence of the two derivations is preserved. #>
    $name = [string]$env:OS_DEVINFRA_DEV_LANES_SELFCHECK_INJECT
    if (-not $name) { return $facts }
    foreach ($fact in @($facts)) {
        $key = [string]$fact.Key
        $marker = ':' + $name
        if ($key.EndsWith($marker) -or ($key -ceq ('repo:' + $name))) {
            $fact.Value = 'INJECTED_DISAGREEMENT'
            return @($facts)
        }
    }
    return @($facts)
}

function Compare-SelfcheckFacts($production, $oracle) {
    $left = @{}
    foreach ($fact in @($production)) { $left[[string]$fact.Key] = [string]$fact.Value }
    $right = @{}
    foreach ($fact in @($oracle)) { $right[[string]$fact.Key] = [string]$fact.Value }
    $keys = New-Object System.Collections.ArrayList
    foreach ($key in $left.Keys) { [void]$keys.Add([string]$key) }
    foreach ($key in $right.Keys) {
        if (-not $left.ContainsKey($key)) { [void]$keys.Add([string]$key) }
    }
    $sorted = @($keys | Sort-Object)
    $disagreed = New-Object System.Collections.ArrayList
    foreach ($key in $sorted) {
        $hasL = $left.ContainsKey($key)
        $hasR = $right.ContainsKey($key)
        $lv = ''
        $rv = ''
        if ($hasL) { $lv = [string]$left[$key] }
        if ($hasR) { $rv = [string]$right[$key] }
        if ((-not $hasL) -or (-not $hasR) -or ($lv -cne $rv)) {
            $prod = '(absent)'
            $ora = '(absent)'
            if ($hasL) { $prod = $lv }
            if ($hasR) { $ora = $rv }
            [void]$disagreed.Add([pscustomobject]@{
                Key        = $key
                Production = $prod
                Oracle     = $ora
            })
        }
    }
    return @($disagreed.ToArray())
}

function Measure-SelfcheckItems($items) {
    if ($null -eq $items) { return 0 }
    return @($items).Count
}

function Cmd-Selfcheck {
    <# Read-only cross-check of the production status derivation against an
       independent plain-Git oracle. Never fetches, never mutates, never
       asserts assignment or Maintenance authority. Disagreement is BLOCKED. #>
    $production = Get-ProductionStatusModel
    $oracle = Get-OracleStatusModel
    $prodFacts = Invoke-SelfcheckInject (ConvertTo-SelfcheckFacts $production)
    $oracleFacts = ConvertTo-SelfcheckFacts $oracle
    $disagreed = Compare-SelfcheckFacts $prodFacts $oracleFacts
    if ($null -eq $disagreed) { $disagreed = @() }
    $disagreed = @($disagreed)
    $disagreeCount = Measure-SelfcheckItems $disagreed

    Write-Host ""
    Write-Host "=== selfcheck ===" -ForegroundColor Cyan
    Write-Field 'MODE' 'production status derivation vs independent plain-Git oracle'
    Write-Field 'FETCH' 'no (read-only)'
    Write-Field 'WORKTREES' ([string](Measure-SelfcheckItems $production.Lanes))
    Write-Field 'FACTS' ([string](Measure-SelfcheckItems $prodFacts))
    Write-Field 'DISAGREED' ([string]$disagreeCount)

    if ($disagreeCount -eq 0) {
        Write-Field 'VERDICT' 'AGREE'
        return $EXIT_OK
    }

    $first = $disagreed[0]
    Write-Field 'VERDICT' 'DISAGREEMENT'
    Write-Field 'FACT' ([string]$first.Key)
    Write-Field 'PRODUCTION' ([string]$first.Production)
    Write-Field 'ORACLE' ([string]$first.Oracle)
    if ($disagreeCount -gt 1) {
        Write-Field 'FURTHER_DISAGREEMENTS' ([string]($disagreeCount - 1))
    }
    return $EXIT_BLOCKED
}
