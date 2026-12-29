param([string]$Goal, [string]$Only)
Set-StrictMode -Version Latest
$script:missingLibraryVerdict = 'GATE: FAILED (GATE_LIBRARY names no gate library script; README.md, section Gate, says how to plug one in or run the steps without one)'
$script:missingLibraryExitCode = 1
$script:repoGateEntryName = 'Invoke-RepoGate.ps1'

if (-not $env:GATE_LIBRARY -or -not (Test-Path -LiteralPath $env:GATE_LIBRARY -PathType Leaf)) {
    Write-Host $script:missingLibraryVerdict
    exit $script:missingLibraryExitCode
}
& (Join-Path (Split-Path -Parent $env:GATE_LIBRARY) $script:repoGateEntryName) -RepoPath $PSScriptRoot -Only $Only
exit $LASTEXITCODE
