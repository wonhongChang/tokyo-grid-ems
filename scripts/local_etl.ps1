param(
    [switch]$Publish,
    [switch]$Build,
    [switch]$SkipRestore,
    [switch]$SkipDeploy,
    [switch]$SkipIntradayDispatch,
    [switch]$SkipValidation,
    [switch]$ForceHistoricalEtl,
    [switch]$AllowOffSchedule,
    [string]$LogDir = "logs/local_etl",
    [string]$OperationsRoot
)

$ErrorActionPreference = "Stop"
$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$publisher = Join-Path $PSScriptRoot "publish_data_branch.py"
if ($OperationsRoot) { $RepoRoot = Resolve-Path $OperationsRoot }
$StartedAt = Get-Date
$requested = if ([IO.Path]::IsPathRooted($LogDir)) { $LogDir } else { Join-Path $RepoRoot $LogDir }
$LogRoot = [IO.Path]::GetFullPath($requested)
$privateLogs = [IO.Path]::GetFullPath((Join-Path $RepoRoot "logs"))
if ($LogRoot -ne $privateLogs -and -not $LogRoot.StartsWith($privateLogs + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
    throw "ETL transcripts must be stored under the private logs directory."
}
$LogPath = Join-Path $LogRoot ($StartedAt.ToString("yyyy-MM-dd_HH-mm-ss") + ".log")
# Refuse links/junctions that would redirect the transcript into a public tree.
for ($cursor = $LogPath; $cursor -ne $RepoRoot.Path; $cursor = [IO.Path]::GetDirectoryName($cursor)) {
    $entry = Get-Item -LiteralPath $cursor -Force -ErrorAction SilentlyContinue
    if ($entry -and ($entry.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw "ETL transcripts cannot use a linked path."
    }
}
New-Item -ItemType Directory -Force -Path $LogRoot | Out-Null

function Invoke-Native {
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [Parameter(ValueFromRemainingArguments = $true)][string[]]$Arguments
    )
    & $FilePath @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Command failed ($LASTEXITCODE): $FilePath $($Arguments -join ' ')"
    }
}

function Write-LocalEtlStatus {
    param(
        [Parameter(Mandatory = $true)][string]$Status,
        [Parameter(Mandatory = $true)][string]$Stage,
        [string]$Message = "",
        [bool]$Published = $false,
        [bool]$DeployTriggered = $false,
        [bool]$IntradayTriggered = $false,
        [bool]$HistoricalEtlSkipped = $false,
        [string]$HistoricalEtlDate = "",
        [string]$HistoricalEtlReason = "",
        [bool]$AiReportRecoveryAttempted = $false,
        [bool]$AiReportRecoverySucceeded = $false,
        [string]$AiReportDate = ""
    )

    $opsDir = Join-Path $RepoRoot "web/public/ops"
    New-Item -ItemType Directory -Force -Path $opsDir | Out-Null
    $payload = [ordered]@{
        lastRunAt = (Get-Date).ToString("yyyy-MM-ddTHH:mm:sszzz")
        startedAt = $StartedAt.ToString("yyyy-MM-ddTHH:mm:sszzz")
        status = $Status
        stage = $Stage
        message = $Message
        dataBranchPublished = $Published
        deployTriggered = $DeployTriggered
        intradayTriggered = $IntradayTriggered
        historicalEtlSkipped = $HistoricalEtlSkipped
        historicalEtlDate = $HistoricalEtlDate
        historicalEtlReason = $HistoricalEtlReason
        aiReportRecoveryAttempted = $AiReportRecoveryAttempted
        aiReportRecoverySucceeded = $AiReportRecoverySucceeded
        aiReportDate = $AiReportDate
    }
    $payload | ConvertTo-Json -Depth 4 | Set-Content -Path (Join-Path $opsDir "local_etl_status.json") -Encoding UTF8
}

