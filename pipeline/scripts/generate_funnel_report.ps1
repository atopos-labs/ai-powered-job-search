param(
    [string]$WorkspaceRoot = (Split-Path -Parent $PSScriptRoot),
    [string]$OutputPath
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'python_maintenance.ps1')
$reportArguments = @()
if (-not [string]::IsNullOrWhiteSpace($OutputPath)) {
    $resolvedOutput = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputPath)
    $reportArguments = @('--output-path', $resolvedOutput)
}
Invoke-PipelineMaintenance 'generate_funnel_report' $WorkspaceRoot $reportArguments
