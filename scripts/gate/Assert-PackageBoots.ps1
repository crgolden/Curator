param([Parameter(Mandatory)][string]$PackagePath)

$script:packagedItems = @('src', 'db', 'pyproject.toml', 'poetry.lock', 'app.py')
$script:workflowPath = '.github\workflows\main_crgolden-curator.yml'
$script:exportNameGroup = 'name'
$script:exportValueGroup = 'value'
$script:exportPattern = "(?m)^[ \t]*export (?<name>\w+)='(?<value>[^']*)'"
$script:keyProgram = 'from curator.persistence.crypto import TokenCrypto; print(TokenCrypto.generate_key().decode())'
$script:bootArguments = @('-c', "import app; print('Package boots OK:', app.app)")
$script:inheritedVariables = @('SystemRoot', 'PATH', 'TEMP', 'TMP', 'USERPROFILE', 'LOCALAPPDATA', 'APPDATA')
$script:tokenKeyVariable = 'CURATOR_TOKEN_KEY'
$script:noExportsMessage = 'no export lines found in the workflow boot-check step'
$script:bootFailedMessage = 'exit {0} with {1} exported settings'
$script:bootedMessage = 'booted with {0} exported settings'

$repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location -LiteralPath $repo
if (Test-Path -LiteralPath $PackagePath) { Remove-Item -LiteralPath $PackagePath -Recurse -Force }
New-Item -ItemType Directory -Force -Path $PackagePath | Out-Null
foreach ($item in $script:packagedItems) {
    Copy-Item -LiteralPath (Join-Path $repo $item) -Destination $PackagePath -Recurse
}
$workflow = [IO.File]::ReadAllText((Join-Path $repo $script:workflowPath))
$exports = [regex]::Matches($workflow, $script:exportPattern)
if ($exports.Count -eq 0) {
    Write-Host $script:noExportsMessage
    exit 1
}
$bootKey = python -c $script:keyProgram
$boot = [Diagnostics.ProcessStartInfo]::new((Get-Command python).Source)
foreach ($argument in $script:bootArguments) { $boot.ArgumentList.Add($argument) }
$boot.WorkingDirectory = $PackagePath
$boot.UseShellExecute = $false
$boot.Environment.Clear()
foreach ($name in $script:inheritedVariables) {
    $boot.Environment[$name] = [Environment]::GetEnvironmentVariable($name)
}
foreach ($export in $exports) {
    $boot.Environment[$export.Groups[$script:exportNameGroup].Value] = $export.Groups[$script:exportValueGroup].Value
}
$boot.Environment[$script:tokenKeyVariable] = $bootKey
$bootProcess = [Diagnostics.Process]::Start($boot)
$bootProcess.WaitForExit()
if ($bootProcess.ExitCode -ne 0) {
    Write-Host ($script:bootFailedMessage -f $bootProcess.ExitCode, $exports.Count)
    exit 1
}
Write-Host ($script:bootedMessage -f $exports.Count)
exit 0
