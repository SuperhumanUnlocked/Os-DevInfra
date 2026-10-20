param(
    [ValidateSet('Status','Activate','Cleanup')][string]$Action = 'Status',
    [Parameter(Mandatory = $true)][string]$RepoRoot,
    [Parameter(Mandatory = $true)][string]$CanonicalPython,
    [string]$Revision,
    [string]$SourceRoot,
    [string]$BinarySource,
    [string]$Artifact,
    [switch]$PL
)
$ErrorActionPreference = 'Stop'
$ToolRoot = Split-Path -Parent $PSScriptRoot
$Entry = Join-Path $ToolRoot 'gepetto_devinfra/revisions.py'
if (-not (Test-Path -LiteralPath $CanonicalPython -PathType Leaf)) {
    Write-Error 'CANONICAL_PYTHON_MISSING: explicit canonical product interpreter required'
    exit 2
}
$ChildArgs = @('-B', $Entry, $Action.ToLowerInvariant(), '--repo-root', $RepoRoot)
if ($Revision) { $ChildArgs += @('--revision', $Revision) }
if ($SourceRoot) { $ChildArgs += @('--source-root', $SourceRoot) }
if ($BinarySource) { $ChildArgs += @('--binary-source', $BinarySource) }
if ($Artifact) { $ChildArgs += @('--artifact', $Artifact) }
if ($PL) { $ChildArgs += '--pl' }
# An absolute entry file avoids a candidate package shadowing the activation tool.
& $CanonicalPython @ChildArgs
exit $LASTEXITCODE
