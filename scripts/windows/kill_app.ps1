param([switch]$AllModes)

$ErrorActionPreference = "Stop"

$ScriptDir = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot "..\..")).Path.TrimEnd('\')
$Port = if ($env:PORT) { [int]$env:PORT } else { 8050 }
$BackendPorts = if ($AllModes) { @($Port, 8050, 8051) | Select-Object -Unique } else { @($Port) }
$FrontendPort = if ($env:FRONTEND_PORT) { [int]$env:FRONTEND_PORT } else { 5173 }
$BackendWatchDir = Join-Path $ScriptDir "backend"
$PipelineWatchDir = Join-Path $ScriptDir "pipeline\scripts"
$ViteCliPath = Join-Path $ScriptDir "frontend\node_modules\vite\bin\vite.js"

function Test-PortArgument([string]$CommandLine, [int]$ExpectedPort) {
    $pattern = "(?:^|\s)--port\s+['`"]?" + [regex]::Escape([string]$ExpectedPort) + "(?:['`"]?)(?:\s|$)"
    return [regex]::IsMatch($CommandLine, $pattern, [System.Text.RegularExpressions.RegexOptions]::IgnoreCase)
}

function Test-ViteScriptArgument([string]$CommandLine) {
    # npm's Windows shim may use node_modules\.bin\\..\vite rather than the resolved path.
    foreach ($match in [regex]::Matches($CommandLine, '"([^"\r\n]+vite\.js)"|(\S+vite\.js)(?=\s|$)')) {
        $candidate = if ($match.Groups[1].Success) { $match.Groups[1].Value } else { $match.Groups[2].Value }
        try {
            if ([System.IO.Path]::GetFullPath($candidate) -eq $ViteCliPath) { return $true }
        } catch { continue }
    }
    return $false
}

$processes = @(Get-CimInstance Win32_Process)
$owned = @()
foreach ($process in $processes) {
    $commandLine = [string]$process.CommandLine
    if ([string]::IsNullOrWhiteSpace($commandLine)) { continue }

    $HasAppDir = $commandLine.Contains("--app-dir") -and $commandLine -match [regex]::Escape($ScriptDir)
    $HasDevelopmentWatchDirs = $commandLine -match [regex]::Escape($BackendWatchDir) -and $commandLine -match [regex]::Escape($PipelineWatchDir)
    if ($process.Name -match '^python(?:w)?\.exe$' -and
        ($commandLine.Contains("-m uvicorn backend.main:app") -or $commandLine.Contains("-m backend.dev_server")) -and
        ($HasAppDir -or $HasDevelopmentWatchDirs) -and
        (@($BackendPorts | Where-Object { Test-PortArgument $commandLine $_ }).Count -gt 0)) {
        $owned += [pscustomobject]@{ Process = $process; Kind = "backend" }
        continue
    }

    if ($process.Name -match '^node(?:\.exe)?$' -and
        (Test-ViteScriptArgument $commandLine) -and
        (Test-PortArgument $commandLine $FrontendPort)) {
        $owned += [pscustomobject]@{ Process = $process; Kind = "frontend" }
    }
}

if ($owned.Count -eq 0) {
    Write-Host "[OK] No Job Search processes owned by this workspace and configured ports were found."
    Write-Host "[INFO] Other processes on the ports were left untouched."
    exit 0
}

$stopFailures = @()
foreach ($item in $owned) {
    $target = $item.Process
    if (-not (Get-CimInstance Win32_Process -Filter "ProcessId = $($target.ProcessId)" -ErrorAction SilentlyContinue)) { continue }
    Write-Host "[INFO] Stopping verified Job Search $($item.Kind) process (PID $($target.ProcessId))."
    & taskkill.exe /F /T /PID $target.ProcessId | Out-Null
    if ($LASTEXITCODE -ne 0) {
        $stillRunning = Get-CimInstance Win32_Process -Filter "ProcessId = $($target.ProcessId)" -ErrorAction SilentlyContinue
        if ($stillRunning) { $stopFailures += "$($item.Kind) PID $($target.ProcessId)" }
    }
}

if ($stopFailures.Count -gt 0) {
    Write-Error "Could not stop verified app process(es): $($stopFailures -join ', ')."
    exit 1
}

Write-Host "[OK] Verified Job Search processes were stopped. Other port owners were not targeted."
exit 0
