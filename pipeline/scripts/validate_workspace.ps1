param(
    [string]$WorkspaceRoot = (Split-Path -Parent $PSScriptRoot)
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'python_maintenance.ps1')
Invoke-PipelineMaintenance 'validate_workspace' $WorkspaceRoot