function Get-JstToday {
    try {
        $timezone = [System.TimeZoneInfo]::FindSystemTimeZoneById("Tokyo Standard Time")
        return ([System.TimeZoneInfo]::ConvertTime((Get-Date), $timezone)).Date
    }
    catch {
        return (Get-Date).Date
    }
}

function Get-JstNow {
    try {
        $timezone = [System.TimeZoneInfo]::FindSystemTimeZoneById("Tokyo Standard Time")
        return [System.TimeZoneInfo]::ConvertTime((Get-Date), $timezone)
    }
    catch {
        return Get-Date
    }
}

function Test-LocalEtlScheduleWindow {
    $now = Get-JstNow
    $start = $now.Date.AddHours(7)
    $end = $now.Date.AddHours(10).AddMinutes(30)
    return ($now -ge $start -and $now -le $end)
}

function Get-ProjectOpenAiKeySource {
    $projectKeyName = "TOKYO_GRID_EMS_OPENAI_API_KEY"
    $standardKeyName = "OPENAI_API_KEY"
    $projectKey = [Environment]::GetEnvironmentVariable($projectKeyName, "Process")
    if (-not [string]::IsNullOrWhiteSpace($projectKey)) {
        return "process_env"
    }

    $envPath = Join-Path $RepoRoot ".env"
    if (Test-Path -LiteralPath $envPath) {
        foreach ($line in Get-Content -LiteralPath $envPath -Encoding UTF8) {
            $trimmed = $line.Trim()
            if ($trimmed.StartsWith("#") -or -not $trimmed.Contains("=")) {
                continue
            }

            $parts = $trimmed.Split("=", 2)
            if ($parts[0].Trim() -ne $projectKeyName) {
                continue
            }

            $value = $parts[1].Trim().Trim('"').Trim("'")
            if (-not [string]::IsNullOrWhiteSpace($value) -and $value -ne "your_openai_api_key_here") {
                return ".env"
            }
        }
    }

    $standardKey = [Environment]::GetEnvironmentVariable($standardKeyName, "Process")
    if (-not [string]::IsNullOrWhiteSpace($standardKey)) {
        return "standard_env_ignored"
    }

    return "missing"
}

function Test-HistoricalEtlNeeded {
    if ($ForceHistoricalEtl) {
        return [ordered]@{
            Needed = $true
            Yesterday = (Get-JstToday).AddDays(-1).ToString("yyyy-MM-dd")
            Reason = "manual_force"
        }
    }

    $yesterday = (Get-JstToday).AddDays(-1).ToString("yyyy-MM-dd")
    $publicDir = Join-Path $RepoRoot "web/public"
    $statePath = Join-Path $publicDir ".etl_state.json"
    $actualPath = Join-Path $publicDir "actual/$yesterday.json"

    if (-not (Test-Path -LiteralPath $statePath)) {
        return [ordered]@{ Needed = $true; Yesterday = $yesterday; Reason = "missing_etl_state" }
    }
    if (-not (Test-Path -LiteralPath $actualPath)) {
        return [ordered]@{ Needed = $true; Yesterday = $yesterday; Reason = "missing_yesterday_actual" }
    }

    try {
        $state = Get-Content -LiteralPath $statePath -Raw -Encoding UTF8 | ConvertFrom-Json
    }
    catch {
        return [ordered]@{ Needed = $true; Yesterday = $yesterday; Reason = "invalid_etl_state" }
    }

    $okDates = @($state.okDates)
    if ($okDates -notcontains $yesterday) {
        return [ordered]@{ Needed = $true; Yesterday = $yesterday; Reason = "yesterday_not_finalized" }
    }

    try {
        $actual = Get-Content -LiteralPath $actualPath -Raw -Encoding UTF8 | ConvertFrom-Json
    }
    catch {
        return [ordered]@{ Needed = $true; Yesterday = $yesterday; Reason = "invalid_yesterday_actual" }
    }

    $observedHours = [System.Collections.Generic.HashSet[int]]::new()
    foreach ($point in @($actual.series)) {
        if ($null -eq $point.actualMw) {
            continue
        }
        if ($point.actualSource -eq "tepco_forecast_fallback") {
            continue
        }

        $ts = [string]$point.ts
        if (-not $ts.StartsWith($yesterday) -or $ts.Length -lt 13) {
            continue
        }

        $hour = 0
        if ([int]::TryParse($ts.Substring(11, 2), [ref]$hour)) {
            [void]$observedHours.Add($hour)
        }
    }

    if ($observedHours.Count -ge 24) {
        return [ordered]@{
            Needed = $false
            Yesterday = $yesterday
            Reason = "yesterday_already_finalized"
        }
    }

    return [ordered]@{
        Needed = $true
        Yesterday = $yesterday
        Reason = "only_$($observedHours.Count)_observed_hours"
    }
}

