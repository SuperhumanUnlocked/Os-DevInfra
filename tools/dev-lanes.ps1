<#
.SYNOPSIS
    Fail-closed lifecycle controller for parallel development lanes.

.DESCRIPTION
    Serialises every lane transition through a control state shared by all
    worktrees of one repository, so the operator stops being the data bus
    between one command's output and the next one's arguments.

    Run state lives in a discriminated control state in the git common dir,
    acquired by exclusive create and rewritten atomically thereafter; exactly one
    run is active and terminal runs are archived out of the active slot.

    States: IDLE -> INTEGRATING -> VERIFIED -> RELEASED
            IDLE -> ASSIGNING -> ASSIGN_LOCAL_CREATED_PENDING_PUSH -> ASSIGNED
            IDLE -> SYNC_PREPARING -> SYNC_PREPARED
                                   -> SYNC_COMMITTED_PENDING_PUSH -> SYNCED
                    SYNC_PREPARING -> SYNC_CONFLICT -> SYNC_PREPARED
                                      (after the human resolution)
            IDLE -> RETIRING -> RETIRE_REMOTE_DELETED_PENDING_LOCAL_DELETE
                                   -> RETIRED
            IDLE -> PARKING -> PARK_DETACHED_PENDING_CLOSE -> PARKED
            INTEGRATING/VERIFIED/SYNC_PREPARING/SYNC_PREPARED/SYNC_CONFLICT/PARKING
                                   -> ABORTED -> IDLE
    A command invoked in an illegal phase is a hard error and leaves the control
    state untouched. Every terminal path prints RESULT/EXIT_CODE/RUN_ID/
    RECEIPT_PATH, with EXIT_CODE 0 PASS / 2 BLOCKED / 3 ERROR (1 FAIL is
    reserved: this tool renders no verdict).

    MUTATION MATRIX (D17) - the invariant this header used to state as a blanket
    "never commits, pushes, resets, cleans, stashes, forces, or resolves
    conflicts" no longer holds and is replaced by per-command precision: the
    lifecycle commands publish by design, and a blanket claim the implementation
    contradicts is worse than no claim at all. Each command may perform exactly
    the mutations listed for it; anything unlisted is forbidden FOR THAT COMMAND.

      status          fetch --prune <remote>, and only with -Fetch
      selfcheck       (none)
      preflight       (none)
      assign          fetch --prune <remote>
                      switch -c <new-branch> --no-track <remote>/<master>
                      push -u <remote> <new-branch>
      sync prepare    fetch <remote>
                      switch <recorded return branch>   - a parked worktree only
                      merge --no-ff --no-commit <remote>/<master>
      sync finalize   commit --no-edit
                      push <remote> <branch>            - the bound sync only
      prepare         fetch <remote>; switch <master>; merge --ff-only
                      merge --no-ff --no-commit <branch>
                      merge --ff-only <remote>/<master> on a stale return branch
      integrate start
                      everything `prepare` may do, and nothing beyond it: the
                      batch runs and the bundle assembly are child processes
      integrate elevated
                      (none - it executes one authorized batch and writes a
                      receipt outside the worktree)
      integrate continue
                      fetch <remote>          - the state-hash re-read, as verify
      verify          fetch <remote>
      abort           merge --abort; switch <recorded return branch>
                      | switch --detach <recorded park sha>   - a run opened parked
      release         switch --detach <merge commit>          - lane re-parked
                      | switch <recorded return branch>       - any other return
      retire          fetch --prune <remote>
                      push --force-with-lease=refs/heads/<branch>:<proved sha>
                           <remote> --delete <branch>
                      branch --set-upstream-to=<remote>/<master> <branch>
                      branch -d <branch>          - never -D, under any proof
      park            fetch --prune <remote>
                      switch --detach <origin/master sha>
      recover lock    control-state ownership only
      recover resume  control-state ownership only; the continuation is PRINTED,
                      never run here, so it keeps its own guard pass (D6)
      recover abort   merge --abort; switch <recorded return branch>
                      | switch --detach <recorded park sha>

    Besides git, `park`, `release` and `assign`/`sync prepare` write or remove
    the worktree's park record (gepetto-park-record.json in THAT worktree's git
    dir): where a parked worktree returns to (BL-147 AP-5d). Every external call
    runs under a declared floor ($DRIVER_TIMEOUTS, dev-lanes.core.ps1).

    The retirement delete is leased in git's compare-and-swap form: the SHA the
    run PROVED is sent as the expected old value and the receiving side refuses
    the delete unless the ref still holds it. That is not an unleased force-push
    and is not covered by the row below; the bare --force-with-lease form is,
    because it leases against a remote-tracking ref this command's own fetch has
    just rewritten.

    FORBIDDEN FOR EVERY COMMAND, without exception:
      reset --hard | clean | stash | unleased force-push | branch -D

    Commit and push lines the controller does not own are PRINTED for the
    operator to run; integration still commits and pushes nothing.

    Prepare always creates and locks a fresh candidate-bound T3 EvidencePlan.
    Authorized batches are executed and assembled between prepare and verify.
    Verify independently validates the exact complete IntegrationBundle before
    the candidate can enter VERIFIED.

    `integrate start` is that same ladder driven end to end (D9): it prepares,
    then runs every batch THIS shell's measured privilege authorizes, and for the
    rest prints one command whose only value is the run id - the run already holds
    the fingerprint, the plan path, the policy, the owner and the batch id, so
    none of them is transported by hand again. The fully resolved arguments are
    echoed beside it, marked display-only, because a value that can be copied is a
    value that can be mistyped. `integrate elevated` executes the handed-off
    batches in the shell that holds the privilege; `integrate continue` finds the
    receipts through the run's own payload convention, assembles and verifies. A
    plan with no elevated batch never pauses at all.

    The pause is not a new phase: the run stays INTEGRATING with per-batch state,
    so `abort`, `recover` and the T3 CLI's own control-state check keep working
    across it unchanged, and out-of-band Git during the wait is caught by the same
    D5 binding every other continuation proves.

    Published mutations get declared intermediate phases (D18):
    ASSIGN_LOCAL_CREATED_PENDING_PUSH, SYNC_COMMITTED_PENDING_PUSH,
    RETIRE_REMOTE_DELETED_PENDING_LOCAL_DELETE and PARK_DETACHED_PENDING_CLOSE
    allow only verified continuation or escalation - never automatic rollback,
    because a mutation that may already have reached the remote (or, for park,
    already detached HEAD) has no safe pre-run state to return to and pretending
    otherwise would fabricate one. Park abort is therefore valid only from
    PARKING, before the detach; after detach the continuation is `park -Apply`.

