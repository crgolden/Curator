param([Parameter(Mandatory)][string]$LogPath)

$script:authzTestPath = 'tests\test_authz.py'
$script:entryPattern = '(?m)^[ \t]*consoles_routes\.list_consoles,\r?\n'
$script:unlistedRoute = 'GET /consoles'
$script:entryAbsentMessage = 'the list_consoles entry is absent from _BEARER_REQUIRED_HANDLERS'
$script:notRestoredMessage = 'the control could not restore {0}'
$script:notCaughtMessage = 'the completeness test did not fail naming {0}; its output is in {1}'
$script:caughtMessage = 'the completeness test failed naming {0}'

$repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location -LiteralPath $repo
$authzPath = Join-Path $repo $script:authzTestPath
$authzOriginal = [IO.File]::ReadAllText($authzPath)
if ($authzOriginal -notmatch $script:entryPattern) {
    Write-Host $script:entryAbsentMessage
    exit 1
}
$controlLog = $null
try {
    [IO.File]::WriteAllText($authzPath, ($authzOriginal -replace $script:entryPattern))
    $controlLog = (python -m pytest $script:authzTestPath -q -k listed_in_bearer_required_handlers 2>&1 | Out-String)
}
finally {
    [IO.File]::WriteAllText($authzPath, $authzOriginal)
}
if ([IO.File]::ReadAllText($authzPath) -ne $authzOriginal) {
    Write-Host ($script:notRestoredMessage -f $script:authzTestPath)
    exit 1
}
[IO.File]::WriteAllText($LogPath, $controlLog)
if (-not $controlLog.Contains($script:unlistedRoute)) {
    Write-Host ($script:notCaughtMessage -f $script:unlistedRoute, $LogPath)
    exit 1
}
Write-Host ($script:caughtMessage -f $script:unlistedRoute)
exit 0
