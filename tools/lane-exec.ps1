<#
.SYNOPSIS
    Runs focused T0/NoTest commands or one plan-authorized T1/T2 evidence batch.

.DESCRIPTION
    Sets cwd to the explicit product root and PYTHONPATH to product root then tool root, proves the lane
    binding with os_devinfra.devtools.provenance via the CANONICAL interpreter.
    T1/T2 are intrinsically plan-bound: they forbid -Command and derive execution
    only from the named authorized ProviderBatch. T0 and NoTest retain the
    caller-selected command path and cannot accept evidence parameters.

    Pass -CanonicalPython for every lane. The launcher states a lane kind
    only when the caller gave a lane label: -NonPrimary passes --non-primary,
    and -Lane 1 passes --primary. A run that gives neither states no lane
    kind, and provenance skips the topology check. A stated primary checkout
    requires <LaneRoot>\.git to be a directory. A stated linked worktree
    requires .git to be a file.

    -Command always runs in a PowerShell 7 child, resolved once to an absolute
    path and reported before the child starts. The caller's own edition is never
    inherited and there is no fallback to Windows PowerShell: an executor run has
    to be reproducible from any shell, and the shell it used has to be a stated
    fact in the output.

    EXECUTION CONTEXT (master.md section 3). Every run declares a gate, and for a
    test gate a lane. From those labels AND the caller's privilege level the
    wrapper derives the basetemp itself and OWNS it: it removes it before the run
    and hands it to the child as PYTEST_ADDOPTS. T1/T2 also receive the controlled
    `-n auto` xdist default from this same wrapper-owned variable; T0 does not.
    A plan-authorized batch is serial only when its validated execution context
    sets `serialized=true`. The basetemp map below is
    executable policy carried in this file - it is never parsed out of master.md.
    Only its ROOT is configurable, and only through the one DevInfra temp-root
    rule (BL-203): -BasetempRoot when given, else OS_DEVINFRA_TEMP_ROOT,
    else the system temp directory. The leaf names cannot be redirected.

        -Gate T0     -> <TempRoot>\pytest-scoped-lane-<Lane>
        -Gate T1     -> <TempRoot>\pytest-exec-t1-lane-<Lane>
        -Gate T2     -> <TempRoot>\pytest-exec-t2-lane-<Lane>
        -Gate NoTest -> no basetemp, PYTEST_ADDOPTS left untouched

    TEMP ROOT (BL-203). The same rule, in the same order, as
    os_devinfra.quality.temp_root.resolve_temp_root, restated here because
    this script runs before any interpreter is proven. The Python children
    resolve the root themselves from the environment they inherit, so node
    traces, the T3 archive and the gate-timing store follow the variable;
    -BasetempRoot moves only this script's own leaves and is not exported.
    A configured value (the parameter or the variable) must be non-empty,
    absolute, an existing directory, and outside every Git checkout and the
    DevInfra tool root, also after following junctions; the variable is
    checked even beside -BasetempRoot. Anything else is refused with one line
    before any write or delete. The root itself is never a basetemp and is
    never removed: only the leaves above are. Windows TEMP/TMP are never
    changed.

    T1 and T2 have SEPARATE leaves (BL-138). They shared `pytest-exec-lane-<Lane>`
    until this AP, and section 5 below deletes the leaf it is given: a T1 child
    spawned from a suite running under the T2 gate of the same lane therefore
    targeted the directory that suite was keeping its tmp_paths in. The test
    that exercises the T1 path had to skip rather than delete it, and a skip is
    not evidence. Separating the leaf removes the collision at its source.

    An ELEVATED caller gets the same name with "-elevated" appended, and the
    printed basetemp line always states which one was chosen.

    PRIVILEGE SEPARATION, not prohibition. What master.md section 3 requires is
    that privilege levels and lanes never SHARE a basetemp: an elevated run
    otherwise leaves a directory the executor can neither read nor delete, which
    blocks its next gate (F31). Separated names enforce that by construction, so
    an elevated caller needs no refusal - it gets its own directory and runs. The
    difference matters for the gates themselves: a refusal would have to be
    skipped over by every test that exercises it, and the canonical elevated T3
    runs at every integration. Separation costs that gate no coverage. -Gate
    NoTest owns no basetemp and is therefore privilege-independent.

    A CLI --basetemp beats PYTEST_ADDOPTS, and a merged PYTEST_ADDOPTS is just a
    slower bypass, so for a test gate both are refused outright rather than
    reconciled: --basetemp in a T0 command, and any non-empty inherited
    PYTEST_ADDOPTS. T1/T2 never accept a caller command, so their xdist policy
    has one authority. -Command is never rewritten or appended to. The variable
    belongs to one run: it is cleared again once the child exits, so
    running the wrapper twice from the same shell does not trip its own guard.

    GATE ENVIRONMENT (BL-206). A T0 run is refused before anything else runs
    when the environment carries OS_ORGANISM_INSTANCE_DIR, OS_ORGANISM_ROOT,
    GEPETTO_INSTANCE_DIR or GEPETTO_ROOT, or a GIT_CONFIG_COUNT/_KEY_<n>/
    _VALUE_<n> set that Git itself would refuse: the T0 child copies this
    environment into Product code. The rule is
    os_devinfra.quality.gate_environment, restated here because a T0 command
    runs no admitting interpreter; T1/T2 batches refuse in the execution
    module. The diagnostic names variables and indices, never values, and
    claims only that no collection, provider or command was started;
    nothing is scrubbed or repaired. NoTest is not a gate run and is not
    admitted.

    -Gate NoTest is a CALLER DECLARATION, not a proof. -Command is a free
    PowerShell string; deciding whether such a string will end up invoking pytest
    is NOT decidable here and is NOT guaranteed. The NoTest check rejects obvious
    pytest tokens as misuse protection only. Declaring NoTest for a run that does
    invoke pytest gets a run with no owned basetemp - the caller owns that
    mistake.

.PARAMETER LaneRoot
    Assigned lane root (worktree). Required.

.PARAMETER Command
    Caller-selected command executed after provenance passes. Required only for
    T0 and NoTest; forbidden for T1/T2.

.PARAMETER EvidencePlanPath
    Validated DEVELOPMENT EvidencePlan. Mandatory for T1/T2 and forbidden for
    T0/NoTest.

.PARAMETER BatchId
    ProviderBatch identity to execute from the EvidencePlan.

.PARAMETER AttestationOutput
    Outside-worktree destination for the transient execution receipt.

.PARAMETER Serialized
    T1/T2 only. Runs the batch's pytest without xdist (no `-n auto`) and states
    `serialized=true` in the execution context passed to the executor; without
    it the context states `serialized=false`. A plan-bound run must match the
    plan's `serialized` value: the executor refuses a context that differs from
    the batch's required context.

.PARAMETER CommittedBase
    BL-182 OD5: base B of a committed range planned with
    `planner.plan_committed_range`. T1/T2 only, and only with -CommittedTip.
    Passed through unchanged; the executor re-checks the range before and after
    the provider runs and refuses a dirty tree, a HEAD other than the tip, a base
    that is not an ancestor and an empty range.

.PARAMETER CommittedTip
    Full commit id T of that committed range. T1/T2 only, with -CommittedBase.

.PARAMETER Gate
    Execution gate: T0, T1, T2 or NoTest. Required - there is no default, because
    a defaulted gate is a silently chosen basetemp.

.PARAMETER Lane
    Lane number, 1 or 2. Required for T0/T1/T2, because the basetemp is per
    lane. NoTest owns no basetemp, so -Lane does not select one there; -Lane 1
    still states a primary checkout to provenance. Lane 3+ is deferred and
    rejected. -Lane and -NonPrimary must agree: -Lane 1 with -NonPrimary and
    -Lane 2 without -NonPrimary are both refused.

.PARAMETER CanonicalPython
    Interpreter used for the provenance check and inherited by -Command.
    Defaults to <LaneRoot>\.venv\Scripts\python.exe.

.PARAMETER NonPrimary
    State a linked worktree: provenance requires <LaneRoot>\.git to be a
    file. Without this switch, only -Lane 1 states a primary checkout
    (.git must be a directory). A run with neither states no lane kind.

.PARAMETER PowerShellPath
    Absolute path to the PowerShell 7 executable that runs -Command. Defaults to
    the resolved `pwsh`. Anything reporting a major version below 7 is refused.

.PARAMETER BasetempRoot
    Explicit temp root for the owned basetemps of T0/T1/T2. Optional: without
    it OS_DEVINFRA_TEMP_ROOT applies, else the system temp directory (see
    TEMP ROOT above). Refused when empty, relative, not an existing directory,
    or inside a Git checkout or the DevInfra tool root.

.EXAMPLE
    & <DevInfraRoot>\tools\lane-exec.ps1 -RepoRoot <LaneRoot> -CanonicalPython <LaneRoot>\.venv\Scripts\python.exe -Gate T0 -Lane 1 `
        -Command "python -m pytest os_organism\M2\tests\test_profiles.py -q"

.EXAMPLE
    & <DevInfraRoot>\tools\lane-exec.ps1 -RepoRoot <LaneRoot> -NonPrimary `
        -Gate T1 -Lane 2 -CanonicalPython <LaneRoot>\.venv\Scripts\python.exe `
        -EvidencePlanPath <TempRoot>\t1-plan.json -BatchId batch:abc `
        -AttestationOutput <TempRoot>\t1-receipt.json -ExecutionOwner EX2

.EXAMPLE
    & <DevInfraRoot>\tools\lane-exec.ps1 -RepoRoot <LaneRoot> -CanonicalPython <LaneRoot>\.venv\Scripts\python.exe -Gate NoTest -Command "python -V"
