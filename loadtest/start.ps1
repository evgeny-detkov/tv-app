param(
    [int]$Count = 10,
    [string]$Base = "http://localhost:8073",
    [double]$Timeout = 20
)
$ErrorActionPreference = "Stop"
$viewer = Join-Path $PSScriptRoot "viewer.py"
$launcher = Get-Command py -ErrorAction SilentlyContinue
if ($launcher) {
    & $launcher.Source -3 -u $viewer --count $Count --base $Base --timeout $Timeout
} else {
    $python = Get-Command python -ErrorAction SilentlyContinue
    if (-not $python) { throw "Python 3 не найден. Установите Python и добавьте его в PATH." }
    & $python.Source -u $viewer --count $Count --base $Base --timeout $Timeout
}
exit $LASTEXITCODE
