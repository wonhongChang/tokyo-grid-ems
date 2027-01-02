# Tokyo Grid EMS

도쿄전력 파워그리드(TEPCO)의 공개 데이터와 기상 자료를 바탕으로 **도쿄전력 관할 지역의 시간별 전력 수요**를 예측합니다. 실측이 들어오면 언제, 얼마나 예측이 빗나갔는지 확인할 수 있습니다.

[대시보드 열기](https://wonhongchang.github.io/tokyo-grid-ems/) · [English](README.md) · [日本語](README_ja.md)

EMS는 **Energy Management System**(에너지 관리 시스템)의 약자입니다. 이 프로젝트는 수요 예측과 모니터링에 초점을 두며 발전 설비나 전력망을 제어하지 않습니다.

## 수요 예측 읽기

**오늘** 탭에서 파란 선은 현재 운영 모델(Champion)의 예측, 연한 파란 띠는 이 모델의 95% 예측구간, 주황 선은 지금까지 관측된 수요입니다. TEPCO 예측이 제공되는 날에는 **TEPCO 예측** 버튼으로 비교선을 켤 수 있습니다.

![오늘의 실측 수요와 예측선, 예측구간 및 다음 한 시간 예측의 발행 이력](docs/assets/forecast-dashboard-ko.png)

*2026년 12월 12일(JST), SD-H1-P50을 사용하던 당시의 화면입니다. 14:00부터 15:00까지의 평균 수요 예측을 13:29에 발행했고, 13:33에 공개를 확인했습니다. 차트는 만 kW, 발행 이력은 MW 단위입니다(1만 kW = 10 MW).*

**당일 예측**(D0)에는 2026년 12월 22일부터 2027년 2월 28일까지(JST) [J10+W](docs/ko/model-operations-spec.md)를 조건부로 적용합니다. J10은 10년간의 데이터로 학습한 겨울철 LightGBM 모델입니다. 기존 T+W도 함께 계산하며, 12월 28일부터 1월 8일까지는 T+W가 기준입니다. 2027년 1월 2일 08~19시와 3일 05~11시·14~18시 시작 구간에 한해, 최근 실측에 근거해 아직 시작되지 않은 시간의 예측만 [제한적으로 조정합니다](docs/ko/model-operations-spec.md). 같은 예측에 두 보정을 겹쳐 적용하지 않습니다. 내일 예측(D-1)은 기존 모델을 유지합니다.

W는 최근 세 시간의 실측 수요를 바탕으로 앞으로 몇 시간의 예측을 갱신합니다. 실측이 오기 전 한파를 미리 알아내는 기능은 아닙니다. 5분 실측을 당일 예측선 전체에 반영하는 T+W+S는 공개선과 분리해 검증합니다.

**과거 자료로 재현한 결과이며 실제 운영 성적은 아닙니다.** 운영 환경의 입력 지연을 반영해 27일간 동일한 예측 6,090건을 비교했습니다. 평균 절대오차는 T+W 930.18 MW에서 J10+W 820.57 MW로 줄었지만, 예측을 수정해 오히려 커진 오차의 합은 4.33% 늘었습니다. [겨울철 적용 및 복구 절차](docs/operations/winter-release.md).

**다음 한 시간 예측**(H1)은 일간 예측선과 별도로 표시합니다. 정규 당일 갱신에서 조건을 충족하면 SD-Pulse-L/1이 TEPCO의 최근 5분 단위 실측을 활용해 다음 정각부터 한 시간 동안의 평균 수요를 예측합니다. 입력이나 예측값이 검증을 통과하지 못하면 기존 SD-H1-P50을 사용합니다. 대상 시간 전에 공개가 확인된 마지막 H1 예측을 같은 시점의 기존 모델 및 **Champion 예측**과 동일한 실측으로 비교합니다.

## 하루 예측 돌아보기

**수요가 얼마나 줄어들지 거의 맞혔는데, 왜 정오 예측은 1,880 MW나 높았을까요?**

12월 22일 오전 11시부터 정오까지 실제 수요는 3,100 MW, Champion의 공개 예측선은 3,077.3 MW 내려갔습니다. 하락폭 차이는 22.7 MW에 불과했습니다. **이미 11시에 수요를 1,857.3 MW 높게 예측한 것**이 정오 오차의 대부분을 설명합니다.

![12월 22일 운영 리포트: 정오 과대예측 해설과 실측 수요, 예측선, 기온 변화](docs/assets/operations-report-ko.png)

*2026년 12월 22일 확정 실측 24시간 기준. 평균 절대오차(MAE)는 예측이 실측과 평균 몇 MW 차이 났는지를 나타냅니다. Champion은 692.2 MW, TEPCO는 483.3 MW였습니다. 같은 대상 시간의 최종 공개값을 사후 비교한 것으로, 발행 시각까지 맞춘 평가는 아닙니다.*

[운영 리포트](docs/ko/ops-report-tab.md)는 전일과 직전 7일·30일의 일간 MAE 평균을 함께 보여줍니다. 기록이 충분하면 최대오차가 난 시간의 예측을 갱신하면서 오차가 줄었는지도 확인할 수 있습니다. 기온·일조시간은 예보와 사후 관측을 구분하며, 수요와 함께 변했다는 이유만으로 오차의 원인으로 단정하지 않습니다.

| 탭 | 확인할 수 있는 내용 |
|---|---|
| 어제 | 실측 곡선과 수요 급변, 예측 오차의 쏠림, 예비율 관련 알림 |
| 오늘 | 당일 잠정 실측, 예측구간과 피크, 다음 한 시간 예측 및 발행 이력 |
| 내일 | 다음 날의 시간별 예측과 예상 피크 |
| 검증 | 날짜별 성능 추이, 같은 시점에 확보한 두 예측의 비교, 과거 자료를 이용한 백테스트 |
| 운영 리포트 | 수요 변화와 예측이 어긋난 구간, 반복되는 편향, 기상 조건과 다음 확인 사항 |
| [캘린더](docs/operations/calendar-web.md) | 일본 공휴일, 모델이 사용한 영업일 구분과 평가 전용 예외 일정 |

상태바의 **공개 데이터 갱신 시각**과 **일간 실측 확정일**은 서로 다릅니다. 오늘의 잠정 실측은 나중에 수정될 수 있습니다.

## 아키텍처

![TEPCO와 기상 자료를 예측·보정한 뒤 GitHub Pages에 게시하고 별도로 검증·관측하는 구조](docs/assets/tokyo-grid-ems-architecture.png)

[구조도 원본 확대](docs/assets/tokyo-grid-ems-architecture.png) · [설명과 편집용 소스](docs/architecture/tokyo-grid-ems-architecture.md)

| 단계 | 역할과 기술 |
|---|---|
| 수집·가공·저장(ETL) | Windows에서 Docker를 실행해 TEPCO 월별 ZIP의 확정 이력을 갱신합니다. Python과 pandas로 수요와 기상청(JMA) 자료를 정리하고, Open-Meteo로 습도·과거 자료를 보완합니다. |
| 예측·이상 탐지 | LightGBM으로 수요를 예측하고 필요하면 통계 모델로 대체합니다. 당일에는 최근 예측 오차를 반영해 보정하고 수요 급변과 예비율 등을 규칙에 따라 점검합니다. |
| 당일 갱신·배포 | GitHub Actions가 당일 CSV와 오늘·내일 예측을 갱신합니다. `data` 브랜치의 JSON과 React/Vite 화면을 GitHub Pages에 배포하므로 별도 예측 API 서버가 필요 없습니다. |
| 추가 갱신 시험 | 자료 확인 예정 시각은 02:20, 04:20, 14:20, 16:20, 18:20, 20:20, 22:20(JST)입니다. 수요 실측이나 기상 자료가 바뀐 경우에만 직전에 공개한 당일 예측과 같은 모델을 자동으로 선택해 다시 계산합니다. 시험 결과는 공개 차트에 반영하지 않습니다. |
| 배포 복구 | 데이터 게시 후 Pages 배포만 실패하면 자동 복구 경로가 배포 조건을 충족한 최신 버전을 찾아 예측 재계산 없이 배포합니다. |
| 운영 리포트 | Python이 지표와 판정을 계산하고 한·영·일 본문을 작성합니다. 화면에서는 보존된 시간별 자료로 주요 오차를 해설합니다. |
| 독립 검증 | 과거 발행을 재현하는 Replay와 실시간으로 후보를 기록하는 Shadow를 구분합니다. 예를 들어 일사량 예보로 아침 수요를 더 잘 맞힐 수 있는지, 공개 예측선을 바꾸지 않고 비교합니다. |
| 관측 | 별도의 읽기 전용 프로그램이 공개 데이터와 Pages의 갱신 시각, 확정 실측 기준의 예측 성능을 확인합니다. OpenTelemetry를 거쳐 로컬 Grafana에 표시하며 예측 실행에는 관여하지 않습니다. |

---

## TEPCO CSV 데이터 포맷

| 항목 | 내용 |
|------|------|
| 출처 | TEPCO 공개 전력 수요/공급 데이터 |
| 인코딩 | **cp932 (Shift-JIS)** |
| 단위 | **万kW (= 10 MW)** |
| 포맷 | 여러 테이블이 빈 줄로 연결된 **멀티 섹션 CSV** |

---

## 리포지토리 구조

```
.
├── python/
│   ├── tepc_parser.py          # TEPCO 멀티 섹션 CSV 파서
│   ├── etl/
│   │   ├── run_batch.py        # 배치 실행 (CSV → JSON 생성)
│   │   ├── fetch_tepco.py      # TEPCO 월별 ZIP 다운로드
│   │   ├── fetch_today.py      # 당일 실시간 데이터 취득
│   │   └── quality_gate.py     # 품질 검사
│   ├── forecast/              # 수요 모델, 보정, 예측 구간
│   ├── anomaly/               # 이상 탐지
│   ├── eval/                  # 지표, 리포트, replay, Review Bundle, challenger 도구
│   └── observability/         # 공개 데이터 관측용 Reader
├── scripts/                   # 로컬 실행 제어, 데이터 복원, 게시
├── ops/observability/         # 독립 관측 스택과 Grafana 대시보드
├── docker/                    # 격리된 shadow 런타임 이미지
├── docker-compose.yml         # 로컬 ETL 및 독립 shadow 서비스
├── web/                        # React/Vite 대시보드
├── docs/
│   ├── en/                     # 영어 문서
│   ├── ko/                     # 한국어 문서
│   ├── ja/                     # 일본어 문서
│   └── assets/                 # README와 문서용 이미지
└── data/
    └── raw/                    # 원본 CSV (통상 로컬에서 취득, git 제외)
        └── YYYY/
            └── YYYYMM_power_usage/
```

---

## 빠른 시작

### 대시보드 미리보기

Git, Python 3, Node.js를 설치한 뒤 저장소 루트에서 실행합니다.

```bash
python scripts/restore_public_from_data_branch.py
cd web
npm ci
npm run dev
```

이 명령은 `web/public/`을 `origin/data`의 내용으로 교체합니다. 게시하지 않은 로컬 파일은 먼저 보존하세요. ETL이나 OpenAI 호출은 실행하지 않습니다.

**공개 화면과의 차이:** Pages 빌드에서 `status.json`에 H1 발행 정보(`hourlyNext`)와 확인 가능한 예측 생성 시각(`forecastBuiltAt`)을 추가하고, 리포트용 기상·비교 자료를 만듭니다. `data` 브랜치만 복원하면 이 정보가 표시되지 않을 수 있습니다.

### 운영 ETL 실행과 게시

Windows에서 실행하려면 Docker Desktop, `py`로 실행 가능한 Python 3.14, Git 인증 및 GitHub Actions 실행 권한이 필요합니다. 아래 명령은 실제로 데이터를 게시하므로 미리보기 용도로는 사용하지 마세요.

```powershell
# 최초 수동 실행: 확정 이력 ETL이 필요한 경우 이미지 빌드
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\local_etl.ps1 -Build -Publish -AllowOffSchedule

# 이후 수동 실행
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\local_etl.ps1 -Publish -AllowOffSchedule
```

호스트가 게시된 데이터와 모델 상태를 복원합니다. 전날 실측이 미확정이면 Docker로 과거 데이터를 갱신하고, 결과 검증과 게시를 거쳐 배포 및 당일 갱신을 요청합니다. 이미 확정됐다면 과거 데이터 처리는 건너뛰고 누락된 v8 리포트만 복구할 수 있습니다. `-AllowOffSchedule`은 오전 예약 시간 밖의 수동 실행을 허용합니다. 게시에는 컨테이너가 아닌 호스트의 Git 인증을 사용합니다.

Python만으로 로컬 산출물을 다시 만들려면 `requirements.txt`를 설치한 뒤 `python python/etl/fetch_tepco.py`, `python python/etl/run_batch.py --input data/raw --out web/public`을 순서대로 실행합니다. 모델·상태 산출물을 복원하지 않은 새 환경에서는 배포된 Champion의 재현을 보장하지 않습니다.

### GitHub Pages 배포

[DEPLOY_ko.md](DEPLOY_ko.md)를 참고하세요.

---

## 정적 JSON 산출물

`data`에서 복원하거나 해당 파이프라인/도구가 생성하는 `web/public/`의 주요 산출물입니다.

| 파일 | 내용 |
|------|------|
| `status.json` | 공개 데이터 갱신 시각, 확정 실측 범위, 오늘·내일 예측 요약. Pages에서는 H1 발행 상태와 이력도 제공 |
| `alerts/YYYY-MM-DD.json` | 이상 탐지 이벤트 목록 |
| `forecast/YYYY-MM-DD.json` | 시간별 예측값 + 예측 구간(95/99%) |
| `actual/YYYY-MM-DD.json` | 시간별 수요. 23시 실측 미공개 시 `actualMw`에 TEPCO 예측이 들어갈 수 있습니다. `actualSource=tepco_forecast_fallback`은 관측 실측이 아닙니다. |
| `ops/hourly-next/` | 다음 한 시간 예측의 발행 기록과 같은 실행 시점의 Champion 대조값 |
| `metrics/forecast_accuracy.json` | TEPCO와 자체 모델의 최종 공개값을 사후 비교한 운영 참고 지표 |
| `metrics/forecast_vintage_accuracy.json` | 같은 시점에 두 예측을 확보하고 대상 시간까지 남은 시간도 맞춘 비교 |
| `reports/daily/*.json` | 검증 탭에서 사용하는 일일 요약 |
| `reports/ai/daily/{ko,en,ja}/*.json` | 날짜별 리포트 원본. v8은 Python이 작성한 본문과 검증된 선택 근거를 보존 |
| `reports/weather/YYYY-MM-DD.json` | Pages 전용. 공개 예측에 사용된 예보 기온과 도쿄의 관측 기온·일조시간 |
| `reports/trend.json` | Pages 전용. 기간별 비교를 위한 일간 MAE와, 확인 가능한 경우 최대오차 대상 시간의 시작 전 첫·마지막 예측 계산값 |
| `forecast_snapshots/`, `reports/internal/` | 발행 시점별 예측, 보정 단계, 진단 자료. 화면에서 직접 링크하지 않습니다. |

백테스트·replay·승격 산출물은 [모델 운영 명세](docs/ko/model-operations-spec.md)에 정리되어 있습니다. 특히 `model_contract_comparison.json`은 명시적인 승격 도구가 작성하며 매 ETL에서 재생성하지 않습니다. `internal`이라는 이름은 접근 제어를 뜻하지 않으며 정적 배포에 포함될 수 있습니다.

> 대상 시간은 일본 표준시(JST, UTC+09:00) 기준입니다. 원본의 1만 kW는 10 MW입니다.

### 운영 리포트 생성 방식

- v8은 실측과 예측이 모두 있는 24시간을 기준으로 수요 수준의 차이와 시간당 변화폭의 차이를 구분합니다. `--status-only`는 검증 탭의 일일 요약을 갱신하지만 v8 리포트는 만들지 않습니다.
- GPT-6 Luna(`none` / `4000`)는 선택 기능입니다. 하루의 수요 흐름과 반복 편향, 반례를 보고 추가로 확인할 근거를 하나 고르거나 선택을 생략합니다. 대상일당 최대 한 번 호출하며, Python이 원본과 대조한 결과만 세 언어에 공통으로 반영합니다. 호출이나 검증이 실패해도 핵심 해설은 제공됩니다.
- 이전 v5는 AI가 작성한 영문을 번역하는 방식이었습니다. 두 버전 모두 수요 예측을 바꾸지 않습니다.
- ETL에서 사용하려면 실행 전에 `TOKYO_GRID_EMS_OPENAI_API_KEY`와 `OPENAI_DAILY_REPORT_AUTO_ENABLE=true`를 설정합니다. 전용 리포트 CLI는 대신 `--use-openai`를 받습니다. `.env`나 키는 커밋하지 않으며 프로젝트 리포트에 일반 런타임 변수 `OPENAI_API_KEY`를 사용하지 않습니다.

[v8 설정·비용·누락 리포트 복구](docs/ko/ops-report-tab.md#v8) · [이전 v5 리포트의 검증 규칙](docs/ko/ai-report-guardrails.md)

---

## 문서

- [처음 접하는 사람을 위한 프로젝트 가이드](docs/ko/project-walkthrough.md)
- [LightGBM 모델 설계](docs/ko/lgbm-design.md)
- [모델 운영 명세](docs/ko/model-operations-spec.md)
- [모델 승격 및 성능 저하 Champion 정책](docs/ko/model-promotion-policy.md)
- [운영 Runbook](docs/ko/operations-runbook.md)
- [공개 관측 운영 가이드](ops/observability/README.md): 독립 OpenTelemetry Reader가 공개 산출물을 로컬 Grafana에 표시합니다. 예약 ETL의 계측을 켜지는 않습니다.
- 모델 점검 도구: [근거 패키지와 읽기 전용 CLI](docs/ko/review-bundle-cli.md), [검증 요약](docs/ko/review-bundle-validation.md)
- 실험용 [학습형 intraday challenger와 격리된 shadow 평가](docs/ko/learned-intraday-challenger.md)
- 독립 [Docker multi-challenger shadow 서비스](docs/ko/docker-intraday-shadow.md)
- [기온 데이터 연동 설계](docs/ko/weather-integration.md)
- [데이터 보존 및 아카이브 전략](docs/ko/data-retention-strategy.md)
- [모델 평가 리포트](docs/ko/model-evaluation.md)
- [이상탐지 기준](docs/ko/anomaly-criteria.md)
- [운영 리포트 탭 설명](docs/ko/ops-report-tab.md)
- [JSON 스키마 계약](docs/ko/json_schema.md)

---

## 주요 개발 이력

| 시기(JST) | 주요 변경 |
|---|---|
| 2026-05 | 프로젝트를 시작하고 LightGBM을 도입했습니다. 발행 시점별 예측을 보존하고 Windows에서 Docker로 과거 데이터를 갱신하기 시작했습니다. |
| 2026-08 | 같은 발행 조건의 예측 비교를 도입하고, [v14-r2를 운영 모델로 승격](docs/ko/model-improvements/model-improvement-2026-08-21-v14-r2-source-robust-day-ahead.md)했습니다. |
| 2026-09 – 2026-10 | [주말 저녁 보정](docs/ko/model-improvements/model-improvement-2026-09-21-observed-evening-recovery.md)을 개선하고, 발행 당시 자료를 읽는 Review Bundle과 격리된 Shadow 평가를 추가했습니다. |
| 2026-11-10 | 공개 데이터와 Pages의 갱신 상태를 OpenTelemetry로 관측하기 시작했습니다. |
| 2026-11-26 | 한국어·영어·일본어 v8 운영 리포트를 도입했습니다. |
| 2026-11-28 – 29 | Pages 자동 복구와 별도 H1 발행을 추가하고, 리포트에서 시간별 오차를 시각화했습니다. |
| 2026-12-12 | 자체 모델 예측을 기본으로 표시하고 TEPCO 예측은 비교가 필요할 때 선택하도록 바꿨습니다. |
| 2026-12-21 | 다음 한 시간 예측에 TEPCO의 5분 단위 실측을 도입했습니다. 조건이 맞지 않으면 기존 H1 모델을 사용합니다. |
| 2026-12-21 | 당일 예측에 겨울 모델을 적용하고, 성능 비교와 복구를 위해 재학습한 기본 모델도 유지했습니다. |
| 2026-12-22 | J10+W를 조건부로 도입하되 연말연시에는 T+W를 유지하고, 읽기 전용 캘린더를 추가했습니다. |
| 2026-12-23 | 운영 리포트에서 수요 수준과 변화폭의 오차를 구분하고 기상 관측, 직전 7일·30일 성적, 예측 수정 효과를 함께 볼 수 있게 했습니다. |
| 2026-12-25 – 26 | 오전 일사량 예보의 검증 절차를 마련하고, 정규 발행이 성공해도 별도 검증 기록이 빠질 수 있어 [누락 점검](docs/operations/winter-release.md)을 추가했습니다. |

[과거 모델 개선 기록](docs/ko/model-improvements/README.md) · [모델 점검 기록](docs/ko/model-reviews/README.md)

---

## 작성자

- Chang Wonhong
- LinkedIn: https://www.linkedin.com/in/wonhong-chang-6660a0177/

---

## 라이선스

이 프로젝트는 [MIT License](LICENSE)를 따릅니다.
