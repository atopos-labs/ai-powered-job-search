param([ValidateSet("dev", "stable", "demo")][string]$Mode)

# Job Search - PowerShell Launcher
$ErrorActionPreference = "Stop"

if (-not $Mode) { $Mode = if ($env:APP_MODE) { $env:APP_MODE } else { "stable" } }
if ($Mode -notin @("dev", "stable", "demo")) {
    Write-Host "[ERROR] APP_MODE must be 'dev', 'stable', or 'demo'." -ForegroundColor Red
    exit 1
}
if ($Mode -eq "dev" -and -not $env:WATCHFILES_FORCE_POLLING) { $env:WATCHFILES_FORCE_POLLING = "true" }

$Port = if ($env:PORT) { $env:PORT } elseif ($Mode -eq "demo") { "8051" } else { "8050" }
$env:PORT = [string]$Port
$FrontendPort = if ($env:FRONTEND_PORT) { $env:FRONTEND_PORT } else { "5173" }
$UiPort = if ($Mode -eq "dev") { $FrontendPort } else { $Port }

Write-Host "=======================================================" -ForegroundColor Cyan
Write-Host "    * JOB SEARCH - DESKTOP APP" -ForegroundColor White
Write-Host "       Antigravity + Codex Engine (Local First)" -ForegroundColor Magenta
Write-Host "=======================================================" -ForegroundColor Cyan
Write-Host ""

$ScriptDir = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot "..\..")).Path
Set-Location $ScriptDir

# Do not silently take over ports owned by other apps.
$PortsToCheck = if ($Mode -eq "dev") { @([int]$Port, [int]$FrontendPort) } else { @([int]$Port) }
foreach ($CheckPort in $PortsToCheck) {
    $ExistingListener = Get-NetTCPConnection -LocalPort $CheckPort -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($ExistingListener) {
        $PortOwner = Get-Process -Id $ExistingListener.OwningProcess -ErrorAction SilentlyContinue
        $OwnerName = if ($PortOwner) { $PortOwner.ProcessName } else { "unknown process" }
        Write-Host "[ERROR] Port $CheckPort is already in use by $OwnerName (PID $($ExistingListener.OwningProcess))." -ForegroundColor Red
        Write-Host "Run .\Stop.bat first, or choose free PORT and FRONTEND_PORT values." -ForegroundColor Yellow
        exit 1
    }
}

# 1. Verify the bootstrap Python runtime
try {
    $pythonVersion = python --version 2>&1
    Write-Host "[1/3] Python detected: $pythonVersion" -ForegroundColor Green
} catch {
    Write-Host "[ERROR] Python is not found in PATH! Please install Python 3.11 through 3.14." -ForegroundColor Red
    exit 1
}
python -c "import sys; raise SystemExit(0 if (3, 11) <= sys.version_info[:2] < (3, 15) else 1)"
if ($LASTEXITCODE -ne 0) {
    Write-Host "[ERROR] Job Search requires Python 3.11 through 3.14. Install one and retry." -ForegroundColor Red
    exit 1
}

$NodeCommand = Get-Command node -ErrorAction SilentlyContinue
if (-not $NodeCommand) {
    Write-Host "[ERROR] Node.js is not found in PATH. Install Node.js 20.19+ or 22.12+." -ForegroundColor Red
    exit 1
}
$NpmCommand = Get-Command npm.cmd -ErrorAction SilentlyContinue
if (-not $NpmCommand) {
    Write-Host "[ERROR] npm is not found in PATH. Reinstall Node.js with npm included." -ForegroundColor Red
    exit 1
}
& $NodeCommand.Source -e "const [major,minor]=process.versions.node.split('.').map(Number);process.exit((major===20&&minor>=19)||(major>=22&&(major!==22||minor>=12))?0:1)"
if ($LASTEXITCODE -ne 0) {
    Write-Host "[ERROR] Job Search requires Node.js 20.19+ or 22.12+. Update Node.js and retry." -ForegroundColor Red
    exit 1
}
$NpmVersionText = & $NpmCommand.Source --version
if ($LASTEXITCODE -ne 0 -or [version]$NpmVersionText -lt [version]'10.0.0') {
    Write-Host "[ERROR] Job Search requires npm 10 or later. Update npm and retry." -ForegroundColor Red
    exit 1
}

