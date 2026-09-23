param(
    [string]$Model = 'synthetic',
    [string]$Mode = 'open',
    [string]$Target = '',
    [string[]]$Scopes = @('FULL','SAFE','ARMATURE','WEIGHTS','MATERIALS','CLEANUP','CUSTOM'),
    [string[]]$Preserve = @('1','0'),
    [string]$ModelTypes = 'AUTO'
)

$ws = Split-Path -Parent $PSScriptRoot
if (-not $env:BLENDER_USER_SCRIPTS) {
    $env:BLENDER_USER_SCRIPTS = Join-Path $ws 'work\harness'
}
$outdir = Join-Path $ws 'work\out\matrix'
New-Item -ItemType Directory -Force -Path $outdir | Out-Null
$log = Join-Path $outdir "run_$Model.log"
Remove-Item $log -Force -ErrorAction SilentlyContinue

foreach ($mt in $ModelTypes.Split(',')) {
    foreach ($scope in $Scopes) {
        foreach ($pres in $Preserve) {
            $out = Join-Path $outdir "$($Model)_$($scope)_$($pres)_$mt.json"
            & 'D:\blender\5.2\blender.exe' -b --factory-startup --python (Join-Path $ws 'tests\matrix_fix.py') -- $Mode $Target $scope $pres $mt $out *>> $log
            $code = $LASTEXITCODE
            $line = Select-String -Path $log -Pattern '^RESULT ' | Select-Object -Last 1
            "[driver] $Model $scope preserve=$pres $mt exit=$code :: $($line.Line)" | Add-Content $log
        }
    }
}
"[driver] done $Model" | Add-Content $log
