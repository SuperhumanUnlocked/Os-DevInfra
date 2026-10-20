param([string]$Core,[string]$Recover,[string]$ProductRoot,[string]$Controller,[string]$Python)
$ErrorActionPreference = 'Stop'
. $Core
. $Recover
$script:Root = $ProductRoot
$script:ToolPath = $Controller
$CanonicalPython = $Python
$kinds = @(Get-Variable KIND_* | ForEach-Object { [string]$_.Value } | Sort-Object -Unique)
$phases = @(Get-Variable PHASE_* | ForEach-Object { [string]$_.Value } | Sort-Object -Unique)
$entries = @(@(Get-Variable ENTRY_* | ForEach-Object { [string]$_.Value }) + @('manual') | Sort-Object -Unique)
$rows = @()
foreach ($kind in $kinds) {
 foreach ($phase in $phases) {
  foreach ($entry in $entries) {
   $payload = [pscustomobject]@{branch='lane/test';new_branch='lane/new';lane=$script:Root;entry=$entry}
   $state = [pscustomobject]@{operation_kind=$kind;phase=$phase;integrate=$payload;assign=$payload;sync=$payload;retire=$payload;park=$payload}
   $rows += [pscustomobject]@{kind=$kind;phase=$phase;entry=$entry;route=(Get-RecoveryRoute $state)}
  }
 }
}
ConvertTo-Json -InputObject @{kinds=$kinds;phases=$phases;entries=$entries;rows=$rows} -Depth 12 -Compress
