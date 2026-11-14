function Invoke-PipelineMaintenance {
    param([string]$Module, [string]$WorkspaceRoot, [string[]]$CommandArguments = @())

    $resolvedWorkspace = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($WorkspaceRoot)
    $repositoryRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
    Push-Location -LiteralPath $repositoryRoot
    try {
        $PSNativeCommandUseErrorActionPreference = $false
        & python -m "pipeline.scripts.$Module" --workspace-root $resolvedWorkspace @CommandArguments
        if ($LASTEXITCODE -ne 0) { throw "Python maintenance command failed with exit code $LASTEXITCODE." }
    } finally {
        Pop-Location
    }
}
