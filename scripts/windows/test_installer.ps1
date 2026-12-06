param([Parameter(Mandatory)][string]$Installer)

$ErrorActionPreference = 'Stop'
$installerPath = (Resolve-Path -LiteralPath $Installer).Path
$uninstallKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\JobSearchWorkspace_is1'
$shortcutPath = Join-Path ([Environment]::GetFolderPath('Programs')) 'Job Search.lnk'
if ((Test-Path -LiteralPath $uninstallKey) -or (Test-Path -LiteralPath $shortcutPath)) {
    throw 'Run this smoke test in a Windows account without an existing Job Search installation.'
}
$scratch = Join-Path ([IO.Path]::GetTempPath()) ('job-search-installer-' + [Guid]::NewGuid())
$installDir = Join-Path $scratch 'Installed app'
$localData = Join-Path $scratch 'User data'
$uninstaller = Join-Path $installDir 'unins000.exe'
$originalPath = $env:PATH
$originalLocalAppData = $env:LOCALAPPDATA
$originalNoBrowser = $env:JOB_SEARCH_NO_BROWSER

function Wait-ForWorkspace($Process, $Url, $ExpectDemo) {
    $deadline = (Get-Date).AddSeconds(45)
    do {
        if ($Process.HasExited) { throw "The installed launcher exited while starting $Url." }
        try {
            $body = Invoke-RestMethod "$Url/api/workspace" -TimeoutSec 1
            if ($body.demo -eq $ExpectDemo -and $null -ne $body.setup_required) { return }
        } catch { }
        Start-Sleep -Milliseconds 250
    } while ((Get-Date) -lt $deadline)
    Get-ChildItem (Join-Path $localData 'Job Search') -Filter '*-startup.log' | Get-Content
    throw "The installed app did not start at $Url."
}

function Test-InstalledWorkspace($Launcher, [string]$Mode, [int]$Port, [bool]$ExpectDemo) {
    $url = "http://127.0.0.1:$Port"
    if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) {
        throw "Port $Port must be free to test the installed app."
    }
    $app = Start-Process -FilePath $Launcher -ArgumentList $Mode -WindowStyle Hidden -PassThru
    try {
        Wait-ForWorkspace $app $url $ExpectDemo
        $page = Invoke-WebRequest "$url/" -UseBasicParsing -TimeoutSec 5
        if ($page.Content -notmatch 'id="root"') { throw 'Expected the built Job Search interface.' }
        $zip = Join-Path $scratch 'companion.zip'
        Invoke-WebRequest "$url/api/extension/download" -Headers @{ Referer = "$url/" } -OutFile $zip -TimeoutSec 5
        if ((Get-Item -LiteralPath $zip).Length -le 0) { throw 'Companion download was empty.' }
    } finally {
        $app.Refresh()
        if (-not $app.HasExited -and (-not $app.CloseMainWindow() -or -not $app.WaitForExit(8000))) {
            $app.Kill()
            $app.WaitForExit()
        }
    }
    $deadline = (Get-Date).AddSeconds(5)
    while (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) {
        if ((Get-Date) -ge $deadline) { throw "The installed app left a process listening on port $Port." }
        Start-Sleep -Milliseconds 100
    }
}

New-Item -ItemType Directory -Path $scratch | Out-Null
try {
    $setup = Start-Process -FilePath $installerPath -ArgumentList @(
        '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', ('/DIR="' + $installDir + '"')
    ) -WindowStyle Hidden -Wait -PassThru
    if ($setup.ExitCode -ne 0) { throw "Installer exited with code $($setup.ExitCode)." }
    $launcher = Join-Path $installDir 'Job Search.exe'
    if (-not (Test-Path -LiteralPath $shortcutPath)) { throw 'Start menu shortcut missing.' }
    $shell = New-Object -ComObject WScript.Shell
    if ($shell.CreateShortcut($shortcutPath).TargetPath -ne $launcher) { throw 'Start menu shortcut points outside the installed app.' }

    $snapshot = Join-Path $installDir 'app/pipeline/defaults/sponsor_evidence/bulk/DE.json'
    if (Test-Path -LiteralPath $snapshot) { throw 'The German bulk register was installed.' }
    $env:PATH = "$env:WINDIR\System32;$env:WINDIR"
    $env:LOCALAPPDATA = $localData
    $env:JOB_SEARCH_NO_BROWSER = '1'
    Test-InstalledWorkspace $launcher '--demo' 8051 $true
    Test-InstalledWorkspace $launcher '--workspace' 8050 $false

    $profile = Join-Path $localData 'Job Search/workspace/config/candidate_profile.json'
    $demoProfile = Join-Path $localData 'Job Search/demo-workspace/config/candidate_profile.json'
    $userName = (Get-Content -LiteralPath $profile -Raw | ConvertFrom-Json).candidate.identity.full_name
    $demoName = (Get-Content -LiteralPath $demoProfile -Raw | ConvertFrom-Json).candidate.identity.full_name
    if ($userName -ne '' -or $demoName -notmatch 'fictional') { throw 'The demo and personal workspace were not isolated.' }

    Push-Location (Join-Path $installDir 'app')
    try {
        & (Join-Path $installDir 'runtime/python/python.exe') -c 'from pipeline.schemas.sponsor_evidence import _country_index; assert _country_index("DE")[0]'
        if ($LASTEXITCODE -ne 0) { throw 'German employer evidence failed to load without the bulk register.' }
    } finally { Pop-Location }

    $remove = Start-Process -FilePath $uninstaller -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART' -WindowStyle Hidden -Wait -PassThru
    if ($remove.ExitCode -ne 0 -or (Test-Path -LiteralPath $launcher) -or (Test-Path -LiteralPath $shortcutPath) -or -not (Test-Path -LiteralPath $profile)) {
        throw 'Uninstall did not remove program files and the shortcut while preserving workspace data.'
    }
    Write-Host 'Installed app passed both startup modes, data isolation, Companion download, and uninstall.'
} finally {
    $env:PATH = $originalPath
    $env:LOCALAPPDATA = $originalLocalAppData
    $env:JOB_SEARCH_NO_BROWSER = $originalNoBrowser
    if (Test-Path -LiteralPath $uninstaller) {
        Start-Process -FilePath $uninstaller -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART' -WindowStyle Hidden -Wait
    }
    # Remove only test data under the fresh directory this script created.
    $resolvedScratch = (Resolve-Path -LiteralPath $scratch).Path
    if ($resolvedScratch -eq [IO.Path]::GetFullPath($scratch)) {
        Remove-Item -LiteralPath $resolvedScratch -Recurse -Force
    }
}
