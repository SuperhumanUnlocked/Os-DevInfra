$script:ToolRoot = Split-Path -Parent $PSScriptRoot
$script:ToolPath = Join-Path $PSScriptRoot 'dev-lanes.ps1'
# Internal sibling of tools/dev-lanes.ps1. Dot-sourced into the facade
# script scope so $script:* is shared. Not a public entry point.

$CONTROL_SCHEMA_VERSION = 1
$CONTROL_STATE_NAME = 'gepetto-run-state.json'
$CONTROL_ARCHIVE_DIR = 'gepetto-run-archive'
$LEGACY_LOCK_NAME = 'gepetto-integration.lock'
$KIND_INTEGRATE = 'integrate'
$KIND_ASSIGN = 'assign'
$KIND_SYNC = 'sync'
$KIND_RETIRE = 'retire'
$KIND_PARK = 'park'
$KNOWN_KINDS = @($KIND_INTEGRATE, $KIND_ASSIGN, $KIND_SYNC, $KIND_RETIRE, $KIND_PARK)
$PHASE_IDLE = 'IDLE'
$PHASE_INTEGRATING = 'INTEGRATING'
$PHASE_VERIFIED = 'VERIFIED'
$PHASE_RELEASED = 'RELEASED'
$PHASE_ABORTED = 'ABORTED'
$PHASE_ASSIGNING = 'ASSIGNING'
$PHASE_ASSIGN_PENDING_PUSH = 'ASSIGN_LOCAL_CREATED_PENDING_PUSH'
$PHASE_ASSIGNED = 'ASSIGNED'
$PHASE_SYNC_PREPARING = 'SYNC_PREPARING'
$PHASE_SYNC_PREPARED = 'SYNC_PREPARED'
$PHASE_SYNC_CONFLICT = 'SYNC_CONFLICT'
$PHASE_SYNC_PENDING_PUSH = 'SYNC_COMMITTED_PENDING_PUSH'
$PHASE_SYNCED = 'SYNCED'
$PHASE_RETIRING = 'RETIRING'
$PHASE_RETIRE_PENDING_LOCAL = 'RETIRE_REMOTE_DELETED_PENDING_LOCAL_DELETE'
$PHASE_RETIRED = 'RETIRED'
$PHASE_PARKING = 'PARKING'
$PHASE_PARK_PENDING_CLOSE = 'PARK_DETACHED_PENDING_CLOSE'
$PHASE_PARKED = 'PARKED'
<# D18. A run in one of these has performed a mutation that may already have
   reached the remote, so there is no pre-run state to return to: only verified
   continuation or escalation, never abort and never rollback. Park's pending
   close is the same shape locally: HEAD is already detached, so abort must not
   switch back onto the vacated branch. #>
$PENDING_PHASES = @($PHASE_ASSIGN_PENDING_PUSH, $PHASE_SYNC_PENDING_PUSH,
                    $PHASE_RETIRE_PENDING_LOCAL, $PHASE_PARK_PENDING_CLOSE)
<# D16's domain, named once and read by both `abort` and `recover abort`: the
   phases whose run has published nothing, so a pre-run state still exists to be
   restored. Everything else is D18's - continuation or escalation. PARKING is
   abortable only before the detach; park abort never reoccupies a vacated branch. #>
$ABORTABLE_PHASES = @($PHASE_INTEGRATING, $PHASE_VERIFIED, $PHASE_SYNC_PREPARING,
                      $PHASE_SYNC_PREPARED, $PHASE_SYNC_CONFLICT, $PHASE_PARKING)
$PRODUCTION_T3_POLICY = 'require_full_pytest'

<# Which command opened the integrate run. `prepare` leaves the operator driving
   the T3 CLI by hand (master.md 6.4); `integrate start` owns the whole ladder, so
   its run has a continuation the other one does not - and offering that
   continuation to a hand-driven run would promise receipts nothing ever wrote. #>
$ENTRY_PREPARE = 'prepare'
$ENTRY_INTEGRATE = 'integrate'
<# The payload convention under -OutputRoot (D3): a run's evidence plan, its
   per-batch receipts and its bundle share one directory, so no evidence path is
   ever an argument anyone has to compose. #>
$RECEIPT_NAME_PREFIX = 'receipt-'
$BUNDLE_NAME = 'evidence-bundle.json'
$PRIVILEGE_STANDARD = 'standard'
$PRIVILEGE_ELEVATED = 'elevated'
<# Per-batch state: the granularity `status` reports and the orchestration reads.
   PASS means this controller ran the batch and the T3 CLI reported PASS. RECEIVED
   means a receipt sits at the run's conventional path that this controller did
   not write - evidence to be VALIDATED, never evidence to be trusted, and the
   unchanged assemble is what decides. #>
$BATCH_PENDING = 'PENDING'
$BATCH_AWAITING = 'AWAITING_ELEVATED'
$BATCH_PASS = 'PASS'
$BATCH_RECEIVED = 'RECEIVED'
$BATCH_FAIL = 'FAIL'

<# master.md 2.10.1: Lane<n>_<Type>_BL<number>_<BL_name>, underscores only. The
   <Type> token is guard-significant - Test-MaintenanceBranch reads exactly this
   segment - so the grammar names the authorized tokens instead of accepting any
   word that happens to sit in the right position. #>
$BRANCH_GRAMMAR = '^Lane(?<lane>[1-9][0-9]*)_(?<type>[A-Za-z]+)_BL(?<bl>[0-9]+)_(?<name>[A-Za-z0-9]+(_[A-Za-z0-9]+)*)$'
$BRANCH_TYPES = @('Feature', 'Maintenance')

# --- exit codes -------------------------------------------------------------
<# The exit code IS the D8 RESULT, one code per verdict and no second dialect:

     0 PASS   1 FAIL   2 BLOCKED   3 ERROR

   the same mapping tools\lane-exec.ps1 speaks, so an orchestrator reads one
   contract across the gate and the controller instead of two.

   1 is reserved and never returned here: FAIL is a rendered verdict and this
   tool renders none - it completes, refuses, or crashes.

   A refusal is a refusal whichever guard produced it, so BLOCKED has exactly one
   code. The two names below are call-site intent, not two outcomes: EXIT_BLOCKED
   reads as "a precondition said no", EXIT_ILLEGAL as "wrong phase, or an
   invocation that never made sense". #>
$EXIT_OK = 0
$EXIT_BLOCKED = 2     # a precondition said no
$EXIT_ILLEGAL = 2     # wrong phase / bad invocation - the same verdict, named
$EXIT_ERROR = 3       # the controller itself failed

# ============================================================================
# helpers
# ============================================================================

function Write-Step($msg) { Write-Host "[*] $msg" -ForegroundColor Cyan }
function Write-Ok($msg) { Write-Host "  [OK] $msg" -ForegroundColor Green }
function Write-Warn($msg) { Write-Host "  [WARN] $msg" -ForegroundColor Yellow }
function Write-Bad($msg) { Write-Host "  [BLOCK] $msg" -ForegroundColor Red }

function Write-ResultLine {
    <#
        The verdict line, coloured: green PASS, red FAIL and BLOCKED, yellow
        ERROR. Cosmetic, and only that - the verdict becomes recognisable at a
        glance instead of after finding and reading one word among four lines.

        The colour is console STATE, never bytes. The write itself is the same
        Write-Host it always was; the console attribute is set around it and
        restored after it, so a redirected or piped run - which is how the
        orchestrator and every drill read this block - captures exactly the
        bytes it captured before. `-ForegroundColor` would hand the colour to
        the host and let the HOST choose a rendering, and on a VT terminal that
        rendering is escape sequences written into the same stream as the text.
        Both editions strip them again when the stream is redirected, so that
        spelling would capture clean today too - but that is host policy
        ($PSStyle.OutputRendering), not a property of this block, and this block
        is parsed by machine. Setting the attribute keeps the colour out of the
        stream by construction instead of by permission.

        Nothing attached to a console means no colour and no failure: the set is
        skipped when the stream is redirected, and a host that refuses it anyway
        is caught rather than turned into a crash about colour. The restore runs
        in `finally`, so not even an exception mid-write can leak green into the
        operator's next prompt.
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

function Exit-Controller {
    <#
        D8: the single terminal exit of this controller. Every command path ends
        here - PASS, refusal, or crash - so an orchestrator reads four fields
        instead of guessing from prose, and a refusal is distinguishable from a
        red run by more than an exit code nobody sees.

        Four short self-contained lines: a console that hard-wraps output
        mid-phrase must not be able to split one fact across two lines, so no
        fact ever shares a line with another.

        RESULT and the exit code now say the same thing: 0 PASS, 2 BLOCKED,
        3 ERROR, with 1 (FAIL) reserved for a rendered verdict this tool never
        produces. Both are printed anyway - the block is what an orchestrator
        parses, and a shell that swallows the code (`pwsh -Command` collapses any
        non-zero to 1) must not be able to lose the verdict with it.
    #>
    param(
        [Parameter(Mandatory = $true)][int]$Code,
        [Parameter(Mandatory = $true)]
        [ValidateSet('PASS', 'FAIL', 'BLOCKED', 'ERROR')]
        [string]$Result,
        [string]$ReceiptPath = ''
    )
    $runId = $script:InvocationRunId
    if ($script:BoundRunId) { $runId = $script:BoundRunId }
    Write-Host ''
    Write-ResultLine -Result $Result
    Write-Host "EXIT_CODE=$Code"
    Write-Host "RUN_ID=$runId"
    Write-Host "RECEIPT_PATH=$ReceiptPath"
    exit $Code
}

function Set-BoundRunId($state) {
    <# From here on the block names the RUN, not this invocation: a run spans
       several operator commands, and correlating them is the whole point. #>
    if ($null -ne $state -and $null -ne $state.PSObject.Properties['run_id'] -and $state.run_id) {
        $script:BoundRunId = [string]$state.run_id
    }
}

# --- bounded external calls (BL-147 AP-5d, PL R6) ----------------------------
<# Every process this controller starts - git, the canonical python and the T3
   CLI through it - runs under a declared floor. Expiry kills the child's WHOLE
   process tree and is a failure of that one call: the control state is never
   written by the timeout path, so the run stays in the last phase it recorded
   and its "only way out" (FACT_SHEET section 4) is exactly what it was. The
   message names that phase and the recovery command.

   Floors, not history: the controller has no timing store of its own, and every
   one of these calls is either a local git operation, a network git operation, a
   short python child, or one T3 batch - whose own provider bound (3600 s floor,
   os_devinfra.quality.execution.TIMEOUT_TABLE) is enforced inside the child and
   sits under this one. #>
$DRIVER_TIMEOUTS = [ordered]@{
    'git'             = 120    # local git: rev-parse, switch, merge, commit, branch, write-tree, hook run
    'git-network'     = 300    # fetch, push, ls-remote - a remote that stops answering
    'python'          = 600    # provenance, dep_surface, fingerprint, timeout query, T3 plan / assemble / validate
}
<# E1: a T3 batch child has no fixed row. It is bounded by the child bound of
   that batch's one timeout decision (execution.BatchTimeoutDecision: provider
   bound + the declared child allowance), and the executor bounds its provider
   by the same decision - Invoke-IntegrateBatch passes both. #>