.PARAMETER Command
    status | selfcheck | preflight | assign | sync <action> | integrate <action> |
    prepare | verify | abort | release | retire | park | recover <action>

.PARAMETER Action
    Second positional token. `sync` takes prepare | finalize; `integrate` takes
    start | continue | elevated; `recover` takes lock | resume | abort - D6's
    three recoveries and nothing else. Deliberately not a free string, and
    validated against the command it follows.

.PARAMETER RepoRoot
    Explicit product worktree to act on; required, never inferred from the tool location.

.PARAMETER Branch
    Lane branch. Default: the branch currently checked out in -RepoRoot; on a
    parked worktree, the branch its park record returns to; on any other
    detached HEAD, none (never the literal 'HEAD'). `retire` takes no default:
    the branch it deletes is named explicitly or not at all.

.PARAMETER NewBranch
    assign only: the branch to create, `Lane<n>_<Type>_BL<number>_<BL_name>`.

.PARAMETER Apply
    Lifecycle and recovery commands (assign, sync, retire, park, recover) default
    to a preview that prints the command list and a verdict per precondition and
    mutates nothing. -Apply re-proves every precondition itself and verifies the
    postconditions; the two modes share no verdict, only the code that produces
    one (D4). For `retire`, -Apply IS the operator's confirmation of intent.

.PARAMETER CanonicalPython
    Explicit canonical product interpreter used for engine/helper children.
    No local, primary-worktree or DevInfra-venv fallback exists.

.PARAMETER EvidencePlanPath
    Destination for prepare. For verify it is optional and, when given, must
    equal the path the run recorded - the run already knows where its plan is.

.PARAMETER EvidenceBundlePath
    Transient exact T3 bundle required by verify.

