param([Parameter(Mandatory=$true)][string]$OperationsRoot, [switch]$CheckOnly)
$ErrorActionPreference = 'Stop'
$release = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$operations = (Resolve-Path $OperationsRoot).Path
Push-Location $operations
try {
    try {
        # Never overlay an independently changed forecasting implementation.
        & git diff --quiet '4739dcd50c88234eeea18fdba0636e01bd38804d' -- python/etl/run_batch.py python/etl/fetch_weather.py python/forecast
        if ($LASTEXITCODE -ne 0) { throw 'Operational base changed; inspect release compatibility.' }
        $extras = & git ls-files --others --exclude-standard -- python/forecast
        if ($LASTEXITCODE -ne 0 -or $extras) { throw 'Unverified local forecast modules.' }
        if ($env:COMPOSE_FILE) { throw 'Existing Compose override; refusing to replace it.' }
        $env:D1_RELEASE_ROOT = $release.Replace('\','/')
        $env:TGEMS_CALENDAR_ROOT = "$env:D1_RELEASE_ROOT/config/calendars"
        try {
            $cache = Join-Path (Split-Path $release -Parent) 'calendar-cache'
            $version = & py -3.14 -B (Join-Path $release 'scripts/sync_business_calendar.py') $cache
            if ($LASTEXITCODE -ne 0 -or $version -notmatch '^[0-9a-f]{64}$') {
                throw 'Calendar validation unavailable.'
            }
            $dir = Join-Path $cache $version
            if (!(Test-Path -LiteralPath $dir -PathType Container)) { throw 'Calendar cache unavailable.' }
            $env:TGEMS_CALENDAR_ROOT = $dir.Replace('\','/')
            Write-Host "[Calendar] $(Split-Path $dir -Leaf)"
        } catch {
            Write-Warning "Calendar sync unavailable; using pinned release calendar."
        }
        if (Test-Path -LiteralPath (Join-Path $operations 'data/raw/.d0-refit.disabled')) { $env:TGEMS_D0_REFIT = '0' }
        if (Test-Path -LiteralPath (Join-Path $operations 'data/raw/.sun1h.disabled')) { $env:TGEMS_SUN1H = '0' }
        if (Test-Path -LiteralPath (Join-Path $operations 'data/raw/.d0-winter.disabled')) { $env:TGEMS_D0_WINTER = '0' }
        if (Test-Path -LiteralPath (Join-Path $operations 'data/raw/.d0-w.disabled')) { $env:TGEMS_D0_W = '0' }
        if (Test-Path -LiteralPath (Join-Path $operations 'data/raw/.ny-e.disabled')) { $env:TGEMS_NY_E = 'off' }
        if (Test-Path -LiteralPath (Join-Path $operations 'data/raw/.ny-early.disabled')) { $env:TGEMS_NY_EARLY = 'off' }
        if (Test-Path -LiteralPath (Join-Path $operations 'data/raw/.ny-rebound.disabled')) { $env:TGEMS_NY_REBOUND = 'off' }
        if (Test-Path -LiteralPath (Join-Path $operations 'data/raw/.j10.disabled')) { $env:TGEMS_J10_MODE = 'off' }
        elseif (Test-Path -LiteralPath (Join-Path $operations 'data/raw/.j10.shadow')) { $env:TGEMS_J10_MODE = 'shadow' }
        if (Test-Path -LiteralPath (Join-Path $operations 'data/raw/.tracking-shadow.disabled')) { $env:TGEMS_TRACK_SHADOW = '0' }
        if (Test-Path -LiteralPath (Join-Path $operations 'data/raw/.hourly-level.disabled')) { $env:TGEMS_H1_LEVEL = '0' }
        if (Test-Path -LiteralPath (Join-Path $operations 'data/raw/.hourly-next.disabled')) { $env:TGEMS_H1_ISSUE = '0' }
        $files = (Join-Path $operations 'docker-compose.yml'),(Join-Path $release 'scripts/d1-local.compose.yml')
        if ($files | Where-Object { -not (Test-Path -LiteralPath $_ -PathType Leaf) }) { throw 'Missing Compose file.' }
        $env:COMPOSE_FILE = $files -join [IO.Path]::PathSeparator
        $env:TGEMS_INNOVATION = '0'
        $secret = Join-Path $env:LOCALAPPDATA 'TokyoGridEMS/receipt.dpapi'
        if ((Test-Path -LiteralPath $secret) -and !(Test-Path -LiteralPath (Join-Path $operations 'data/raw/.innovation.disabled'))) {
            try {
                $key = ConvertTo-SecureString (Get-Content -LiteralPath $secret -Raw)
                $revision = (Get-Content -LiteralPath (Join-Path $release 'REVISION') -Raw).Trim()
                if ($revision -notmatch '^[0-9a-f]{40}$') { throw 'Release identity missing' }
                $env:TGEMS_INNOVATION_SHA = $revision
                $env:TGEMS_INNOVATION_KEY = [System.Net.NetworkCredential]::new('', $key).Password
                $env:TGEMS_INNOVATION = '1'
            } catch {
                Write-Warning 'Research key or revision missing; skipping optional receipts.'
            }
        }
    } catch {
        if ($CheckOnly) { throw }
        Write-Warning "D-1 overlay not selected: $_. Running the unmodified ETL."
    }
    if ($CheckOnly) {
        if (-not $env:D1_RELEASE_ROOT) { throw 'Release unavailable.' }
        if ($env:TGEMS_INNOVATION -eq '1') {
            & docker compose run --rm --no-deps --no-TTY --entrypoint python etl -B -c "from python.forecast import innovation as i; assert i.recovery_check(); print('Independent receipt verified:',i.POLICY)"
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        }
        & docker compose run --rm --no-deps --no-TTY --entrypoint python etl -B -c "from python.forecast import business_calendar as c; print('calendar',c.LIB,c.load().version); assert c.LIB=='1.0.3'"
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        & docker compose run --rm --no-deps --no-TTY --entrypoint python etl -B -c "from datetime import date; import os,yaml,jpholiday; from python.forecast import d1_component as d, hourly_next as h; from python.etl import run_batch as b; from python.eval.luna_brief import dashboard; from scripts.hourly_delivery import finalized_comparison, LEVEL; from python.forecast.hourly_level import load_level, IDENTITY; assert LEVEL==h.LEVEL_ID==IDENTITY; print('H1 level:',load_level()['model'],os.getenv('TGEMS_H1_LEVEL')); c=d.with_trial(yaml.safe_load(open('config.yaml'))); print('ETL selector:',hasattr(b,'_select_tomorrow_point'),'Enabled targets:',[t for t in d.APPROVED_TARGETS if d.requested(c,date.fromisoformat(t))]); assert hasattr(b,'_select_tomorrow_point'); assert h.load_model().num_feature()==12; print('SD-H1-P50 verified:',h.IDENTITY,'switch:',h.switch(os.environ),'report:',dashboard.VERSION)"
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        & docker compose run --rm --no-deps --no-TTY --entrypoint python etl -B -c "import os,yaml; from python.forecast import d0_refit as d, d0_tracking as w; cfg=yaml.safe_load(open('config.yaml')); d.load(cfg); d.winter.load(cfg); w.load(); print('D0 verified:',d.EDITION,os.getenv('TGEMS_D0_REFIT'),d.winter.EDITION,os.getenv('TGEMS_D0_WINTER'),w.VERSION,os.getenv('TGEMS_D0_W'))"
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        & docker compose run --rm --no-deps --no-TTY --entrypoint python etl -B -c "import os,yaml; from python.forecast import d0_long as j, issue_audit as a, d0_newyear as n; j.winter.load(yaml.safe_load(open('config.yaml')),long_window=True); assert len(a.activity(a.START,[8]*47))==24; print('Long verified:',j.VERSION,os.getenv('TGEMS_J10_MODE')); n.load() if os.getenv('TGEMS_NY_E')==n.ENABLE else None; print('New Year D0:',n.VERSION,os.getenv('TGEMS_NY_E'))"
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        & docker compose run --rm --no-deps --no-TTY --entrypoint python etl -B -c "import os; from python.forecast import tracking_shadow as s; s.load(); print('Shadow verified:',s.VERSION,os.getenv('TGEMS_TRACK_SHADOW'))"
        exit $LASTEXITCODE
    }
    if ($env:D1_RELEASE_ROOT -and $env:COMPOSE_FILE -and (Test-Path 'data/raw/.d1-point/trial.json')) {
        $tomorrow=[TimeZoneInfo]::ConvertTimeBySystemTimeZoneId([DateTime]::UtcNow,'Tokyo Standard Time').Date.AddDays(1).ToString('yyyy-MM-dd')
        if ($tomorrow -in @('2026-11-30','2026-12-03','2026-12-05')) {
            try {
                $branch = & git ls-remote --exit-code --heads origin refs/heads/data
                if ($LASTEXITCODE -ne 0 -or $branch -notmatch '^([0-9a-f]{40})\s+refs/heads/data$') { throw 'Could not attest remote head.' }
                $headSha = $Matches[1]
                $kind = $headSha | git cat-file '--batch-check=%(objecttype)'
                if ($LASTEXITCODE -ne 0 -or $kind -ne 'commit') {
                    & git fetch --quiet --no-tags --no-write-fetch-head '--refmap=' origin $headSha
                    if ($LASTEXITCODE -ne 0) { throw 'Public data not fetched.' }
                }
                & py -3.14 -B (Join-Path $release 'scripts/prepare_d1_receipt.py') --repository $operations --ref $headSha --target $tomorrow
                if ($LASTEXITCODE -ne 0) { throw 'No new receipt.' }
            } catch { Write-Warning "D-1 proof unavailable: $_; no update without a verified prior origin." }
        }
    }
    & (Join-Path $release 'scripts/local_etl.ps1') -OperationsRoot $operations -Publish
    exit $LASTEXITCODE
} finally {
    Remove-Item Env:TGEMS_INNOVATION_KEY -ErrorAction SilentlyContinue
    Pop-Location
}
