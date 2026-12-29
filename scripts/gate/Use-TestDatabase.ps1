[string[]]$Command = @($args)
$script:dotenvName = '.env'
$script:urlGroup = 'url'
$script:urlLinePattern = '^CURATOR_TEST_DATABASE_URL=(?<url>.*)$'
$script:noCommandMessage = 'Use-TestDatabase.ps1 was given no command to run'
$script:noDatabaseMessage = 'CURATOR_TEST_DATABASE_URL is neither in the environment nor in the .env at the repository root'

if (-not $Command.Count) {
    Write-Host $script:noCommandMessage
    exit 1
}
$repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
if ([string]::IsNullOrWhiteSpace($env:CURATOR_TEST_DATABASE_URL)) {
    $envFile = Join-Path $repo $script:dotenvName
    $databaseLine = if (Test-Path -LiteralPath $envFile) {
        Select-String -LiteralPath $envFile -Pattern $script:urlLinePattern | Select-Object -First 1
    }
    if (-not $databaseLine) {
        Write-Host $script:noDatabaseMessage
        exit 1
    }
    $env:CURATOR_TEST_DATABASE_URL = $databaseLine.Matches[0].Groups[$script:urlGroup].Value.Trim()
}
Set-Location -LiteralPath $repo
$global:LASTEXITCODE = $null
& $Command[0] @($Command | Select-Object -Skip 1)
if ($null -eq $global:LASTEXITCODE) { exit 1 }
exit $global:LASTEXITCODE
