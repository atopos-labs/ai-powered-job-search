param(
    [string]$WorkspaceRoot = (Split-Path -Parent $PSScriptRoot),
    [string]$JobFile = 'data\jobs\active_jobs_2026-09-19.json'
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'python_maintenance.ps1')
Invoke-PipelineMaintenance 'validate_job_records' $WorkspaceRoot @('--job-file', $JobFile)
