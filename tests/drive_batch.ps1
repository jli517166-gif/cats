param(
    [string]$ListFile,
    [string]$Tag = 'batch'
)

$ws = Split-Path -Parent $PSScriptRoot
if (-not $env:BLENDER_USER_SCRIPTS) {
    $env:BLENDER_USER_SCRIPTS = Join-Path $ws 'work\harness'
}
$outdir = Join-Path $ws 'work\out\batch'
New-Item -ItemType Directory -Force -Path $outdir | Out-Null
$log = Join-Path $outdir "run_$Tag.log"
Remove-Item $log -Force -ErrorAction SilentlyContinue

$i = 0
foreach ($line in (Get-Content $ListFile -Encoding UTF8)) {
    $line = $line.Trim()
    if ($line -eq '' -or $line.StartsWith('#')) { continue }
    $parts = $line -split '\|'
    $mode = $parts[0]
    $path = $parts[1]
    $name = [System.IO.Path]::GetFileNameWithoutExtension($path)
    $i++
    $safe = ($name -replace '[^\w\-]', '_')
    $out = Join-Path $outdir "$($Tag)_$('{0:d2}' -f $i)_$safe.json"
    if (-not (Test-Path $path)) {
        "[driver] MISSING $path" | Add-Content $log
        continue
    }
    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    & 'D:\blender\5.2\blender.exe' -b --factory-startup --python (Join-Path $ws 'tests\matrix_fix.py') -- $mode $path FULL 0 AUTO $out *>> $log
    $code = $LASTEXITCODE
    $sw.Stop()
    $res = Select-String -Path $log -Pattern '^RESULT ' | Select-Object -Last 1
    "[driver] $($sw.Elapsed.TotalSeconds.ToString('0.0'))s exit=$code :: $($res.Line)" | Add-Content $log
}
"[driver] done $Tag ($i models)" | Add-Content $log