.PARAMETER OutputRoot
    Payload root for a run's evidence when no explicit path is given
    (<OutputRoot>\<run-id>\evidence-plan.json). Must lie outside the worktree;
    only control data ever goes into the git common dir.

.PARAMETER ExecutionOwner
    Explicit execution-owner identity used by the live E3 catalog context.
    `integrate start` records it, so no later step of that run asks for it again.

.PARAMETER RunId
    `integrate elevated` only, and mandatory there: the run the elevated shell is
    continuing. It is the WHOLE payload of the handoff (D9) - everything else that
    invocation needs is already recorded in the run it names - and it is checked
    against the run this repository is actually holding, so a stale or mistyped id
    is a refusal rather than a foreign execution.

.NOTES
    PowerShell 7 is the only supported interpreter (PL SYSTEM DECISION
    2026-08-24, BL-133 AP-4.7). The Windows PowerShell 5.1 authoring
    prohibition this file used to declare - no ternary, no ?? operator, no
    && chaining - is lifted with it.
#>

param(
    [Parameter(Mandatory = $true, Position = 0)]
    [ValidateSet('status', 'selfcheck', 'preflight', 'assign', 'sync', 'integrate',
                 'prepare', 'verify', 'abort', 'release', 'retire', 'park', 'recover')]
    [string]$Command,

    <# The second positional token: 'sync prepare|finalize' and
       'recover lock|resume|abort'. Deliberately not a free string, and validated
       against the COMMAND below as well, because the two sets overlap in neither
       meaning nor phase and a controller that accepted the wrong pairing would be
       choosing a default where the operator named nothing. #>
    [Parameter(Position = 1)]
    [ValidateSet('lock', 'resume', 'abort', 'prepare', 'finalize',
                 'start', 'continue', 'elevated')]
    [string]$Action,

    [string]$RepoRoot,

    <# Lane branch. Defaults to the branch checked out in -RepoRoot for every
       command that acts on the lane it is standing in. `retire` is the exception
       and refuses the default outright: it deletes what it is given, so the name
       is required rather than inferred. #>
    [string]$Branch,

    <# assign only. A separate parameter from -Branch on purpose: -Branch names a
       branch that exists (and defaults to the checked-out one), while this names
       one that must NOT exist yet. Collapsing them would make the difference
       between "act on" and "create" a matter of context. #>
    [string]$NewBranch,

    [string]$CanonicalPython,
    [string]$MasterRef = 'master',
    [string]$Remote = 'origin',
    [string]$EvidencePlanPath,
    [string]$EvidenceBundlePath,
    [string]$OutputRoot,
    [string]$ExecutionOwner,

    <# `integrate elevated` only. The single value the D9 handoff transports, and
       the only one it needs to: everything else that invocation requires is
       recorded in the run this names. #>
    [string]$RunId,

    <# status only. Performs exactly one named mutation - fetch --prune <remote> -
       and is refused outright while an integration run is in flight (D10). #>
    [switch]$Fetch,

    <# D4, lifecycle commands only. Without it they print what they would do and
       touch nothing; with it they re-prove every precondition themselves. The
       preview never hands the apply a verdict - only the same function does. #>
    [switch]$Apply
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'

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

# A refusal cannot load mutable siblings when no verifier can run.
if ($RepoRoot -and (-not $CanonicalPython -or -not (Test-Path -LiteralPath $CanonicalPython -PathType Leaf))) {
    $reason = 'Explicit -CanonicalPython is required; no interpreter fallback is permitted'
    if ($CanonicalPython) { $reason = "canonical python not found ($CanonicalPython)" }
    Write-Host ("[BLOCK] CANONICAL_PYTHON_REQUIRED: " + $reason)
    Write-Host 'RESULT=BLOCKED'; Write-Host 'EXIT_CODE=2'
    Write-Host ('RUN_ID=run:' + [guid]::NewGuid().ToString('N')); Write-Host 'RECEIPT_PATH='
    exit 2
}

# Resolve before loading controller siblings; a continuation cannot load a newer implementation.
if ($RepoRoot -and $CanonicalPython -and (Test-Path -LiteralPath $CanonicalPython -PathType Leaf)) {
    $commonProbe = Invoke-BindingProbe -FilePath git -Arguments @('-C', $RepoRoot, 'rev-parse', '--path-format=absolute', '--git-common-dir')
    $common = $commonProbe.Text
    if ($commonProbe.Code -eq 0) {
        $hasRun = Test-Path -LiteralPath (Join-Path ([string]$common) 'gepetto-run-state.json')
        $acquires = ($Command -eq 'prepare' -or ($Command -eq 'integrate' -and $Action -eq 'start') -or
            ($Apply -and $Command -in @('assign','sync','retire','park')))
        if ($hasRun -or $acquires) {
            # Registration precedes activation, just as the mutation guard does.
            $trees = Invoke-BindingProbe -FilePath git -Arguments @('-C', $RepoRoot, 'worktree', 'list', '--porcelain')
            $registered = $false; $matching = $false; $bare = $false
            $repoFull = [IO.Path]::GetFullPath($RepoRoot).TrimEnd('\', '/')
            foreach ($line in ($trees.Text -split "\r?\n")) {
                if ($line.StartsWith('worktree ')) {
                    $reported = [IO.Path]::GetFullPath($line.Substring(9)).TrimEnd('\', '/')
                    $matching = ($reported -ieq $repoFull)
                    if ($matching) { $registered = $true }
                } elseif ($matching -and $line.Trim() -ceq 'bare') { $bare = $true }
            }
            if ($trees.Code -ne 0 -or -not $registered -or $bare) {
                $detail = "not in git worktree list: $RepoRoot"
                if ($bare) { $detail = "bare: $RepoRoot" }
                Write-Host ("[BLOCK] REGISTERED - " + $detail)
                Write-Host 'RESULT=BLOCKED'; Write-Host 'EXIT_CODE=2'
                Write-Host ('RUN_ID=run:' + [guid]::NewGuid().ToString('N')); Write-Host 'RECEIPT_PATH='
                exit 2
            }
            $probe = Invoke-ExportSelection -Python $CanonicalPython -Common $common -ProductRoot $RepoRoot
            if ($probe.Code -ne 0) {
                Write-Host ("[BLOCK] RUN_BOUND_EXPORT_REFUSED: " + $probe.Error)
                Write-Host 'RESULT=BLOCKED'; Write-Host 'EXIT_CODE=2'
                Write-Host ('RUN_ID=run:' + [guid]::NewGuid().ToString('N')); Write-Host 'RECEIPT_PATH='
                exit 2
            }
            $selected = ($probe.Text | ConvertFrom-Json)
            $boundController = Join-Path $selected.export 'tools/dev-lanes.ps1'
            if ([IO.Path]::GetFullPath($boundController) -cne [IO.Path]::GetFullPath($PSCommandPath)) {
                & $boundController @PSBoundParameters
                exit $LASTEXITCODE
            }
        }
    }
}

$script:ControllerHome = $PSScriptRoot
if (-not $script:ControllerHome) {
    $script:ControllerHome = Split-Path -Parent $MyInvocation.MyCommand.Path
}

$script:ToolRoot = Split-Path -Parent $script:ControllerHome

$script:ControllerSiblings = @(
    'dev-lanes.core.ps1',
    'dev-lanes.preflight.ps1',
    'dev-lanes.status.ps1',
    'dev-lanes.selfcheck.ps1',
    'dev-lanes.integrate.ps1',
    'dev-lanes.lifecycle.ps1',
    'dev-lanes.recover.ps1'
)

foreach ($name in $script:ControllerSiblings) {
    $sibling = Join-Path $script:ControllerHome $name
    if (-not (Test-Path -LiteralPath $sibling -PathType Leaf)) {
        Write-Host "  [BLOCK] controller sibling missing: $sibling"
        Write-Host ''
        Write-Host 'RESULT=ERROR'
        Write-Host 'EXIT_CODE=3'
        Write-Host 'RUN_ID=run:uninitialized'
        Write-Host 'RECEIPT_PATH='
        exit 3
    }
}
foreach ($name in $script:ControllerSiblings) {
    . (Join-Path $script:ControllerHome $name)
}

# D8: minted before anything can refuse, so even an invocation that never reaches
# a control state carries an identity the orchestrator can correlate. Once a run
# is read or acquired, Set-BoundRunId promotes the RUN's id over this one.
$script:InvocationRunId = 'run:' + [guid]::NewGuid().ToString('N')
$script:BoundRunId = ''
$script:ReceiptPath = ''
$script:PlanPath = ''
$script:BundlePath = ''
$script:LastGitExit = 0
<# The state `integrate start` hands to the orchestration without re-reading it
   from disk, and the resolved path of THIS script - which is what the D9 handoff
   prints, because the elevated shell has to be told which controller to run and
   the one that is running is the only honest answer. #>
$script:RunState = $null
$script:ToolPath = $PSCommandPath
<# What the operator typed, for the messages that quote it back. A two-token
   command refused as '$Command' alone would name a command that does not exist:
   there is no bare `integrate`, only `integrate start|continue|elevated`. #>
$script:CommandLabel = $Command
if ($Action) { $script:CommandLabel = "$Command $Action" }
# Assigned only on the branches that take them, but read unconditionally when
# status reports itself - and Set-StrictMode 2.0 throws on an unassigned read.
$script:FetchPerformed = $false
$script:FetchRefused = $false

if (-not $RepoRoot -or -not (Test-Path -LiteralPath $RepoRoot -PathType Container)) {
    Write-Bad "repo root not found: $RepoRoot"
    $script:Root = $RepoRoot
    $script:StatePath = ''
    Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
}
$script:Root = (Resolve-Path -LiteralPath $RepoRoot).Path
if (-not $CanonicalPython) {
    Write-Bad 'Explicit -CanonicalPython is required; no interpreter fallback is permitted'
    $script:StatePath = ''
    Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
}
if (-not $script:ToolPath) {
    $script:ToolPath = Join-Path $script:ControllerHome 'dev-lanes.ps1'
}

<# BL-206 AP-A3. The two commands that open a T3 run admit the caller's
   environment before the controller's own first Git call: a GIT_CONFIG_* set Git
   refuses would otherwise surface here as "not a git repository", the wrong
   cause, and an instance variable would reach the T3 children. Nothing has been
   read, fetched, acquired or removed yet. #>
if ($Command -ceq 'prepare' -or ($Command -ceq 'integrate' -and $Action -ceq 'start')) {
    $script:StatePath = ''
    if (-not (Test-T3GateEnvironment $script:CommandLabel)) {
        Exit-Controller -Code $EXIT_BLOCKED -Result 'BLOCKED'
    }
}

try {
    $script:StatePath = Get-ControlStatePath
} catch {
    Write-Bad "not a git repository: $script:Root"
    Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
}

<# Recorded BEFORE the default is filled in, because one command has to be able
   to tell "the operator named this branch" from "this is the branch we happen to
   be standing in", and after the line below the two are indistinguishable. #>
$script:BranchWasGiven = -not [string]::IsNullOrWhiteSpace($Branch)
if (-not $Branch) {
    <# BL-147 AP-5d. `rev-parse --abbrev-ref HEAD` answers the literal 'HEAD' on a
       detached worktree, which every command then treated as a branch name. A
       parked worktree defaults to where it returns; any other detached HEAD has
       no default, and the command that needs one says so. #>
    $Branch = Get-CheckedOutBranch
    if (-not $Branch) {
        $parkedAt = Get-ReturnPosition
        if ($parkedAt.Kind -ceq $RETURN_KIND_PARKED) { $Branch = $parkedAt.ReturnBranch }
    }
}

if (($Command -notin @('prepare', 'verify', 'integrate')) -and
    ($EvidencePlanPath -or $EvidenceBundlePath -or $OutputRoot -or $ExecutionOwner)) {
    Write-Bad "T3 evidence parameters are not valid for '$Command'"
    Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
}
<# `integrate start` opens the run, so it is the one action that still takes the
   plan destination and the owner. Its continuations take neither: the run
   recorded both, and a continuation that accepted them again would re-open the
   transcription vector this command exists to close (D9). #>
if ($Command -ceq 'integrate' -and $Action -cne 'start' -and
    ($EvidencePlanPath -or $EvidenceBundlePath -or $OutputRoot -or $ExecutionOwner)) {
    Write-Bad "T3 evidence parameters are not valid for 'integrate $Action'"
    Write-Host '        The run already records its plan, its payload root and its owner.' -ForegroundColor Yellow
    Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
}
if ($Command -ceq 'integrate' -and $EvidenceBundlePath) {
    Write-Bad '-EvidenceBundlePath is valid only for verify'
    Write-Host '        An orchestrated run assembles its bundle where its receipts live.' -ForegroundColor Yellow
    Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
}
if ($RunId -and $Command -cne 'integrate') {
    Write-Bad "-RunId is valid only for 'integrate elevated' and 'integrate continue'"
    Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
}
if ($RunId -and $Command -ceq 'integrate' -and $Action -ceq 'start') {
    Write-Bad "-RunId is not valid for 'integrate start': that command mints the run"
    Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
}
<# The second positional token is validated against the command as well as
   against its own set: 'sync lock' and 'recover finalize' parse but mean
   nothing, and a controller that accepted them would be choosing a default. #>
if ($Command -ceq 'recover') {
    if (@('lock', 'resume', 'abort') -cnotcontains $Action) {
        Write-Bad "recover requires an action: lock | resume | abort"
        Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
    }
} elseif ($Command -ceq 'sync') {
    if (@('prepare', 'finalize') -cnotcontains $Action) {
        Write-Bad "sync requires an action: prepare | finalize"
        Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
    }
} elseif ($Command -ceq 'integrate') {
    if (@('start', 'continue', 'elevated') -cnotcontains $Action) {
        Write-Bad "integrate requires an action: start | continue | elevated"
        Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
    }
} elseif ($Action) {
    Write-Bad "'$Command' takes no second action token (got '$Action')"
    Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
}
if ($NewBranch -and $Command -cne 'assign') {
    Write-Bad "-NewBranch is valid only for 'assign'"
    Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
}
<# D4 scopes preview/apply to the lifecycle and recovery commands. The
   integration commands keep the phase model as their safety mechanism - a merge
   preview is the merge - so they take no -Apply and never gain one. #>
if ($Apply -and @('assign', 'sync', 'retire', 'park', 'recover') -cnotcontains $Command) {
    Write-Bad "-Apply is valid only for: assign, sync, retire, park, recover"
    Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
}

# One try around the dispatch so an unexpected exception is RESULT=ERROR /
# EXIT_CODE=3, not a raw PowerShell trace with no result block (D8).
try {
    $code = $EXIT_ILLEGAL
    switch ($Command) {
        'status'    { $code = Cmd-Status }
        'selfcheck' { $code = Cmd-Selfcheck }
        'preflight' {
            if (Invoke-Preflight -branch $Branch) { $code = $EXIT_OK } else { $code = $EXIT_BLOCKED }
        }
        'prepare'   { $code = Cmd-Prepare -branch $Branch }
        'verify'    { $code = Cmd-Verify }
        'integrate' {
            if ($Action -ceq 'start') { $code = Cmd-IntegrateStart -branch $Branch }
            elseif ($Action -ceq 'elevated') { $code = Cmd-IntegrateElevated }
            else { $code = Cmd-IntegrateContinue }
        }
        'abort'     { $code = Cmd-Abort }
        'release'   { $code = Cmd-Release }
        'recover'   { $code = Cmd-Recover -action $Action }
        'retire'    { $code = Cmd-Retire -branch $Branch }
        'park'      { $code = Cmd-Park }
        'assign'    { $code = Cmd-Assign -newBranch $NewBranch }
        'sync'      {
            if ($Action -ceq 'prepare') { $code = Cmd-SyncPrepare -branch $Branch }
            else { $code = Cmd-SyncFinalize }
        }
    }
} catch {
    Write-Bad "unexpected controller failure: $($_.Exception.Message)"
    Write-Host "        $($_.ScriptStackTrace)" -ForegroundColor Gray
    Exit-Controller -Code $EXIT_ERROR -Result 'ERROR'
}

$result = 'BLOCKED'
if ($code -eq $EXIT_OK) { $result = 'PASS' }
elseif ($code -eq $EXIT_ERROR) { $result = 'ERROR' }
Exit-Controller -Code $code -Result $result -ReceiptPath $script:ReceiptPath