#>

param(
    [Parameter(Mandatory = $true)][Alias("RepoRoot")][string]$LaneRoot,
    [string]$Command,
    [string]$Gate,
    [string]$Lane,
    [string]$CanonicalPython,
    [switch]$NonPrimary,
    [string]$PowerShellPath,
    [string]$EvidencePlanPath,
    [string]$BatchId,
    [string]$AttestationOutput,
    [string]$ExecutionOwner,
    [switch]$Serialized,
    [string]$TargetIdentity,
    [string]$CommittedBase,
    [string]$CommittedTip,
    [string]$BasetempRoot
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'

$ValidGates = @('T0', 'T1', 'T2', 'NoTest')
$TestGates = @('T0', 'T1', 'T2')
$ValidLanes = @('1', '2')
$ToolRoot = Split-Path -Parent $PSScriptRoot
# Declared up here, not at the basetemp section, because Complete-Run reads it
# and Complete-Run is reachable from the very first argument refusal - under
# Set-StrictMode 2.0 an unassigned variable would throw inside the exit path.
$Basetemp = ''

# BL-138 AP-6. Same rule, same reason: Complete-Run reads both, and it is
# reachable before the gate is even parsed. L4 - the GATE TOTAL - is the wall
# clock of this whole script, which is deliberately NOT any batch's wall time:
# it also covers provenance, shell resolution and basetemp removal, which no
# batch owns.
$PlanBoundExecution = $false
$TimingClosureEligible = $false
$ExecutorKilled = $false
# X-7f F1: what sat at -AttestationOutput before the executor started, and the
# plan digest of the batch's decision. A receipt is this invocation's only if the
# executor created or replaced that file AND it names this plan and batch.
$ReceiptBefore = $null
$DecidedPlanDigest = ''
$RunStopwatch = [System.Diagnostics.Stopwatch]::StartNew()

# D8: one identity per run, minted here so it exists on every terminal path -
# including the ones that refuse before any child is spawned. A plan-bound run
# hands the same value to the execution module (`--run-id`), so the wrapper's
# block and the child's block name one run rather than two.
$RunId = 'run:' + [guid]::NewGuid().ToString('N')

# BL-147 AP-5 (PL R5). Every child this wrapper starts is bounded. These are the
# `wrapper:*` rows of os_devinfra.quality.execution.TIMEOUT_TABLE, restated by
# hand because this script runs before any interpreter is proven. The execution
# child has no row here: its bound is the `child_seconds` of the batch's one
# timeout decision (E1), which the executor receives unchanged.
$WrapperTimeouts = @{
    'wrapper:provenance'      = 300
    'wrapper:shell_probe'     = 60
    'wrapper:timeout_query'   = 120
    'wrapper:close'           = 120
    'wrapper:command'         = 3600
}

function ConvertTo-NativeArgument([string]$Value) {
    <# One argv element as the MSVC runtime reads it back (CommandLineToArgvW):
       the Windows PowerShell 5.1 host has no ProcessStartInfo.ArgumentList. #>
    if ($Value -ne '' -and $Value -notmatch '[\s"]') { return $Value }
    $escaped = [regex]::Replace($Value, '(\\*)"', '$1$1\"')
    $escaped = [regex]::Replace($escaped, '(\\+)$', '$1$1')
    return '"' + $escaped + '"'
}

function Stop-ChildTree {
    <#
        Kill a child and EVERY process below it; returns how many pids the tree
        held. The descendants are enumerated from ONE Win32_Process snapshot
        BEFORE anything is killed -- the technique tools\dev-lanes.core.ps1
        Stop-ProcessTree uses. .NET Process.Kill($true) walks the tree while
        killing it and was measured (BL-147 AP-5d F1) leaving a venv python
        launcher's interpreter alive: once the launcher is dead its child is no
        longer found through it. Only when no snapshot can be taken does this
        fall back to the host's own tree kill.
    #>
    param([Parameter(Mandatory = $true)][System.Diagnostics.Process]$Process)
    $rootId = $Process.Id
    $table = @(Get-CimInstance -ClassName Win32_Process -Property ProcessId, ParentProcessId `
        -ErrorAction SilentlyContinue)
    if ($table.Count -eq 0) {
        if ($PSVersionTable.PSVersion.Major -ge 6) {
            try { $Process.Kill($true) } catch { }
        } else {
            try { & taskkill.exe /T /F /PID $rootId 2>&1 | Out-Null } catch { }
        }
        return 1
    }
    $tree = New-Object System.Collections.Generic.List[int]
    $tree.Add($rootId)
    for ($index = 0; $index -lt $tree.Count; $index++) {
        foreach ($row in $table) {
            $id = [int]$row.ProcessId
            if ([int]$row.ParentProcessId -eq $tree[$index] -and $id -ne $tree[$index] -and -not $tree.Contains($id)) {
                $tree.Add($id)
            }
        }
    }
    foreach ($id in $tree) {
        try { Stop-Process -Id $id -Force -ErrorAction Stop } catch { }
    }
    return $tree.Count
}

function Invoke-BoundedChild {
    <#
        Start one child with a hard bound. On expiry the WHOLE process tree is
        killed through Stop-ChildTree -- never just the direct child -- and
        TimedOut says so. -Capture reads stdout and stderr privately and returns their
        lines; without it the child writes straight to this script's own
        handles, which is how the live line reaches the operator.
    #>
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [string[]]$Arguments = @(),
        [Parameter(Mandatory = $true)][int]$TimeoutSeconds,
        [switch]$Capture
    )
    $info = New-Object System.Diagnostics.ProcessStartInfo $FilePath
    $modernHost = $PSVersionTable.PSVersion.Major -ge 6
    if ($modernHost) {
        foreach ($argument in $Arguments) { $info.ArgumentList.Add([string]$argument) }
    } else {
        $info.Arguments = (@($Arguments | ForEach-Object { ConvertTo-NativeArgument ([string]$_) }) -join ' ')
    }
    $info.UseShellExecute = $false
    $info.WorkingDirectory = (Get-Location).Path
    if ($Capture) {
        $info.RedirectStandardOutput = $true
        $info.RedirectStandardError = $true
    }
    $process = [System.Diagnostics.Process]::Start($info)
    $stdout = $null
    $stderr = $null
    if ($Capture) {
        $stdout = $process.StandardOutput.ReadToEndAsync()
        $stderr = $process.StandardError.ReadToEndAsync()
    }
    $finished = $process.WaitForExit([int]([math]::Min([double]$TimeoutSeconds * 1000, [int]::MaxValue)))
    if (-not $finished) {
        $null = Stop-ChildTree -Process $process
        $null = $process.WaitForExit(30000)
    } else {
        # The parameterless wait also drains the asynchronous readers.
        $process.WaitForExit()
    }
    $lines = @()
    if ($Capture) {
        foreach ($task in @($stdout, $stderr)) {
            if ($task.Wait(30000)) {
                $lines += @(([string]$task.Result) -split "\r?\n" | Where-Object { $_ -ne '' })
            }
        }
    }
    $code = -1
    if ($finished) { $code = $process.ExitCode }
    return [pscustomobject]@{ TimedOut = (-not $finished); ExitCode = $code; Lines = $lines }
}

function Get-OutputSnapshot {
    <#
        X-7f F1. The bytes at a path, as '<length>:<sha256>', or '' when there is
        no file. Taken before and after the execution child, it tells a receipt
        the executor published from one that was only already there.
    #>
    param([string]$Path)
    if (-not $Path -or -not (Test-Path -LiteralPath $Path -PathType Leaf)) { return '' }
    $item = Get-Item -LiteralPath $Path
    return ('{0}:{1}' -f $item.Length, (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash)
}

function Test-PublishedReceipt {
    <#
        X-7f F1. True only when this invocation's executor published the receipt
        at -AttestationOutput: the file is there, its bytes are not the bytes that
        were there before the launch (a refusal before publication leaves them
        alone; every receipt carries its own start time), and it names this plan
        digest and batch. Anything else is reported as no receipt, never as one.
    #>
    if (-not $AttestationOutput -or $null -eq $ReceiptBefore) { return $false }
    $after = Get-OutputSnapshot $AttestationOutput
    if (-not $after -or $after -ceq $ReceiptBefore) { return $false }
    try {
        $value = Get-Content -LiteralPath $AttestationOutput -Raw | ConvertFrom-Json -ErrorAction Stop
    } catch {
        return $false
    }
    return ([string]$value.batch_id -ceq $BatchId -and $DecidedPlanDigest -and
            [string]$value.plan_digest -ceq $DecidedPlanDigest)
}

function Get-BatchTimeoutDecision {
    <#
        E1. Ask the selected export for the ONE timeout decision of this batch
        invocation and check that it is one: exactly one TIMEOUT_DECISION= line,
        naming this plan digest, batch and gate, with a positive provider bound
        below the child bound. Returns Text (handed to the executor unchanged,
        which validates it again), Provider, Child and Source -- or $null after
        printing why. A refusal never falls back to a fixed bound.
    #>
    param([Parameter(Mandatory = $true)][string]$PlanPath)
    $query = Invoke-BoundedChild -FilePath $CanonicalPython -Arguments @(
        '-m', 'os_devinfra.quality.gate_timing', '--timeout-for',
        '--plan', $PlanPath, '--batch', $BatchId, '--gate', $GateName,
        '--product-root', $LaneRoot
    ) -TimeoutSeconds $WrapperTimeouts['wrapper:timeout_query'] -Capture
    $why = ''
    $value = $null
    $text = ''
    $provider = 0
    $child = 0
    $answers = @(@($query.Lines) | Where-Object { ([string]$_).StartsWith('TIMEOUT_DECISION=') })
    if ($query.TimedOut) {
        $why = "query exceeded $($WrapperTimeouts['wrapper:timeout_query']) s; process tree killed"
    } elseif ($query.ExitCode -ne 0) {
        $why = "query exit $($query.ExitCode)"
    } elseif ($answers.Count -ne 1) {
        $why = "expected one TIMEOUT_DECISION line, got $($answers.Count)"
    } else {
        $text = ([string]$answers[0]).Substring('TIMEOUT_DECISION='.Length)
        $planDigest = ''
        try {
            $value = $text | ConvertFrom-Json -ErrorAction Stop
            $planDigest = [string]((Get-Content -LiteralPath $PlanPath -Raw | ConvertFrom-Json -ErrorAction Stop).plan_digest)
        } catch {
            $why = "unreadable decision or plan: $($_.Exception.Message)"
            $value = $null
        }
        if ($null -ne $value) {
            $provider = $value.provider_seconds
            $child = $value.child_seconds
            if ([string]$value.batch -cne $BatchId -or [string]$value.gate -cne $GateName -or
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
        Write-Host "[BLOCKED] TIMEOUT_DECISION_REFUSED: $why" -ForegroundColor Red
        foreach ($line in @(@($query.Lines) | Select-Object -Last 5)) { Write-Host "        $line" -ForegroundColor Gray }
        return $null
    }
    return [pscustomobject]@{
        Text = $text; Provider = [long]$provider; Child = [long]$child; Source = [string]$value.source
        PlanDigest = $planDigest
    }
}

function Get-PytestSummaryLine {
    <#
        BL-206 AP-A2. The last pytest summary line in captured output, or ''.

        pytest ends a session with one line of counts and the wall time
        ("3 passed, 2 skipped in 1.20s", framed by '=' unless -q). A passing T0
        prints it, so its pass/skip counts survive the capture the wrapper
        discards. Colour codes and the '=' frame are stripped; a command that
        printed no such line yields ''.
    #>
    param([string[]]$Lines)
    $pattern = '^(?:no tests ran|\d+ [a-z]+)(?:, \d+ [a-z]+)* in \d+(?:\.\d+)?s(?: \([^)]*\))?$'
    for ($i = @($Lines).Count - 1; $i -ge 0; $i--) {
        $text = [regex]::Replace([string]$Lines[$i], '\x1b\[[0-9;]*m', '').Trim().Trim('=').Trim()
        if ($text -cmatch $pattern) { return $text }
    }
    return ''
}

function Get-T0ParallelDecision {
    <#
        D12. Whether a T0 -Command deserves the wrapper's `-n auto`.

        WHY THIS EXISTS. T0 is the only serial pytest path this repo offers, and
        AP-5 measured what that costs: every one of the 35 archived gate receipts
        ran parallel, and the 319-461 s "serial suite" figures came from T0
        commands that no receipt records. An executor timing the suite through T0
        measures roughly 4.5x the gate and has no way to know it.

        WHAT IT MAY NOT DO. -Command is never rewritten - that rule predates this
        and survives it. The wrapper already OWNS PYTEST_ADDOPTS for T0 (it puts
        the basetemp there), so the only thing added is one more token in a
        variable this script already writes. The caller's string is untouched.

        THE RULE. Parallel when the command targets a whole tree - a directory,
        several paths, or no path at all (which means pytest's rootdir, i.e. the
        whole suite, and is the case that produced the 4.5x). Serial when it
        targets one file or one node id, where xdist's worker startup costs more
        than it saves. Never when the caller has already spoken: an explicit
        -n / --numprocesses / -p no:xdist is a decision, not an omission.

        Returns a hashtable: Parallel (bool) and Reason (string, for the line
        printed to the operator).
    #>
    param([string]$CommandText, [string]$Root)

    $decision = @{ Parallel = $false; Reason = 'not a pytest command' }
    if (-not ($CommandText -match '(?i)(?:^|\s)(?:[^\s]*[\\/])?pytest(?:\.exe)?(?=\s|$)')) {
        return $decision
    }

    # Quoted segments survive as single tokens; anything else splits on space.
    $tokens = @()
    foreach ($match in [regex]::Matches($CommandText, '"[^"]*"|''[^'']*''|\S+')) {
        $tokens += $match.Value.Trim('"', "'")
    }

    if ($tokens -match '^(?:-n|--numprocesses(?:=.*)?|--dist(?:=.*)?)$' -or
        ($tokens -join ' ') -match '(?i)(?:^|\s)-p\s+no:xdist(?:\s|$)' -or
        ($tokens -join ' ') -match '(?i)--numprocesses') {
        return @{ Parallel = $false; Reason = 'the command already states its own xdist policy' }
    }

    # Options that consume the NEXT token, so an expression like `-k not_slow`
    # is never mistaken for a path.
    $valueOptions = @('-k', '-m', '-p', '-c', '-o', '-W', '--rootdir', '--dist', '--junitxml')
    $targets = @()
    $skipNext = $false
    $seenPytest = $false
    foreach ($token in $tokens) {
        if ($skipNext) { $skipNext = $false; continue }
        if (-not $seenPytest) {
            if ($token -match '(?i)^(?:[^\s]*[\\/])?pytest(?:\.exe)?$') { $seenPytest = $true }
            continue
        }
        if ($valueOptions -contains $token) { $skipNext = $true; continue }
        if ($token.StartsWith('-')) { continue }
        $targets += $token
    }

    if ($targets.Count -eq 0) {
        return @{ Parallel = $true; Reason = 'no path given, so pytest collects the whole rootdir' }
    }
    if ($targets.Count -gt 1) {
        return @{ Parallel = $true; Reason = "$($targets.Count) paths" }
    }

    $only = $targets[0]
    if ($only.Contains('::')) {
        return @{ Parallel = $false; Reason = 'a single node id' }
    }
    # Disk first, because it is the truth when it is available. Then a lexical
    # fallback, because it often is not: a path is resolved against the LANE
    # root, and the same command is legitimately run against a disposable lane
    # that carries only a fraction of the tree. Deciding purely on existence
    # would make one command parallel in one lane and serial in another, which
    # is the kind of invisible difference this whole BL exists to remove.
    $resolved = $only
    if (-not [System.IO.Path]::IsPathRooted($resolved)) {
        $resolved = Join-Path $Root $only
    }
    if (Test-Path -LiteralPath $resolved -PathType Container) {
        return @{ Parallel = $true; Reason = 'a directory' }
    }
    if (Test-Path -LiteralPath $resolved -PathType Leaf) {
        return @{ Parallel = $false; Reason = 'a single file' }
    }
    if ($only -match '(?i)\.py$') {
        return @{ Parallel = $false; Reason = 'a single file' }
    }
    return @{ Parallel = $true; Reason = 'a directory' }
}

function Write-ResultLine {
    <#
        The verdict line, coloured: green PASS, red FAIL and BLOCKED, yellow
        ERROR. The twin of the controller's helper, and deliberately a copy -
        this script is launched on its own and shares no module with it, exactly
        as the result block it belongs to is already a copy.

        The colour is console STATE, never bytes. The write is the same
        Write-Host it always was and the console attribute is set around it, so
        a redirected or piped run - which is how the orchestrator and this
        tool's own suite read the block - captures the bytes it captured before.
        `-ForegroundColor` would let the host choose the rendering instead, and
        on a VT terminal that rendering is escape sequences in the same stream
        as the text. The restore runs in `finally` so no colour survives the
        line, and a host with no console to set is skipped rather than raised.
    #>
    param(
        [Parameter(Mandatory = $true)]
        [ValidateSet('PASS', 'FAIL', 'BLOCKED', 'ERROR')]
        [string]$Result
    )
    $colour = switch ($Result) {
        'PASS' { [ConsoleColor]::Green }
        'FAIL' { [ConsoleColor]::Red }
        'BLOCKED' { [ConsoleColor]::Red }
        'ERROR' { [ConsoleColor]::Yellow }
    }
    $restore = $null
    if (-not [Console]::IsOutputRedirected) {
        try {
            $restore = [Console]::ForegroundColor
            [Console]::ForegroundColor = $colour
        } catch {
            $restore = $null
        }
    }
    try {
        Write-Host "RESULT=$Result"
    } finally {
        if ($null -ne $restore) {
            try { [Console]::ForegroundColor = $restore } catch { }
        }
    }
}

function Complete-Run {
    <#
        The single terminal exit of this script. Every path ends here, whether it
        passed, failed, was refused, or crashed - before D8 a refusal and a red
        batch were told apart only by an exit code nobody could see, and the last
        line on screen was a *progress* line that operators read as the verdict.

        Four short, self-contained lines. A console that hard-wraps child output
        mid-phrase must not be able to split one fact across two lines, so no fact
        shares a line with another; the exit code and the receipt remain the
        machine truth behind them.
    #>
    param(
        [Parameter(Mandatory = $true)]
        [ValidateSet('PASS', 'FAIL', 'BLOCKED', 'ERROR')]
        [string]$Result,
        [Parameter(Mandatory = $true)][int]$ExitCode,
        [string]$ReceiptPath = ''
    )
    if ($Basetemp) { Remove-Item -LiteralPath 'env:PYTEST_ADDOPTS' -ErrorAction SilentlyContinue }

    # BL-147 AP-4 WO-4-D (PL R3). The leaf is TRANSIENT on PASS: its producer
    # removes it at gate close. After FAIL, BLOCKED or ERROR it is RETAINED_ON_FAIL
    # with N=1 -- the failing run's own leaf, for diagnosis -- until the next
    # same-leaf run removes it in section 5, as it always has. A leaf this caller
    # cannot remove is reported and left; the verdict below is unaffected.
    if ($Basetemp -and $Result -eq 'PASS' -and (Test-Path -LiteralPath $Basetemp)) {
        try { Remove-Item -LiteralPath $Basetemp -Recurse -Force -ErrorAction Stop } catch { }
        if (Test-Path -LiteralPath $Basetemp) {
            Write-Host "[WARN] Basetemp retained after PASS (not removable): $Basetemp"
        }
    }

    # L4, BL-138 AP-6. ABOVE the block and never inside it: the four lines below
    # are asserted byte for byte, ANSI-free and CRLF-terminated, and nothing may
    # join them. Uncoloured for the same reason - a single escape byte anywhere
    # in this stream fails assert_block_bytes.
    #
    # The whole emission is wrapped, and the persist half is guarded further,
    # because this function is reachable from the very first argument refusal:
    # an unvalidated interpreter or a store defect must not make a BLOCKED run
    # die inside its own exit path. A gate total that cannot be recorded is
    # simply not recorded.
    try {
        $RunStopwatch.Stop()
        $GateSeconds = [math]::Round($RunStopwatch.Elapsed.TotalSeconds, 2)
        Write-Host "[*] Gate total: $GateSeconds s"
        if ($TimingClosureEligible -and $CanonicalPython -and
            (Test-Path -LiteralPath $CanonicalPython -PathType Leaf)) {
            # BL-147 AP-5 (PL R3): the batch's closure is written beside its
            # receipt and printed here, at gate close, above the block.
            $closeArgs = @('-m', 'os_devinfra.quality.gate_timing', '--close',
                           '--run-id', $RunId, '--seconds', [string]$GateSeconds,
                           '--product-root', $LaneRoot)
            if ($AttestationOutput) {
                $sidecar = [System.IO.Path]::ChangeExtension($AttestationOutput, '.timing.json')
                if (Test-Path -LiteralPath $sidecar -PathType Leaf) { $closeArgs += @('--sidecar', $sidecar) }
            }
            $closed = Invoke-BoundedChild -FilePath $CanonicalPython -Arguments $closeArgs `
                -TimeoutSeconds $WrapperTimeouts['wrapper:close'] -Capture
            foreach ($line in $closed.Lines) { Write-Host $line }
            if ($closed.TimedOut) { Write-Host "[WARN] gate close exceeded $($WrapperTimeouts['wrapper:close']) s; not recorded" -ForegroundColor Yellow }
        }
    } catch {
        # Recorded or not, the verdict below is unaffected.
    }

    Write-ResultLine -Result $Result
    Write-Host "EXIT_CODE=$ExitCode"
    Write-Host "RUN_ID=$RunId"
    Write-Host "RECEIPT_PATH=$ReceiptPath"
    exit $ExitCode
}

