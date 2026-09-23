param(
    [string]$Model = 'synthetic',
    [int]$MaxRuns = 30
)

# workspace root = one level above this script ( <ws>\tests\drive_fulltest.ps1 )
$ws = Split-Path -Parent $PSScriptRoot
if (-not $env:BLENDER_USER_SCRIPTS) {
    $env:BLENDER_USER_SCRIPTS = Join-Path $ws 'work\harness'
}
$progress = Join-Path $ws "work\out\progress_$Model.json"
$log = Join-Path $ws "work\out\fulltest_$Model.log"
Remove-Item $progress -Force -ErrorAction SilentlyContinue
Remove-Item $log -Force -ErrorAction SilentlyContinue

for ($n = 1; $n -le $MaxRuns; $n++) {
    & 'D:\blender\5.2\blender.exe' -b --factory-startup --python (Join-Path $ws 'work\tests\fulltest.py') -- $Model $progress (Join-Path $ws 'work\out') *>> $log
    $code = $LASTEXITCODE
    "[driver] run #$n exit=$code $(Get-Date -Format o)" | Add-Content $log
    if (-not (Test-Path $progress)) { "[driver] no progress file - aborting" | Add-Content $log; break }
    try { $s = Get-Content $progress -Raw | ConvertFrom-Json } catch { "[driver] cannot parse progress - aborting" | Add-Content $log; break }
    if ($s.op -eq 'FINISHED') { "[driver] completed in $n run(s)" | Add-Content $log; break }
    "[driver] stopped at index $($s.index) op $($s.op) - resuming" | Add-Content $log
}
"[driver] done for $Model" | Add-Content $log