$GIT_NETWORK_VERBS = @('fetch', 'push', 'ls-remote', 'pull')
$EXIT_CHILD_TIMEOUT = 124
<# After the child exits, a grandchild that inherited its pipes can keep them open
   indefinitely. The child's own exit is the verdict; this is how long its last
   buffered lines are still waited for. #>
$CHILD_DRAIN_SECONDS = 2
$script:GitExecutable = ''

function Get-GitExecutable {
    if (-not $script:GitExecutable) {
        $found = @(Get-Command -Name 'git' -CommandType Application -ErrorAction SilentlyContinue)
        if ($found.Count -eq 0) { throw 'git is not on PATH' }
        $script:GitExecutable = $found[0].Source
    }
    return $script:GitExecutable
}

function Stop-ProcessTree([int]$RootId) {
    <# Kill a child and EVERY process below it. The descendants are enumerated
       from one Win32_Process snapshot BEFORE anything is killed: .NET's
       Process.Kill($true) walks the tree while killing it and was measured
       leaving a grandchild alive (a venv python launcher and the interpreter it
       started), because a killed parent's children are no longer found through
       it. Returns how many processes the tree held. #>
    $table = @(Get-CimInstance -ClassName Win32_Process -Property ProcessId, ParentProcessId `
        -ErrorAction SilentlyContinue)
    $tree = New-Object System.Collections.Generic.List[int]
    $tree.Add($RootId)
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

function Write-TimeoutRecovery([string]$Site, [string]$What, [long]$Limit, [switch]$Decided) {
    <# Phase-safe by construction: nothing here writes the control state. The
       phase is read raw, never through Read-ControlState, because this runs from
       inside other commands and must not be able to end the process itself. #>
    if ($Decided) {
        Write-Bad "TIMEOUT: $What exceeded its decided child bound $Limit s ('$Site'); its process tree was killed and no receipt is claimed"
    } else {
        Write-Bad "TIMEOUT: $What exceeded $Limit s (declared floor '$Site'); its process tree was killed"
    }
    $phase = $PHASE_IDLE
    try {
        if ($script:StatePath -and (Test-Path -LiteralPath $script:StatePath)) {
            $raw = Get-Content -LiteralPath $script:StatePath -Raw | ConvertFrom-Json
            if ($null -ne $raw.PSObject.Properties['phase']) { $phase = [string]$raw.phase }
        }
    } catch {
        $phase = 'unreadable'
    }
    Write-Host "        The run was not advanced by this call; it is still at phase '$phase'." -ForegroundColor Yellow
    Write-Host "        Recovery: & '$script:ToolPath' -CanonicalPython '$(Resolve-CanonicalPython)' status -RepoRoot '$script:Root'" -ForegroundColor White
    Write-Host '        then the continuation that phase names (FACT_SHEET section 4), or' -ForegroundColor Yellow
    Write-Host "        & '$script:ToolPath' -CanonicalPython '$(Resolve-CanonicalPython)' recover resume -RepoRoot '$script:Root' -Apply   once this process has exited." -ForegroundColor White
}

function Invoke-BoundedProcess {
    <#
        Start one child with its output captured line by line in arrival order,
        under the declared floor for -Site. -OnLine sees each line as it arrives
        (the T3 relay); the lines are also returned. On expiry the child's whole
        tree is killed and Code is $EXIT_CHILD_TIMEOUT.

        stdin is closed: a child that waits for input (a credential prompt, a
        pager) gets EOF instead of the operator's console - a question nobody
        can see is a hang, not an interaction.
    #>
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [string[]]$Arguments = @(),
        [Parameter(Mandatory = $true)][string]$Site,
        [scriptblock]$OnLine = $null,
        [string]$Label = '',
        # E1: a bound decided for this one call (a T3 batch's child bound). Only
        # a site without a declared row takes one, so no declared floor can be
        # lowered or raised by a caller.
        [long]$TimeoutSeconds = 0
    )
    $limit = [long]0
    if ($DRIVER_TIMEOUTS.Contains($Site)) {
        if ($TimeoutSeconds -gt 0) { throw "driver site '$Site' has a declared timeout; no per-call bound" }
        $limit = [long]$DRIVER_TIMEOUTS[$Site]
    } else {
        $limit = $TimeoutSeconds
    }
    if ($limit -le 0) { throw "no declared or decided timeout for driver site '$Site'" }
    $info = New-Object System.Diagnostics.ProcessStartInfo
    $info.FileName = $FilePath
    foreach ($argument in $Arguments) { [void]$info.ArgumentList.Add([string]$argument) }
    $info.UseShellExecute = $false
    $info.CreateNoWindow = $true
    $info.RedirectStandardInput = $true
    $info.RedirectStandardOutput = $true
    $info.RedirectStandardError = $true
    $info.StandardOutputEncoding = [System.Text.Encoding]::UTF8
    $info.StandardErrorEncoding = [System.Text.Encoding]::UTF8
    if ($Site.StartsWith('python')) { $info.Environment['PYTHONIOENCODING'] = 'utf-8' }
    $location = Get-Location
    if ($location.Provider.Name -eq 'FileSystem') { $info.WorkingDirectory = $location.ProviderPath }

    $process = [System.Diagnostics.Process]::Start($info)
    try { $process.StandardInput.Close() } catch { }
    $lines = New-Object System.Collections.Generic.List[string]
    $streams = @(
        [pscustomobject]@{ Reader = $process.StandardOutput; Task = $null; Done = $false },
        [pscustomobject]@{ Reader = $process.StandardError; Task = $null; Done = $false }
    )
    foreach ($stream in $streams) { $stream.Task = $stream.Reader.ReadLineAsync() }
    $clock = [System.Diagnostics.Stopwatch]::StartNew()
    $exitSeen = -1.0
    $timedOut = $false
    while ($true) {
        $open = @($streams | Where-Object { -not $_.Done })
        if ($open.Count -eq 0) { break }
        $tasks = [System.Threading.Tasks.Task[]]@($open | ForEach-Object { $_.Task })
        [void][System.Threading.Tasks.Task]::WaitAny($tasks, 100)
        $progress = $false
        foreach ($stream in $open) {
            if (-not $stream.Task.IsCompleted) { continue }
            $progress = $true
            $line = $null
            try { $line = $stream.Task.Result } catch { $line = $null }
            if ($null -eq $line) {
                $stream.Done = $true
                continue
            }
            $lines.Add($line)
            if ($null -ne $OnLine) { & $OnLine $line }
            $stream.Task = $stream.Reader.ReadLineAsync()
        }
        if ($progress) { continue }
        $elapsed = $clock.Elapsed.TotalSeconds
        if ($process.HasExited) {
            if ($exitSeen -lt 0) { $exitSeen = $elapsed }
            elseif ($elapsed - $exitSeen -gt $CHILD_DRAIN_SECONDS) { break }
        } elseif ($elapsed -gt $limit) {
            $timedOut = $true
            break
        }
    }
    if (-not $timedOut) {
        $remainingMs = [int][math]::Max(1, ($limit - $clock.Elapsed.TotalSeconds) * 1000)
        if (-not $process.WaitForExit($remainingMs)) { $timedOut = $true }
    }
    $code = $EXIT_CHILD_TIMEOUT
    if ($timedOut) {
        $null = Stop-ProcessTree $process.Id
        $null = $process.WaitForExit(30000)
        $what = $Label
        if (-not $what) { $what = (@([System.IO.Path]::GetFileName($FilePath)) + $Arguments) -join ' ' }
        Write-TimeoutRecovery $Site $what $limit -Decided:($TimeoutSeconds -gt 0)
        $lines.Add("TIMEOUT: $what exceeded $limit s; process tree killed")
    } else {
        $code = $process.ExitCode
    }
    $process.Dispose()
    return [pscustomobject]@{ Code = $code; Lines = @($lines); TimedOut = $timedOut }
}

function Invoke-Git {
    <# Read or write git in $script:Root, or in -At for a linked worktree.
       Returns the output; throws on failure unless -AllowFail. Never called with a
       forbidden verb.

       -At exists because worktree-local facts (HEAD, the index, porcelain
       status) are NOT shared between worktrees: asking the primary lane about
       lane 2's dirtiness answers the wrong question. Refs are shared, so ref
       reads stay on $script:Root.

       Bounded (PL R6): network verbs under 'git-network', everything else under
       'git'. git reports progress on stderr ("Switched to branch ..."), so only
       the exit code decides success; both streams are returned, in arrival
       order, as they always were. #>
    param([string[]]$GitArgs, [switch]$AllowFail, [string]$At = '')
    $cwd = $script:Root
    if ($At) { $cwd = $At }
    $site = 'git'
    if ($GitArgs.Count -gt 0 -and $GIT_NETWORK_VERBS -ccontains $GitArgs[0]) { $site = 'git-network' }
    $run = Invoke-BoundedProcess -FilePath (Get-GitExecutable) -Arguments (@('-C', $cwd) + $GitArgs) `
        -Site $site -Label ('git ' + ($GitArgs -join ' '))
    $code = $run.Code
    $text = (@($run.Lines) -join "`n")
    if ($code -ne 0 -and -not $AllowFail) {
        throw ("git " + ($GitArgs -join ' ') + " failed (exit $code): " + $text.Trim())
    }
    $script:LastGitExit = $code
    return $text.Trim()
}

function Get-CommonDir {
    <# The directory shared by every worktree of this repository. Both the
       run control state and FETCH_HEAD live here, which is why a fetch in one
       worktree is freshness evidence for all of them. #>
    $common = Invoke-Git @('rev-parse', '--git-common-dir')
    if (-not [System.IO.Path]::IsPathRooted($common)) {
        $common = Join-Path $script:Root $common
    }
    return (Resolve-Path -LiteralPath $common).Path
}

function Get-ControlStatePath {
    return (Join-Path (Get-CommonDir) $CONTROL_STATE_NAME)
}

<# BL-206 AP-A3 (WO-206-A3c): the invocation lock of the T3 batch loop. Two
   controller invocations never run the batch loop of one run at once:
   `integrate start`, `integrate continue` and `integrate elevated` each hold it
   from before they select a batch until they return. It is an exclusive OS
   handle on <git common dir>/gepetto-devinfra/t3-batch-loop.lock, opened
   delete-on-close: the system closes the handle and deletes the file when the
   holder ends, however it ends, so the lock is never stale and nothing removes
   it by hand. It lies outside the run's T3 registration directory, which the
   run's cleanup removes, and there is one per repository because a repository
   holds one run at a time. The holder shares the file for reading only, so a
   refused invocation can name the holder while nothing can write, rename or
   delete the file. .NET opens the handle non-inheritable: no child holds it.

   Not covered (FACT_SHEET section 9, operator rule): a T3 `execute` started by
   hand beside a running loop. The executor does not take this lock - the loop's
   own child could never obtain it - so only the path claims keep the two apart. #>
$T3_LOOP_LOCK_RELATIVE = 'gepetto-devinfra/t3-batch-loop.lock'
$script:T3LoopLock = $null

function Get-T3LoopLockPath {
    return (Join-Path (Get-CommonDir) $T3_LOOP_LOCK_RELATIVE)
}

function Read-T3LoopLockHolder([string]$Path) {
    <# What the holder wrote about itself (pid, start time, command), or ''. #>
    try {
        $stream = [System.IO.FileStream]::new($Path, [System.IO.FileMode]::Open,
            [System.IO.FileAccess]::Read, ([System.IO.FileShare]::ReadWrite -bor [System.IO.FileShare]::Delete))
        try {
            $reader = [System.IO.StreamReader]::new($stream)
            return ((@($reader.ReadToEnd() -split "`n") | Where-Object { $_ }) -join ', ')
        } finally {
            $stream.Dispose()
        }
    } catch {
        return ''
    }
}

function Write-T3LoopLockRecord([System.IO.FileStream]$Stream, [string]$Label) {
    <# The holder's record in the lock file: pid, start time, command. #>
    $started = ''
    try { $started = (Get-Process -Id $PID).StartTime.ToUniversalTime().ToString('o') } catch { }
    $bytes = [System.Text.Encoding]::UTF8.GetBytes("pid=$PID`nstarted_utc=$started`ncommand=$Label`n")
    $Stream.SetLength(0)
    $Stream.Write($bytes, 0, $bytes.Length)
    $Stream.Flush()
}

function Enter-T3BatchLoop([string]$Label) {
    <# $true with the lock held. $false after printing why: the caller returns
       BLOCKED with nothing launched and nothing written to the control state.
       A sharing violation, or the access-denied of a file whose previous holder
       is still being deleted, is retried within the state-rewrite budget (a
       scanner's handle on the newly created file); a holder that is a controller
       outlasts it. #>
    if ($null -ne $script:T3LoopLock) { return $true }
    $path = Get-T3LoopLockPath
    $code = 0
    $why = ''
    for ($attempt = 1; $attempt -le $STATE_REWRITE_ATTEMPTS; $attempt++) {
        $stream = $null
        try {
            $directory = Split-Path -Parent $path
            if (-not (Test-Path -LiteralPath $directory -PathType Container)) {
                New-Item -ItemType Directory -Path $directory -Force | Out-Null
            }
            $stream = [System.IO.FileStream]::new($path, [System.IO.FileMode]::OpenOrCreate,
                [System.IO.FileAccess]::ReadWrite, [System.IO.FileShare]::Read, 4096,
                [System.IO.FileOptions]::DeleteOnClose)
            Write-T3LoopLockRecord $stream $Label
            $script:T3LoopLock = $stream
            return $true
        } catch {
            $failure = $_
            # F206-11 (1): a stream opened but not yet stored is this attempt's
            # alone. Disposing it deletes the file (DeleteOnClose), so the next
            # attempt, a later invocation in this process and a holder read all
            # find the lock free instead of held by an orphaned handle.
            if ($null -ne $stream) {
                try { $stream.Dispose() } catch { }
                $stream = $null
            }
            $code = Get-Win32FailureCode $failure
            $why = $failure.Exception.Message
            if (@(5, 32, 33) -notcontains $code) { break }
            Start-Sleep -Milliseconds ($STATE_REWRITE_BACKOFF_MS * $attempt)
        }
    }
    $holder = Read-T3LoopLockHolder $path
    if (@(32, 33) -contains $code -or $holder) {
        Write-Host ("  [BLOCK] " + ("another invocation is running the T3 batch loop of this repository's run; '$Label' launched nothing")) -ForegroundColor Red
    } else {
        Write-Host ("  [BLOCK] " + ("the T3 batch-loop lock could not be taken (win32 $code): $why; '$Label' launched nothing")) -ForegroundColor Red
    }
    Write-Host "        lock:   $path" -ForegroundColor Cyan
    if ($holder) { Write-Host "        holder: $holder" -ForegroundColor Cyan }
    Write-Host '        The control state was not written. Once that invocation has returned (or' -ForegroundColor Yellow
    Write-Host '        its process has ended), run the continuation it printed.' -ForegroundColor Yellow
    return $false
}

function Exit-T3BatchLoop {
    if ($null -ne $script:T3LoopLock) {
        $script:T3LoopLock.Dispose()
        $script:T3LoopLock = $null
    }
}

function Get-LegacyLockPath {
    return (Join-Path (Get-CommonDir) $LEGACY_LOCK_NAME)
}

function Get-WorktreeGitDir {
    <# THIS worktree's git dir, which is where MERGE_HEAD lives. Not the common
       dir: a linked worktree's merge state sits in .git/worktrees/<name>/, so
       asking the common dir answers about the main worktree instead. #>
    $dir = Invoke-Git @('rev-parse', '--absolute-git-dir')
    return ([string]$dir).Trim()
}

function New-RunId {
    return ('run:' + [guid]::NewGuid().ToString('N'))
}

function Get-UtcStamp {
    return (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
}

function Get-OwnerIdentity {
    <# The triple D6 recovery is decided on. Start time is what separates "the
       owner is still running" from "some other process inherited its PID"; a
       PID alone has never been an identity. #>
    $started = 'unavailable'
    try {
        $started = (Get-Process -Id $PID).StartTime.ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ss.fffZ')
    } catch {
        $started = 'unavailable'
    }
    return [pscustomobject]@{
        pid                = $PID
        host               = [System.Net.Dns]::GetHostName()
        process_start_time = $started
    }
}

function Get-IndexStateClass {
    <# The merge/index class a pause point binds to (D5). MERGE_HEAD is the only
       durable record that a merge is open; unmerged index entries separate a
       stopped-clean merge from a conflicted one. #>
    if (-not (Test-Path -LiteralPath (Join-Path (Get-WorktreeGitDir) 'MERGE_HEAD'))) {
        return 'CLEAN'
    }
    $unmerged = Invoke-Git @('diff', '--name-only', '--diff-filter=U') -AllowFail
    if ($script:LastGitExit -eq 0 -and -not [string]::IsNullOrWhiteSpace($unmerged)) {
        return 'MERGING_CONFLICTED'
    }
    return 'MERGING'
}

function New-StateHashes([string]$targetBranch, [string]$returnBranch) {
    <# D5: everything the run depends on, read live, at the moment the run pauses.
       '' means "did not resolve" - a continuing step must be able to tell an
       absent ref from a ref that happens to match. #>
    return [pscustomobject]@{
        head          = (Get-RefSha 'HEAD')
        target_tip    = (Get-RefSha ('refs/heads/' + $targetBranch))
        return_tip    = (Get-RefSha ('refs/heads/' + $returnBranch))
        origin_master = (Get-RefSha ($Remote + '/' + $MasterRef))
        index_state   = (Get-IndexStateClass)
    }
}

function New-ControlState {
    <# The common block is exactly the seven keys of concept sec.3; everything
       else hangs off the operation_kind's own payload key. A later kind adds a
       sibling payload, it never reshapes what is above it.

       lane/branch/return_branch are the substrate EVERY kind carries, because
       the shared machinery reads them by name: New-StateHashes binds a target
       and a return tip, and Invoke-AbortContract restores that return branch.
       -Extra carries the kind's own fields (concept sec.3: integrate ->
       candidate/plan/policy/batches, assign -> new-branch/upstream, sync ->
       base/index/evidence) in declaration order, so the written JSON stays
       readable rather than alphabetised. #>
    param(
        [string]$Kind, [string]$Phase, [string]$Lane,
        [string]$Branch, [string]$ReturnBranch, $Hashes,
        [System.Collections.Specialized.OrderedDictionary]$Extra
    )
    $now = Get-UtcStamp
    $state = [pscustomobject]@{
        schema_version = $CONTROL_SCHEMA_VERSION
        run_id         = (New-RunId)
        operation_kind = $Kind
        phase          = $Phase
        owner          = (Get-OwnerIdentity)
        state_hashes   = $Hashes
        timestamps     = [pscustomobject]@{ created = $now; updated = $now }
    }
    $payload = [pscustomobject]@{
        lane          = $Lane
        branch        = $Branch
        return_branch = $ReturnBranch
    }
    if ($null -ne $Extra) {
        foreach ($key in $Extra.Keys) {
            Add-Member -InputObject $payload -NotePropertyName ([string]$key) `
                -NotePropertyValue $Extra[$key]
        }
    }
    Add-Member -InputObject $state -NotePropertyName $Kind -NotePropertyValue $payload
    return $state
}

function New-IntegratePayload {
    <# The integrate payload's own fields, in the order the schema has always
       written them. Named here so the shape lives in one place instead of being
       re-typed at each construction site.

       The last four are what the orchestration needs and `prepare` leaves null: which
       command opened the run, the owner identity every later step would otherwise
       ask for again, the directory the payload convention hangs off, and the
       bundle once one exists. They are written by BOTH entry points, so the shape
       does not depend on which one ran - a state whose keys varied by entry would
       make every reader guess. #>
    return ([ordered]@{
        candidate       = $null
        plan            = $null
        policy          = $null
        batches         = @()
        entry           = $null
        execution_owner = $null
        payload_root    = $null
        bundle          = $null
    })
}

function Get-PayloadField($payload, [string]$name) {
    <# '' for a field this state does not carry. Set-StrictMode 2.0 throws on an
       unassigned property read, and a state written by an older build is a
       missing field, not a crash. #>
    if ($null -eq $payload) { return '' }
    if ($null -eq $payload.PSObject.Properties[$name]) { return '' }
    return [string]$payload.$name
}

function Set-PayloadField($payload, [string]$name, $value) {
    if ($null -eq $payload.PSObject.Properties[$name]) {
        Add-Member -InputObject $payload -NotePropertyName $name -NotePropertyValue $value
    } else {
        $payload.$name = $value
    }
}

function Get-StatePayload($state) {
    <# The discriminated half. An unknown kind yields $null, and every caller
       treats that as a refusal: a state this build cannot interpret must not be
       acted on, and guessing at its shape is how a schema stops being one. #>
    if ($null -eq $state) { return $null }
    if ($null -eq $state.PSObject.Properties['operation_kind']) { return $null }
    $kind = [string]$state.operation_kind
    if ($KNOWN_KINDS -cnotcontains $kind) { return $null }
    if ($null -eq $state.PSObject.Properties[$kind]) { return $null }
    return $state.$kind
}

function ConvertTo-StateJson($state) {
    return ($state | ConvertTo-Json -Depth 8 -EscapeHandling EscapeNonAscii)
}

function New-ControlStateAcquisition($state) {
    <# Atomic acquisition (D3): CreateNew is the exclusive-create the filesystem
       itself arbitrates, so two acquirers racing on one common dir cannot both
       win. A rewrite could never do this - it would overwrite the other run's
       state and leave both processes believing they hold the lock. #>
    $entry = Join-Path $script:ToolRoot 'os_devinfra/revisions.py'
    $result = Invoke-CanonicalPython @($entry, 'acquire', '--repo-root', $script:Root,
        '--executing-root', $script:ToolRoot, '--state-json', (ConvertTo-StateJson $state)) -Quiet
    if ($result.Code -ne 0) {
        foreach ($line in $result.Lines) { Write-Bad $line }
        return $false
    }
    $bound = ($result.Lines -join "`n") | ConvertFrom-Json
    Add-Member -InputObject $state -NotePropertyName devinfra -NotePropertyValue $bound.devinfra
    return $true
}

<# Windows keeps a handle open on a file for a few milliseconds after it is
   written - real-time scanning and the search indexer both do it - and a rename
   over a file under such a handle is refused outright. Measured against this
   repository's own git common dir over 400 consecutive rewrites, ReplaceFile
   (File.Replace) lost 49 that way and MoveFileEx (File.Move) lost 7, and every
   one of those cleared within a single retry. So the primitive below is the one
   that loses least, and this budget is sized for the window that was actually
   observed rather than for "retry until something works". A failure that is NOT
   contention - a revoked ACL, a read-only file - burns the same handful of
   milliseconds and then fails carrying its own message, which is the whole
   reason the budget is this small. #>
$STATE_REWRITE_ATTEMPTS = 5
$STATE_REWRITE_BACKOFF_MS = 10
<# The Win32 codes that mean "another handle is on this file right now", and no
   others. ACCESS_DENIED is among them because MoveFileEx reports a contended
   destination that way; it is also how a genuine permission failure reports,
   and the budget above is what makes sharing one code between the two safe. #>
$STATE_CONTENDED_CODES = @(5, 32, 33, 1175, 1224)
<# The canonical shell exposes MoveFileEx as File.Move's overwriting overload.
   The .NET Framework the compatibility edition runs on has no such overload, and
   its only atomic replace is ReplaceFile - the contended one. Both are
   same-volume atomic renames, so the invariant is identical on both editions and
   only the contention profile differs, which is precisely what the budget above
   exists to absorb. Asked once: this is a reflection call, and a state machine
   does not need to re-derive its own runtime on every transition. #>
$STATE_MOVE_CAN_OVERWRITE = $null -ne [System.IO.File].GetMethod(
    'Move', [type[]]@([string], [string], [bool]))

function Get-Win32FailureCode($errorRecord) {
    <# The Win32 code behind a failed file operation, or 0 when the failure was
       not a Win32 one. PowerShell wraps a .NET method's exception in a
       MethodInvocationException, so the outer HResult is always PowerShell's own
       0x80131501 and the code that decides anything sits further down the chain. #>
    $exception = $errorRecord.Exception
    while ($null -ne $exception) {
        if ((($exception.HResult -shr 16) -band 0xFFFF) -eq 0x8007) {
            return ($exception.HResult -band 0xFFFF)
        }
        $exception = $exception.InnerException
    }
    return 0
}

function Invoke-ContendedFileOperation([string]$What, [scriptblock]$Operation) {
    <# One file operation run against the budget above. Anything that is not a
       contention code fails on the first attempt untouched - a bounded retry is
       for a handle that is about to close, not for a condition that will still
       be true in a hundred milliseconds. Exhausting the budget rethrows naming
       the operation and the code, so a failure that survives is diagnosable
       instead of anonymous. #>
    for ($attempt = 1; $attempt -le $STATE_REWRITE_ATTEMPTS; $attempt++) {
        try {
            & $Operation
            return
        } catch {
            $code = Get-Win32FailureCode $_
            if ($STATE_CONTENDED_CODES -notcontains $code) { throw }
            if ($attempt -eq $STATE_REWRITE_ATTEMPTS) {
                throw ("$What failed after $STATE_REWRITE_ATTEMPTS attempts " +
                       "(win32 $code): $($_.Exception.Message)")
            }
            Start-Sleep -Milliseconds ($STATE_REWRITE_BACKOFF_MS * $attempt)
        }
    }
}

function Write-DurableFile([string]$Path, [string]$Text) {
    <# The bytes reach the disk before the caller renames this file into place.
       Without the flush the rename can outlive its own contents across a power
       loss and leave a control state of zeros - which reads as corrupt rather
       than as absent, and blocks the next run instead of yielding to it.
       New-ControlStateAcquisition has always written this way; the rewrite path
       had not, and the two write the same file. #>
    $bytes = [System.Text.Encoding]::UTF8.GetBytes($Text)
    $stream = [System.IO.File]::Open(
        $Path, [System.IO.FileMode]::Create,
        [System.IO.FileAccess]::Write, [System.IO.FileShare]::None)
    try {
        $stream.Write($bytes, 0, $bytes.Length)
        $stream.Flush($true)
    } finally {
        $stream.Dispose()
    }
}

function Write-ControlState($state) {
    <# Atomic rewrite of an already-acquired state: write beside it, then rename
       over it in one filesystem operation, so a reader never sees a half-written
       run.

       Where the runtime offers it the rename is MoveFileEx
       (MOVEFILE_REPLACE_EXISTING) through File.Move, not ReplaceFile through
       File.Replace. ReplaceFile has to open the file it is replacing and unlink
       it, and that unlink is what a scanner's handle refuses - "Unable to remove
       the file to be replaced" - whereas MoveFileEx needs only to swap a
       directory entry. Both are atomic and both are same-volume; one simply has
       far less that can be refused, and the edition that has only the other one
       is carried by the retry budget instead.

       The temporary is a sibling of the state file BY CONSTRUCTION, which is
       what keeps this same-volume: File.Move falls back to a NON-ATOMIC copy
       across volumes, and a temporary built anywhere but beside its destination
       would open that door. #>
    $state.timestamps.updated = Get-UtcStamp
    $temporary = $script:StatePath + '.' + $PID + '.tmp'
    $text = (ConvertTo-StateJson $state) + [Environment]::NewLine
    try {
        Invoke-ContendedFileOperation "control state staging write beside $script:StatePath" {
            Write-DurableFile $temporary $text
        }
        Invoke-ContendedFileOperation "control state rewrite of $script:StatePath" {
            if ($STATE_MOVE_CAN_OVERWRITE) {
                [System.IO.File]::Move($temporary, $script:StatePath, $true)
            } elseif (Test-Path -LiteralPath $script:StatePath) {
                [System.IO.File]::Replace($temporary, $script:StatePath, [NullString]::Value)
            } else {
                [System.IO.File]::Move($temporary, $script:StatePath)
            }
        }
    } catch {
        <# The rename never half-happened, so the state file still holds the run
           the last successful write left there and the caller is told the
           rewrite did not land. The staging file goes: leaving it would hand the
           next attempt someone else's half of this one. #>
        Remove-Item -LiteralPath $temporary -Force -ErrorAction SilentlyContinue
        throw
    }
}

function Read-ControlState {
    <# $null = no active run. A present-but-unreadable state is never treated as
       absent - that would let a corrupt file be overwritten by a fresh run - and
       never as a crash either: it is a refusal, and refusals name their cause.

       The common block is validated here, once, so every caller downstream can
       read the seven keys without re-proving they exist. #>
    if (-not (Test-Path -LiteralPath $script:StatePath)) { return $null }
    $state = $null
    try {
        $state = (Get-Content -LiteralPath $script:StatePath -Raw | ConvertFrom-Json)
    } catch {
        Write-Bad "control state is unreadable/corrupt: $script:StatePath"
        Write-Host "        $($_.Exception.Message)" -ForegroundColor Gray
        Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
    }
    foreach ($key in @('schema_version', 'run_id', 'operation_kind', 'phase',
                       'owner', 'state_hashes', 'timestamps')) {
        if ($null -eq $state.PSObject.Properties[$key]) {
            Write-Bad "control state is missing the required field '$key': $script:StatePath"
            Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
        }
    }
    foreach ($key in @('pid', 'host', 'process_start_time')) {
        if ($null -eq $state.owner.PSObject.Properties[$key]) {
            Write-Bad "control state owner is missing '$key': $script:StatePath"
            Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
        }
    }
    foreach ($key in @('head', 'target_tip', 'return_tip', 'origin_master', 'index_state')) {
        if ($null -eq $state.state_hashes.PSObject.Properties[$key]) {
            Write-Bad "control state state_hashes is missing '$key': $script:StatePath"
            Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
        }
    }
    if ([int]$state.schema_version -ne $CONTROL_SCHEMA_VERSION) {
        Write-Bad ("control state schema_version $($state.schema_version) is not understood " +
                   "by this build (expects $CONTROL_SCHEMA_VERSION): $script:StatePath")
        Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
    }
    $entry = Join-Path $script:ToolRoot 'os_devinfra/revisions.py'
    $verified = Invoke-CanonicalPython @($entry, 'resolve', '--repo-root', $script:Root, '--require-run') -Quiet
    if ($verified.Code -ne 0) {
        foreach ($line in $verified.Lines) { Write-Bad $line }
        Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
    }
    $selected = ($verified.Lines -join "`n") | ConvertFrom-Json
    foreach ($field in @('source_root','revision','export_identity')) {
        if ([string]$state.devinfra.$field -cne [string]$selected.binding.$field) {
            Write-Bad 'RUN_BINDING_CHANGED: control binding changed during read'
            Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
        }
    }
    if ([IO.Path]::GetFullPath($selected.export) -cne [IO.Path]::GetFullPath($script:ToolRoot)) {
        Write-Bad 'EXECUTED_EXPORT_MISMATCH: controller is not the run-bound export'
        Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
    }
    return $state
}

function Close-ControlState($state, [string]$TerminalPhase) {
    <# Terminal states leave the active slot and are archived, so the next run can
       acquire while the closed one stays readable evidence (D3). #>
    $state.phase = $TerminalPhase
    $state.timestamps.updated = Get-UtcStamp
    $archiveDir = Join-Path (Get-CommonDir) $CONTROL_ARCHIVE_DIR
    if (-not (Test-Path -LiteralPath $archiveDir)) {
        New-Item -ItemType Directory -Path $archiveDir -Force | Out-Null
    }
    $safeRun = ([string]$state.run_id) -replace '[^0-9A-Za-z._-]', '-'
    $archive = Join-Path $archiveDir ($safeRun + '.json')
    <# Durable BEFORE the active slot is released, in that order and for that
       reason: the archive is the only remaining record of a closed run, and a
       release that outran its own evidence would lose the run it just closed. #>
    Write-DurableFile $archive ((ConvertTo-StateJson $state) + [Environment]::NewLine)
    if (Test-Path -LiteralPath $script:StatePath) {
        <# Same contention, same file, same budget as the rewrite: the archive
           above is on disk, so a scanner's handle must not be what leaves a
           terminal run sitting in the active slot blocking every run after it. #>
        Invoke-ContendedFileOperation "control state release of $script:StatePath" {
            Remove-Item -LiteralPath $script:StatePath -Force
        }
    }
    Write-Ok "run $($state.run_id) closed $TerminalPhase and archived: $archive"
    return $archive
}

function Test-StateHashBinding($state, [string]$Continuation, [string[]]$Fields) {
    <# D5. Every continuing step re-reads git first and refuses on any drift,
       naming the ref that moved. Adoption is never an option: the proofs the run
       already recorded were taken against the recorded SHAs, so a step that
       silently re-based them would certify evidence it never checked. #>
    $recorded = $state.state_hashes
    $payload = Get-StatePayload $state
    $live = New-StateHashes ([string]$payload.branch) ([string]$payload.return_branch)
    $labels = @{
        head          = 'HEAD'
        target_tip    = ('refs/heads/' + [string]$payload.branch)
        return_tip    = ('refs/heads/' + [string]$payload.return_branch)
        origin_master = ($Remote + '/' + $MasterRef)
        index_state   = 'merge/index state'
    }
    $diverged = @()
    foreach ($field in $Fields) {
        $was = ''
        if ($null -ne $recorded.PSObject.Properties[$field]) { $was = [string]$recorded.$field }
        $now = [string]$live.$field
        if ($was -cne $now) {
            $diverged += ('{0} moved since the run recorded it ({1} -> {2})' -f $labels[$field], $was, $now)
        }
    }
    if ($diverged.Count -eq 0) {
        Write-Ok "state-hash binding holds ($($Fields -join ', '))"
        return $true
    }
    Write-Bad "state-hash binding broken - '$Continuation' refuses to continue"
    foreach ($line in $diverged) { Write-Host "        $line" -ForegroundColor Red }
    Write-Host "        Out-of-band Git is never adopted. Exits: 'abort', or 'recover lock'." -ForegroundColor Yellow
    return $false
}

function Assert-NoLegacyLock {
    <# The legacy lock is a flat file with no run id, no owner and no state
       hashes, so no command can continue on it - and none may ignore it either,
       because an active legacy run is a real run. Missing provenance refuses. #>
    $legacy = Get-LegacyLockPath
    if (-not (Test-Path -LiteralPath $legacy)) { return }
    Write-Bad "legacy integration lock present (pre-BL-129 format): $legacy"
    Write-Host "        It carries no run id, owner or state hashes, so no command can" -ForegroundColor Yellow
    Write-Host "        continue on it and none of them will silently discard it." -ForegroundColor Yellow
    Write-Host "        LEGACY_UNBOUND_RUN; no automatic conversion. Inspect refusal: & '$script:ToolPath' recover lock -RepoRoot '$script:Root' -CanonicalPython '$(Resolve-CanonicalPython)'" -ForegroundColor Yellow
    Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
}

function Assert-Phase($state, [string[]]$Allowed) {
    <# D8: bind the RUN before the refusal, not after it. An illegal-phase block
       is exactly the moment correlation matters - the operator ran the wrong
       command on a run that exists - and a block naming this invocation instead
       would leave that refusal unattached to the run it was about. With no state
       there is no run and the minted invocation id stands. #>
    Set-BoundRunId $state
    $current = $PHASE_IDLE
    if ($null -ne $state) { $current = [string]$state.phase }
    if ($Allowed -notcontains $current) {
        Write-Bad "illegal phase: '$script:CommandLabel' requires $($Allowed -join '/'), current phase is '$current'"
        Write-Host "        Control state untouched: $script:StatePath" -ForegroundColor Gray
        Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
    }
    if ($null -ne $state -and $null -eq (Get-StatePayload $state)) {
        Write-Bad "active run has operation_kind '$($state.operation_kind)', which this build cannot act on"
        Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
    }
    return $current
}

<# The `python -c` entry every T3 subcommand is reached through. `--run-id` is a
   TOP-LEVEL option of that parser, so it has to precede the subcommand, and the
   `-c` form keeps runpy out of the picture for a module that is also imported. #>
$INTEGRATION_ENTRY = 'from os_devinfra.quality.integration import _cli; raise SystemExit(_cli())'

function Invoke-CanonicalPython {
    <#
        One convention for every python child this controller spawns: the
        canonical product interpreter, product/tool roots on PYTHONPATH, git's own progress
        chatter demoted from a terminating error, and the child's output relayed
        under the controller's own indent.

        PYTHONPATH is set HERE rather than demanded of the operator: a shell
        variable someone has to remember before the tool works cannot reach the
        elevated shell the D9 handoff opens. The worktree is PREPENDED, never
        substituted, so an operator's own entries survive the call.

        Returns the child's exit code and its output; every caller decides what a
        non-zero code means for the step it was running.
    #>
    param([string[]]$Arguments, [switch]$Quiet, [string]$Site = 'python', [long]$TimeoutSeconds = 0)
    $Arguments = @('-B') + $Arguments
    $py = Resolve-CanonicalPython
    if (-not (Test-Path -LiteralPath $py -PathType Leaf)) {
        Write-Bad "canonical python not found ($py)"
        return [pscustomobject]@{ Code = -1; Lines = @() }
    }
    $hadPath = Test-Path Env:\PYTHONPATH
    $previousPath = ''
    if ($hadPath) { $previousPath = [string]$env:PYTHONPATH }
    $paths = @($script:Root, $script:ToolRoot)
    if ($previousPath) {
        foreach ($entry in ($previousPath -split [regex]::Escape([string][IO.Path]::PathSeparator))) {
            if ($entry -and $paths -notcontains $entry) { $paths += $entry }
        }
    }
    $env:PYTHONPATH = $paths -join [IO.Path]::PathSeparator
    $hadBytecodeFlag = Test-Path Env:\PYTHONDONTWRITEBYTECODE
    $oldBytecodeFlag = $env:PYTHONDONTWRITEBYTECODE
    $env:PYTHONDONTWRITEBYTECODE = '1'
    $oldProductRoot = $env:OS_DEVINFRA_PRODUCT_ROOT
    $env:OS_DEVINFRA_PRODUCT_ROOT = $script:Root
    # Relay each line as it arrives while retaining the same captured output
    # for callers. Write-Host uses the information stream, never the return.
    $relay = $null
    if (-not $Quiet) {
        $relay = {
            param([string]$text)
            $color = if ($text -match '^\[(BLOCKED|BLOCK|FAIL)\]') { 'Red' }
                elseif ($text -match '^\[(WARN|ERROR|!)\]') { 'Yellow' }
                elseif ($text -match '^(PASS:|OUTCOME=PASS$|\[OK\])') { 'Green' }
                elseif ($text -match '^OUTCOME=(FAIL|BLOCKED)$') { 'Red' }
                elseif ($text -match '^OUTCOME=EXECUTION_ERROR$') { 'Yellow' }
                else { 'Gray' }
            Write-Host "      $text" -ForegroundColor $color
        }
    }
    try {
        Push-Location -LiteralPath $script:Root
        try {
            $run = Invoke-BoundedProcess -FilePath $py -Arguments $Arguments -Site $Site -OnLine $relay `
                -Label ('python ' + ((@($Arguments) | Select-Object -First 4) -join ' ')) `
                -TimeoutSeconds $TimeoutSeconds
        } finally { Pop-Location }
    } finally {
        if ($hadBytecodeFlag) { $env:PYTHONDONTWRITEBYTECODE = $oldBytecodeFlag }
        else { Remove-Item Env:\PYTHONDONTWRITEBYTECODE -ErrorAction SilentlyContinue }
        $env:OS_DEVINFRA_PRODUCT_ROOT = $oldProductRoot
        if ($hadPath) { $env:PYTHONPATH = $previousPath }
        else { Remove-Item Env:\PYTHONPATH -ErrorAction SilentlyContinue }
    }
    return [pscustomobject]@{ Code = $run.Code; Lines = @($run.Lines); TimedOut = [bool]$run.TimedOut }
}

function Get-CandidateFingerprint {
    <# Python owns the one canonical staged-index fingerprint algorithm. #>
    $run = Invoke-CanonicalPython @(
        '-m', 'os_devinfra.quality.integration', 'fingerprint',
        '--repo-root', $script:Root
    ) -Quiet
    if ($run.Code -eq -1) {
        Write-Host '        candidate fingerprint unavailable' -ForegroundColor Yellow
        return ''
    }
    $lines = @(
        $run.Lines | ForEach-Object { ([string]$_).Trim() } |
            Where-Object { $_ }
    )
    if (
        $run.Code -ne 0 -or
        $lines.Count -ne 1 -or
        $lines[0] -cnotmatch '^[0-9a-f]{64}$'
    ) {
        foreach ($line in $lines) {
            Write-Host "      $line" -ForegroundColor Gray
        }
        Write-Bad 'canonical candidate fingerprint production failed'
        return ''
    }
    return $lines[0]
}

function Test-CleanWorktree {
    $porcelain = Invoke-Git @('status', '--porcelain')
    return [string]::IsNullOrWhiteSpace($porcelain)
}

function Test-SameWorktreePath([string]$left, [string]$right) {
    <# Worktree identity is a filesystem path, compared after GetFullPath so
       git's forward slashes and Windows drive-letter case cannot disagree. #>
    if (-not $left -or -not $right) { return $false }
    $a = $left
    $b = $right
    try { $a = [System.IO.Path]::GetFullPath($left) } catch { }
    try { $b = [System.IO.Path]::GetFullPath($right) } catch { }
    $a = $a.TrimEnd('\', '/')
    $b = $b.TrimEnd('\', '/')
    return ($a -ieq $b)
}

function Get-RegisteredWorktree {
    <# The -RepoRoot this invocation resolved, matched against `git worktree
       list` of this repository. $null means the path is not a member of the
       common-worktree set (a subdirectory, a foreign clone, a leftover dir). #>
    foreach ($worktree in (Get-Worktrees)) {
        if (Test-SameWorktreePath $worktree.Path $script:Root) { return $worktree }
    }
    return $null
}

function Get-GitInProgressKind {
    <# Merge / sequenced replay / revert / bisect in THIS worktree's git dir.
       Distinct from Get-IndexStateClass, which only classifies MERGE_HEAD for
       D5 binding and must stay that way. Labels are not git argv tokens. #>
    $gitDir = Get-WorktreeGitDir
    if (Test-Path -LiteralPath (Join-Path $gitDir 'MERGE_HEAD') -PathType Leaf) {
        return 'MERGE'
    }
    if (Test-Path -LiteralPath (Join-Path $gitDir 'rebase-merge') -PathType Container) {
        return 'REBASE'
    }
    if (Test-Path -LiteralPath (Join-Path $gitDir 'rebase-apply') -PathType Container) {
        return 'REBASE'
    }
    if (Test-Path -LiteralPath (Join-Path $gitDir 'CHERRY_PICK_HEAD') -PathType Leaf) {
        return 'CHERRY_PICK'
    }
    if (Test-Path -LiteralPath (Join-Path $gitDir 'REVERT_HEAD') -PathType Leaf) {
        return 'REVERT'
    }
    if (Test-Path -LiteralPath (Join-Path $gitDir 'BISECT_LOG') -PathType Leaf) {
        return 'BISECT'
    }
    return ''
}

function Test-DetachedAt([string]$sha) {
    if (-not $sha) { return $false }
    if (Get-CheckedOutBranch) { return $false }
    return ((Get-RefSha 'HEAD') -ceq $sha)
}

function Get-MasterOccupant {
    $raw = Invoke-Git @('worktree', 'list', '--porcelain')
    $current = $null
    foreach ($line in ($raw -split "`n")) {
        $t = $line.Trim()
        if ($t.StartsWith('worktree ')) { $current = $t.Substring(9) }
        if ($t -eq ('branch refs/heads/' + $MasterRef)) { return $current }
    }
    return $null
}

function Resolve-CanonicalPython {
    if (-not $CanonicalPython) { throw 'Explicit -CanonicalPython is required' }
    return $CanonicalPython
}

function Get-CheckedOutBranch {
    $current = Invoke-Git @('symbolic-ref', '--quiet', '--short', 'HEAD') -AllowFail
    if ($script:LastGitExit -ne 0) { return '' }
    return ([string]$current).Trim()
}

function Test-LocalBranch([string]$branch) {
    if (-not $branch -or $branch -ceq $MasterRef) { return $false }
    Invoke-Git @('show-ref', '--verify', '--quiet', ('refs/heads/' + $branch)) -AllowFail | Out-Null
    return ($script:LastGitExit -eq 0)
}


function Test-Ancestor([string]$older, [string]$newer) {
    Invoke-Git @('merge-base', '--is-ancestor', $older, $newer) -AllowFail | Out-Null
    return ($script:LastGitExit -eq 0)
}

function Get-RefSha([string]$ref) {
    <# '' means "does not resolve". Callers decide explicitly instead of letting
       an unresolvable ref fall through -AllowFail as a false verdict. #>
    $sha = Invoke-Git @('rev-parse', '--verify', '--quiet', $ref) -AllowFail
    if ($script:LastGitExit -ne 0) { return '' }
    return ([string]$sha).Trim()
}

function Write-GitDetail($text) {
    <# D8: when a Git operation fails at mutation time the operator sees WHICH
       check caught them, not a generic controller verdict. #>
    foreach ($line in (([string]$text) -split "`n")) {
        if ($line.Trim()) { Write-Host "        $($line.Trim())" -ForegroundColor Gray }
    }
}

function Test-ExternalOutput([string]$path, [string]$label) {
    <# execution.py::_external_output: evidence never lands inside the worktree
       it attests to, or the candidate would contain its own proof. #>
    $full = [System.IO.Path]::GetFullPath($path)
    $root = [System.IO.Path]::GetFullPath($script:Root)
    if (-not $root.EndsWith([System.IO.Path]::DirectorySeparatorChar)) {
        $root = $root + [System.IO.Path]::DirectorySeparatorChar
    }
    if ($full.StartsWith($root, [System.StringComparison]::OrdinalIgnoreCase)) {
        Write-Bad "$label must be outside the source worktree: $full"
        Write-Host "        Worktree: $script:Root" -ForegroundColor Yellow
        Write-Host "        Use -OutputRoot, or a path under $env:TEMP." -ForegroundColor Yellow
        return $false
    }
    return $true
}

function Resolve-PlanPath {
    <# One resolved plan path per run, from the explicit path or from -OutputRoot,
       so the payload lands where D3 says it may and the run records where that
       was. Returns '' when the caller gave the controller nothing to resolve. #>
    if ($EvidencePlanPath) { return [System.IO.Path]::GetFullPath($EvidencePlanPath) }
    if ($OutputRoot) {
        $safeRun = $script:InvocationRunId -replace '[^0-9A-Za-z._-]', '-'
        return [System.IO.Path]::GetFullPath((Join-Path (Join-Path $OutputRoot $safeRun) 'evidence-plan.json'))
    }
    return ''
}

function Get-T3PayloadOccupants([string]$planPath) {
    <# BL-206 AP-A3: no two runs share a plan, receipt or bundle path. What an
       earlier run left at this run's plan path or in its payload directory - the
       plan, a claim, a receipt, the bundle - is named here; the caller refuses
       the run before it produces anything. Only these T3 names are looked at;
       anything else in an explicit plan directory is not the tool's. #>
    $found = @()
    foreach ($path in @($planPath, ($planPath + '.t3claim'))) {
        if (Test-Path -LiteralPath $path) { $found += $path }
    }
    $directory = Split-Path -Parent $planPath
    if (Test-Path -LiteralPath $directory -PathType Container) {
        foreach ($item in @(Get-ChildItem -LiteralPath $directory -Force -ErrorAction SilentlyContinue)) {
            $name = $item.Name
            if ($name -like 'receipt-*' -or $name -like 'evidence-bundle.json*' -or $name -like '*.t3claim') {
                if ($found -notcontains $item.FullName) { $found += $item.FullName }
            }
        }
    }
    return ,$found
}

function Test-BranchGrammar {
    <#
        master.md 2.10.1: Lane<n>_<Type>_BL<number>_<BL_name>, underscores only.

        The <Type> segment is the same one Test-MaintenanceBranch reads to decide
        dependency authority, so "structured enough to parse" is not the bar: the
        token has to be one this project actually defines. A branch whose type
        segment is a typo would parse, would never be Maintenance, and would fail
        that guard silently months later - which is the F13 shape.

        Returns a verdict object; an empty Problem means the name is well formed.
    #>
    param([string]$Name)
    $verdict = [pscustomobject]@{ Problem = ''; Lane = ''; Type = ''; BL = ''; BLName = '' }
    if (-not $Name) {
        $verdict.Problem = 'no branch name given'
        return $verdict
    }
    if ($Name -cmatch '[^A-Za-z0-9_]') {
        $verdict.Problem = ("branch name '$Name' uses a character outside [A-Za-z0-9_] " +
                            '(master.md 2.10.1: underscores only)')
        return $verdict
    }
    if (-not ($Name -cmatch $BRANCH_GRAMMAR)) {
        $verdict.Problem = ("branch name '$Name' does not match " +
                            'Lane<n>_<Type>_BL<number>_<BL_name> (master.md 2.10.1)')
        return $verdict
    }
    $verdict.Lane = [string]$Matches['lane']
    $verdict.Type = [string]$Matches['type']
    $verdict.BL = [string]$Matches['bl']
    $verdict.BLName = [string]$Matches['name']
    if ($BRANCH_TYPES -cnotcontains $verdict.Type) {
        $verdict.Problem = ("branch type token '$($verdict.Type)' is not one of: " +
                            ($BRANCH_TYPES -join ', ') +
                            ' - the token is guard-significant (master.md 2.10.1)')
        return $verdict
    }
    return $verdict
}

function Write-Verdict {
    <# One precondition, one line, with the same [OK]/[BLOCK] prefixes the rest of
       the tool uses - preview and apply print the identical line because they
       call the identical function (D4). #>
    param([string]$Key, [bool]$Ok, [string]$Detail)
    if ($Ok) { Write-Ok "$Key - $Detail" } else { Write-Bad "$Key - $Detail" }
}

function Write-PlannedCommands([string[]]$Commands) {
    Write-Host ''
    Write-Host '  -- commands -Apply would run --' -ForegroundColor DarkGray
    foreach ($line in $Commands) { Write-Host "    $line" -ForegroundColor White }
}

function Complete-Preview([string[]]$Problems) {
    Write-Host ''
    if ($Problems.Count -gt 0) {
        Write-Host "PREVIEW BLOCKED ($($Problems.Count)):" -ForegroundColor Red
        foreach ($problem in $Problems) { Write-Host "  - $problem" -ForegroundColor Red }
        Write-Host 'PREVIEW ONLY - nothing was mutated.' -ForegroundColor Gray
        return $EXIT_BLOCKED
    }
    Write-Host 'PREVIEW OK' -ForegroundColor Green
    <# The sentence matters as much as the verdict: a preview is a statement about
       the repository a moment ago, and -Apply proves everything again from
       scratch rather than trusting what this run just printed (D4). #>
    Write-Host 'PREVIEW ONLY - nothing was mutated.' -ForegroundColor Gray
    Write-Host '-Apply re-proves every precondition itself; this verdict is not carried over.' -ForegroundColor Gray
    return $EXIT_OK
}

function Get-IndexDigest {
    <#
        `git write-tree` is git's own answer to "what exactly would a commit from
        this index contain": it writes the index out as a tree object and prints
        that tree's id, moving no ref, no HEAD and nothing in the worktree.

        That is what makes it the digest a prepared sync can be BOUND to. The
        finalize commit is built from the same index, so an equal tree id proves
        the commit carries the state that was verified and nothing else - an
        unrelated staged file changes the tree and the binding refuses.

        Returns '' while the index still carries unmerged entries, which is also
        git's own behaviour: a conflicted index has no single tree.
    #>
    $tree = Invoke-Git @('write-tree') -AllowFail
    if ($script:LastGitExit -ne 0) { return '' }
    return ([string]$tree).Trim()
}

function Get-MergeHead {
    <# The commit an open merge is merging IN, read from the file that is the only
       durable record of it. '' means no merge is open. #>
    $path = Join-Path (Get-WorktreeGitDir) 'MERGE_HEAD'
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { return '' }
    $raw = (Get-Content -LiteralPath $path -Raw)
    $parts = @(([string]$raw) -split '\s+' | Where-Object { $_ })
    if ($parts.Count -eq 0) { return '' }
    return $parts[0]
}

function Get-WorktreeResidue {
    <# What a commit from the current index would leave BEHIND: tracked files
       modified but not staged, and files not tracked at all. Both are recorded at
       prepare and required unchanged at finalize - not because a commit would
       swallow them (it would not), but because the clean-worktree postcondition
       is unreachable if they appear in between, and because the verification the
       operator ran covered the state as it was measured. #>
    $unstaged = @(Invoke-Git @('diff', '--name-only') -split "`n" |
        ForEach-Object { $_.Trim() } | Where-Object { $_ })
    $untracked = @(Invoke-Git @('ls-files', '--others', '--exclude-standard') -split "`n" |
        ForEach-Object { $_.Trim() } | Where-Object { $_ })
    return [pscustomobject]@{ Unstaged = $unstaged; Untracked = $untracked }
}

function Write-FetchEvidenceField([switch]$Fresh) {
    if ($Fresh) {
        Write-Field 'FETCH_EVIDENCE' 'fetch ran in this invocation'
        return
    }
    $evidence = Get-FetchEvidence
    if ($evidence.Proven) {
        Write-Field 'FETCH_EVIDENCE' ('FETCH_HEAD ' + $evidence.Stamp + ' (age ' + $evidence.Age +
                                      ') - remote-relative verdicts are UNVERIFIED_FRESHNESS')
    } else {
        Write-Field 'FETCH_EVIDENCE' 'none - remote-relative verdicts are UNVERIFIED_FRESHNESS'
    }
}

# ============================================================================
# return position - where a parked worktree goes back to (BL-147 AP-5d, PL R3)
# ============================================================================
<# `park` used to record its vacated branch in the run archive and never read it
   again, so a parked primary had no way back that did not go through hand-run
   git. The record below is what closes that: written when a park closes, read by
   every command that may start from a parked worktree, and never trusted past
   what it can prove about itself.

   It lives in THIS worktree's own git dir (not the common dir): the position is a
   fact of one worktree, a linked lane's park must not be read by the primary, and
   the file is outside every worktree so no porcelain, fingerprint or source
   identity ever sees it. No registry: one small file per parked worktree, gone
   when the worktree leaves the parked position through this tool. #>
$PARK_RECORD_NAME = 'gepetto-park-record.json'
$PARK_RECORD_SCHEMA = 1
$RETURN_KIND_BRANCH = 'branch'
$RETURN_KIND_PARKED = 'parked'
$RETURN_KIND_DETACHED = 'detached'

function Get-ParkRecordPath {
    return (Join-Path (Get-WorktreeGitDir) $PARK_RECORD_NAME)
}

function Write-ParkRecord([string]$ParkedSha, [string]$ReturnBranch, [string]$RunId) {
    <# The return branch's own tip and its upstream's tip are recorded beside it,
       so a later command can tell "still where it was left" from "moved since",
       locally or on the remote - staleness is detected, never repaired here. #>
    $returnTip = ''
    $upstreamTip = ''
    if ($ReturnBranch) {
        $returnTip = Get-RefSha ('refs/heads/' + $ReturnBranch)
        $upstreamTip = Get-RefSha ('refs/remotes/' + $Remote + '/' + $ReturnBranch)
    }
    $record = [ordered]@{
        schema_version      = $PARK_RECORD_SCHEMA
        run_id              = $RunId
        parked_sha          = $ParkedSha
        return_branch       = $ReturnBranch
        return_tip          = $returnTip
        return_upstream_tip = $upstreamTip
        recorded            = (Get-UtcStamp)
    }
    Write-DurableFile (Get-ParkRecordPath) ((ConvertTo-Json -InputObject $record -Depth 3) + [Environment]::NewLine)
    Write-Field 'PARK_RECORD' ("parked $ParkedSha, returns to '" + $ReturnBranch + "'")
}

function Read-ParkRecord {
    <# $null for no record. A record this build cannot read is reported and
       treated as absent - it is a hint about where to return, never a lock, so an
       unreadable one must not strand the worktree. #>
    $path = Get-ParkRecordPath
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { return $null }
    try {
        $record = Get-Content -LiteralPath $path -Raw | ConvertFrom-Json
    } catch {
        Write-Warn "park record unreadable, ignored: $path"
        return $null
    }
    foreach ($key in @('schema_version', 'parked_sha', 'return_branch', 'return_tip', 'return_upstream_tip')) {
        if ($null -eq $record.PSObject.Properties[$key]) {
            Write-Warn "park record lacks '$key', ignored: $path"
            return $null
        }
    }
    if ([int]$record.schema_version -ne $PARK_RECORD_SCHEMA) {
        Write-Warn "park record schema $($record.schema_version) is not understood, ignored: $path"
        return $null
    }
    return $record
}

function Remove-ParkRecord {
    $path = Get-ParkRecordPath
    if (Test-Path -LiteralPath $path) {
        Remove-Item -LiteralPath $path -Force -ErrorAction SilentlyContinue
    }
}

function Get-ReturnPosition {
    <#
        Where THIS worktree stands and where it returns, proven from live git:

          branch    HEAD is on a branch - the ordinary case, nothing recorded.
          parked    HEAD is detached exactly where a park record put it; the
                    record's return branch is where the worktree goes back.
          detached  HEAD is detached with no record, or not where the record put
                    it. Nothing is guessed: Problems says why.

        Stale lists what moved since the park - the return branch locally, or its
        upstream on the remote - each with its recovery command. It is reported,
        never repaired: a moved return branch is somebody's work.
    #>
    $position = [pscustomobject]@{
        Kind         = $RETURN_KIND_DETACHED
        Branch       = ''
        Head         = (Get-RefSha 'HEAD')
        ParkedSha    = ''
        ReturnBranch = ''
        Problems     = @()
        Stale        = @()
    }
    $branch = Get-CheckedOutBranch
    if ($branch) {
        $position.Kind = $RETURN_KIND_BRANCH
        $position.Branch = $branch
        return $position
    }
    $record = Read-ParkRecord
    if ($null -eq $record) {
        $position.Problems += ("HEAD is detached at $($position.Head) and no park record says where " +
                               'this worktree returns')
        return $position
    }
    if ([string]$record.parked_sha -cne $position.Head) {
        $position.Problems += ("HEAD is detached at $($position.Head), not at $($record.parked_sha) where " +
                               'the park left it - out-of-band movement is never adopted')
        return $position
    }
    $position.Kind = $RETURN_KIND_PARKED
    $position.ParkedSha = $position.Head
    $returnBranch = ([string]$record.return_branch).Trim()
    if (-not $returnBranch) { return $position }
    $live = Get-RefSha ('refs/heads/' + $returnBranch)
    if (-not $live) {
        $position.Stale += ("return branch '$returnBranch' no longer exists (retired?) - " +
                            'the worktree has no branch to return to; assign a new one')
        return $position
    }
    $position.ReturnBranch = $returnBranch
    if ($live -cne [string]$record.return_tip) {
        $position.Stale += ("'$returnBranch' moved locally since the park ($($record.return_tip) -> $live); " +
                            "inspect it: git -C $script:Root log --oneline $($record.return_tip)..$returnBranch")
    }
    $upstream = Get-RefSha ('refs/remotes/' + $Remote + '/' + $returnBranch)
    $recordedUpstream = [string]$record.return_upstream_tip
    if ($recordedUpstream -and $upstream -cne $recordedUpstream) {
        if (-not $upstream) {
            $position.Stale += "$Remote/$returnBranch is gone since the park (it was $recordedUpstream)"
        } else {
            $position.Stale += ("$Remote/$returnBranch moved since the park ($recordedUpstream -> $upstream); " +
                                "bring the local branch level first: git -C $script:Root fetch $Remote ${returnBranch}:${returnBranch}")
        }
    }
    return $position
}

function Write-ReturnPosition($position) {
    <# One rendering for every consumer, so a parked worktree reads the same
       whichever command is standing in it. #>
    switch ($position.Kind) {
        $RETURN_KIND_BRANCH { Write-Field 'RETURN_POSITION' "on '$($position.Branch)'" }
        $RETURN_KIND_PARKED {
            $to = $position.ReturnBranch
            if (-not $to) { $to = '(no return branch recorded)' }
            Write-Field 'RETURN_POSITION' "parked at $($position.ParkedSha), returns to $to"
        }
        default { Write-Field 'RETURN_POSITION' "detached at $($position.Head), no valid park record" }
    }
    foreach ($problem in @($position.Problems)) { Write-Bad "RETURN_POSITION - $problem" }
    foreach ($stale in @($position.Stale)) { Write-Warn "RETURN_STALE - $stale" }
}
