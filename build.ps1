<#
.SYNOPSIS
    Build the two CATS release archives (legacy add-on + Blender extension).

.DESCRIPTION
    The archives themselves are produced by pack_release.py - one implementation, so the two
    packaging paths cannot drift apart again. This script only prepares the source tree, runs the
    packager and then verifies the result, including the layout rules Blender enforces:

      legacy    : everything inside a cats/ folder (used by "Install from File")
      extension : blender_manifest.toml AND the module files at the ZIP root. Blender creates the
                  <manifest id>/ folder itself; wrapping the files in such a folder made the add-on
                  fail to load with "module loaded with no associated file".

    Both archives are written with forward slashes, which Compress-Archive does not do on Windows.

.PARAMETER Version
    Version to stamp into the archives and the checksum file, e.g. 5.0.0.
#>
[CmdletBinding()]
param(
    [string]$Version = '5.0.0',
    [string]$Delivery = 'E:\BaiduNetdiskDownload',
    [switch]$NoDelivery
)

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$source = Join-Path $root 'build_gpt\cats'
$python = 'D:\blender\5.2\5.2\python\bin\python.exe'
if (-not (Test-Path $python)) { $python = 'python' }

Write-Output "SOURCE build_gpt\cats version=$Version"

if (-not (Test-Path (Join-Path $source 'blender_manifest.toml'))) {
    throw 'blender_manifest.toml is missing from the source tree'
}
$manifestVersion = (Select-String -Path (Join-Path $source 'blender_manifest.toml') -Pattern '^version\s*=' |
    Select-Object -First 1).Line.Split('=')[1].Trim().Trim('"')
if ($manifestVersion -ne $Version) {
    throw "blender_manifest.toml says version $manifestVersion, -Version says $Version"
}

# never ship byte code
Get-ChildItem -Recurse -Directory -Filter __pycache__ $source -ErrorAction SilentlyContinue |
    Remove-Item -Recurse -Force

$arguments = @((Join-Path $root 'pack_release.py'), '--delivery', $Delivery)
if ($NoDelivery) { $arguments += '--no-delivery' }
& $python @arguments
if ($LASTEXITCODE -ne 0) {
    throw "pack_release.py failed with exit code $LASTEXITCODE"
}

$dist = Join-Path $root 'dist'
$legacy = Join-Path $dist 'cats-blender-plugin-5.0-blender52.zip'
$extension = Join-Path $dist 'cats-blender-plugin-5.0-extension.zip'
foreach ($file in @($legacy, $extension, (Join-Path $dist 'SHA256SUMS.txt'))) {
    if (-not (Test-Path $file)) { throw "missing build output: $file" }
}

Add-Type -AssemblyName System.IO.Compression.FileSystem
function Get-ZipEntries([string]$Path) {
    $archive = [IO.Compression.ZipFile]::OpenRead($Path)
    try { $archive.Entries | Where-Object { $_.Name } | ForEach-Object { $_.FullName } }
    finally { $archive.Dispose() }
}

$legacyEntries = @(Get-ZipEntries $legacy)
$extensionEntries = @(Get-ZipEntries $extension)
$identifier = (Select-String -Path (Join-Path $source 'blender_manifest.toml') -Pattern '^id\s*=' |
    Select-Object -First 1).Line.Split('=')[1].Trim().Trim('"')

if ($legacyEntries -notcontains 'cats/__init__.py') { throw 'legacy ZIP must contain cats/__init__.py' }
if (($legacyEntries | Sort-Object -Unique).Count -ne $legacyEntries.Count) { throw 'legacy ZIP contains duplicate entries' }
if ($legacyEntries | Where-Object { $_ -notlike 'cats/*' }) { throw 'legacy ZIP entries must live under cats/' }
if ($legacyEntries -match '__pycache__|\.pyc$') { throw 'legacy ZIP contains byte code' }
if ($extensionEntries -notcontains 'blender_manifest.toml') { throw 'extension ZIP must contain blender_manifest.toml at its root' }
if (($extensionEntries | Sort-Object -Unique).Count -ne $extensionEntries.Count) { throw 'extension ZIP contains duplicate entries' }
if ($extensionEntries -notcontains '__init__.py') { throw 'extension ZIP must contain the module files at its root' }
if ($extensionEntries | Where-Object { $_ -like "$identifier/*" }) { throw "extension ZIP must not wrap the payload in $identifier/" }
if ($extensionEntries -match '__pycache__|\.pyc$') { throw 'extension ZIP contains byte code' }
$backslash = @($legacyEntries + $extensionEntries | Where-Object { $_ -like '*\*' })
if ($backslash.Count) { throw "ZIP entries must use forward slashes: $($backslash[0])" }

Write-Output "LEGACY    entries=$($legacyEntries.Count) root=cats/"
Write-Output "EXTENSION entries=$($extensionEntries.Count) manifest=root module=root id=$identifier"
Write-Output "BUILD_OK version=$Version"
