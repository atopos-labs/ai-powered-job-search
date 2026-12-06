# Run against a disposable checkout. The batch launcher installs both locked
# environments, builds the frontend, and starts the fictional workspace.
$ErrorActionPreference = 'Stop'
$previousPort = $env:PORT
$previousNoBrowser = $env:JOB_SEARCH_NO_BROWSER
$started = $false
Push-Location (Join-Path $PSScriptRoot '..\..')
try {
    $listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, 0)
    $listener.Start()
    try { $env:PORT = [string]$listener.LocalEndpoint.Port } finally { $listener.Stop() }
    $env:JOB_SEARCH_NO_BROWSER = '1'
    & cmd.exe /d /c 'call "Start Demo.bat" <nul'
    if ($LASTEXITCODE -ne 0) { throw 'Start Demo.bat failed.' }
    $started = $true

    $url = "http://127.0.0.1:$env:PORT"
    $page = Invoke-WebRequest "$url/" -UseBasicParsing
    $workspace = Invoke-RestMethod "$url/api/workspace"
    if ($page.StatusCode -ne 200 -or $page.Content -notmatch 'id="root"' -or $workspace.demo -ne $true) {
        throw 'Expected the built Job Search UI and an isolated demo workspace.'
    }
    & .\.venv\Scripts\python.exe -m scripts.package_extension
    if ($LASTEXITCODE -ne 0) { throw 'Companion packaging failed.' }
    $version = (Get-Content extension/manifest.json -Raw | ConvertFrom-Json).version
    $expected = Get-FileHash "dist/job-search-companion-$version.zip"
    $download = Join-Path (Resolve-Path demo-workspace/logs) 'companion-smoke.zip'
    Invoke-WebRequest "$url/api/extension/download" -Headers @{ Referer = "$url/" } -OutFile $download -UseBasicParsing
    if ((Get-FileHash $download).Hash -ne $expected.Hash) { throw 'The served ZIP differs from the packaged ZIP.' }
    Write-Host "Verified demo and Companion $version (SHA-256 $($expected.Hash))."
} finally {
    try {
        if ($started) {
            & powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$PSScriptRoot/kill_app.ps1"
            if ($LASTEXITCODE -ne 0) { throw 'Could not stop the demo launched by this check.' }
        }
    } finally {
        $env:PORT = $previousPort
        $env:JOB_SEARCH_NO_BROWSER = $previousNoBrowser
        Pop-Location
    }
}
