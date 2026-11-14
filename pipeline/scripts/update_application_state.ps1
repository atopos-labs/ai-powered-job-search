param(
    [Parameter(Mandatory = $true)][string]$JobId,
    [Parameter(Mandatory = $true)][ValidateSet('DRAFTED', 'APPROVED', 'SUBMITTED', 'SUBMISSION_UNCONFIRMED', 'MANUAL_ACTION_REQUIRED', 'RECRUITER_RESPONSE', 'TECHNICAL_SCREEN', 'ONSITE', 'OFFER', 'REJECTED', 'WITHDRAWN', 'CLOSED')][string]$Status,
    [string]$WorkspaceRoot = (Split-Path -Parent $PSScriptRoot),
    [string]$ResumeVariant,
    [string]$ContactRoute,
    [string]$NextAction,
    [string]$RejectionReason,
    [string]$Note
)

$ErrorActionPreference = 'Stop'

function Get-JobRecord {
    param([string]$TargetJobId, [string]$Root)
    $registryPath = Join-Path $Root 'data\registry\jobs.json'
    if (Test-Path -LiteralPath $registryPath) {
        $registry = Get-Content -Raw -LiteralPath $registryPath | ConvertFrom-Json
        $found = @($registry.records.PSObject.Properties | ForEach-Object { $_.Value } | Where-Object { $_.job_id -eq $TargetJobId })
        if ($found.Count -gt 0) { return $found[0] }
    }
    $files = Get-ChildItem -LiteralPath (Join-Path $Root 'data\jobs') -Filter '*.json'
    foreach ($file in $files) {
        $found = @(Get-Content -Raw -LiteralPath $file.FullName | ConvertFrom-Json | Where-Object { $_.job_id -eq $TargetJobId })
        if ($found.Count -gt 0) { return $found[0] }
    }
    return $null
}

function Has-Status {
    param($Application, [string]$Expected)
    return @($Application.status_history | Where-Object { $_.status -eq $Expected }).Count -gt 0
}

$statePath = Join-Path $WorkspaceRoot 'state\application_checkpoints.json'
$state = Get-Content -Raw -LiteralPath $statePath | ConvertFrom-Json
$job = Get-JobRecord $JobId $WorkspaceRoot
if ($null -eq $job) { throw "No canonical job record found for $JobId." }

$existingProperty = $state.applications.PSObject.Properties[$JobId]
$existing = if ($null -eq $existingProperty) { $null } else { $existingProperty.Value }
if ($Status -eq 'DRAFTED' -and -not [bool]$job.application_eligible) { throw "Cannot draft ${JobId}: the current canonical record is not application-eligible." }
if ($Status -eq 'APPROVED' -and ($null -eq $existing -or -not (Has-Status $existing 'DRAFTED'))) { throw "Cannot approve ${JobId} before a DRAFTED checkpoint." }
if ($Status -eq 'SUBMITTED' -and ($null -eq $existing -or -not (Has-Status $existing 'APPROVED'))) { throw "Cannot mark ${JobId} SUBMITTED before an APPROVED checkpoint." }
if ($Status -in @('RECRUITER_RESPONSE', 'TECHNICAL_SCREEN', 'ONSITE', 'OFFER', 'REJECTED', 'WITHDRAWN', 'CLOSED') -and $null -eq $existing) { throw "Cannot record $Status for ${JobId} before creating an application checkpoint." }
if ($Status -eq 'REJECTED' -and [string]::IsNullOrWhiteSpace($RejectionReason)) { throw 'REJECTED requires -RejectionReason.' }

$now = [DateTimeOffset]::UtcNow.ToString('o')
if ($null -eq $existing) {
    $existing = [PSCustomObject]@{
        job_id = $job.job_id
        company = $job.company
        title = $job.title
        country_code = $job.country_code
        level = $job.level
        channel = $job.channel
        sponsorship_status = $job.sponsorship.status
        resume_variant = $null
        contact_route = $null
        next_action = $null
        rejection_reason = $null
        notes = @()
        status = $Status
        status_history = @()
        updated_at = $now
    }
    $state.applications | Add-Member -NotePropertyName $JobId -NotePropertyValue $existing
}

foreach ($prop in @('resume_variant', 'contact_route', 'next_action', 'rejection_reason', 'notes', 'status', 'status_history', 'updated_at')) {
    if (-not $existing.PSObject.Properties[$prop]) {
        $existing | Add-Member -NotePropertyName $prop -NotePropertyValue $null -Force
    }
}

if (-not [string]::IsNullOrWhiteSpace($ResumeVariant)) { $existing.resume_variant = $ResumeVariant }
if (-not [string]::IsNullOrWhiteSpace($ContactRoute)) { $existing.contact_route = $ContactRoute }
if (-not [string]::IsNullOrWhiteSpace($NextAction)) { $existing.next_action = $NextAction }
if (-not [string]::IsNullOrWhiteSpace($RejectionReason)) { $existing.rejection_reason = $RejectionReason }
if (-not [string]::IsNullOrWhiteSpace($Note)) { $existing.notes = @($existing.notes) + [PSCustomObject]@{ at = $now; text = $Note } }
$existing.status = $Status
$existing.updated_at = $now
$existing.status_history = @($existing.status_history) + [PSCustomObject]@{ status = $Status; at = $now; note = $Note }
if ([string]::IsNullOrWhiteSpace($existing.next_action)) {
    $existing.next_action = if ($Status -eq 'DRAFTED' -and $job.sponsorship.status -eq 'EMPLOYER_CAPABLE') { 'Confirm role-level sponsorship before spending significant tailoring time.' } elseif ($Status -eq 'DRAFTED') { 'Review the draft and unresolved application questions.' } else { 'Update this field with the next concrete action.' }
}

$state.version = '2.1.0'
$allApplications = @($state.applications.PSObject.Properties | ForEach-Object { $_.Value })
$metricMap = @{
    drafted = 'DRAFTED'; approved = 'APPROVED'; submitted = 'SUBMITTED'; recruiter_responses = 'RECRUITER_RESPONSE';
    technical_screens = 'TECHNICAL_SCREEN'; onsites = 'ONSITE'; offers = 'OFFER'; rejected = 'REJECTED'; withdrawn = 'WITHDRAWN'
}
$metrics = [ordered]@{}
foreach ($metric in $metricMap.Keys) { $metrics[$metric] = @($allApplications | Where-Object { Has-Status $_ $metricMap[$metric] }).Count }
$state.funnel_metrics = [PSCustomObject]$metrics

$state | ConvertTo-Json -Depth 20 | Set-Content -LiteralPath $statePath -Encoding UTF8
& (Join-Path $PSScriptRoot 'generate_funnel_report.ps1') -WorkspaceRoot $WorkspaceRoot | Write-Output
Write-Output "Recorded $Status for $JobId"