function Resolve-PhysicalPath {
    <#
        The path with every junction or symbolic link along it replaced by its
        target - what Python's Path.resolve() answers - so a link cannot smuggle
        a worktree past the checkout test. Reads only; bounded hops.
    #>
    param([Parameter(Mandatory = $true)][string]$Path, [int]$Depth = 0)
    $full = [IO.Path]::GetFullPath($Path)
    if ($Depth -gt 32) { return $full }
    $root = [IO.Path]::GetPathRoot($full)
    $rest = @($full.Substring($root.Length).Split([char[]]@('\', '/'), [StringSplitOptions]::RemoveEmptyEntries))
    $current = $root
    for ($i = 0; $i -lt $rest.Count; $i++) {
        $next = Join-Path $current $rest[$i]
        $item = Get-Item -LiteralPath $next -Force -ErrorAction SilentlyContinue
        if ($item -and $item.LinkType) {
            $target = [string](@($item.Target) | Select-Object -First 1)
            if ($target) {
                $target = $target -replace '^\\\\\?\\|^\\\?\?\\', ''
                if (-not [IO.Path]::IsPathRooted($target)) { $target = Join-Path $current $target }
                for ($j = $i + 1; $j -lt $rest.Count; $j++) { $target = Join-Path $target $rest[$j] }
                return Resolve-PhysicalPath -Path $target -Depth ($Depth + 1)
            }
        }
        $current = $next
    }
    return $current
}

function Test-DevInfraTempRootValue {
    <#
        Admission of one CONFIGURED temp root, the twin of
        os_devinfra.quality.temp_root.admit_temp_root: non-empty, absolute,
        an existing directory, and - both as spelled and with links resolved -
        outside the DevInfra tool root, every .git directory and every Git
        checkout. Returns Root and Error; Error is one line, or ''.
    #>
    param([Parameter(Mandatory = $true)][string]$Origin, [string]$Value, [Parameter(Mandatory = $true)][string]$Tool)
    $text = ([string]$Value).Trim()
    $why = ''
    $full = ''
    if (-not $text) {
        $why = 'is empty'
    } elseif ($text -notmatch '^(?:[A-Za-z]:[\\/]|[\\/]{2}[^\\/])') {
        $why = 'is not an absolute path'
    } elseif (-not (Test-Path -LiteralPath $text -PathType Container)) {
        $why = 'is not an existing directory'
    } else {
        $full = [IO.Path]::GetFullPath($text)
        $toolRoot = [IO.Path]::GetFullPath($Tool).TrimEnd('\', '/')
        foreach ($candidate in @($full, (Resolve-PhysicalPath -Path $full)) | Select-Object -Unique) {
            $bare = $candidate.TrimEnd('\', '/')
            if (($bare -ieq $toolRoot) -or $bare.StartsWith($toolRoot + '\', [StringComparison]::OrdinalIgnoreCase)) {
                $why = 'lies inside the DevInfra tool root'
            } elseif (($candidate -split '[\\/]') -contains '.git') {
                $why = 'lies inside a .git directory'
            } else {
                $cursor = $candidate
                while ($cursor) {
                    if (Test-Path -LiteralPath (Join-Path $cursor '.git')) {
                        $why = "lies inside the Git checkout '$($cursor.TrimEnd('\', '/'))'"
                        break
                    }
                    $parent = Split-Path -Parent $cursor
                    if ((-not $parent) -or ($parent -eq $cursor)) { break }
                    $cursor = $parent
                }
            }
            if ($why) { break }
        }
    }
    if ($why) { return [pscustomobject]@{ Root = ''; Error = "TEMP_ROOT_REFUSED: $Origin '$text' $why" } }
    return [pscustomobject]@{ Root = $full; Error = '' }
}

function Resolve-DevInfraTempRoot {
    <#
        BL-203. The one DevInfra temp root: -BasetempRoot when given, else
        OS_DEVINFRA_TEMP_ROOT, else the system temp directory - the rule of
        os_devinfra.quality.temp_root.resolve_temp_root, restated because
        this script runs before any interpreter is proven. The system temp is
        Python's: the first of TMPDIR, TEMP, TMP naming an existing directory,
        else the platform's answer. A configured variable is admitted even when
        -BasetempRoot overrides it here, because the Python children resolve it
        from the environment they inherit: an invalid one refuses this run
        before anything is written or deleted, not halfway through. Returns
        Root, Origin and Error; Error is one line, or ''. Reads only.
    #>
    param([bool]$ExplicitGiven, [string]$Explicit, [Parameter(Mandatory = $true)][string]$Tool)
    $variable = $null
    if (Test-Path -LiteralPath 'env:OS_DEVINFRA_TEMP_ROOT') {
        $variable = Test-DevInfraTempRootValue -Origin 'OS_DEVINFRA_TEMP_ROOT' `
            -Value ([string]$env:OS_DEVINFRA_TEMP_ROOT) -Tool $Tool
    }
    if ($ExplicitGiven) {
        $explicitRoot = Test-DevInfraTempRootValue -Origin '-BasetempRoot' -Value $Explicit -Tool $Tool
        if ($explicitRoot.Error) { return [pscustomobject]@{ Root = ''; Origin = '-BasetempRoot'; Error = $explicitRoot.Error } }
        if ($variable -and $variable.Error) {
            return [pscustomobject]@{ Root = ''; Origin = 'OS_DEVINFRA_TEMP_ROOT'; Error = $variable.Error }
        }
        return [pscustomobject]@{ Root = $explicitRoot.Root; Origin = '-BasetempRoot'; Error = '' }
    }
    if ($variable) {
        return [pscustomobject]@{ Root = $variable.Root; Origin = 'OS_DEVINFRA_TEMP_ROOT'; Error = $variable.Error }
    }
    foreach ($name in 'TMPDIR', 'TEMP', 'TMP') {
        $candidate = [Environment]::GetEnvironmentVariable($name)
        if ($candidate -and (Test-Path -LiteralPath $candidate -PathType Container)) {
            return [pscustomobject]@{ Root = [IO.Path]::GetFullPath($candidate); Origin = "system temp ($name)"; Error = '' }
        }
    }
    return [pscustomobject]@{ Root = [IO.Path]::GetFullPath([IO.Path]::GetTempPath()); Origin = 'system temp'; Error = '' }
}

function Get-GateEnvironmentRefusals {
    <#
        BL-206 AP-A1. The twin of os_devinfra.quality.gate_environment
        (gate_environment_refusals), restated because a T0 command runs no
        admitting interpreter: every T0 child copies this environment, so an
        instance/root variable would bind Product code to a real installation,
        and a malformed GIT_CONFIG_COUNT / _KEY_<n> / _VALUE_<n> set would make
        every Git call in the run die. Git's own rule (config.c): an absent
        count declares nothing; the count is strtoul base 10 with nothing after
        the digits (empty = 0, above INT_MAX or negative = too many); every
        index below it needs both variables, where an empty VALUE is
        legitimate; a key needs section, dot and variable name, the outer two
        ASCII alphanumerics or '-', the name starting with a letter, and the
        subsection anything but a newline. Leading zeros of the count are
        trimmed and its length bounded before conversion. Returns the problems,
        naming variables and indices, never values; empty when admitted. Reads
        only. -Environment (names to values) replaces the process environment,
        so the shared case table of tests/quality/test_gate_environment.py can
        drive this function without setting anything; names match
        case-insensitively either way, as Windows and Git read them.
    #>
    param([System.Collections.IDictionary]$Environment = $null)
    if ($null -eq $Environment) { $Environment = [Environment]::GetEnvironmentVariables() }
    $source = [System.Collections.Generic.Dictionary[string, string]]::new([StringComparer]::OrdinalIgnoreCase)
    foreach ($entry in $Environment.GetEnumerator()) { $source[[string]$entry.Key] = [string]$entry.Value }
    $read = { param([string]$Name) if ($source.ContainsKey($Name)) { $source[$Name] } else { $null } }
    $problems = @()
    foreach ($name in @('OS_ORGANISM_INSTANCE_DIR', 'OS_ORGANISM_ROOT', 'GEPETTO_INSTANCE_DIR', 'GEPETTO_ROOT')) {
        if ($source.ContainsKey($name)) {
            $problems += "${name}: instance/root variable is set"
        }
    }
    $countText = & $read 'GIT_CONFIG_COUNT'
    if ($null -eq $countText) { return $problems }
    $count = 0
    if ($countText -ne '') {
        $match = [regex]::Match($countText, '\A[ \t\n\v\f\r]*([+-]?)([0-9]+)\z')
        if (-not $match.Success) { return ($problems + 'GIT_CONFIG_COUNT: bogus count') }
        $digits = $match.Groups[2].Value.TrimStart('0')
        if ($match.Groups[1].Value -eq '-' -and $digits) {
            return ($problems + 'GIT_CONFIG_COUNT: too many entries (negative count)')
        }
        if ($digits.Length -gt 10 -or ($digits -and [long]$digits -gt 2147483647)) {
            return ($problems + 'GIT_CONFIG_COUNT: too many entries (above INT_MAX)')
        }
        if ($digits) { $count = [long]$digits }
    }
    for ($index = 0; $index -lt $count; $index++) {
        $keyName = "GIT_CONFIG_KEY_$index"
        $valueName = "GIT_CONFIG_VALUE_$index"
        $key = & $read $keyName
        $missing = @()
        if (-not $source.ContainsKey($keyName)) { $missing += $keyName }
        if (-not $source.ContainsKey($valueName)) { $missing += $valueName }
        if ($missing.Count) {
            # Git stops at the first missing index, and so does this.
            foreach ($name in $missing) { $problems += "${name}: missing (index $index of $count)" }
            break
        }
        $why = ''
        $last = $key.LastIndexOf('.')
        if ($key -eq '') { $why = 'empty key' }
        elseif ($last -le 0) { $why = 'key has no section' }
        elseif ($last -eq $key.Length - 1) { $why = 'key has no variable name' }
        else {
            $dot = $false
            for ($i = 0; $i -lt $key.Length; $i++) {
                $char = [string]$key[$i]
                if ($char -eq '.') { $dot = $true }
                if ((-not $dot) -or ($i -gt $last)) {
                    if (($char -cnotmatch '\A[A-Za-z0-9-]\z') -or
                        (($i -eq $last + 1) -and ($char -cnotmatch '\A[A-Za-z]\z'))) {
                        $why = 'invalid key character'; break
                    }
                } elseif ($char -eq "`n") {
                    $why = 'newline in key subsection'; break
                }
            }
        }
        if ($why) { $problems += "${keyName}: $why" }
    }
    return $problems
}

function Block {
    param([Parameter(Mandatory = $true)][string[]]$Reason)
    Write-Host "[BLOCKED] $($Reason[0])" -ForegroundColor Red
    for ($i = 1; $i -lt $Reason.Count; $i++) {
        Write-Host "          $($Reason[$i])" -ForegroundColor Cyan
    }
    Write-Host "          Command NOT executed." -ForegroundColor Cyan
    Complete-Run -Result BLOCKED -ExitCode 2
}

$GateGiven = ''
if ($Gate) { $GateGiven = $Gate.Trim() }
$LaneGiven = ''
if ($Lane) { $LaneGiven = $Lane.Trim() }

# === 1. privilege ===
# Read before anything can name a directory: the privilege level is an INPUT to
# the basetemp, not a veto over it. Determining it is fail-closed - if the
# identity cannot be read at all, $ErrorActionPreference terminates the script
# here rather than letting the run pick a directory it cannot justify.
$IsElevated = (New-Object Security.Principal.WindowsPrincipal(
    [Security.Principal.WindowsIdentity]::GetCurrent())).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
$PrivilegeLabel = if ($IsElevated) { 'elevated' } else { 'standard' }

# === 2. gate and lane ===
$GateName = ''
foreach ($candidate in $ValidGates) { if ($candidate -eq $GateGiven) { $GateName = $candidate } }

if (-not $GateGiven) {
    Block @("-Gate is mandatory: T0 | T1 | T2 | NoTest.",
            "A run without a declared gate has no basetemp and no privilege",
            "level - both are execution context, not defaults.")
}
if (-not $GateName) {
    Block @("Unknown -Gate '$GateGiven'. Allowed: T0 | T1 | T2 | NoTest.")
}

if ($LaneGiven -and ($ValidLanes -notcontains $LaneGiven)) {
    Block @("Unknown -Lane '$LaneGiven'. Allowed: 1 | 2.",
            "Lane 3+ is deferred; it owns no basetemp in master.md section 3.")
}
if (($TestGates -contains $GateName) -and (-not $LaneGiven)) {
    Block @("-Lane is mandatory for -Gate $GateName. Allowed: 1 | 2.",
            "The basetemp is per lane; there is no lane-agnostic test run.")
}
# A labelled lane and -NonPrimary must name the same kind. Disagreement
# writes into the wrong lane's basetemp, so it is refused before section 5.
if (($LaneGiven -eq '1') -and $NonPrimary) {
    Block @("-Lane 1 with -NonPrimary: lane 1 IS the primary lane.")
}
if (($LaneGiven -eq '2') -and (-not $NonPrimary)) {
    Block @("-Lane 2 without -NonPrimary: lane 2 is a linked worktree and must",
            "be stated non-primary so provenance requires .git to be a file.")
}

$PlanBoundExecution = $GateName -in @('T1', 'T2')
if ($PlanBoundExecution) {
    if ($Command) {
        Block @("-Command is forbidden for plan-bound $GateName.",
                "Evidence is derived only from the authorized ProviderBatch.")
    }
    if (-not $EvidencePlanPath) { Block @("-EvidencePlanPath is mandatory for $GateName.") }
    if (-not $BatchId) { Block @("-BatchId is mandatory for $GateName.") }
    if (-not $AttestationOutput) {
        Block @("-AttestationOutput is mandatory for $GateName.")
    }
    if (-not $ExecutionOwner) {
        Block @("-ExecutionOwner is mandatory for $GateName.")
    }
    if (-not (Test-Path -LiteralPath $EvidencePlanPath -PathType Leaf)) {
        Block @("-EvidencePlanPath not found: $EvidencePlanPath")
    }
    if ([bool]$CommittedBase -ne [bool]$CommittedTip) {
        Block @("-CommittedBase and -CommittedTip go together.")
    }
} else {
    if (-not $Command) {
        Block @("-Command is mandatory for $GateName.")
    }
    if ($EvidencePlanPath -or $BatchId -or $AttestationOutput -or $ExecutionOwner -or
        $Serialized -or $TargetIdentity -or $CommittedBase -or $CommittedTip) {
        Block @("Evidence parameters are forbidden for $GateName.")
    }
}
$ParallelPytest = (($GateName -eq 'T1') -or ($GateName -eq 'T2')) -and
    (-not $Serialized)

# === 3. gate environment and basetemp collisions ===
# BL-206 AP-A1. T0 only: T1/T2 and T3 children admit the same rule themselves
# (os_devinfra.quality.gate_environment), and NoTest is not a gate run.
if ($GateName -eq 'T0') {
    $environmentProblems = @(Get-GateEnvironmentRefusals)
    if ($environmentProblems.Count) {
        Block (@("GATE_ENVIRONMENT_REFUSED (T0): this environment would mislead the Product code the command runs.") +
               $environmentProblems +
               @("No collection, provider or command was started; nothing is scrubbed or repaired.",
                 "Clear these variables, or correct the GIT_CONFIG_* set, and re-run."))
    }
}

$InheritedAddopts = ''
if (Test-Path -LiteralPath 'env:PYTEST_ADDOPTS') {
    $InheritedAddopts = ([string]$env:PYTEST_ADDOPTS).Trim()
}

if ($TestGates -contains $GateName) {
    if ((-not $PlanBoundExecution) -and ($Command -match '--basetemp')) {
        Block @("--basetemp in -Command. The wrapper owns the basetemp for $GateName.",
                "A CLI --basetemp beats PYTEST_ADDOPTS, so this is not merged and",
                "not rewritten - remove it from -Command.")
    }
    if ($InheritedAddopts) {
        Block @("Inherited PYTEST_ADDOPTS is not empty: '$InheritedAddopts'.",
                "Any inherited value is a bypass of the owned basetemp; there is",
                "no merge. Clear PYTEST_ADDOPTS and re-run.")
    }
} else {
    # Misuse protection only - see the NoTest paragraph in .DESCRIPTION.
    if (($Command -match '(?i)(?:^|\s)(?:[^\s]*[\\/])?pytest(?:\.exe)?(?=\s|$)') -or
        ($Command -match '--basetemp')) {
        Block @("-Gate NoTest but -Command looks like a pytest invocation.",
                "NoTest owns no basetemp, so such a run would inherit whatever",
                "the environment offers. Declare T0, T1 or T2 instead.")
    }
}

# === 4. lane binding ===
if (-not (Test-Path -LiteralPath $LaneRoot -PathType Container)) {
    Write-Host "[FATAL] Lane root not found: $LaneRoot" -ForegroundColor Red
    Complete-Run -Result BLOCKED -ExitCode 2
}
$LaneRoot = (Resolve-Path -LiteralPath $LaneRoot).Path

if (-not $CanonicalPython) {
    Block @('Explicit -CanonicalPython is required; no interpreter fallback is permitted.')
}
if (-not (Test-Path -LiteralPath $CanonicalPython -PathType Leaf)) {
    Write-Host "[FATAL] Canonical interpreter not found: $CanonicalPython" -ForegroundColor Red
    Write-Host "        Pass -CanonicalPython. The wrapper has no interpreter fallback." -ForegroundColor Cyan
    Complete-Run -Result BLOCKED -ExitCode 2
}
$CanonicalPython = (Resolve-Path -LiteralPath $CanonicalPython).Path

# === 4a. the one temp root (BL-203) ===
# Resolved and admitted before anything is written or deleted. NoTest owns no
# basetemp and resolves nothing here; plan-bound children resolve the same rule
# themselves from the environment they inherit, which this script leaves as is.
$TempRoot = ''
if ($TestGates -contains $GateName) {
    $resolution = Resolve-DevInfraTempRoot -ExplicitGiven $PSBoundParameters.ContainsKey('BasetempRoot') `
        -Explicit $BasetempRoot -Tool $ToolRoot
    if ($resolution.Error) { Block @($resolution.Error) }
    $TempRoot = $resolution.Root
    Write-Host "[*] Temp root: $TempRoot ($($resolution.Origin))" -ForegroundColor Cyan
}

function Invoke-BindingProbe {
    param([string]$FilePath, [string[]]$Arguments, [int]$Seconds = 120)
    $info = [Diagnostics.ProcessStartInfo]::new()
    $info.FileName = $FilePath
    $info.UseShellExecute = $false
    $info.CreateNoWindow = $true
    $info.RedirectStandardOutput = $true
    $info.RedirectStandardError = $true
    $info.StandardOutputEncoding = [Text.Encoding]::UTF8
    $info.StandardErrorEncoding = [Text.Encoding]::UTF8
    # Ambient Git routing must not choose the config/verifier before validation.
    foreach ($key in @($info.EnvironmentVariables.Keys)) {
        if ([string]$key -like 'GIT_*') { $info.EnvironmentVariables.Remove([string]$key) }
    }
    if ($null -ne $info.PSObject.Properties['ArgumentList']) {
        foreach ($arg in $Arguments) { $info.ArgumentList.Add($arg) }
    } else {
        $quoted = foreach ($arg in $Arguments) {
            if ($arg -ne '' -and $arg -notmatch '[\s"]') { $arg; continue }
            $escaped = [regex]::Replace($arg, '(\\*)"', '$1$1\"')
            $escaped = [regex]::Replace($escaped, '(\\+)$', '$1$1')
            '"' + $escaped + '"'
        }
        $info.Arguments = $quoted -join ' '
    }
    $process = [Diagnostics.Process]::new()
    $process.StartInfo = $info
    try {
        [void]$process.Start()
        $out = $process.StandardOutput.ReadToEndAsync()
        $err = $process.StandardError.ReadToEndAsync()
        if (-not $process.WaitForExit($Seconds * 1000)) {
            try { $process.Kill($true) } catch { }
            throw 'BINDING_PROBE_TIMEOUT: bootstrap child exceeded its declared bound'
        }
        if (-not ($out.Wait(1000) -and $err.Wait(1000))) {
            throw 'BINDING_PROBE_PIPE_TIMEOUT: inherited pipe did not close'
        }
        return [pscustomobject]@{ Code = $process.ExitCode; Text = $out.Result.Trim(); Error = $err.Result.Trim() }
    } catch {
        return [pscustomobject]@{ Code = 2; Text = ''; Error = $_.Exception.Message }
    } finally { $process.Dispose() }
}

function Invoke-ExportSelection {
    param([string]$Python, [string]$Common, [string]$ProductRoot)
    # Only Git-verified verifier bytes may run before full export validation.
    $bootstrap = @'
import json, os, pathlib, re, stat, subprocess, sys
try:
    common=pathlib.Path(sys.argv[1]).resolve()
    product=pathlib.Path(sys.argv[2]).resolve()
    env={k:v for k,v in os.environ.items() if not k.startswith("GIT_")}
    def git(root,*args):
        return subprocess.run(["git","--no-replace-objects","-C",str(root),*args],env=env,capture_output=True,timeout=120)
    def config(key):
        result=git(product,"config","--no-includes","--file",str(common/"config"),"-z","--get-all",key)
        if result.returncode==1: return None
        if result.returncode: raise ValueError("CONFIG_INVALID")
        values=result.stdout.rstrip(b"\0").split(b"\0")
        if len(values)!=1 or not values[0]: raise ValueError("CONFIG_AMBIGUOUS")
        return values[0].decode("utf-8")
    def unique(pairs):
        result={}
        for key,value in pairs:
            if key in result: raise ValueError("duplicate control-state key: "+key)
            result[key]=value
        return result
    state=common/"gepetto-run-state.json"
    if state.exists() or state.is_symlink():
        try:
            value=json.loads(state.read_text(encoding="utf-8"),object_pairs_hook=unique)
        except Exception as error:
            raise ValueError("control state is unreadable/corrupt: "+str(error))
        if not isinstance(value,dict): raise ValueError("control state is unreadable/corrupt")
        binding=value.get("devinfra")
        if not isinstance(binding,dict): raise ValueError("RUN_BINDING_MISSING")
        source=binding.get("source_root"); sha=binding.get("revision")
    else:
        source=config("gepetto.devinfraRoot"); sha=config("gepetto.devinfraRevision")
        if not source or not sha: raise ValueError("ACTIVATION_UNCONFIGURED")
    if not isinstance(source,str) or not pathlib.Path(source).is_absolute(): raise ValueError("SOURCE_ROOT_REQUIRED")
    if not isinstance(sha,str) or not re.fullmatch(r"[0-9a-f]{40}",sha): raise ValueError("RUN_BINDING_INVALID")
    # D-16 (BL-205): the DevInfra package is the bound revision's own -- exactly one
    # of os_devinfra/ and gepetto_devinfra/ with __init__.py; anything else refuses.
    listed=git(source,"ls-tree","-z","--name-only",sha,"--","os_devinfra/__init__.py","gepetto_devinfra/__init__.py")
    if listed.returncode: raise ValueError("RUN_BINDING_INVALID: bound revision unreadable")
    found=sorted(name.decode("utf-8").split("/")[0] for name in listed.stdout.split(b"\0") if name)
    # Same refusal as revisions.package_layout; restated here because this probe runs
    # before the export's own revisions.py is verified and so cannot import it.
    if len(found)!=1: raise ValueError("EXPORT_LAYOUT_INVALID: exactly one of os_devinfra/__init__.py and gepetto_devinfra/__init__.py required, found "+(" and ".join(name for name in ("os_devinfra","gepetto_devinfra") if name in found) or "neither"))
    namespace=found[0]
    verifier=common/"gepetto-devinfra"/sha/namespace/"revisions.py"
    for path in (verifier,*verifier.parents):
        if path==common.parent: break
        if path.is_symlink() or path.is_junction(): raise ValueError("EXPORT_CONTENT_MISMATCH: linked verifier path")
    if not verifier.is_file() or not stat.S_ISREG(verifier.lstat().st_mode): raise ValueError("EXPORT_MISSING: verifier")
    raw=git(source,"show",sha+":"+namespace+"/revisions.py")
    if raw.returncode or verifier.read_bytes()!=raw.stdout: raise ValueError("EXPORT_CONTENT_MISMATCH: verifier differs from Git")
    child=subprocess.run([sys.executable,"-I","-B",str(verifier),"resolve","--repo-root",str(product)],env=env,capture_output=True,text=True,timeout=240)
    sys.stdout.write(child.stdout); sys.stderr.write(child.stderr)
    raise SystemExit(child.returncode)
except Exception as error:
    print("BLOCK: RUN_BOUND_EXPORT_REFUSED: "+str(error),file=sys.stderr)
    raise SystemExit(2)
'@
    $result = Invoke-BindingProbe -FilePath $Python -Arguments @('-I', '-B', '-c', $bootstrap, $Common, $ProductRoot) -Seconds 300
    if ($result.Code -eq 0) {
        try {
            $payload = ConvertFrom-Json -InputObject $result.Text -ErrorAction Stop
            if ($null -eq $payload -or $null -eq $payload.PSObject.Properties['export'] -or
                $payload.export -isnot [string] -or -not [IO.Path]::IsPathRooted($payload.export)) {
                throw 'missing absolute export path'
            }
        } catch {
            return [pscustomobject]@{ Code = 2; Text = ''; Error = 'BINDING_PROBE_INVALID: verifier returned no valid export selection' }
        }
    }
    return $result
}

$commonProbe = Invoke-BindingProbe -FilePath git -Arguments @('-C', $LaneRoot, 'rev-parse', '--path-format=absolute', '--git-common-dir')
$common = $commonProbe.Text
if ($commonProbe.Code -eq 0 -and ($PlanBoundExecution -or (Test-Path -LiteralPath (Join-Path ([string]$common) 'gepetto-run-state.json')))) {
    $probe = Invoke-ExportSelection -Python $CanonicalPython -Common $common -ProductRoot $LaneRoot
    if ($probe.Code -ne 0) { Block @('RUN_BOUND_EXPORT_REFUSED: ' + $probe.Error) }
    $selected = $probe.Text | ConvertFrom-Json
    $boundWrapper = Join-Path $selected.export 'tools/lane-exec.ps1'
    if ([IO.Path]::GetFullPath($boundWrapper) -cne [IO.Path]::GetFullPath($PSCommandPath)) {
        & $boundWrapper @PSBoundParameters
        exit $LASTEXITCODE
    }
}
$env:OS_DEVINFRA_PRODUCT_ROOT = $LaneRoot
$env:PYTHONDONTWRITEBYTECODE = '1'

# The lane binding IS cwd + PYTHONPATH; set both before proving anything.
Set-Location -LiteralPath $LaneRoot
$env:PYTHONPATH = $LaneRoot + [IO.Path]::PathSeparator + $ToolRoot

# === 5. own the basetemp ===
$Basetemp = ''
if ($TestGates -contains $GateName) {
    # The GATE is part of the name too (BL-138), so T1 and T2 of one lane never
    # share a directory that section 5 is about to delete.
    $leaf = if ($GateName -eq 'T0') {
        "pytest-scoped-lane-$LaneGiven"
    } else {
        "pytest-exec-$($GateName.ToLowerInvariant())-lane-$LaneGiven"
    }
    # The privilege level is part of the NAME, which is what keeps an elevated
    # run from ever leaving a directory in the executor's path (F31). Nothing
    # downstream has to check privilege again.
    if ($IsElevated) { $leaf = $leaf + '-elevated' }
    # Always a leaf BELOW the root: the root itself is never the basetemp, so
    # the removal below and the one at gate close can never reach it.
    $Basetemp = Join-Path $TempRoot $leaf

    Write-Host "[*] Gate: $GateName lane $LaneGiven ($PrivilegeLabel)" -ForegroundColor Cyan
    Write-Host "[*] Basetemp: $Basetemp" -ForegroundColor Cyan

    # What has to hold afterwards is that the directory is gone; whether the
    # cmdlet also raised is secondary. Judging the postcondition instead of the
    # error keeps a concurrent remover from being reported as a failure, while
    # still stopping dead on the case that matters - a directory this privilege
    # level cannot delete.
    if (Test-Path -LiteralPath $Basetemp) {
        $removalError = ''
        try {
            Remove-Item -LiteralPath $Basetemp -Recurse -Force -ErrorAction Stop
        } catch {
            $removalError = $_.Exception.Message
        }
        if (Test-Path -LiteralPath $Basetemp) {
            Write-Host "[FATAL] Basetemp removal failed: $Basetemp" -ForegroundColor Red
            if ($removalError) { Write-Host "        $removalError" -ForegroundColor Cyan }
            Write-Host "        The name is separated per privilege level and lane, so this is" -ForegroundColor Cyan
            Write-Host "        not a foreign owner - something still holds the directory open." -ForegroundColor Cyan
            Write-Host "        Command NOT executed." -ForegroundColor Cyan
            Complete-Run -Result BLOCKED -ExitCode 2
        }
    }

    # pytest reads PYTEST_ADDOPTS through shlex.split in POSIX mode, where a
    # backslash escapes the next character - an unquoted <TempRoot>\... such as
    # C:\Temp\... arrives as C:Temp... The quotes are load-bearing, not decoration.
    $env:PYTEST_ADDOPTS = '--basetemp="' + $Basetemp + '"'
    if ($ParallelPytest) { $env:PYTEST_ADDOPTS += ' -n auto' }
    # D12 (BL-138 AP-6). T0 is caller-selected, so its xdist policy is a
    # HEURISTIC over the command rather than a plan-derived fact - which is why
    # it announces itself on a line of its own instead of applying silently.
    if ($GateName -eq 'T0') {
        $t0 = Get-T0ParallelDecision -CommandText $Command -Root $LaneRoot
        if ($t0.Parallel) {
            $env:PYTEST_ADDOPTS += ' -n auto'
            Write-Host "[*] T0 parallel: -n auto applied ($($t0.Reason))"
        } else {
            Write-Host "[*] T0 serial: no -n auto ($($t0.Reason))"
        }
    }
    Write-Host "[*] PYTEST_ADDOPTS: $env:PYTEST_ADDOPTS" -ForegroundColor Cyan
} else {
    Write-Host "[*] Gate: NoTest ($PrivilegeLabel; no basetemp owned, PYTEST_ADDOPTS untouched)" -ForegroundColor Cyan
}

# === 6. provenance ===
# State a lane kind only from the caller's label. -NonPrimary passes
# --non-primary. -Lane 1 passes --primary. Anything else leaves the kind
# unstated, and provenance skips the topology check.
$provenanceArgs = @('-m', 'os_devinfra.devtools.provenance', '--lane-root', $LaneRoot, '--tool-root', $ToolRoot)
if ($NonPrimary) {
    $provenanceArgs += '--non-primary'
} elseif ($LaneGiven -eq '1') {
    $provenanceArgs += '--primary'
}

Write-Host "[*] Provenance: $LaneRoot" -ForegroundColor Cyan
# The provenance module reports itself with a bare "PASS" on stdout. Streamed
# straight through, that word became the last thing an operator saw before a
# failing run ended - and it has twice been read as that run's verdict.
# It is a NON-TERMINAL check, so its output is captured and restated under this
# script's own prefix; only Complete-Run may print a verdict.
$provenanceRun = Invoke-BoundedChild -FilePath $CanonicalPython -Arguments $provenanceArgs `
    -TimeoutSeconds $WrapperTimeouts['wrapper:provenance'] -Capture
$provenanceOutput = @($provenanceRun.Lines)
$provenanceExit = $provenanceRun.ExitCode
if ($provenanceRun.TimedOut) {
    $provenanceOutput += "provenance exceeded $($WrapperTimeouts['wrapper:provenance']) s; process tree killed"
    $provenanceExit = 2
}

if ($provenanceExit -ne 0) {
    Write-Host "[BLOCKED] Provenance failed (exit $provenanceExit) - command NOT executed." -ForegroundColor Red
    foreach ($line in $provenanceOutput) {
        $text = ([string]$line).Trim()
        if ($text) { Write-Host "          $text" -ForegroundColor Cyan }
    }
    Complete-Run -Result BLOCKED -ExitCode $provenanceExit
}
Write-Host "[*] Provenance: OK" -ForegroundColor Green

# A bare "python" in -Command must resolve to the stated canonical interpreter.
# Prepending its directory keeps PATH from selecting a different one.
$CanonicalScripts = Split-Path -Parent $CanonicalPython
$env:PATH = $CanonicalScripts + ';' + $env:PATH

# PowerShell 7 is the canonical automation shell (operator ruling 2026-08-06).
# Resolve it ONCE to an absolute path: PATH resolution at spawn time, or the
# caller's own edition, would make the same work order run differently depending
# on who launched it. There is deliberately NO fallback to Windows PowerShell -
# a missing 7 blocks the command rather than silently downgrading it.
$Pwsh = ''
if ($PowerShellPath) {
    if (-not (Test-Path -LiteralPath $PowerShellPath -PathType Leaf)) {
        Write-Host "[FATAL] -PowerShellPath not found: $PowerShellPath" -ForegroundColor Red
        Write-Host "        Command NOT executed." -ForegroundColor Cyan
        Complete-Run -Result BLOCKED -ExitCode 2
    }
    $Pwsh = (Resolve-Path -LiteralPath $PowerShellPath).Path
} else {
    $found = Get-Command -Name 'pwsh' -CommandType Application -ErrorAction SilentlyContinue
    if (-not $found) {
        Write-Host "[FATAL] PowerShell 7 (pwsh) not found - command NOT executed." -ForegroundColor Red
        Write-Host "        PowerShell 7 is the canonical automation shell; there is no" -ForegroundColor Cyan
        Write-Host "        fallback to Windows PowerShell. Install it, or pass" -ForegroundColor Cyan
        Write-Host "        -PowerShellPath <absolute path>." -ForegroundColor Cyan
        Complete-Run -Result BLOCKED -ExitCode 2
    }
    $Pwsh = @($found)[0].Source
}

# Asking the executable for its own version proves three things at once: the path
# is runnable, it really is 7+, and the number we print is measured rather than
# assumed. An override aimed at powershell.exe fails here, as it should.
$PwshVersion = ''
try {
    $probe = Invoke-BoundedChild -FilePath $Pwsh `
        -Arguments @('-NoProfile', '-NonInteractive', '-Command', '$PSVersionTable.PSVersion.ToString()') `
        -TimeoutSeconds $WrapperTimeouts['wrapper:shell_probe'] -Capture
    if (-not $probe.TimedOut) { $PwshVersion = (@($probe.Lines) | Select-Object -Last 1) }
} catch {
    $PwshVersion = ''
}
$PwshMajor = 0
if ($PwshVersion) {
    try { $PwshMajor = ([version](([string]$PwshVersion).Trim())).Major } catch { $PwshMajor = 0 }
}
if ($PwshMajor -lt 7) {
    Write-Host "[FATAL] Not a usable PowerShell 7 executable: $Pwsh" -ForegroundColor Red
    Write-Host "        Reported version: '$PwshVersion' - command NOT executed." -ForegroundColor Cyan
    Write-Host "        There is no fallback to Windows PowerShell." -ForegroundColor Cyan
    Complete-Run -Result BLOCKED -ExitCode 2
}

Write-Host "[*] Shell: $Pwsh (PowerShell $PwshVersion)" -ForegroundColor Cyan
if ($PlanBoundExecution) {
    $planPath = (Resolve-Path -LiteralPath $EvidencePlanPath).Path
    # node_test uses the same plan-bound dispatcher; Python measures Node and
    # validates structured per-member evidence before producing a receipt.
    try {
        $dispatchPlan = Get-Content -LiteralPath $planPath -Raw | ConvertFrom-Json
        $dispatchBatch = @($dispatchPlan.batches | Where-Object { $_.id -eq $BatchId })
        if ($dispatchBatch.Count -eq 1 -and $dispatchBatch[0].provider -eq 'node_test') {
            Write-Host '[*] Node dispatch: built-in node --test / JUnit member evidence' -ForegroundColor Cyan
        }
    } catch {
        # The executor below owns malformed-plan refusal and the result block.
    }
    $serializedValue = if ($Serialized) { 'true' } else { 'false' }
    $executionArgs = @(
        '-m', 'os_devinfra.quality.execution',
        '--plan', $planPath,
        '--gate', $GateName,
        '--batch', $BatchId,
        '--lane-root', $LaneRoot,
        '--lane', $LaneGiven,
        '--canonical-python', $CanonicalPython,
        '--powershell', $Pwsh,
        '--privilege', $PrivilegeLabel,
        '--execution-owner', $ExecutionOwner,
        '--serialized', $serializedValue,
        '--output', $AttestationOutput,
        '--run-id', $RunId
    )
    if ($TargetIdentity) { $executionArgs += @('--target-identity', $TargetIdentity) }
    if ($CommittedBase) {
        # BL-182 OD5 R7: the run states the range it is bound to, above the block.
        Write-Host "[*] Source: committed range base=$CommittedBase tip=$CommittedTip" -ForegroundColor Cyan
        $executionArgs += @('--committed-base', $CommittedBase, '--committed-tip', $CommittedTip)
    }
    # E1. ONE timeout decision for this invocation: the provider bound (floor, or
    # 3 x the slowest comparable PASS) and the child bound = provider bound + the
    # declared `batch:child_overhead` allowance. This child is bounded by the
    # child bound; the executor receives the same decision and bounds its
    # provider by it instead of re-reading history. A query that fails, or
    # answers anything but one decision for this plan, batch and gate, blocks:
    # there is no fallback bound.
    $decision = Get-BatchTimeoutDecision -PlanPath $planPath
    if ($null -eq $decision) {
        Write-Host '[BLOCKED] no timeout decision for this batch; nothing was executed' -ForegroundColor Red
        $ChildExit = 2
    } else {
        $childTimeout = [long]$decision.Child
        $DecidedPlanDigest = [string]$decision.PlanDigest
        $executionArgs += @('--timeout-decision', $decision.Text)
        $ReceiptBefore = Get-OutputSnapshot $AttestationOutput
        Write-Host ("[*] Running authorized ProviderBatch: $BatchId (provider bound $($decision.Provider) s, " +
            "$($decision.Source); child bound $childTimeout s)") -ForegroundColor Cyan
        $child = Invoke-BoundedChild -FilePath $CanonicalPython -Arguments $executionArgs `
            -TimeoutSeconds $childTimeout
        $ChildExit = $child.ExitCode
        if ($child.TimedOut) {
            # The outer watchdog, not the provider bound: the executor itself was
            # killed, so no file at the output path -- one it published before the
            # kill, or one left by an earlier run -- is reported as this run's.
            Write-Host "[BLOCKED] execution child exceeded its child bound $childTimeout s; process tree killed, no receipt" -ForegroundColor Red
            $ChildExit = 2
            $ExecutorKilled = $true
        } else {
            # A returned execution child permits diagnostic closure, regardless of verdict.
            $TimingClosureEligible = $true
        }
    }
} else {
    Write-Host "[*] Running: $Command" -ForegroundColor Cyan
    $commandTimeout = $WrapperTimeouts['wrapper:command']
    if ($GateName -eq 'T0') {
        # Capture test output privately; the command and its exit code stay intact.
        $testRun = Invoke-BoundedChild -FilePath $Pwsh `
            -Arguments @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command', $Command) `
            -TimeoutSeconds $commandTimeout -Capture
        $testOutput = @($testRun.Lines)
        $ChildExit = $testRun.ExitCode
        if ($testRun.TimedOut) {
            Write-Host "[BLOCKED] T0 command exceeded $commandTimeout s; process tree killed" -ForegroundColor Red
            $ChildExit = 2
        }
        if ($ChildExit -eq 0) {
            Write-Host '[OK] T0 command completed; no completeness claim' -ForegroundColor Green
            # BL-206 AP-A2: the counts, before the capture is discarded.
            $summary = Get-PytestSummaryLine -Lines $testOutput
            if (-not $summary) { $summary = 'none in the command output' }
            Write-Host "[*] T0 pytest summary: $summary"
        } else {
            Write-Host '[FAIL] T0 command failed; failing node unavailable' -ForegroundColor Red
            # BL-147 AP-5 (PL R4). The complete output goes to disk in the leaf,
            # which is RETAINED_ON_FAIL; the excerpt is the TAIL, where pytest
            # prints its summary, not the header.
            try {
                if (-not (Test-Path -LiteralPath $Basetemp)) { New-Item -ItemType Directory -Path $Basetemp -Force | Out-Null }
                $outputLog = Join-Path $Basetemp 't0-output.log'
                [System.IO.File]::WriteAllLines($outputLog, [string[]]$testOutput, [System.Text.UTF8Encoding]::new($false))
                Write-Host "[*] T0 full output: $outputLog" -ForegroundColor Gray
            } catch { }
            $budget = 4000
            $tail = @()
            foreach ($line in @($testOutput | Select-Object -Last 19)) {
                $escaped = '| ' + (ConvertTo-Json -InputObject ([string]$line) -Compress)
                $escaped = [regex]::Replace($escaped, '[^\x20-\x7e]', { param($m) '\u{0:x4}' -f [int][char]$m.Value })
                $tail += $escaped
            }
            $kept = @()
            for ($i = $tail.Count - 1; $i -ge 0 -and $budget -gt 0; $i--) {
                $line = $tail[$i]
                if ($line.Length -gt $budget) { $line = $line.Substring(0, $budget) }
                $kept = @($line) + $kept
                $budget -= $line.Length + 1
            }
            Write-Host ('| omitted_lines=' + [math]::Max(0, $testOutput.Count - $kept.Count)) -ForegroundColor Gray
            foreach ($line in $kept) { Write-Host $line -ForegroundColor Gray }
        }
        $testOutput = $null
    } else {
        $noTest = Invoke-BoundedChild -FilePath $Pwsh `
            -Arguments @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command', $Command) `
            -TimeoutSeconds $commandTimeout
        $ChildExit = $noTest.ExitCode
        if ($noTest.TimedOut) {
            Write-Host "[BLOCKED] command exceeded $commandTimeout s; process tree killed" -ForegroundColor Red
            $ChildExit = 2
        }
    }
}

# X-7f F1. A returned executor is credited with a receipt only if it published
# one for this plan and batch during this invocation. A PASS or FAIL exit without
# that proof is not a verdict this wrapper can stand behind: it becomes BLOCKED,
# so a file left at the output path can never stand in for this run's evidence.
$ReceiptPublished = $false
if ($PlanBoundExecution -and $TimingClosureEligible -and -not $ExecutorKilled) {
    $ReceiptPublished = Test-PublishedReceipt
    if (-not $ReceiptPublished) {
        if ($AttestationOutput -and (Test-Path -LiteralPath $AttestationOutput -PathType Leaf)) {
            Write-Host "[*] The file at $AttestationOutput was not published by this invocation; it is not this run's receipt." -ForegroundColor Yellow
        }
        if ($ChildExit -in @(0, 1)) {
            Write-Host "[BLOCKED] execution child exited $ChildExit without publishing a receipt for this batch" -ForegroundColor Red
            $ChildExit = 2
        }
    }
}

# The exit code keeps its meaning exactly; the block only says out loud what it
# already meant. A plan-bound child speaks the same codes as this script - 0 pass,
# 1 red batch, 2 refusal, 3 defect - so the mapping is a translation, not a policy.
# A caller-selected T0/NoTest command has no such contract: anything non-zero is
# reported as FAIL, because the wrapper cannot tell a failing test from a crash.
$ResultLabel = 'ERROR'
if ($PlanBoundExecution) {
    switch ($ChildExit) {
        0 { $ResultLabel = 'PASS' }
        1 { $ResultLabel = 'FAIL' }
        2 { $ResultLabel = 'BLOCKED' }
        default { $ResultLabel = 'ERROR' }
    }
} elseif ($ChildExit -eq 0) {
    $ResultLabel = 'PASS'
} else {
    $ResultLabel = 'FAIL'
}

# Only a run that reached a provider can have produced a receipt, and only if the
# file is really there - naming a path that was never written would be worse than
# naming none. PYTEST_ADDOPTS is cleared inside Complete-Run, on every path.
$ReceiptPath = ''
if ($ReceiptPublished) {
    $ReceiptPath = (Resolve-Path -LiteralPath $AttestationOutput).Path
}

Complete-Run -Result $ResultLabel -ExitCode $ChildExit -ReceiptPath $ReceiptPath