# 2. Create or reuse the project environment, then install its exact lock.
$VenvPython = Join-Path $ScriptDir ".venv\Scripts\python.exe"
if (-not (Test-Path $VenvPython)) {
    Write-Host "Creating project Python environment..." -ForegroundColor Yellow
    python -m venv (Join-Path $ScriptDir ".venv")
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $VenvPython)) {
        Write-Host "[ERROR] Could not create .venv. No servers were started." -ForegroundColor Red
        exit 1
    }
}
& $VenvPython -c "import sys; raise SystemExit(0 if (3, 11) <= sys.version_info[:2] < (3, 15) else 1)"
if ($LASTEXITCODE -ne 0) {
    Write-Host "[ERROR] The project .venv uses an unsupported Python version. Delete .venv and relaunch with Python 3.11 through 3.14 installed." -ForegroundColor Red
    exit 1
}
Write-Host "[2/3] Installing pinned Python backend dependencies..." -ForegroundColor Cyan
$LockPath = Join-Path $ScriptDir "backend\requirements.lock.txt"
& $VenvPython -m pip install --disable-pip-version-check -r $LockPath
if ($LASTEXITCODE -ne 0) {
    Write-Host "[ERROR] Pinned backend dependency installation failed. No servers were started." -ForegroundColor Red
    exit 1
}
& $VenvPython -c "import fastapi, uvicorn, pydantic, websockets; from fastapi.sse import EventSourceResponse" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "[ERROR] Locked backend dependencies are unavailable after installation. No servers were started." -ForegroundColor Red
    exit 1
}

$FrontendLock = Join-Path $ScriptDir "frontend\package-lock.json"
$FrontendLockStamp = Join-Path $ScriptDir "frontend\node_modules\.job-search-lock.sha256"
$FrontendLockHash = & $VenvPython -c "import hashlib, pathlib, sys; print(hashlib.sha256(pathlib.Path(sys.argv[1]).read_bytes()).hexdigest())" $FrontendLock
if ($LASTEXITCODE -ne 0) { throw "Could not read the frontend dependency lock." }
$InstalledHash = Get-Content -LiteralPath $FrontendLockStamp -ErrorAction SilentlyContinue
if ($InstalledHash -ne $FrontendLockHash -or -not (Test-Path (Join-Path $ScriptDir "frontend\node_modules\vite\package.json"))) {
    Write-Host "Installing locked frontend dependencies..." -ForegroundColor Yellow
    & $NpmCommand.Source --prefix frontend ci
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[ERROR] Frontend dependencies could not be installed." -ForegroundColor Red
        exit 1
    }
    Set-Content -LiteralPath $FrontendLockStamp -Value $FrontendLockHash -Encoding ASCII
}
if (-not (Test-Path (Join-Path $ScriptDir "frontend\node_modules\vite\package.json"))) {
    Write-Host "[ERROR] Vite is still unavailable after dependency installation. No servers were started." -ForegroundColor Red
    exit 1
}

# Initialize the selected workspace before starting its server.
if ($Mode -eq "demo") {
    $env:JOB_SEARCH_DEMO = "1"
    $env:JOB_SEARCH_DATA_ROOT = Join-Path $ScriptDir "demo-workspace"
    & $VenvPython -m scripts.launcher --demo --init
} else {
    Remove-Item Env:JOB_SEARCH_DEMO -ErrorAction SilentlyContinue
    & $VenvPython -m scripts.launcher --init
}
if ($LASTEXITCODE -ne 0) {
    Write-Host "[ERROR] Workspace initialization failed. No servers were started." -ForegroundColor Red
    exit 1
}

