# Tokyo Grid EMS Architecture

Verified against current repository revision: [`35e16c3582`](https://github.com/wonhongChang/tokyo-grid-ems/commit/35e16c35824503a907cd4f6e81068703c8241fe9) · 2026-12-12 JST

[English](#english) · [한국어](#한국어) · [日本語](#日本語) · [Editable HTML](tokyo-grid-ems-architecture.html) · [PNG, 3200 × 2240](../assets/tokyo-grid-ems-architecture.png)

![Forecasting and delivery from TEPCO and weather inputs, with independent review, research, shadow evaluation and monitoring](../assets/tokyo-grid-ems-architecture.png)

## English

- **Inputs and execution.** A Windows host restores the published state, runs the historical ETL in Docker and publishes the results. Scheduled GitHub Actions use `--status-only` to refresh provisional observations and forecasts for today and tomorrow. Both use Japan Standard Time and MW internally.
- **Two outputs.** The LightGBM Champion produces the daily curve, with corrections and calibrated prediction intervals. On eligible same-day runs, SD-H1-P50 averages the Champion’s next-hour value with a direct estimate based on completed hours. It records both the result and its comparator before the target hour. This separate forecast never updates the daily curve, its intervals or next-day state.
- **Delivery and recovery.** GitHub Actions builds the static site from code and a specific `data` revision. The Pages build adds H1 history and publication checks to `status.json`; restoring the data branch alone can look different. If enabled, Pages recovery can publish the latest eligible revision without repeating ETL. Python writes the v8 report, optionally using a verified evidence selection from GPT-6 Luna.
- **Evidence and monitoring.** The diagram separates uses, not access permissions. Snapshots and diagnostics may also be public. The build removes ETL binary state. Review and replay examine issue-time evidence; shadow forecasts stay isolated. A read-only public reader checks GitHub data and Pages. OpenTelemetry sends metrics to Prometheus and traces to Tempo for local Grafana dashboards. This does not enable instrumentation inside scheduled ETL.

## 한국어

- **입력과 실행.** Windows 호스트가 공개된 상태를 복원하고 Docker에서 과거 실적을 갱신한 뒤 결과를 게시합니다. GitHub Actions의 예약 실행은 `--status-only`로 당일 잠정 실측과 오늘·내일 예측을 갱신합니다. 내부 기준은 일본 표준시와 MW입니다.
- **두 가지 예측.** 일간 곡선은 운영 모델인 LightGBM Champion의 예측에 보정과 예측구간 조정을 적용한 결과입니다. 정규 당일 발행 조건을 만족하면 SD-H1-P50이 다음 한 시간의 Champion 예측과 완료된 시간의 실측으로 구한 별도 예측을 평균합니다. 대상 시간 전에 이 값과 당시 Champion 값을 함께 기록합니다. 일간 예측선과 구간, 다음 날의 예측 상태는 바뀌지 않습니다.
- **배포와 복구.** GitHub Actions가 코드와 특정 `data` 버전으로 정적 사이트를 빌드합니다. Pages용 `status.json`에는 H1 이력과 공개 확인 정보가 추가되므로 로컬에서 데이터만 복원한 화면과 다를 수 있습니다. 자동 복구를 켜면 배포 실패 시 ETL을 반복하지 않고 조건을 충족하는 최신 버전을 배포할 수 있습니다. v8 본문은 Python이 작성하며, GPT-6 Luna가 선택한 근거는 검증을 거쳐 선택적으로 사용합니다.
- **검증과 관측.** 그림의 화살표는 사용 목적을 구분하며 접근 권한을 뜻하지 않습니다. 발행 당시 스냅샷과 진단 자료도 공개될 수 있습니다. 빌드에서는 ETL용 바이너리 파일을 제외합니다. 리뷰와 리플레이는 발행 당시 자료를 확인하고, Shadow 예측은 운영과 분리합니다. 별도 읽기 전용 프로그램이 GitHub 데이터와 Pages를 확인합니다. OpenTelemetry를 통해 지표는 Prometheus에, 실행 추적 정보는 Tempo에 보내고 로컬 Grafana에서 봅니다. 예약 ETL의 내부 계측은 별개입니다.

## 日本語

- **入力と実行。** Windowsホストで公開済みの状態を復元し、Dockerで過去の実績を更新して結果を公開します。GitHub Actionsの定期実行では `--status-only` を使い、当日の暫定実績と今日・明日の予測を更新します。内部では日本標準時とMWを使用します。
- **2種類の予測。** 日別の予測線は、運用モデルであるLightGBM（Champion）の予測を補正し、予測区間を調整したものです。所定の条件を満たす当日の定期更新では、次の1時間のChampionの予測値と、集計済みの実績から直接推定した値を平均します。このSD-H1-P50の予測値と比較用のChampionの値を対象時間の開始前に記録します。日別の予測線や予測区間、翌日の予測に使う状態は変更しません。
- **配信と復旧。** GitHub Actionsがコードと特定の `data` リビジョンから静的サイトをビルドします。Pages向けの `status.json` にはH1の履歴と公開確認情報を追加するため、データだけを復元した画面とは異なる場合があります。自動復旧を有効にすると、配信の失敗時にETLを繰り返さず、条件を満たす最新版を配信できます。v8本文はPythonで作成し、必要に応じてGPT-6 Lunaが選んだ根拠を検証して使用します。
- **検証と監視。** 図の矢印は用途の違いを示し、アクセス権を表すものではありません。発行時点のスナップショットや診断データも公開される場合があります。ビルド時にはETL用のバイナリを除外します。レビューとリプレイでは発行時点の資料を使い、シャドー予測は運用から分離します。読み取り専用の処理でGitHubのデータとPagesを確認し、OpenTelemetry経由で指標をPrometheusへ、トレースをTempoへ送ります。表示にはローカルのGrafanaを使用します。定期ETLの内部計測は別の機能です。

## Repository Evidence

| Architecture capability | Implementation / configuration |
| --- | --- |
| TEPCO / weather ingestion | `python/etl/fetch_tepco.py`, `fetch_today.py`, `fetch_weather.py` |
| Normalization / quality / cache | `python/tepc_parser.py`, `python/etl/quality_gate.py`, `run_batch.py` |
| Feature preparation / forecast engine | `python/forecast/feature_builder.py`, `lgbm_model.py` |
| Calibration / intraday / intervals | `python/forecast/same_regime_calibration.py`, `adjustment.py`, `intraday_correction.py`, `interval_calibration.py`, `rolling_interval_calibration.py` |
| Next-hour issue and Pages history | `python/forecast/hourly_next.py`, `scripts/hourly_delivery.py`, `web/src/components/NextHour.tsx` |
| Anomaly / metrics / reports | `python/anomaly/detector.py`, `python/eval/forecast_accuracy.py`, `forecast_vintage_accuracy.py`, `daily_operation_report.py`, `ai_daily_report.py`, `luna_brief/dashboard.py` |
| Serving artifacts / retained evidence | `python/etl/run_batch.py`, `scripts/publish_data_branch.py` |
| Local orchestration | `scripts/register_local_etl_task.ps1`, `local_etl.ps1`, `docker-compose.yml` |
| Intraday / static delivery | `.github/workflows/intraday.yml`, `deploy.yml`, `etl.yml` |
| Pages recovery and artifact checks | `.github/workflows/pages-recovery.yml`, `scripts/pages_release.py`, `scripts/public_artifact_security.py` |
| Dashboard | `web/src/App.tsx`, `web/src/components/ForecastChart.tsx`, `web/src/components/OperationsBrief.tsx`, `web/vite.config.ts` |
| Review Bundle / read-only validation | `python/eval/review_bundle/`, `python/eval/operational_replay.py` |
| Research / isolated shadow | `python/eval/intraday_challenger/`, `docker/shadow.Dockerfile`, `docker-compose.yml` |
| Public observability | `python/observability/public.py`, `ops/observability/compose.yml`, `ops/observability/collector.yml`, [runbook](../../ops/observability/README.md) |

Paths are relative to repository root; abbreviated filenames in a row share the preceding directory.

## Export

The offline HTML uses CSS Grid for layout and inline SVG for connectors and icons. Export the 1600 × 1120 CSS-pixel poster at 2× from the repository root with Playwright and Chromium. All three READMEs use the same PNG. The dashboard screenshots are separate captures of the live site, not part of this export.

```javascript
const { chromium } = require('playwright');
const { pathToFileURL } = require('node:url');
const path = require('node:path');

(async () => {
  const browser = await chromium.launch({ headless: true });
  const page = await browser.newPage({
    viewport: { width: 1640, height: 1160 },
    deviceScaleFactor: 2,
  });
  await page.goto(pathToFileURL(path.resolve(
    'docs/architecture/tokyo-grid-ems-architecture.html'
  )).href);
  await page.waitForFunction(() => window.architectureReady === true);
  await page.locator('#poster').screenshot({
    path: 'docs/assets/tokyo-grid-ems-architecture.png',
  });
  await browser.close();
})();
```