function Test-CompleteBrief {
    param([string]$DateIso)
    foreach ($locale in @("ko","ja","en","")) {
        $path = Join-Path $RepoRoot "web/public/reports/ai/daily/$locale/$DateIso.json"
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { return $false }
        $report = Get-Content -LiteralPath $path -Raw -Encoding UTF8 | ConvertFrom-Json
        $lang = if ($locale) { $locale } else { "ko" }
        $view = $report.operationsBrief
        if ($report.date -ne $DateIso -or $view.date -ne $DateIso -or $view.version -ne 'tokyo-grid-ops/v8' -or
            $report.language -ne $lang -or $view.language -ne $lang -or -not $view.fingerprint -or
            $view.fingerprint -ne $report.inputSnapshot.fingerprint -or -not $view.nodes) { return $false }
    }
    return $true
}

function Test-AiReportRecoveryNeeded {
    param(
        [Parameter(Mandatory = $true)][string]$DateIso,
        [Parameter(Mandatory = $true)][string]$OpenAiKeySource
    )

    $v8 = $DateIso -ge '2026-11-26' -and $env:TOKYO_GRID_EMS_DISABLE_REPORT_V8 -ne '1'
    if (-not $v8 -and $OpenAiKeySource -notin @("process_env", ".env")) {
        return $false
    }

    $reportPath = Join-Path $RepoRoot "web/public/reports/ai/daily/$DateIso.json"
    if (-not (Test-Path -LiteralPath $reportPath)) {
        return $true
    }

    try {
        $report = Get-Content -LiteralPath $reportPath -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($report.operationsBrief) { return (-not (Test-CompleteBrief $DateIso)) }
        return ($OpenAiKeySource -in @("process_env", ".env") -and [string]$report.generator.provider -ne "openai")
    }
    catch {
        return $true
    }
}

function Invoke-AiReportRecovery {
    param(
        [Parameter(Mandatory = $true)][string]$DateIso
    )

    Write-Host "[AI-REPORT] Checking missing report for $DateIso"
    Push-Location (Resolve-Path (Join-Path $PSScriptRoot '..'))
    try {
    Invoke-Native -FilePath "py" -Arguments @(
        "-3.14",
        "-m",
        "python.eval.ai_daily_report",
        "--public-dir",
        (Join-Path $RepoRoot "web/public"),
        "--language",
        "ko",
        "--languages",
        "ko,en,ja",
        "--use-openai",
        "--openai-max-calls",
        "2"
    )
    } finally { Pop-Location }

    $reportPath = Join-Path $RepoRoot "web/public/reports/ai/daily/$DateIso.json"
    if (-not (Test-Path -LiteralPath $reportPath)) {
        return $false
    }

    try {
        $report = Get-Content -LiteralPath $reportPath -Raw -Encoding UTF8 | ConvertFrom-Json
        $provider = [string]$report.generator.provider
        $complete = if ($report.operationsBrief) { Test-CompleteBrief $DateIso } else { $provider -eq "openai" }
        if ($complete) {
            Write-Host "[AI-REPORT] Recovery succeeded for $DateIso"
            return $true
        }
        Write-Warning "[AI-REPORT] Recovery did not produce a complete report for $DateIso (provider=$provider)"
        return $false
    }
    catch {
        Write-Warning "[AI-REPORT] Recovery output could not be validated for $DateIso`: $($_.Exception.Message)"
        return $false
    }
}