# 3. Start both services with local logs, then wait for HTTP readiness.
$FrontendProcess = $null
$BackendProcess = $null
if ($Mode -ne "dev") {
    Write-Host "[3/3] Building the production frontend..." -ForegroundColor Yellow
    & $NpmCommand.Source --prefix frontend run build
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[ERROR] Frontend build failed. No server was started." -ForegroundColor Red
        exit 1
    }
} else {
    Write-Host "[3/3] Starting frontend hot reload on http://localhost:$UiPort..." -ForegroundColor Yellow
}
$DataRoot = if ($env:JOB_SEARCH_DATA_ROOT) { $env:JOB_SEARCH_DATA_ROOT } else { Join-Path $ScriptDir "workspace" }
$LogDirectory = Join-Path $DataRoot "logs"
New-Item -ItemType Directory -Path $LogDirectory -Force | Out-Null
$FrontendLog = Join-Path $LogDirectory "frontend.log"
$FrontendErrorLog = Join-Path $LogDirectory "frontend-error.log"
$BackendLog = Join-Path $LogDirectory "backend.log"
$BackendErrorLog = Join-Path $LogDirectory "backend-error.log"
if ($Mode -eq "dev") {
    $env:JOB_SEARCH_DEV_UI_ORIGIN = "http://localhost:$FrontendPort"
    $ViteCli = Join-Path $ScriptDir "frontend\node_modules\vite\bin\vite.js"
    $ViteArgs = @(('"' + $ViteCli + '"'), "--host", "127.0.0.1", "--port", [string]$FrontendPort, "--strictPort")
    try {
        $FrontendProcess = Start-Process -FilePath $NodeCommand.Source -ArgumentList $ViteArgs -WorkingDirectory (Join-Path $ScriptDir "frontend") -WindowStyle Hidden -PassThru -RedirectStandardOutput $FrontendLog -RedirectStandardError $FrontendErrorLog
    } catch {
        Write-Host "[ERROR] Frontend process could not start: $($_.Exception.Message)" -ForegroundColor Red
        exit 1
    }
}

$BackendWatchDir = Join-Path $ScriptDir "backend"
$PipelineWatchDir = Join-Path $ScriptDir "pipeline\scripts"
$BackendArgs = @("-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", [string]$Port, "--app-dir", ('"' + $ScriptDir + '"'))
if ($Mode -eq "dev") {
    $BackendArgs = @("-m", "backend.dev_server", "--host", "127.0.0.1", "--port", [string]$Port, "--app-dir", ('"' + $ScriptDir + '"'), "--reload-dir", ('"' + $BackendWatchDir + '"'), "--reload-dir", ('"' + $PipelineWatchDir + '"'))
}
try {
    $BackendProcess = Start-Process -FilePath $VenvPython -ArgumentList $BackendArgs -WorkingDirectory $ScriptDir -WindowStyle Hidden -PassThru -RedirectStandardOutput $BackendLog -RedirectStandardError $BackendErrorLog
} catch {
    Write-Host "[ERROR] Backend process could not start: $($_.Exception.Message)" -ForegroundColor Red
    if ($FrontendProcess) { & taskkill.exe /F /T /PID $FrontendProcess.Id 2>$null | Out-Null }
    exit 1
}
Write-Host "[3/3] Waiting for Job Search services..." -ForegroundColor Yellow
$Ready = $false
$ReadinessClock = [System.Diagnostics.Stopwatch]::StartNew()
while ($ReadinessClock.Elapsed.TotalSeconds -lt 45) {
    try {
        Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:$Port/api/health" -TimeoutSec 1 | Out-Null
        Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:$UiPort/" -TimeoutSec 1 | Out-Null
        $Ready = $true
        break
    } catch {
        if ($BackendProcess.HasExited -or ($FrontendProcess -and $FrontendProcess.HasExited)) { break }
        Start-Sleep -Milliseconds 400
    }
}

if (-not $Ready) {
    Write-Host "[ERROR] Job Search did not become ready. Recent startup output:" -ForegroundColor Red
    Get-Content -Tail 30 $BackendLog, $BackendErrorLog, $FrontendLog, $FrontendErrorLog -ErrorAction SilentlyContinue
    foreach ($ProcessId in @($BackendProcess.Id, $(if ($FrontendProcess) { $FrontendProcess.Id }))) {
        if (-not $ProcessId) { continue }
        & taskkill.exe /F /T /PID $ProcessId 2>$null | Out-Null
    }
    exit 1
}

Write-Host "[OK] Job Search services are ready." -ForegroundColor Green
Write-Host "Mode: $Mode" -ForegroundColor Gray
Write-Host "UI:  http://localhost:$UiPort" -ForegroundColor Yellow
Write-Host "API: http://localhost:$Port" -ForegroundColor Yellow
$StopLauncher = if ($Mode -eq "demo") { "Stop.bat" } else { "Stop.bat" }
Write-Host "Run .\$StopLauncher to stop this app." -ForegroundColor Gray
if ($env:JOB_SEARCH_NO_BROWSER -ne "1") { Start-Process "http://localhost:$UiPort" }
