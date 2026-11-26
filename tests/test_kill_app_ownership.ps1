$ErrorActionPreference = "Stop"

$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path.TrimEnd('\')
$Python = (Get-Command python -ErrorAction Stop).Source
$NodeCommand = Get-Command node -ErrorAction SilentlyContinue
$Node = if ($NodeCommand) { $NodeCommand.Source } else { $null }
$Port = Get-Random -Minimum 30000 -Maximum 45000
$FrontendPort = $Port + 1
$BackendDir = Join-Path $Root "backend"
$PipelineDir = Join-Path $Root "pipeline\scripts"
$ViteCli = Join-Path $Root "frontend\node_modules\vite\bin\vite.js"
$ShimViteCli = Join-Path $Root "frontend\node_modules\.bin\\..\vite\bin\vite.js"
$OldPort = $env:PORT
$OldFrontendPort = $env:FRONTEND_PORT
$ProcessesToClean = [System.Collections.Generic.List[int]]::new()

try {
    $env:PORT = [string]$Port
    $env:FRONTEND_PORT = [string]$FrontendPort

    # This HTTP server deliberately owns the configured backend port but is
    # unrelated to Mission Control and must survive the stop operation.
    $unrelated = Start-Process -FilePath $Python -ArgumentList @(
        "-m", "http.server", [string]$Port, "--bind", "127.0.0.1"
    ) -PassThru -WindowStyle Hidden
    $ProcessesToClean.Add($unrelated.Id)

    # These sleeping processes have the exact launcher signatures, but do no
    # application work. The stop script must identify and stop these fixtures.
    $ownedBackend = Start-Process -FilePath $Python -ArgumentList @(
        "-c", '"import time; time.sleep(180)"',
        "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1",
        "--port", [string]$Port, "--reload",
        "--reload-dir", $BackendDir, "--reload-dir", $PipelineDir
    ) -PassThru -WindowStyle Hidden
    $ProcessesToClean.Add($ownedBackend.Id)
    $ownedDevBackend = Start-Process -FilePath $Python -ArgumentList @(
        "-c", '"import time; time.sleep(180)"', "-m", "backend.dev_server",
        "--port", [string]$Port, "--app-dir", ('"' + $Root + '"')
    ) -PassThru -WindowStyle Hidden
    $ProcessesToClean.Add($ownedDevBackend.Id)

    if ($Node) {
        $ownedFrontend = Start-Process -FilePath $Node -ArgumentList @(
            "-e", '"setInterval(() => {}, 1000)"', "--", ('"' + $ViteCli + '"'),
            "--host", "127.0.0.1", "--port", [string]$FrontendPort, "--strictPort"
        ) -PassThru -WindowStyle Hidden
        $ProcessesToClean.Add($ownedFrontend.Id)
        $ownedShimFrontend = Start-Process -FilePath $Node -ArgumentList @(
            "-e", '"setInterval(() => {}, 1000)"', "--", ('"' + $ShimViteCli + '"'),
            "--host", "127.0.0.1", "--port", [string]$FrontendPort, "--strictPort"
        ) -PassThru -WindowStyle Hidden
        $ProcessesToClean.Add($ownedShimFrontend.Id)
    }

    $listenerReady = $false
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) {
            $listenerReady = $true
            break
        }
        Start-Sleep -Milliseconds 100
    }
    if (-not $listenerReady) { throw "The unrelated test server did not bind its port." }

    foreach ($ownedId in @($ownedBackend.Id) + @($(if ($Node) { $ownedFrontend.Id }))) {
        if (-not (Get-CimInstance Win32_Process -Filter "ProcessId = $ownedId" -ErrorAction SilentlyContinue)) {
            throw "Owned-process fixture $ownedId exited before the stop check."
        }
    }

    $PowerShellCommand = Get-Command powershell.exe -ErrorAction SilentlyContinue
    if (-not $PowerShellCommand) { $PowerShellCommand = Get-Command pwsh.exe -ErrorAction Stop }
    $PowerShell = $PowerShellCommand.Source
    $stopProcess = Start-Process -FilePath $PowerShell -ArgumentList @(
        "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ('"' + (Join-Path $Root "scripts/windows/kill_app.ps1") + '"')
    ) -Wait -PassThru -NoNewWindow
    if ($stopProcess.ExitCode -ne 0) { throw "The ownership-scoped stop script returned an error." }

    Start-Sleep -Milliseconds 300
    if (-not (Get-Process -Id $unrelated.Id -ErrorAction SilentlyContinue)) {
        throw "The stop script terminated an unrelated process on the configured port."
    }
    if (Get-Process -Id $ownedBackend.Id -ErrorAction SilentlyContinue) {
        throw "The stop script did not terminate the owned backend fixture."
    }
    if (Get-Process -Id $ownedDevBackend.Id -ErrorAction SilentlyContinue) {
        throw "The stop script did not terminate the development supervisor fixture."
    }
    if ($Node -and (Get-Process -Id $ownedFrontend.Id -ErrorAction SilentlyContinue)) {
        throw "The stop script did not terminate the owned frontend fixture."
    }
    if ($Node -and (Get-Process -Id $ownedShimFrontend.Id -ErrorAction SilentlyContinue)) {
        throw "The stop script did not terminate the npm-shim frontend fixture."
    }

    Write-Host "PASS: owned launcher processes stopped; unrelated port owner survived."
}
finally {
    foreach ($processId in $ProcessesToClean) {
        Stop-Process -Id $processId -Force -ErrorAction SilentlyContinue
    }
    if ($null -eq $OldPort) { Remove-Item Env:PORT -ErrorAction SilentlyContinue } else { $env:PORT = $OldPort }
    if ($null -eq $OldFrontendPort) { Remove-Item Env:FRONTEND_PORT -ErrorAction SilentlyContinue } else { $env:FRONTEND_PORT = $OldFrontendPort }
}