function Invoke-IntradayDispatch {
    param(
        [bool]$Published = $false,
        [bool]$DeployTriggered = $false,
        [bool]$HistoricalEtlSkipped = $false,
        [string]$HistoricalEtlDate = "",
        [string]$HistoricalEtlReason = ""
    )

    if ($SkipDeploy -or $SkipIntradayDispatch) {
        return
    }

    Write-LocalEtlStatus `
        -Status "running" `
        -Stage "trigger_intraday" `
        -Message "Triggering Intraday Update workflow" `
        -Published $Published `
        -DeployTriggered $DeployTriggered `
        -HistoricalEtlSkipped $HistoricalEtlSkipped `
        -HistoricalEtlDate $HistoricalEtlDate `
        -HistoricalEtlReason $HistoricalEtlReason
    Invoke-Native -FilePath "py" -Arguments @("-3.14", "scripts/trigger_deploy_workflow.py", "--workflow", "intraday.yml")
}

Push-Location $RepoRoot
$baseReceipt = Join-Path $LogRoot ("restore-" + [guid]::NewGuid().ToString("N") + ".sha")
$writerLock = $null
try {
    if ($Publish -and $SkipRestore) { throw "Publication requires this run's restore; cannot publish with -SkipRestore." }
    $writerLock = [IO.File]::Open((Join-Path $privateLogs "local-etl.lock"),'OpenOrCreate','ReadWrite','None')
    Start-Transcript -Path $LogPath -Append | Out-Null
    Write-LocalEtlStatus -Status "running" -Stage "starting" -Message "Local ETL started"

    if (-not $AllowOffSchedule -and -not $ForceHistoricalEtl -and -not (Test-LocalEtlScheduleWindow)) {
        $jstNow = Get-JstNow
        $message = "Skipped off-schedule local ETL at $($jstNow.ToString("yyyy-MM-dd HH:mm:ss zzz")); pass -AllowOffSchedule for manual recovery runs"
        Write-Host "[SCHEDULE] $message"
        Write-LocalEtlStatus -Status "ok" -Stage "skipped_off_schedule" -Message $message
        return
    }

    $openAiKeySource = Get-ProjectOpenAiKeySource
    Write-Host "[OPENAI] TOKYO_GRID_EMS_OPENAI_API_KEY source: $openAiKeySource"
    if ($openAiKeySource -eq "standard_env_ignored") {
        Write-Host "[OPENAI] Ignoring process OPENAI_API_KEY; use TOKYO_GRID_EMS_OPENAI_API_KEY for report generation"
    }

    if (-not $SkipRestore) {
        Write-LocalEtlStatus -Status "running" -Stage "restore_data_branch" -Message "Restoring web/public from origin/data"
        $restoreArgs = @("-3.14", (Join-Path $PSScriptRoot "restore_public_from_data_branch.py"), "--operations-root", $RepoRoot.Path)
        if ($Publish) { $restoreArgs += @("--receipt", $baseReceipt) }
        Invoke-Native -FilePath "py" -Arguments $restoreArgs
        if ($Publish -and $env:TGEMS_INNOVATION -eq '1') {
            try {
                $restored = (Get-Content -LiteralPath $baseReceipt -Raw).Trim()
                if ($restored -notmatch '^[a-f0-9]{40}$') { throw 'Missing base' }
                $env:TGEMS_INNOVATION_BASE = & git show -s '--format=%H:%ct' $restored
                if ($LASTEXITCODE -ne 0) { throw 'Unverified base' }
            } catch {
                $env:TGEMS_INNOVATION_BASE = ''
                Write-Warning 'Optional research history unavailable.'
            }
        }
    }

    $historicalCheck = Test-HistoricalEtlNeeded
    if ($Publish -and -not $historicalCheck.Needed) {
        $aiReportRecoveryAttempted = $false
        $aiReportRecoverySucceeded = $false
        $published = $false
        $deployTriggered = $false
        $aiReportDate = $historicalCheck.Yesterday

        Write-LocalEtlStatus `
            -Status "running" `
            -Stage "historical_etl_skipped" `
            -Message "Yesterday is already finalized; skipping Docker ETL and dispatching intraday only" `
            -HistoricalEtlSkipped $true `
            -HistoricalEtlDate $historicalCheck.Yesterday `
            -HistoricalEtlReason $historicalCheck.Reason `
            -AiReportDate $aiReportDate

        if (Test-AiReportRecoveryNeeded -DateIso $aiReportDate -OpenAiKeySource $openAiKeySource) {
            $aiReportRecoveryAttempted = $true
            Write-LocalEtlStatus `
                -Status "running" `
                -Stage "retry_ai_report" `
                -Message "Checking missing or incomplete report; no forecast recalculation" `
                -HistoricalEtlSkipped $true `
                -HistoricalEtlDate $historicalCheck.Yesterday `
                -HistoricalEtlReason $historicalCheck.Reason `
                -AiReportRecoveryAttempted $true `
                -AiReportDate $aiReportDate

            try {
                $aiReportRecoverySucceeded = Invoke-AiReportRecovery -DateIso $aiReportDate
            }
            catch {
                Write-Warning "[AI-REPORT] Recovery command failed: $($_.Exception.Message)"
                $aiReportRecoverySucceeded = $false
            }

            if ($aiReportRecoverySucceeded) {
                if (-not $SkipValidation) {
                    Write-LocalEtlStatus `
                        -Status "running" `
                        -Stage "validate_ai_report_recovery" `
                        -Message "Validating recovered AI report before publish" `
                        -HistoricalEtlSkipped $true `
                        -HistoricalEtlDate $historicalCheck.Yesterday `
                        -HistoricalEtlReason $historicalCheck.Reason `
                        -AiReportRecoveryAttempted $true `
                        -AiReportRecoverySucceeded $true `
                        -AiReportDate $aiReportDate
                    Invoke-Native -FilePath "py" -Arguments @(
                        "-3.14",
                        "scripts/validate_public_before_publish.py"
                    )
                }

                Invoke-Native -FilePath "py" -Arguments @(
                    "-3.14",
                    $publisher, "--operations-root", $RepoRoot.Path, "--receipt", $baseReceipt
                )
                $published = $true

                if (-not $SkipDeploy) {
                    Invoke-Native -FilePath "py" -Arguments @(
                        "-3.14",
                        "scripts/trigger_deploy_workflow.py",
                        "--workflow",
                        "deploy.yml"
                    )
                    $deployTriggered = $true
                }
            }
        }

        $intradayTriggered = $false
        if (-not $SkipDeploy -and -not $SkipIntradayDispatch) {
            Invoke-IntradayDispatch `
                -Published $published `
                -DeployTriggered $deployTriggered `
                -HistoricalEtlSkipped $true `
                -HistoricalEtlDate $historicalCheck.Yesterday `
                -HistoricalEtlReason $historicalCheck.Reason
            $intradayTriggered = $true
        }
        $completedMessage = if ($intradayTriggered) {
            if ($aiReportRecoverySucceeded) {
                "Local ETL skipped because yesterday is finalized; recovered and published its AI report, then queued intraday refresh"
            }
            elseif ($aiReportRecoveryAttempted) {
                "Local ETL skipped because yesterday is finalized; AI report recovery was attempted, then intraday refresh was queued"
            }
            else {
                "Local ETL skipped because yesterday is already finalized; intraday dispatch queued current-day refresh"
            }
        }
        else {
            if ($aiReportRecoverySucceeded) {
                "Local ETL skipped because yesterday is finalized; recovered and published its AI report"
            }
            else {
                "Local ETL skipped because yesterday is already finalized; intraday dispatch was not requested"
            }
        }

        Write-LocalEtlStatus `
            -Status "ok" `
            -Stage "completed" `
            -Message $completedMessage `
            -Published $published `
            -DeployTriggered $deployTriggered `
            -IntradayTriggered $intradayTriggered `
            -HistoricalEtlSkipped $true `
            -HistoricalEtlDate $historicalCheck.Yesterday `
            -HistoricalEtlReason $historicalCheck.Reason `
            -AiReportRecoveryAttempted $aiReportRecoveryAttempted `
            -AiReportRecoverySucceeded $aiReportRecoverySucceeded `
            -AiReportDate $aiReportDate
        return
    }

    if ($Build) {
        Write-LocalEtlStatus -Status "running" -Stage "docker_build" -Message "Building Docker ETL image"
        Invoke-Native -FilePath "docker" -Arguments @("compose", "build", "etl")
    }

    # Use a one-shot container for Task Scheduler reliability. `docker compose up`
    # can leave the scheduler waiting even after the ETL container exits.
    $composeArgs = @("compose", "run", "--rm", "--no-TTY", "etl")
    Write-LocalEtlStatus -Status "running" -Stage "docker_etl" -Message "Running Docker ETL"
    Invoke-Native -FilePath "docker" -Arguments $composeArgs
    Write-LocalEtlStatus -Status "running" -Stage "docker_etl_finished" -Message "Docker ETL finished; preparing publish"

    $published = $false
    $deployTriggered = $false
    $intradayTriggered = $false
    if ($Publish) {
        if (-not $SkipValidation) {
            Write-LocalEtlStatus -Status "running" -Stage "validate_public" -Message "Validating web/public before publish"
            Invoke-Native -FilePath "py" -Arguments @("-3.14", "scripts/validate_public_before_publish.py")
        }

        # This status file is included in the data branch commit. If the publish
        # succeeds, this snapshot is accurate; if it fails, catch{} overwrites the
        # local copy with the failure details and no data-branch commit is made.
        Write-LocalEtlStatus -Status "ok" -Stage "ready_to_publish" -Message "Generated artifacts validated; publishing this snapshot to origin/data" -Published $true
        $publishArgs = @("-3.14", $publisher, "--operations-root", $RepoRoot.Path, "--receipt", $baseReceipt)
        if ($SkipValidation) {
            $publishArgs += "--skip-validation"
        }
        Invoke-Native -FilePath "py" -Arguments $publishArgs
        $published = $true

        if (-not $SkipDeploy) {
            Write-LocalEtlStatus -Status "running" -Stage "trigger_deploy" -Message "Triggering Deploy Only workflow" -Published $published
            Invoke-Native -FilePath "py" -Arguments @("-3.14", "scripts/trigger_deploy_workflow.py", "--workflow", "deploy.yml")
            $deployTriggered = $true

            if (-not $SkipIntradayDispatch) {
                Invoke-IntradayDispatch -Published $published -DeployTriggered $deployTriggered
                $intradayTriggered = $true
            }
        }
    }

    Write-LocalEtlStatus -Status "ok" -Stage "completed" -Message "Local ETL completed" -Published $published -DeployTriggered $deployTriggered -IntradayTriggered $intradayTriggered
}
catch {
    if ($writerLock) { Write-LocalEtlStatus -Status "failed" -Stage "failed" -Message "Local ETL failed; check the private scheduler log." }
    throw
}
finally {
    if ($writerLock) { $writerLock.Dispose() }
    if (Test-Path -LiteralPath $baseReceipt) { Remove-Item -LiteralPath $baseReceipt }
    try {
        Stop-Transcript | Out-Null
    }
    catch {
        # Transcript may not have started if PowerShell failed very early.
    }
    Pop-Location
}
