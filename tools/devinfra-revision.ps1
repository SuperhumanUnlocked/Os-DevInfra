param(
    [ValidateSet('Status','Activate','Update','Cleanup')][string]$Action = 'Status',
    [string]$RepoRoot,
    [string]$CanonicalPython,
    [string]$Revision,
    [string]$SourceRoot,
    [string]$BinarySource,
    [string]$Artifact,
    [switch]$PL
)
$ErrorActionPreference = 'Stop'
$ToolRoot = Split-Path -Parent $PSScriptRoot
$Entry = Join-Path $ToolRoot 'gepetto_devinfra/revisions.py'
try {
    if ($Action -eq 'Update') {
        if (-not $PL) { throw 'PL_AUTHORIZATION_REQUIRED: Update requires explicit PL authorization' }
        if ($Revision -cnotmatch '^[0-9a-f]{40}$') { throw 'INVALID_REVISION: explicit 40-hex approved revision required' }
        if ($Artifact) { throw 'UPDATE_ARGUMENT_INVALID: Artifact is only valid for Cleanup' }
        if (-not $RepoRoot) {
            if ((Get-Location).Provider.Name -ne 'FileSystem') { throw 'PRODUCT_ROOT_INVALID: filesystem invocation context required' }
            $cursor = (Get-Item -LiteralPath (Get-Location).Path).FullName
            while ($cursor -and -not (Test-Path -LiteralPath (Join-Path $cursor '.git'))) {
                $cursor = Split-Path -Parent $cursor
            }
            if (-not $cursor) { throw 'PRODUCT_ROOT_INVALID: invocation context is outside a repository' }
            $RepoRoot = $cursor
        }
        $RepoRoot = (Resolve-Path -LiteralPath $RepoRoot).ProviderPath
        if (-not (Test-Path -LiteralPath (Join-Path $RepoRoot '.git')) -or
            -not (Test-Path -LiteralPath (Join-Path $RepoRoot 'Gepetto/__init__.py') -PathType Leaf) -or
            -not (Test-Path -LiteralPath (Join-Path $RepoRoot 'pyproject.toml') -PathType Leaf) -or
            -not (Test-Path -LiteralPath (Join-Path $RepoRoot 'uv.lock') -PathType Leaf) -or
            $RepoRoot -eq $ToolRoot) { throw 'PRODUCT_ROOT_INVALID: exact product repository root required' }
        if (-not $CanonicalPython) {
            $CanonicalPython = Join-Path $RepoRoot '.venv/Scripts/python.exe'
            if (-not (Test-Path -LiteralPath (Join-Path $RepoRoot '.venv/pyvenv.cfg') -PathType Leaf)) {
                throw 'CANONICAL_PYTHON_MISSING: product .venv is not configured'
            }
        }
        if (-not $SourceRoot) { $SourceRoot = $ToolRoot }
        if (-not $BinarySource) { $BinarySource = Join-Path $ToolRoot 'tools/bin' }
    } elseif (-not $RepoRoot -or -not $CanonicalPython) {
        throw 'EXPLICIT_CONTEXT_REQUIRED: RepoRoot and CanonicalPython required'
    }
    if (-not (Test-Path -LiteralPath $CanonicalPython -PathType Leaf)) {
        throw 'CANONICAL_PYTHON_MISSING: canonical product interpreter required'
    }
    $ChildArgs = @('-B', $Entry, $Action.ToLowerInvariant(), '--repo-root', $RepoRoot)
    if ($Revision) { $ChildArgs += @('--revision', $Revision) }
    if ($SourceRoot) { $ChildArgs += @('--source-root', $SourceRoot) }
    if ($BinarySource) { $ChildArgs += @('--binary-source', $BinarySource) }
    if ($Artifact) { $ChildArgs += @('--artifact', $Artifact) }
    if ($PL) { $ChildArgs += '--pl' }
    # Absolute entry excludes candidate package shadowing. JSON stays on stdout;
    # Update's terminal human verdict is on stderr, after final verification.
    & $CanonicalPython @ChildArgs
    $ChildExit = $LASTEXITCODE
    if ($Action -eq 'Update' -and $ChildExit -ne 0) {
        [Console]::Error.WriteLine("[BLOCK] DevInfra Update — child execution failed (exit $ChildExit); see diagnostic above")
    }
    exit $ChildExit
} catch {
    $message = if ($Action -eq 'Update') { "[BLOCK] DevInfra Update — $($_.Exception.Message)" } else { "BLOCK: $($_.Exception.Message)" }
    [Console]::Error.WriteLine($message)
    exit 2
}
