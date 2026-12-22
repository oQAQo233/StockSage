param(
    [string]$Python = '',
    [int]$Port = 8765,
    [string]$DataDir = '',
    [switch]$NoServer,
    [ValidateSet('rule', 'llm', 'kggen', 'none')][string]$KnowledgeBackend = 'rule',
    [string]$NewsSource = 'dataset',
    [ValidateSet('observed', 'historical_assumption')][string]$NewsTimeMode = 'observed',
    [string]$NewsSnapshot = '',
    [int]$NewsLimit = 20
)
$ErrorActionPreference = 'Stop'
$pythonArgs = @()
if (-not $Python) {
    $pythonCommand = Get-Command python -ErrorAction SilentlyContinue
    $launcher = Get-Command py -ErrorAction SilentlyContinue
    $bundledPython = Join-Path $env:USERPROFILE '.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe'
    $projectPython = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
    if (Test-Path -LiteralPath $projectPython) { $Python = $projectPython }
    elseif ($pythonCommand) { $Python = $pythonCommand.Source }
    elseif ($launcher) { $Python = $launcher.Source; $pythonArgs = @('-3') }
    elseif (Test-Path -LiteralPath $bundledPython) { $Python = $bundledPython }
    else { throw 'Python 3.10+ is required. Install Python or pass -Python <path>.' }
}
& $Python @pythonArgs -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)'
if ($LASTEXITCODE -ne 0) { throw 'Python 3.10+ is required.' }
$runArgs = @('-m', 'stocksage', 'demo', '--port', "$Port")
$runArgs += @('--knowledge-backend', $KnowledgeBackend, '--news-source', $NewsSource, '--news-time-mode', $NewsTimeMode, '--news-limit', "$NewsLimit")
if ($NewsSnapshot) { $runArgs += @('--news-snapshot', $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($NewsSnapshot)) }
if ($DataDir) { $runArgs += @('--data-dir', $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($DataDir)) }
if ($NoServer) { $runArgs += '--no-server' }
if (Test-Path -LiteralPath $Python -PathType Leaf) { $Python = (Resolve-Path -LiteralPath $Python).Path }
Push-Location -LiteralPath $PSScriptRoot
try {
    & $Python @pythonArgs @runArgs
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
