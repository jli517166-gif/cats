param(
    [string]$Version = '5.0.0'
)

$ErrorActionPreference = 'Stop'
$Workspace = $PSScriptRoot
$Source = Join-Path $Workspace 'build_gpt\cats'
$Dist = Join-Path $Workspace 'dist'
$StageRoot = Join-Path $Workspace 'work\out\release-package'
$LegacyStage = Join-Path $StageRoot 'legacy\cats'
$ExtensionStage = Join-Path $StageRoot 'extension'
$LegacyZip = Join-Path $Dist 'cats-blender-plugin-5.0-blender52.zip'
$ExtensionZip = Join-Path $Dist 'cats-blender-plugin-5.0-extension.zip'
$SumsPath = Join-Path $Dist 'SHA256SUMS.txt'

if ($Version -ne '5.0.0') {
    throw "This release script is locked to version 5.0.0; requested: $Version"
}
if (-not (Test-Path -LiteralPath $Source)) {
    throw "Unique source tree is missing: $Source"
}
if (Test-Path -LiteralPath (Join-Path $Workspace 'build\cats')) {
    throw 'Legacy build\cats still exists; archive it before building.'
}

$initPath = Join-Path $Source '__init__.py'
$init = [IO.File]::ReadAllText($initPath)
$versionTuple = ($Version.Split('.') -join ', ')
$init = ([regex]::new("'version':\s*\([^\)]*\)")).Replace($init, "'version': ($versionTuple)", 1)
$init = ([regex]::new("_cats_version\s*=\s*\([^\)]*\)")).Replace($init, "_cats_version = ($versionTuple)", 1)
[IO.File]::WriteAllText($initPath, $init, [Text.UTF8Encoding]::new($false))

if (Test-Path -LiteralPath $StageRoot) {
    Remove-Item -LiteralPath $StageRoot -Recurse -Force
}
New-Item -ItemType Directory -Path $LegacyStage, $ExtensionStage, $Dist -Force | Out-Null

function Get-ReleaseFiles {
    Get-ChildItem -LiteralPath $Source -Recurse -Force -File | Where-Object {
        $_.FullName -notmatch '[\\/]__pycache__[\\/]' -and
        $_.Extension -ne '.pyc' -and
        $_.Name -notin @('.gitignore', '.travis.yml')
    }
}

function Copy-ReleaseTree([string]$Destination) {
    foreach ($file in Get-ReleaseFiles) {
        $relative = $file.FullName.Substring($Source.Length).TrimStart('\', '/')
        $target = Join-Path $Destination $relative
        New-Item -ItemType Directory -Path (Split-Path -Parent $target) -Force | Out-Null
        Copy-Item -LiteralPath $file.FullName -Destination $target -Force
    }
}

Copy-ReleaseTree $LegacyStage
Copy-ReleaseTree $ExtensionStage

$manifest = @"
schema_version = "1.0.0"

id = "cats_blender_plugin"
version = "$Version"
name = "Fork of CATS for Blender 5.2 LTS"
tagline = "CATS model tools maintained for Blender 5.2 LTS"
maintainer = "CATS contributors and Blender 5.2 fork contributors"
type = "add-on"

blender_version_min = "5.2.0"
blender_version_max = "5.3.0"

license = [
  "SPDX:MIT",
  "SPDX:GPL-3.0-or-later",
]
"@
[IO.File]::WriteAllText((Join-Path $ExtensionStage 'blender_manifest.toml'), $manifest, [Text.UTF8Encoding]::new($false))

foreach ($path in @($LegacyZip, $ExtensionZip, $SumsPath)) {
    if (Test-Path -LiteralPath $path) {
        Remove-Item -LiteralPath $path -Force
    }
}

Compress-Archive -LiteralPath $LegacyStage -DestinationPath $LegacyZip -CompressionLevel Optimal
Compress-Archive -Path (Join-Path $ExtensionStage '*') -DestinationPath $ExtensionZip -CompressionLevel Optimal

Add-Type -AssemblyName System.IO.Compression.FileSystem
function Get-ZipFileEntries([string]$Path) {
    $archive = [IO.Compression.ZipFile]::OpenRead($Path)
    try {
        return @($archive.Entries | Where-Object { $_.Name })
    } finally {
        $archive.Dispose()
    }
}

$sourceCount = @(Get-ReleaseFiles).Count
$legacyEntries = @(Get-ZipFileEntries $LegacyZip)
$extensionEntries = @(Get-ZipFileEntries $ExtensionZip)
$badLegacy = @($legacyEntries | Where-Object { $_.FullName -match '(^|/)__pycache__(/|$)|\.pyc$' })
$badExtension = @($extensionEntries | Where-Object { $_.FullName -match '(^|/)__pycache__(/|$)|\.pyc$' })

if ($sourceCount -ne 141) { throw "Release source file count is $sourceCount, expected 141" }
if ($legacyEntries.Count -ne 141) { throw "Legacy ZIP file count is $($legacyEntries.Count), expected 141" }
if ($extensionEntries.Count -ne 142) { throw "Extension ZIP file count is $($extensionEntries.Count), expected 142 including manifest" }
if ($legacyEntries.FullName -notcontains 'cats/__init__.py') { throw 'Legacy ZIP must contain cats/__init__.py' }
if ($extensionEntries.FullName -notcontains 'blender_manifest.toml') { throw 'Extension ZIP must contain blender_manifest.toml at ZIP root' }
if ($badLegacy.Count -or $badExtension.Count) { throw 'Generated ZIP contains __pycache__ or .pyc' }

$sumLines = foreach ($path in @($LegacyZip, $ExtensionZip)) {
    $hash = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
    "$hash  $([IO.Path]::GetFileName($path))"
}
[IO.File]::WriteAllLines($SumsPath, $sumLines, [Text.UTF8Encoding]::new($false))

Write-Output "SOURCE build_gpt\cats files=$sourceCount"
Write-Output "LEGACY entries=$($legacyEntries.Count) root=cats/ pycache=$($badLegacy.Count)"
Write-Output "EXTENSION entries=$($extensionEntries.Count) manifest=root pycache=$($badExtension.Count)"
foreach ($path in @($LegacyZip, $ExtensionZip, $SumsPath)) {
    $item = Get-Item -LiteralPath $path
    $hash = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash
    Write-Output ("ARTIFACT {0} size={1} sha256={2}" -f $item.Name, $item.Length, $hash)
}
