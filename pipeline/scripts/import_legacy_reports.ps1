param(
    [string]$WorkspaceRoot = (Split-Path -Parent $PSScriptRoot),
    [string]$OutputPath,
    [string]$SummaryPath
)

$ErrorActionPreference = 'Stop'
if ([string]::IsNullOrWhiteSpace($OutputPath)) {
    $OutputPath = Join-Path $WorkspaceRoot 'data\jobs\legacy_leads.json'
}
if ([string]::IsNullOrWhiteSpace($SummaryPath)) {
    $SummaryPath = Join-Path $WorkspaceRoot 'reports\_legacy\2026-09-19_inventory.md'
}

function Remove-MarkdownFormatting {
    param([string]$Value)
    return ($Value -replace '\*\*', '' -replace '`', '').Trim()
}

function Get-StableId {
    param([string]$Value)
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        $bytes = [System.Text.Encoding]::UTF8.GetBytes($Value)
        $hash = $sha.ComputeHash($bytes)
        return -join ($hash[0..7] | ForEach-Object { $_.ToString('x2') })
    }
    finally {
        $sha.Dispose()
    }
}

function Test-ExactRequisitionUrl {
    param([string]$Url)
    $patterns = @(
        'greenhouse\.io/.+/(jobs|job_app)/?[^\s]*[?&]gh_jid=\d+',
        'greenhouse\.io/.+/jobs/\d+',
        'jobs\.lever\.co/[^/]+/[0-9a-f-]{16,}',
        'jobs\.ashbyhq\.com/[^/]+/[0-9a-f-]{16,}',
        'amazon\.jobs/.*/jobs/\d+',
        'myworkdayjobs\.com/.+/job/.+/.+',
        '/jobs?/[A-Za-z_-]*\d{4,}',
        '[?&](job|jobId|job_id|gh_jid|req|requisitionId)=\w{4,}'
    )
    foreach ($pattern in $patterns) {
        if ($Url -match $pattern) { return $true }
    }
    return $false
}

$reportDefinitions = @(
    @{ Path = 'reports\canada\2026-09-17_jobs.md'; CountryCode = 'CA' },
    @{ Path = 'reports\uk\2026-09-17_jobs.md'; CountryCode = 'UK' },
    @{ Path = 'reports\australia\2026-09-17_jobs.md'; CountryCode = 'AU' }
)

$rows = @()
foreach ($definition in $reportDefinitions) {
    $absolutePath = Join-Path $WorkspaceRoot $definition.Path
    foreach ($line in Get-Content -LiteralPath $absolutePath) {
        if ($line -notmatch '^\|\s*\*\*(\d+)\*\*\s*\|') { continue }
        $cells = @($line.Trim('|').Split('|') | ForEach-Object { $_.Trim() })
        if ($cells.Count -lt 8) { continue }
        $roleMatch = [regex]::Match($cells[2], '\[(?<title>[^\]]+)\]\((?<url>https?://[^)]+)\)')
        if (-not $roleMatch.Success) { continue }
        $url = $roleMatch.Groups['url'].Value.TrimEnd('/')
        $rows += [PSCustomObject]@{
            SourceReport = $definition.Path
            CountryCode = $definition.CountryCode
            LegacyIndex = [int](Remove-MarkdownFormatting $cells[0])
            Company = Remove-MarkdownFormatting $cells[1]
            Title = $roleMatch.Groups['title'].Value.Trim()
            Url = $url
            Level = Remove-MarkdownFormatting $cells[3]
            LegacySponsorshipClaim = Remove-MarkdownFormatting $cells[4]
            BasePayClaim = Remove-MarkdownFormatting $cells[5]
            TotalCompClaim = Remove-MarkdownFormatting $cells[6]
            MatchClaim = Remove-MarkdownFormatting $cells[7]
            ExactUrl = Test-ExactRequisitionUrl $url
        }
    }
}

$records = @()
foreach ($group in ($rows | Group-Object Url)) {
    $first = $group.Group[0]
    $title = if ($group.Count -eq 1) { $first.Title } else { "$($first.Company) legacy role claims" }
    $records += [PSCustomObject]@{
        job_id = "legacy-$(Get-StableId $group.Name)"
        company = $first.Company
        legal_employer_name = $null
        requisition_id = $null
        title = $title
        country_code = $first.CountryCode
        location = $null
        exact_apply_url = $group.Name
        link_quality = if ($first.ExactUrl) { 'EXACT_REQUISITION' } else { 'GENERIC_CAREER_PAGE' }
        posting_status = 'UNVERIFIED'
        posted_at = $null
        last_checked_at = '2026-09-19T00:00:00+05:30'
        salary = $null
        sponsorship = [PSCustomObject]@{
            status = 'UNKNOWN'
            evidence = @()
        }
        hard_disqualifiers = @('LEGACY_UNVERIFIED')
        fit = [PSCustomObject]@{
            score = 0
            components = [PSCustomObject]@{}
        }
        application_eligible = $false
        source_report = ($group.Group.SourceReport | Sort-Object -Unique) -join '; '
        legacy_role_claims = @($group.Group | ForEach-Object {
            [PSCustomObject]@{
                title = $_.Title
                level = $_.Level
                sponsorship_claim = $_.LegacySponsorshipClaim
                base_pay_claim = $_.BasePayClaim
                total_comp_claim = $_.TotalCompClaim
                match_claim = $_.MatchClaim
                source_index = $_.LegacyIndex
            }
        })
    }
}

$outputDirectory = Split-Path -Parent $OutputPath
$summaryDirectory = Split-Path -Parent $SummaryPath
New-Item -ItemType Directory -Force -Path $outputDirectory | Out-Null
New-Item -ItemType Directory -Force -Path $summaryDirectory | Out-Null
$records | ConvertTo-Json -Depth 12 | Set-Content -LiteralPath $OutputPath -Encoding UTF8

$exactRows = @($rows | Where-Object ExactUrl).Count
$genericRows = $rows.Count - $exactRows
$duplicateRows = $rows.Count - $records.Count
$exactRecords = @($records | Where-Object { $_.link_quality -eq 'EXACT_REQUISITION' }).Count

$summary = @(
    '# Legacy Job Inventory Audit',
    '',
    '**Generated:** 2026-09-19  ',
    '**Operational status:** Not eligible for automatic application',
    '',
    '| Metric | Count |',
    '|---|---:|',
    "| Legacy table rows | $($rows.Count) |",
    "| Distinct URLs | $($records.Count) |",
    "| Duplicate URL rows | $duplicateRows |",
    "| Rows with exact-requisition-shaped URLs | $exactRows |",
    "| Rows using generic or ambiguous URLs | $genericRows |",
    "| Distinct exact-requisition-shaped URLs | $exactRecords |",
    '| Application-eligible records | 0 |',
    '',
    'All imported records are `LEGACY_UNVERIFIED` with sponsorship status `UNKNOWN`. URL shape alone does not prove that a requisition is live. Each role must be recrawled and verified before ranking or application.',
    '',
    'Canonical legacy data: `data/jobs/legacy_leads.json`'
)
$summary | Set-Content -LiteralPath $SummaryPath -Encoding UTF8

[PSCustomObject]@{
    Rows = $rows.Count
    DistinctUrls = $records.Count
    DuplicateRows = $duplicateRows
    ExactUrlRows = $exactRows
    GenericUrlRows = $genericRows
    ApplicationEligible = 0
    OutputPath = $OutputPath
    SummaryPath = $SummaryPath
} | Format-List
