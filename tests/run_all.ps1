param(
    [string]$Blender = 'D:\blender\5.2\blender.exe',
    [string]$Python = 'D:\blender\5.2\5.2\python\bin\python.exe',
    [string]$RealModelList = '',
    [string]$ExportModel = '',
    [string]$ModelTypes = 'MMD,VRM,SOURCE,FBX_XPS,GENERIC'
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$out = Join-Path $root 'work\out\run_all'
$runId = Get-Date -Format 'yyyyMMdd-HHmmss-fff'
$runOut = Join-Path $out $runId
$harness = Join-Path $runOut 'harness'
$addonTarget = Join-Path $harness 'addons\cats'
$source = Join-Path $root 'build_gpt\cats'
New-Item -ItemType Directory -Force -Path $addonTarget | Out-Null
Copy-Item -Path (Join-Path $source '*') -Destination $addonTarget -Recurse -Force
$env:BLENDER_USER_SCRIPTS = $harness
$env:PYTHONUNBUFFERED = '1'

$results = New-Object System.Collections.Generic.List[object]
function Add-Result([string]$Name, [string]$Status, [string]$Evidence) {
    $results.Add([pscustomobject]@{ Name=$Name; Status=$Status; Evidence=$Evidence })
    Write-Host ('[{0}] {1}: {2}' -f $Status, $Name, $Evidence)
}
function Count-Matches([string]$Path, [string]$Pattern) {
    if (-not (Test-Path -LiteralPath $Path)) { return 0 }
    return (Select-String -LiteralPath $Path -Pattern $Pattern | Measure-Object).Count
}

# 1. Syntax and static checks.
$parseFailures = 0
Get-ChildItem -LiteralPath $PSScriptRoot -Filter '*.ps1' | ForEach-Object {
    $tokens = $null
    $errors = $null
    [System.Management.Automation.Language.Parser]::ParseFile($_.FullName, [ref]$tokens, [ref]$errors) | Out-Null
    $parseFailures += $errors.Count
}
$qualityLog = Join-Path $runOut 'code_quality.log'
& $Python (Join-Path $PSScriptRoot 'code_quality.py') *> $qualityLog
$qualityExit = $LASTEXITCODE
$syntaxFindings = Count-Matches $qualityLog 'SYNTAX:|AST:'
if ($parseFailures -eq 0 -and $qualityExit -eq 0 -and $syntaxFindings -eq 0) {
    Add-Result 'syntax' 'PASS' "PowerShell=$parseFailures Python=$syntaxFindings"
} else {
    Add-Result 'syntax' 'FAIL' "PowerShell=$parseFailures Python=$syntaxFindings exit=$qualityExit"
}

$compatLog = Join-Path $runOut 'compat_smoke.log'
& $Blender -b --factory-startup --python (Join-Path $PSScriptRoot 'compat_smoke.py') *> $compatLog
$compatExit = $LASTEXITCODE
$compatProblems = Count-Matches $compatLog 'Traceback|AssertionError'
if ($compatExit -eq 0 -and $compatProblems -eq 0 -and (Count-Matches $compatLog '^COMPAT_SMOKE=PASS') -eq 1) {
    Add-Result 'compatibility API' 'PASS' "exit=$compatExit Blender 4.x/5.x boundary"
} else {
    Add-Result 'compatibility API' 'FAIL' "exit=$compatExit problems=$compatProblems log=$compatLog"
}

# 2. Deterministic synthetic fixture and 70-cell repair matrix.
$fixture = Join-Path $runOut 'fulltest_synthetic.blend'
$fixtureLog = Join-Path $runOut 'fixture.log'
& $Blender -b --factory-startup --python (Join-Path $PSScriptRoot 'create_synthetic_fixture.py') -- $fixture *> $fixtureLog
$fixtureExit = $LASTEXITCODE
if ($fixtureExit -eq 0 -and (Test-Path -LiteralPath $fixture) -and (Count-Matches $fixtureLog 'Traceback') -eq 0) {
    Add-Result 'synthetic fixture' 'PASS' "exit=$fixtureExit file=$fixture"
} else {
    Add-Result 'synthetic fixture' 'FAIL' "exit=$fixtureExit traceback=$(Count-Matches $fixtureLog 'Traceback')"
}

& (Join-Path $PSScriptRoot 'drive_matrix.ps1') -Model "runall_$runId" -Mode open -Target $fixture -ModelTypes $ModelTypes
$matrixLog = Join-Path $root "work\out\matrix\run_runall_$runId.log"
$matrixExpected = 7 * 2 * $ModelTypes.Split(',').Count
$matrixResults = Count-Matches $matrixLog '^RESULT '
$matrixOk = Count-Matches $matrixLog '^RESULT .* -> OK$'
$matrixProblem = Count-Matches $matrixLog '^RESULT .* -> PROBLEM$'
$matrixExceptions = Count-Matches $matrixLog 'Traceback|EXCEPTION'
if ($matrixResults -eq $matrixExpected -and $matrixOk -eq $matrixExpected -and $matrixProblem -eq 0 -and $matrixExceptions -eq 0) {
    Add-Result 'synthetic matrix' 'PASS' "$matrixOk/$matrixExpected OK"
} else {
    Add-Result 'synthetic matrix' 'FAIL' "results=$matrixResults ok=$matrixOk expected=$matrixExpected problem=$matrixProblem exceptions=$matrixExceptions log=$matrixLog"
}

# 3. Optional real-model batch.
if ($RealModelList) {
    if (-not (Test-Path -LiteralPath $RealModelList)) { throw "Real model list not found: $RealModelList" }
    $tag = "runall_$runId"
    & (Join-Path $PSScriptRoot 'drive_batch.ps1') -ListFile $RealModelList -Tag $tag
    $batchLog = Join-Path $root "work\out\batch\run_$tag.log"
    $expectedModels = (Get-Content -LiteralPath $RealModelList -Encoding UTF8 | Where-Object {
        $_.Trim() -and -not $_.Trim().StartsWith('#')
    } | Measure-Object).Count
    $batchResults = Count-Matches $batchLog '^RESULT '
    $batchProblems = Count-Matches $batchLog '^RESULT .* -> PROBLEM$|Traceback|EXCEPTION|^\[driver\] MISSING '
    if ($batchResults -eq $expectedModels -and $batchProblems -eq 0) {
        Add-Result 'real model batch' 'PASS' "$batchResults/$expectedModels results"
    } else {
        Add-Result 'real model batch' 'FAIL' "results=$batchResults expected=$expectedModels problems=$batchProblems log=$batchLog"
    }
} else {
    Add-Result 'real model batch' 'SKIP' '未提供 -RealModelList（CI 默认）'
}

# 4. Export roundtrip. The synthetic fixture keeps this CI-safe; a real model can override it.
$exportTarget = if ($ExportModel) { $ExportModel } else { $fixture }
$glb = Join-Path $runOut 'roundtrip.glb'
$exportLog = Join-Path $runOut 'export_roundtrip.log'
& $Blender -b --factory-startup --python (Join-Path $PSScriptRoot 'export_roundtrip.py') -- $exportTarget $glb *> $exportLog
$exportExit = $LASTEXITCODE
$exportProblems = Count-Matches $exportLog 'Traceback|FAILED'
if ($exportExit -eq 0 -and (Test-Path -LiteralPath $glb) -and $exportProblems -eq 0 -and (Count-Matches $exportLog 'what other software sees') -eq 1) {
    Add-Result 'export roundtrip' 'PASS' "exit=$exportExit bytes=$((Get-Item -LiteralPath $glb).Length)"
} else {
    Add-Result 'export roundtrip' 'FAIL' "exit=$exportExit problems=$exportProblems glb=$(Test-Path -LiteralPath $glb) log=$exportLog"
}

Write-Host ''
Write-Host '=== CATS RUN_ALL SUMMARY ==='
$results | Format-Table -AutoSize
$failed = ($results | Where-Object Status -eq 'FAIL' | Measure-Object).Count
if ($failed -gt 0) {
    Write-Host "RUN_ALL=FAIL failed=$failed output=$runOut"
    exit 1
}
Write-Host "RUN_ALL=PASS failed=0 output=$runOut"
exit 0
