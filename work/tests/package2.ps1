param(
    [string]$Version = '5.0.0'
)

$ErrorActionPreference = 'Stop'
$Workspace = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$BuildScript = Join-Path $Workspace 'build.ps1'

if (-not (Test-Path -LiteralPath $BuildScript)) {
    throw "Release build script not found: $BuildScript"
}

& $BuildScript -Version $Version
if ($LASTEXITCODE) {
    exit $LASTEXITCODE
}
