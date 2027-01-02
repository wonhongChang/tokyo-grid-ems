# 모델 운영 명세

> TokyoGridEMS의 LightGBM 예측 모델을 운영, 점검, 수정할 때 참고하는 모델 운영 명세서입니다.

언어: [English](../en/model-operations-spec.md) · [日本語](../ja/model-operations-spec.md)

구조별 참고: [운영 모델 설계](lgbm-design.md) · [Read-only Review Bundle](review-bundle-cli.md) · [Challenger 연구](learned-intraday-challenger.md) · [리드별 Shadow 연구](lead-aware-intraday-shadow.md) · [Docker Shadow runtime](docker-intraday-shadow.md). Review Bundle은 선택적으로 사용하는 로컬 근거 도구이며 replay 실행·승격 판단 엔진이 아닙니다. 연구·Shadow 산출물은 운영 예측에 입력되거나 모델을 자동 승격하지 않습니다.

---

## 당일 예측선과 대조 기록

기본 당일 모델(B)과 [겨울 모델(T)](lgbm-design.md)은 2026년 11월 22일까지 학습했다. 기존 모델(A)은 내일 예측(D-1)과 H1의 기준 입력에 계속 사용한다. 2026년 12월 21일부터 2027년 2월 28일까지(JST, 양 끝 날짜 포함) 정규 D0 발행에서만 T를 선택할 수 있다. GitHub Actions와 Windows 운영 오버레이에서 각각 `TGEMS_D0_REFIT=1`과 `TGEMS_D0_WINTER=1`이 모두 필요하다.

**D0 조건부 적용(J10+W/1).** J10은 2016-11-23부터 2026-11-22까지 학습했다. `TGEMS_J10_MODE=live`와 `TGEMS_D0_W=1`인 경우 2026-12-22부터 2027-02-28까지(JST) 검증을 통과한 J10을 공개하고 같은 실행의 T+W를 비교용으로 보존한다. 2026-12-28부터 2027-01-08까지(양 끝 날짜 포함) 또는 J10 검증 실패 시 T+W 경로를 유지한다. W는 적격 실측이 있을 때만 반영한다. T+W+S는 T+W를 기준으로 별도 검증한다. J10만 끄려면 GitHub의 `TGEMS_J10_MODE=off`와 Windows의 `data/raw/.j10.disabled` 파일을 사용하고 W는 켜 둔다. [겨울철 운영과 복귀](../operations/winter-release.md) · [캘린더와 평가 전용 예외 일정](../operations/calendar-web.md).

**연초 한정 시험(`NY-Limited/1-E`).** 2027년 1월 2일 08~19시, 3일 06~11시(JST)에 시작하는 당일 예측 중 아직 시작되지 않은 시간만 대상이다. 최근 완료된 세 시간의 실측과 각 시간 시작 전 마지막 T+W 예측의 차이(중앙값)가 연초 모델 K의 조정 방향과 일치할 때만 최대 500 MW까지 조정한다. 기존 T+W 대조값과 예측구간 폭을 유지하고, 근거가 불충분하면 조정하지 않는다. 과거 모의 검증에 따른 이틀 한정 시험이며 상시 승격은 아니다. GitHub `TGEMS_NY_E=off`와 Windows `data/raw/.ny-e.disabled`로 중단한다.

3일 06·07시는 K의 추가 시험 범위다. 05시대 발행은 두 시간, 06시대 발행은 07시만 추가 대상이다. 기존 08시 이후 중단 기준은 그대로다. 지난 5년의 1월 3일 재생에서 K의 새벽 조정은 모두 과대예측을 줄인 사례였다. 급반등 시 과소예측 개선을 입증한 것은 아니다. GitHub의 `TGEMS_NY_EARLY=off`와 Windows의 `data/raw/.ny-early.disabled`로 새벽 연장과 아래 시험을 함께 끌 수 있다.

**1월 3일 수요 변화량 시험(`NY-Rebound/1-S`).** 05~07시와 14~18시 대상 중 발행 시각의 다음 정시부터 세 시간만 본다. 최근 완료된 세 시간 각각의 실측에 2017~2026년 1월 3일의 해당 시간부터 대상 시간까지 수요 변화량 중앙값을 더한다. 세 전망이 모두 T+W보다 높거나 모두 낮을 때만 가장 가까운 전망과의 차이의 절반을 반영한다(최대 500 MW). K로 바뀐 값은 건드리지 않는다. 예측구간 폭과 대조값을 보존하고 손실을 점검한다. [과거 재생 결과](../operations/winter-release.md)는 운영 성적이 아니다. 이 시험만 중지하려면 `TGEMS_NY_REBOUND=off`와 `data/raw/.ny-rebound.disabled`를 사용한다.

**발행 기록과 채점은 별개다.** 겨울철 보정 후보는 J10+W의 정규 발행에 맞춰 별도로 기록하고, 일사량 예보를 쓰는 오전 후보는 공개 작업이 끝난 뒤 계산한다. 둘 다 공개 예측에는 반영하지 않는다. 기상 파일 수신이나 Pages 배포 성공만으로 후보 예측이 저장됐다고 판단하지 않는다. 같은 발행의 공개 예측과 대조하고 대상 시간 시작 전에 후보 예측이 저장됐는지 확인한 뒤, 수요 실측이 확정되면 오차를 비교한다. 누락, 지연, 기준 예측으로의 대체는 [각 검증 절차](../operations/winter-release.md)에 따라 구분한다.

매번 모델 파일·설정·입력 및 24시간 예측과 구간을 검증한다. T 검증이 실패하면 같은 실행의 B를, B 검증도 실패하면 A를 사용한다. 실측이 들어온 시간의 예측과 구간은 바꾸지 않는다. T 발행 시 대조군 B는 `d0Refit.baselineSeries`, H1 입력용 A는 `d0Refit.referenceSeries`에 따로 보존한다. 구간 보정은 전환 전 이력으로 시작하고 이후 각 모델의 예측 오차를 사용한다.

**개발용 재현 결과이며 실제 운영 성적은 아니다.** 2026년 11월 24일부터 12월 20일까지 27일, 발행 457회, 대상 시간 시작 전 예측 6,090건의 평균 절대오차(MAE)는 A 1,096.35 MW, B 1,017.76 MW, T 960.82 MW였다. T는 B보다 5.59% 개선됐지만 12월 20일을 빼면 개선율은 2.72%다. 일별로는 27일 중 13일 개선됐고, 날짜 단위로 계산한 T/B 오차 비율의 95% 신뢰구간(0.8874~1.0067)은 1을 포함한다. 이후에도 개선된다는 보장은 없다.

**가까운 시간대의 예측(T+W/1).** `TGEMS_D0_W=1`이면 기존 보정을 마친 T에 SD-Departure/2-W를 결합한다. 연속된 최근 세 시간의 실측과 영업 유형이 같은 과거 8일의 흐름을 비교한다. 마지막 완료 실측이 끝난 시각을 기준으로 1~6시간 뒤에 시작할 구간 중 아직 시작되지 않은 구간만 바꾼다. T의 구간 폭과 전일 이월 기준, H1 입력 및 T와 B의 성적 비교는 유지한다. 입력 부족이나 W 검증 실패 시 T를 쓴다. [배포 및 점검](../operations/public-freshness-and-pages.md#d0-tracking).

동일한 개발 표본 6,090행의 MAE는 T 960.82 → T+W 930.18 MW, 시간 시작 전 마지막 예측 621건은 669.45 → 499.92 MW였다. 수정 폭 P95는 542.8 → 580.2 MW로 커졌다. 실제 운영 성적은 아니다.

**J10 개발 재현.** 운영 시점의 입력 지연을 반영한 동일 27일 6,090행에서 MAE는 T+W 930.18 MW에서 J10+W 820.57 MW로 줄었지만, 해로운 수정의 누적 손실은 4.33% 늘었다. 운영 성적이나 일일 리포트의 T와 B 비교가 아니다.

**재점검.** 겨울 모델 발행이 있는 날의 리포트는 각 시간 시작 전에 생성해 보존한 마지막 T 예측과 같은 실행의 B를 확정 실측으로 비교한다. B와 A의 비교를 섞지 않으며, 화면에 공개된 시각을 보증하지 않는다. 확정 실측이 최소 7일, 공통 대상이 100시간 이상 쌓이면 검토한다. 같은 시간을 여러 번 예측해도 한 시간으로 센다. 비영업일, 08시, 갱신으로 오차가 커진 사례는 따로 확인한다. 시험은 자동 연장하지 않는다.

**복귀.** B로 돌아갈 때는 GitHub 변수 `TGEMS_D0_WINTER=0`과 Windows 운영 루트의 `data/raw/.d0-winter.disabled` 파일을 사용한다. 재학습 모델은 켜 둔다. A로 돌아갈 때는 `TGEMS_D0_REFIT=0`으로 설정하고 `data/raw/.d0-refit.disabled`를 만든다. 다음 정규 발행에서 모델 SHA, 이미 관측된 시간의 값, H1 원장을 확인한다. 과거 발행은 수정하지 않는다.

## 다음 한 시간 예측(H1): SD-Pulse-L/1과 SD-H1-P50

정규 발행에서만 `TGEMS_H1_ISSUE` 미설정·빈 값은 기본 활성, `0`은 비활성, 잘못된 값은 안전하게 비활성으로 처리한다. 대기·비활성·발행 누락·사전 발행 확인은 Pages 배포 정상과 별개다. 현재 실행의 상태 기록이 없으면 미확인으로 표시하며, 늦은 기록은 소급 발행하거나 채점하지 않는다.


`TGEMS_H1_LEVEL=1`이어도 먼저 SD-H1-P50을 계산한다. SD-Pulse-L/1은 JST 03시, 05~13시, 15시, 17시, 19시, 21시의 정규 `intraday` 실행에서만 선택할 수 있다. 당일 자정부터 직전 시간까지의 시간별 실측, 유효한 기상 자료(다음 두 시간은 일본 기상청 예보), 기존 TEPCO 응답에서 현재 정각부터 빠짐없이 이어지는 5분 실측이 최소 1개 필요하다. 예측 생성 시각까지 수신한 최신 관측값은 관측부터 수신까지 20분 이하, 관측부터 예측 생성까지 25분 미만이어야 한다. 입력이 부족하거나 잘못된 경우, 지원하지 않는 시간대, 모델 장애 시에는 기존 H1을 사용한다. H2는 변경하지 않는다.

정규 당일 발행에서 직전 완료 시간의 실측이 있고 대상 시간이 시작되지 않았을 때 다음 정시 한 시간만 발행한다(JST). D-1, preview, Champion 상태와 구간 학습은 바뀌지 않는다. 대조값은 **같은 발행**의 Champion이다. 운영 MAE는 대상별 마지막 적격 사전 발행과 동일 관측 실측으로 계산한다. 잠정 실측은 수정될 수 있고 매칭 실측이 없으면 점수를 표시하지 않는다.

`hourlyNext.rows[].selection`에는 선택한 모델과 예측값, 대체 사유, 수신 시각, 표본 수를 기록한다. 바깥쪽 `forecastMw`는 항상 SD-H1-P50 값이며 `selection`이 없으면 이 값을 표시한다. 운영 리포트는 대체 발행을 포함한 실제 발행값을 기존 H1 및 Champion과 비교한다. L을 적용한 시간만 비교할 때는 기존 H1도 같은 시간대로 한정한다.

JST 발행 시각이 01~22시이고 분이 10 이상일 때, 직전 완료 시간(m−1)의 관측 평균이 있어야 다음 시간(m+1)이 대상이 된다. 시작 전 공개를 입증할 수 없는 기록은 이전 예측을 대체하지 않으며 채점에서 제외한다.

## 1. 모델 개요 및 역할

### 타임존 운영 원칙

시스템의 모든 파이프라인 기준 시각은 JST(UTC+9)로 통일합니다. TEPCO와 JMA 데이터는 일본 기준 시간으로 제공되고, GitHub Actions cron은 UTC 기준으로 동작하므로, 스케줄 표현과 데이터 처리 시각을 분리해서 관리해야 합니다.

운영 원칙:

- 데이터 row의 timestamp, forecast date, actual date는 JST 기준으로 해석합니다.
- GitHub Actions cron은 UTC로 작성하되, 주석과 문서에는 JST 실행 시각을 함께 적습니다.
- ETL, intraday update, daily report, forecast snapshot의 `generatedAt`과 운영 판단 기준은 JST를 기준으로 맞춥니다.
- 날짜 경계 residual carry-over는 UTC 자정이 아니라 JST 날짜 경계를 기준으로 판단합니다.

| 항목 | 현재 값 |
|---|---|
| 운영 모델 | LightGBM quantile regression |
| 구현 | `python/forecast/lgbm_model.py` |
| 피처 생성 | `python/forecast/feature_builder.py` |
| 후처리 | `python/forecast/adjustment.py`, `python/forecast/intraday_correction.py` |
| 운영 contract | `v14-r2-source-robust-day-ahead` |
| 구간 contract | `q025_q50_q975_p95_v14_source_robust_day_ahead` |
| D-1 / H1 reference | SHA-256 `c2914b699dc306c61c6eb8f777d99fdebf1f7336dbf83bd01d851156e8b0cdd3` |
| D0 (B) · `v14-r2-d0-20261122` | SHA-256 `b49443e66c1dcc5517aa2a1f33d0f8a860c5f4ec7dfe3811c9727e3d3c555f27` |
| D0 (T) · `v14-r2-d0-heat-20261122` | SHA-256 `0acd60c5520a8d81c2b7c99d7a2a5a85fd6404596459109887c57cecf0b8f31b` |
| D0 (J10) · `v14-r2-d0-j10-20261122` | SHA-256 `e7cfc9dd8fc42b336070426d6eaabe11993fd6db6a871a2f47c16dbf80070f06` |
| Rollback artifact | v11 SHA-256 `28b75352b8b13713aba04880111dd11b3450864a3580f355081072af4266a640` |
| 최소 학습량 | `90 * 24 = 2160` hourly rows |
| fallback | `baseline_dow_hour_mean` |

모델은 시간별 전력 수요를 예측하고, 오늘/내일 예측선, p95/p99 예측 밴드, 이상탐지 expected demand를 생성합니다.

운영 v14-r2 artifact는 절대수요 quantile regressor 3개와 여러 q50 보조 경로를 포함합니다.

| 모델 | alpha | 역할 |
|---|---:|---|
| `q025` | 0.025 | p95 하단 추정 |
| `q50` | 0.50 | 중심 예측선 |
| `q975` | 0.975 | p95 상단 추정 |
| `q50_lag24_residual` | 0.50 | `actual_mw - lag_24h` 중앙값 추정 |
| `q50_non_business` | 0.50 | 토요일·일요일·공휴일 중심선의 보조 추정 |
| `q50_feature_views` | 0.50 | 불안정한 기상 입력을 줄인 source-robust 병렬 추정 |
| `q50_lag_unavailable` | 0.50 | 미확정 수요 lag 피처를 제외한 D-1 추정 |
| `q50_lag_unavailable_non_business` | 0.50 | 주말·공휴일 D-1 specialist |

일반 D0 추론은 절대 q50, lag-24 잔차, 비영업일 구조를 유지합니다. source view는 500MW trust region으로 제한됩니다. D-1 행에서 `lag_24h`나 최근 영업 타입 수요가 없으면 LightGBM 결측 분기에 의존하지 않고 축소된 정보 집합의 전용 모델을 사용합니다. 비영업일 specialist는 가중치 1.0입니다.

Same-regime 보정은 JST 전날에 발행하는 D-1 예측에만 적용합니다. 최근 같은 레짐 확정 3일의 일평균 잔차 중앙값에 25%를 곱하고 +/-1,000MW로 제한합니다. 수정 불가능한 D-1 발행본이 있는 잔차만 사용하며, D0 seed와 오래된 같은 레짐 표본은 제외합니다. 다른 레짐의 최신 기록이 이를 대신 통과시키지 못합니다. 당일 D0에는 이 D-1 보정을 재사용하지 않고 기존 intraday 보정을 유지합니다.

최종 p95 target은 최근 28일의 사전 발행본을 리드 구간과 대상 시간대로 나누어 계산합니다. 호환되는 각 집계에는 최소 24표본·4개 날짜가 필요하며, 유효한 같은 레짐/전체 레짐 오차 q95 중 큰 값에 1.05를 곱합니다. 이력 부족, artifact·정책 불일치, 필요 반폭 3,750MW 초과 시 native 밴드의 정규화·상한 처리를 유지합니다. 정책 fingerprint가 없는 과거 발행본은 새 집계를 초기화할 수 없으므로 도입 초기 밴드가 넓어질 수 있습니다. 대체 밴드나 p95 명칭 자체가 실측 포함률 95%를 보장하지는 않습니다. 자세한 조건은 [서빙 보정 계약 개선](model-improvements/model-improvement-2026-09-09-serving-calibration-contracts.md)을 참고합니다.

---

## 2. 데이터 소스 파이프라인 및 우선순위

### 전력 데이터

| 우선순위 | 데이터 | 역할 | 운영 메모 |
|---:|---|---|---|
| 1 | TEPCO 월별 ZIP CSV | 확정 과거 실측, 학습 target | 보통 익일 오전 갱신. GitHub-hosted runner에서 403 가능 |
| 2 | TEPCO intraday CSV | 당일 실측 보강 | 실시간 차트와 intraday residual correction에 사용 |
| 3 | `actual/YYYY-MM-DD.json` | 월별 ZIP 갱신 전 gap 보완 | ETL 지연 시 cache 보강 |
| 4 | TEPCO forecast fallback | 23시 등 미확정 실측 임시 입력 | lag 입력 안정화용. 검증 actual로 취급 금지 |

TEPCO forecast fallback은 pipeline continuity를 위한 임시값입니다. LightGBM의 lag 입력에는 사용할 수 있지만, residual 계산, 모델 성능 검증, 이상탐지 actual 판정에서는 진짜 실측으로 보면 안 됩니다.

### 기상 데이터

| 시간 범위 | 기온 우선순위 | 습도 우선순위 | 운영 메모 |
|---|---|---|---|
| 최근 관측 조회 | JMA AMeDAS 우선, 공백은 Open-Meteo archive | JMA AMeDAS 우선, 공백은 archive | 시작·종료일 차이가 3일 이하이고 종료일이 오늘-2일 이상인 경우 AMeDAS 우선 |
| 오래되거나 넓은 과거 조회 | Open-Meteo archive | Open-Meteo archive | 미래 습도 보완용 Open-Meteo JMA와 다른 경로 |
| 가까운 미래 | JMA 공식 예보 | 최신 AMeDAS 습도 forward fill | 기온은 JMA forecast를 신뢰 |
| 미래 습도 보완 | JMA forecast temperature 유지 | Open-Meteo JMA, 이후 계절 습도 평균 | Open-Meteo JMA는 예보 습도만 보완 |
| 공식 예보 취득 실패 | ETL 예보 확장에서 기존 캐시 유지 | 기존 캐시 유지 | 다른 예보 기온으로 대체하지 않음. 미래 입력 결측이 남을 수 있음 |

운영 원칙:

- 미래 기온은 JMA 공식 forecast를 사용합니다. `fetch_forecast_temps`는 공식 기온 취득 실패 또는 빈 결과에 예외를 내고, ETL 예보 확장은 이를 받아 기존 캐시를 유지합니다.
- Open-Meteo JMA는 기온을 덮어쓰지 않고 습도 결측 보완에만 사용합니다.
- 계절 습도 평균은 예보 습도의 최종 보완값이며 기온 대체값이 아닙니다.
- `weather_source`는 예측 튐 원인을 추적하는 핵심 필드입니다.

### 관측 입력 공백과 외부 benchmark 맥락

2026-08-21 캐시 감사 범위는 2023-01-01부터 현재 예측 horizon까지 31,897개 시간 행입니다. 기온은 완전했지만 `humidity_pct`, `discomfort_index`, `weather_source`는 전체 이력의 93.0%가 비어 있었고 최근 60일만 세 항목이 완전했습니다. LightGBM은 결측을 처리할 수 있지만, 이 이력으로는 계절을 가로지르는 안정적인 습도 반응을 학습하기 어렵습니다.

| 공백 | 현재 프로젝트 입력 | 더 풍부한 운영 맥락을 보여주는 공개 근거 | 우선순위 |
|---|---|---|---:|
| 시간 해상도 | 시간 단위 수요 | TEPCO AREA 실적 파일은 30분 수요·발전·재생에너지 출력을 제공 | 높음 |
| 기상 공간장 | 도쿄 AMeDAS 한 지점 | 광역 수요는 공급구역 내 지역별 기상 차이에 반응 가능 | 높음 |
| 예보 vintage | 과거 replay에 최종 관측 기상 사용 | 실제 발행 시점에 이용 가능했던 기상 예보가 보존되지 않음 | 최우선 |
| 재생에너지 맥락 | 운영 피처 없음 | AREA 파일에 재생에너지 출력이 있음. 5개 lag 피처 실험은 28일만 개선하고 56/84일을 악화시켜 기각 | 중간, 재설계 필요 |
| 운영 맥락 | 달력과 공휴일 | 산업체 일정, 대형 이벤트, 수요반응, 계통 운영 신호 없음 | 연구 |

TEPCO의 비공개 운영 피처는 알 수 없습니다. 특정 비공개 입력을 쓴다는 설명은 사실이 아니라 추정으로만 다뤄야 합니다. 프로젝트에서 먼저 해결할 수 있는 공백은 발행 시점 기상 vintage 보존이며, 이후 지역 기상과 30분 shape 피처를 같은 28/56/84일 gate로 검증합니다.

---

## 3. LightGBM 하이퍼파라미터

표는 주 시간별 trainer의 기본값과 구간 설정을 기록하며, 모든 보조 모델·저장된 booster의 파라미터 목록은 아닙니다. 후보 override는 별도로 확인해야 하며, 현재 운영 config는 주 trainer의 `subsample_freq`를 덮어쓰지 않습니다.

| 파라미터 | 현재 값 | 튜닝 의도 |
|---|---:|---|
| `objective` | `quantile` | 예측 밴드 생성을 위한 quantile regression |
| `alpha` | `0.025 / 0.50 / 0.975` | 하단/중심/상단 모델 분리 |
| `n_estimators` | `500` | 충분한 비선형 패턴 학습 |
| `learning_rate` | `0.05` | 안정적인 boosting step |
| `num_leaves` | `31` | 중간 수준의 트리 복잡도 |
| `min_child_samples` | `20` | 작은 split 과적합 방지 |
| `subsample` | `0.8` | 설정된 행 비율. `subsample_freq=0`일 때는 적용되지 않음 |
| `subsample_freq` | `0` (LightGBM 기본값) | 행 bagging 비활성. 양의 frequency를 설정해야 `subsample`이 작동 |
| `colsample_bytree` | `0.8` | 특정 lag/피처 의존 완화 |
| `min_p95_half_width_mw` | `500` | 밴드 과소폭 방지 |

운영 판단:

- hyperparameter를 자주 흔들기보다 먼저 데이터 소스, lag regime, post-processing carryover를 점검합니다.
- 특정 하루의 shape를 맞추기 위해 모델 복잡도를 올리는 수정은 피합니다.
- 신규 피처는 전체 MAE뿐 아니라 시간대별 WAPE/RMSE와 shape 부작용을 함께 봅니다.

후보 실험에서는 `forecast.training_window_days`, `forecast.n_estimators`, `forecast.learning_rate`, `forecast.lightgbm_params`를 선택적으로 지정할 수 있습니다. 이 값들은 Challenger 재현 실험용이며 현재 운영 설정에는 활성화되어 있지 않습니다. `training_window_days`는 최소 90일이고, `lightgbm_params`는 코드에서 허용한 규제·복잡도 파라미터만 받습니다. 값을 바꿔도 같은 cutoff의 Champion replay와 28/56/84일 검증을 모두 다시 통과하기 전에는 운영 모델에 반영하지 않습니다.

---

## 4. 전체 피처 카탈로그

통합 q50, lag-24 잔차, q025/q975 모델은 63개 피처를 사용합니다. 비영업일 전용 q50은 출처 민감 변화량 4개를 제외한 59개를 사용합니다. 현재 구현은 LightGBM에 `categorical_feature`를 명시적으로 넘기지 않고 대부분 numeric matrix로 학습합니다. 따라서 아래의 "논리 타입"은 사람이 해석하는 의미이고, "모델 입력 타입"은 실제 모델에 들어가는 형태입니다.

### 캘린더

| No. | 피처명 | 논리 타입 | 모델 입력 타입 | 출처 | 의미 | 운영 메모 |
|---:|---|---|---|---|---|---|
| 1 | `hour` | categorical-like integer | Integer/Numeric | timestamp | 0-23시 | 하루 수요 리듬의 핵심 |
| 2 | `dayofweek` | categorical-like integer | Integer/Numeric | timestamp | 요일 | 평일/주말 패턴 반영 |
| 3 | `month` | categorical-like integer | Integer/Numeric | timestamp | 월 | 계절성 반영 |
| 4 | `is_holiday` | binary flag | Integer/Numeric | `jpholiday` | 일본 공휴일 여부 | 공휴일 수요 변화 반영 |
| 5 | `is_weekend` | binary flag | Integer/Numeric | timestamp | 토/일 여부 | 비영업일 패턴 반영 |
| 6 | `is_non_business_day` | binary flag | Integer/Numeric | weekend or holiday | 주말/공휴일 통합 flag | 영업/비영업 전환의 핵심 gate |

### Lag 및 rolling 통계

| No. | 피처명 | 논리 타입 | 모델 입력 타입 | 출처 | 의미 | 운영 메모 |
|---:|---|---|---|---|---|---|
| 7 | `lag_24h` | continuous lag | Float/Numeric | actual cache | 전날 같은 시간 수요 | 강한 단기 관성. 영업/비영업 전환 때 오염 가능 |
| 8 | `lag_48h` | continuous lag | Float/Numeric | actual cache | 이틀 전 같은 시간 수요 | 전날이 비정상일 때 보완 |
| 9 | `lag_168h` | continuous lag | Float/Numeric | actual cache | 1주 전 같은 시간 수요 | 요일 패턴 반영. 공휴일/날씨 차이에 취약 |
| 10 | `lag_336h` | continuous lag | Float/Numeric | actual cache | 2주 전 같은 시간 수요 | 안정적 계절/요일 기준 |
| 11 | `roll_4w_mean` | rolling statistic | Float/Numeric | actual cache | 최근 4주 같은 요일/시간 평균 | 안정적 기준선 |
| 12 | `roll_4w_std` | rolling statistic | Float/Numeric | actual cache | 최근 4주 변동성 | 패턴 불안정성 신호 |

### 휴일/영업일 보정

| No. | 피처명 | 논리 타입 | 모델 입력 타입 | 출처 | 의미 | 운영 메모 |
|---:|---|---|---|---|---|---|
| 13 | `lag_last_biz_hour` | continuous lag | Float/Numeric | actual + calendar | 직전 영업일 같은 시간 수요 | 연휴 후 평일 복귀 보완 |
| 14 | `lag_last_nonhol_hour` | continuous lag | Float/Numeric | actual + calendar | 직전 비공휴일 같은 시간 수요 | 공휴일 영향 완화 |
| 15 | `consec_holiday_len` | ordinal count | Integer/Numeric | calendar | 직전 연속 휴일 길이 | Golden Week/연휴 후 복귀 감지 |
| 16 | `days_since_holiday_end` | ordinal count | Integer/Numeric | calendar | 휴일 종료 후 경과일 | 복귀 첫날/둘째날 분리 |
| 17 | `major_holiday_season` | categorical-like integer | Integer/Numeric | date range | GW/Obon/New Year zone | 대형 연휴 주변 특수 패턴 |

### 기상/환경

| No. | 피처명 | 논리 타입 | 모델 입력 타입 | 출처 | 의미 | 운영 메모 |
|---:|---|---|---|---|---|---|
| 18 | `temp_c` | continuous weather | Float/Numeric | JMA/AMeDAS | 기온 | 냉난방 수요의 기본 driver |
| 19 | `cooling_degree` | continuous derived | Float/Numeric | derived | `max(0, temp_c - 22)` | 여름 냉방 수요 반영 |
| 20 | `heating_degree` | continuous derived | Float/Numeric | derived | `max(0, 18 - temp_c)` | 겨울 난방 수요 반영 |
| 21 | `apparent_temp_c` | continuous weather | Float/Numeric | humidity-derived | 체감온도 | 습도 영향 반영 |
| 22 | `apparent_cooling_degree` | continuous derived | Float/Numeric | derived | 체감온도 기반 냉방 degree | 고습 냉방 수요 보완 |
| 23 | `temp_anomaly_7d` | continuous delta | Float/Numeric | weather history | 최근 7일 평균 대비 기온 편차 | 갑작스런 더위/추위 감지 |
| 24 | `temp_anomaly_doy` | continuous delta | Float/Numeric | month/hour baseline | 계절 기준 기온 편차 | 계절 대비 이상 기온 감지 |
| 25 | `temp_delta_24h` | continuous delta | Float/Numeric | weather lag | 전날 같은 시간 대비 기온 변화 | `lag_24h` 신뢰도 조절 |
| 26 | `cooling_delta_24h` | continuous delta | Float/Numeric | weather lag | 전날 대비 냉방 degree 변화 | 어제 수요 관성 보정 |
| 27 | `temp_delta_168h` | continuous delta | Float/Numeric | weather lag | 전주 같은 시간 대비 기온 변화 | `lag_168h` 신뢰도 조절 |
| 28 | `cooling_delta_168h` | continuous delta | Float/Numeric | weather lag | 전주 대비 냉방 degree 변화 | 주간 패턴의 날씨 차이 반영 |
| 29 | `temp_delta_1h` | continuous delta | Float/Numeric | weather sequence | 1시간 전 대비 기온 변화 | 오전 상승/오후 하강 방향성 |
| 30 | `temp_delta_2h` | continuous delta | Float/Numeric | weather sequence | 2시간 전 대비 기온 변화 | 단기 방향성 안정화 |
| 31 | `apparent_temp_delta_1h` | continuous delta | Float/Numeric | weather sequence | 체감온도 1시간 변화 | 습도 포함 체감 변화 |
| 32 | `cooling_delta_1h` | continuous delta | Float/Numeric | weather sequence | 냉방 degree 1시간 변화 | 냉방 수요 증가/감소 방향 |
| 33 | `cooling_degree_3h_mean` | rolling weather | Float/Numeric | rolling weather | 최근 3시간 냉방 누적 | 단기 열 관성 |
| 34 | `cooling_degree_6h_mean` | rolling weather | Float/Numeric | rolling weather | 최근 6시간 냉방 누적 | 반나절 열 관성 |
| 35 | `heating_degree_3h_mean` | rolling weather | Float/Numeric | rolling weather | 최근 3시간 난방 누적 | 단기 추위 관성 |
| 36 | `heating_degree_6h_mean` | rolling weather | Float/Numeric | rolling weather | 최근 6시간 난방 누적 | 반나절 추위 관성 |
| 37 | `temp_72h_mean` | rolling weather | Float/Numeric | rolling weather | 72시간 평균 기온 | 건물 열 축적/방열 반영 |
| 38 | `cooling_degree_72h_mean` | rolling weather | Float/Numeric | rolling weather | 72시간 냉방 누적 | 폭염 지속 효과 |
| 39 | `heating_degree_72h_mean` | rolling weather | Float/Numeric | rolling weather | 72시간 난방 누적 | 한파 지속 효과 |

### Interaction 및 lag context

| No. | 피처명 | 논리 타입 | 모델 입력 타입 | 출처 | 의미 | 운영 메모 |
|---:|---|---|---|---|---|---|
| 40 | `business_morning_x_temp_delta_24h` | interaction | Float/Numeric | derived | 영업일 오전 x 전일 대비 기온 변화 | 평일 오전 ramp의 날씨 반응 |
| 41 | `business_morning_x_temp_anomaly_7d` | interaction | Float/Numeric | derived | 영업일 오전 x 최근 7일 대비 기온 편차 | 갑작스런 오전 냉난방 수요 |
| 42 | `business_morning_x_temp_anomaly_doy` | interaction | Float/Numeric | derived | 영업일 오전 x 계절 대비 기온 편차 | 계절 평균 대비 이른 냉난방 |
| 43 | `business_late_afternoon_x_temp_delta_1h` | interaction | Float/Numeric | derived | 영업일 15-18시 x 기온 방향 | 오후 상승/하강 국면 분리 |
| 44 | `business_late_afternoon_x_cooling_delta_1h` | interaction | Float/Numeric | derived | 영업일 15-18시 x 냉방 변화 | 냉방 감소/증가 방향 반영 |
| 45 | `holiday_x_heat` | interaction | Float/Numeric | derived | 연속 휴일 x 더위 | 연휴 중 더운 날의 수요 왜곡 |
| 46 | `post_holiday_x_heat` | interaction | Float/Numeric | derived | 연휴 종료 직후 x 더위 | 복귀일 업무/냉방 spike 보완 |
| 47 | `business_hour_x_post_holiday_heat` | interaction | Float/Numeric | derived | 영업시간 x 연휴 직후 x 더위 | 낮 업무 수요 복귀와 더위 결합 |
| 48 | `lag_24h_dsh` | ordinal context | Integer/Numeric | calendar lag | 전날의 휴일 종료 후 경과일 | 전날 lag의 post-holiday 오염 감지 |
| 49 | `lag_24h_consec` | ordinal context | Integer/Numeric | calendar lag | 전날 기준 연속 휴일 길이 | 전날 lag가 휴일 체제였는지 감지 |
| 50 | `lag_168h_dsh` | ordinal context | Integer/Numeric | calendar lag | 1주 전 휴일 종료 후 경과일 | 전주 lag 오염 감지 |
| 51 | `lag_24h_business_type_mismatch` | binary flag | Integer/Numeric | calendar | 오늘과 전날 영업 타입 차이 | Fri->Sat, Sun->Mon 전환 핵심 |
| 52 | `lag_24h_mismatch_x_business_hour` | interaction | Float/Numeric | derived | mismatch x 영업시간 | 영업시간 차이를 집중 반영 |
| 53 | `recent_same_business_type_mean` | anchor statistic | Float/Numeric | actual history | 최근 같은 영업 타입 평균 | 영업/비영업 anchor |
| 54 | `lag_24h_to_last_biz_gap` | continuous gap | Float/Numeric | derived | 직전 영업일 수요 - `lag_24h` | 휴일 후 평일 복귀 shortfall 감지 |
| 55 | `lag_24h_to_same_business_type_gap` | continuous gap | Float/Numeric | derived | same-business anchor - `lag_24h` | business return guard와 연결 |
| 56 | `lag_24h_gap_x_business_hour` | interaction | Float/Numeric | derived | gap x 영업시간 | 낮 시간대 lag 부족/과열 신호 |
| 57 | `humidity_pct` | continuous weather | Float/Numeric | JMA/AMeDAS or fallback | 상대습도 | 고습 부하 직접 신호 |
| 58 | `discomfort_index` | continuous derived | Float/Numeric | temp + humidity | 습도 기반 불쾌지수 | 덥고 습한 날 수요 신호 |
| 59 | `humidity_delta_24h` | continuous delta | Float/Numeric | weather lag | 전날 같은 시간 대비 습도 변화 | 통합 모델에는 사용, 비영업일 전용 q50에서는 제외 |
| 60 | `discomfort_delta_24h` | continuous delta | Float/Numeric | weather lag | 전날 대비 불쾌지수 변화 | 통합 모델에는 사용, 비영업일 전용 q50에서는 제외 |
| 61 | `business_morning_x_humidity_delta_24h` | interaction | Float/Numeric | derived | 영업일 오전 x 습도 변화 | 통합 모델에는 사용, 비영업일 전용 q50에서는 제외 |
| 62 | `business_morning_x_discomfort_delta_24h` | interaction | Float/Numeric | derived | 영업일 오전 x 불쾌지수 변화 | 통합 모델에는 사용, 비영업일 전용 q50에서는 제외 |
| 63 | `business_daytime_x_discomfort_index` | interaction | Float/Numeric | derived | 영업일 낮 x 불쾌지수 | 고습 낮 시간대 레벨 문맥 |

---

## 5. Inference-only Context & Guard 변수

아래 변수는 LightGBM 학습에는 사용하지 않고, 예측 생성 시점의 진단 및 guard 판단에 사용합니다.

| 변수명 | 용도 |
|---|---|
| `lag_24h_hourly_delta` | 전날 같은 날의 시간별 변화율 |
| `lag_168h_hourly_delta` | 전주 같은 날의 시간별 변화율 |
| `recent_same_business_type_delta_mean` | 최근 같은 영업 타입의 평균 시간별 변화 |
| `recent_same_business_type_delta_q25` | 같은 영업 타입 변화량의 하위 quantile |
| `same_day_latest_actual_hour` | 당일 최신 실측 hour |
| `same_day_latest_actual_mw` | 근거리 가드의 증거로 쓰는 당일 최신 실측 수요 |
| `same_day_latest_hourly_delta` | 최신 당일 실측 기울기 |
| `same_day_recent_hourly_delta_mean` | 최근 당일 실측 평균 기울기 |
| `business_midday_x_lag_24h_delta` | 영업일 점심 x lag24 delta |
| `business_midday_x_recent_delta_mean` | 영업일 점심 x 최근 평균 delta |
| `business_midday_x_recent_delta_q25` | 영업일 점심 x 최근 q25 delta |
| `business_midday_x_same_day_recent_delta_mean` | 영업일 점심 x 당일 최근 기울기 |

전역 학습 피처로 승격하기 전에는 특정 시간대 외 부작용을 반드시 확인해야 합니다.

---

## 6. 후처리 레이어

### 후처리 파이프라인 실행 순서

후처리는 직렬 파이프라인입니다. 앞 단계의 결과가 다음 단계의 입력이 되므로 순서가 예측선 shape에 직접 영향을 줍니다.

```text
Raw LightGBM Forecast
  -> Same-Regime D-1 Level Calibration (D-1 only)
  -> Analogous Day Adjustment
  -> Post-holiday / Timeband Guard
  -> Midday Transition Guard
  -> Localized Shape Spike Guard
  -> Intraday Residual Correction
  -> Observed-hour Preservation (D0, when enabled)
  -> Served Band Normalization / Lead-aware Interval Calibration
  -> Published Forecasts / Issuance Snapshots / Reports
```

현재 `run_batch.py` 기준 stage 이름은 `raw_lgbm`, `same_regime_level_calibrated`, `analog_adjusted`, `post_holiday_guarded`, `midday_guarded`, `localized_shape_guarded`, `pre_calibration`입니다. Intraday 보정은 `pre_calibration` 이후 실행합니다. 그 내부의 최종 shape/ramp 가드는 `shapeGuardDeltaMw`, `rampGuardDeltaMw`로 별도 기록하므로 이 변동을 잔차 이월량만으로 설명하면 안 됩니다.

위 흐름은 서빙 순서이며 모든 근거가 마지막에 기록된다는 뜻은 아닙니다. Same-run operational calibration snapshot은 intraday 보정 중, 관측 시간 보존과 최종 서빙 밴드 구성 전에 기록합니다. 따라서 published/issuance 예측과 same-run stage는 다른 평가 모집단으로 유지합니다. D-1 예측은 당일 intraday 보정을 건너뛰며, 구간 보정 자체는 q50을 바꾸지 않습니다.

| 레이어 | 구현 | 목적 |
|---|---|---|
| Analogous day | `AnalogousDayAdjuster` | 최근 replay 악화로 현재 우회(`analogous_day.enabled: false`)하며, shadow 검토를 위해 stage 측정은 유지 |
| Post-holiday timeband | `PostHolidayTimeBandGuard` | 유사일 보정이 잘못된 방향으로 밀리는 것을 제한 |
| 관측 기반 주말 아침 shape floor | `PostHolidayTimeBandGuard` | 영업유형 mismatch에서 가드 전 연속 두 실측이 예측 수준을 기존 250MW slack 이내로 지지할 때만 동유형 기울기 우선. 그 외 기존 방어 유지 ([9월 13일 계약](model-improvements/model-improvement-2026-09-13-observed-weekend-shape-support.md)) |
| Business return anchor shortfall | `PostHolidayTimeBandGuard` | 예측 shape도 부족할 때만 휴일/주말 lag가 영업일 오전을 과도하게 낮추는 문제 완화 |
| Declining-shape analog uplift cap | `PostHolidayTimeBandGuard` | 일반 영업일 오후에 lag/recent shape와 기상이 모두 상방을 지지하지 않을 때 유사일 양수 shift를 제한 |
| Midday transition guard | `MiddayTransitionGuard` | 영업일 12시 lunch dip이 지나치게 평활화되는 문제 완화 |
| Localized shape spike guard | `LocalizedShapeSpikeGuard` | intraday residual 적용 전에 근거 없는 한 시간짜리 오후 피크를 감쇠 |
| Intraday residual correction | `IntradayResidualCorrector` | 당일 실측 residual을 남은 시간에 보수적으로 반영 |
| Day-boundary carryover | intraday calibration | 자정 경계에서 마지막 진짜 실측 residual을 약하게 이월 |
| Business transition prior | intraday calibration | 실측 부족 구간에서 영업/비영업 전환 prior 적용 |
| Negative residual recovery damping | intraday calibration | 주말 회복 국면에서 음수 residual 전파 과잉 방지 |
| Negative residual continuity floor | intraday calibration | 비영업일 초반 음수 residual이 안정적인 당일 plateau를 최신 실측보다 과하게 낮추는 문제 방지 |
| Near-term negative residual floor | intraday calibration | 과거 지지를 실측 수준과 크기까지 확인된 상승 여유로 제한하며, 음수 보정의 최대 700MW 복원만 허용 ([9월 10일 계약](model-improvements/model-improvement-2026-09-10-observed-support-floor.md)) |
| 연속 하락 시 복원 완화 | 동일 near-term floor | 진짜 실측 두 구간이 모두 하락하고 합계 하락폭이 500MW 이상이며, 미래 모든 구간의 두 과거 delta가 하락을 지지할 때 복원의 25%만 유지. 대상 시간 추가 없음 ([9월 11일 점검](model-improvements/model-improvement-2026-09-11-review-and-sustained-decline.md)) |
| Positive residual slope damping | intraday calibration | 실측 slope 둔화/하락 시 양수 residual 폭주 방지 |
| 실측 기반 저녁 회복 | 비영업일 양수 잔차 감쇠 | 연속 세 실측 잔차가 양수이고 최신/평균 기울기 600/300MW 및 타깃 과거 지지 0 이상일 때, 마지막 실측에서 3시간 이내의 이 감쇠만 생략 ([9월 21일 계약](model-improvements/model-improvement-2026-09-21-observed-evening-recovery.md)) |
| Morning ramp continuity guard | intraday calibration | 영업일 오전 near-term dip 방지 |
| Morning observed ramp floor | intraday calibration | 당일 실측이 이미 강한 오전 ramp를 보였을 때 다음 1~2시간 영업일 오전 예측을 보수적으로 지지 |
| Evening decline continuity guard | intraday calibration | 저녁 하락 국면의 near-term rebound spike와 높은 레벨 overhang 제한 |

후처리 레이어의 기본 원칙:

- TEPCO 예측을 직접 따라가지 않습니다.
- 특정 하루만 맞추는 날짜 하드코딩을 넣지 않습니다.
- cap, shrinkage, max lead time을 둡니다.
- 적용 여부와 MW 효과를 metadata에 남깁니다.

---

## 7. 운영 Config 및 검증 기준

### 주요 config

| 영역 | 설정 (Config Key) | 현재 값 | 운영 가이드 및 튜닝 팁 |
|---|---|---:|---|
| forecast | `lag24_residual_ensemble.weight` | 0.5 | 올리면 전일 대비 잔차 모델을 더 신뢰하고, 내리면 절대수요 모델 성향을 더 유지합니다. 버전 인지 rolling replay와 frozen-origin holdout을 함께 통과할 때만 조정합니다. |
| forecast | `lag24_residual_ensemble.transition_cooling_attenuation` | 활성 | 급격한 냉방 수요 하락 전환에서 lag-24 잔차 영향력을 감쇠합니다. 임계값을 바꾸면 운영 계약이 달라지므로 새 고정 시점 replay가 필요합니다. |
| forecast | `q50_regime_model.weight` | 0.5 | 비영업일 전용 q50 반영 비율입니다. 높이면 주말 레짐 분리가 강해지고, 낮추면 통합 q50 형태를 더 보존합니다. 비영업일 MAE와 shape를 함께 검증합니다. |
| forecast | `q50_feature_view_ensemble` | 활성, 습도 축소 share 0.50, 비영업일 full share 0.40, 500MW cap | 출처가 불안정한 과거 필드 의존도를 줄이되 병렬 view가 중심선을 다시 쓰지 못하게 합니다. 고정 시점 최대오차가 개선될 때만 cap 상향을 검토합니다. |
| forecast | `partial_lag_q50_fallback.lag_unavailable_models_enabled` | true, 비영업일 weight 1.0 | 수요 lag가 없는 D-1 행을 같은 축소 정보 집합으로 학습한 모델에 전달합니다. 끄면 구조적으로 약한 v11 결측 분기로 돌아갑니다. |
| forecast | `same_regime_day_level_calibration` | 3일, shrinkage 0.25, 1000MW cap | 확정된 같은 레짐 일자의 지속적인 일간 bias만 보정합니다. 기간을 늘리면 안정적이고, shrinkage를 높이면 빠르지만 레짐 전환 지연 위험이 커집니다. |
| serving calibration | `same_regime_day_level.max_state_lag_days` | 2일 | 발행일 기준 전체 freshness와 일본 영업일·휴일 달력 기준 같은 레짐 표본의 최신성을 함께 확인합니다. 해당 날짜가 빠지면 보정을 생략하며, 한도를 늘리면 오래된 증거를 허용하게 됩니다. |
| serving calibration | `same_regime_day_level.application`, `require_day_ahead_origin` | `day_ahead_only`, true | D-1 발행 잔차를 D-1 예측에만 사용합니다. 별도 리드 일치 검증 없이 D0 적용이나 D0 seed 허용을 복구하지 않습니다. |
| promotion | `scheduled_challenger_training_enabled`, `retrain_weekday` | false, 0 (월요일) | 기존 ETL의 자동 학습·교체 경로만 끈다. 후보 학습은 [주간 심사](model-promotion-policy.md)에서 별도로 실행한다. |
| promotion | `validation_window_days` | 28 | 평가할 때마다 최근 확정 28일을 사용합니다. 28일마다 한 번 재학습한다는 뜻이 아닙니다. |
| promotion | 절대 품질 상한 | MAE 1000, WAPE 3.0%, shape 750, 최대 오차 6500 MW | 약한 baseline만 이겼지만 운영 품질이 나쁜 모델을 거부합니다. 구간별 상한은 MAE 1500, shape 1100 MW입니다. |
| promotion | 예측 drift 상한 | 평균 900, 시간 최대 2500 MW | 전체 데이터로 학습한 Challenger가 오늘/내일 곡선을 Champion보다 과도하게 바꾸면 승격을 거부합니다. |
| promotion | Champion 상대 gate | MAE 개선 5%, 핵심 구간 퇴행 최대 5% | 기존 모델이 약하거나 절대 상한이 느슨하다는 이유만으로 후보가 통과하지 못하게 합니다. 두 계약은 동일 cutoff에서 재현합니다. |
| promotion | 성능 저하 Champion 복구 | 28일 MAE/WAPE 8% 개선, 56/84일 비퇴행 | 8% 기준은 구간, 최대오차, shape, 정확한 artifact, smoke, drift gate를 모두 통과할 때만 유효하며 이 조건만으로 배포를 승인하지 않습니다. |
| promotion | 복구 shadow 근거 | 72 forecast-hour, 확정 2일 | `metrics/model_shadow_evaluation.json`이 없거나 부족하면 fail-closed입니다. 통과 뒤에도 명시적 승인이 필요합니다. |
| promotion | 고정 시점 복구 | D0·D-1 개발/holdout 4개, 정확한 v11 holdout SHA | 두 실제 Champion holdout이 strict recovery를 통과하고 D0 8%, D-1 20% MAE 개선을 넘을 때만 대규모 drift를 승인합니다. rollback 보존과 명시적 승인은 필수입니다. |
| benchmark | `forecast_vintages` 자격 | 28/84일, coverage 80%, MAE/WAPE 1.10 | 같은 캡처의 TEPCO/모델 값을 사용합니다. RMSE 비율 1.15, 최대오차·구간 비율 1.25, paired bootstrap MAE 비율 상한 1.10도 요구합니다. |
| weather | `cooling_base_temp_c` | 22.0 | 낮추면 냉방 민감도가 빨리 켜지고, 올리면 여름 초입 과대반응을 줄입니다. 계절 전체 backtest로 조정해야 합니다. |
| weather | `heating_base_temp_c` | 18.0 | 올리면 난방 수요 신호가 강해지고, 내리면 겨울철 과민 반응을 줄입니다. |
| weather bias | `min_abs_bias_c` | 1.5 | 낮추면 AMeDAS-JMA 연속성 보정이 자주 켜지고, 높이면 작은 출처 경계 noise를 무시합니다. 너무 낮으면 날씨 noise를 추종합니다. |
| weather bias | `max_abs_bias_c`, `shrinkage`, `decay_per_hour` | 2.5, 0.7, 0.6 | 출처 경계 차이를 제한하고 일부만 반영한 뒤 감쇠합니다. 값을 올리면 빠르게 반응하지만 정상적인 JMA 레짐 변화까지 왜곡할 수 있습니다. |
| interval | `min_p95_half_width_mw` | 500 | 밴드 과소폭 방지 하한입니다. 올리면 안정적으로 보이지만 경보 민감도가 낮아질 수 있습니다. |
| interval | `max_p95_half_width_mw`, `p95_half_width_scale` | 3000, 1.25 | sanity 보정 half-width를 먼저 제한한 뒤 coverage scale을 적용하며 최종 상한은 3,750MW입니다. scale을 낮추면 coverage가 줄고, 높이면 중심선 오차를 넓은 밴드로 가릴 수 있습니다. |
| interval | `max_p95_asymmetry_ratio` | 2.5 | 상단/하단 tail 비대칭을 제한합니다. 낮추면 밴드가 더 대칭적이고, 높이면 모델이 추정한 skew를 더 보존합니다. |
| interval | `rolling_conformal_floor` | 이전 설정 유지, 목표 포함률 95% | 운영에서는 lead-aware 분기가 이전 final-served 집계보다 우선합니다. 사후 공개선 포함률을 고정 발행본 포함률로 해석하거나 이전 모드를 손쉬운 롤백으로 복구하지 않습니다. |
| served interval | `served_interval_calibration` | `lead_aware_conformal_target_width`, 28일, 24표본, 4개 날짜, safety 1.05, 상한 3,750MW | artifact·q50 정책·리드 구간·시간대를 맞춥니다. 필요 표본을 늘리면 가동이 늦어지고, safety를 낮추면 폭과 포함률이 함께 낮아질 수 있습니다. 표본 부족이나 상한 초과 시 native 폭 유지 상태를 명시합니다. 학습 artifact fingerprint와 별도의 정책입니다. |
| intraday | `lookback_hours` | 3 | 짧게 잡으면 최근 변화에 민감하고, 길게 잡으면 안정적이지만 반응이 늦습니다. |
| intraday | `decay_per_hour` | 0.92 | 높이면 residual 영향이 먼 미래까지 남고, 낮추면 근거리 보정 중심이 됩니다. shape 오염이 있으면 낮추는 쪽을 검토합니다. |
| intraday | `max_abs_adjustment_mw` | 1200 | 당일 residual 보정의 하드 상한입니다. 올리면 큰 오차를 빠르게 따라가지만 폭주 위험이 커집니다. |
| intraday | `morning_observed_ramp_floor.max_lift_mw` | 1200 | 당일 실측 ramp 증거가 강할 때만 08~11시 근거리 영업일 오전 예측을 지지합니다. 올리면 갑작스러운 ramp 과소예측에는 강해지지만, 일시적 실측 급등을 과도하게 따라갈 수 있습니다. |
| intraday | `morning_observed_ramp_floor.non_business_floor_basis` | latest | 비영업일 늦은 ramp에서는 최신 slope가 2,000 MW 이상이고 평균 slope가 1,200 MW 이상일 때, 두 구간 평균 대신 최신 실측 slope를 floor 기준으로 씁니다. 주말 오전을 무조건 올리지 않도록 `non_business_max_lift_mw`는 보수적으로 유지합니다. |
| intraday | `morning_observed_anchor_cap.max_reduction_mw` | 1000 | 당일 실측이 이미 모델 과대예측을 보여주고 lag/recent shape가 공개 예측 레벨을 설명하지 못할 때, 가까운 09~13시 예측만 제한합니다. |
| intraday | `morning_observed_anchor_cap.non_business_extension` | enabled, shrinkage 0.75, cap 1000 MW | 08시 또는 09시 비영업일 오전에 최신 음수 residual로 과대예측이 확인된 경우만 observed anchor를 확장합니다. 최신 ramp 4,000MW veto가 실제 늦은 급등을 보호하며 09시 이후에는 자동 인계합니다. |
| intraday | `morning_observed_anchor_cap.support_overhang` | enabled | 최신 관측 residual이 중립이어도 더운 날 09~10시 예측 점프가 관측 ramp support를 크게 초과하면 좁게 cap을 허용합니다. 실제 폭발적 오전 ramp를 누르지 않도록 overhang 임계치는 높게 유지합니다. |
| intraday | `morning_observed_anchor_cap.ramp_veto` | enabled | 최신 당일 ramp가 폭발적으로 강하고, 최근 2구간 평균 ramp도 강하며, shape support가 충분하고 최신 over-forecast가 작을 때 cap을 건너뜁니다. 실제 오전 ramp-up을 보호하되 심각한 과대예측 방어는 유지합니다. |
| intraday | `afternoon_observed_anchor_cap.max_reduction_mw` | 1200 | 당일 오후 실측이 지속적인 과대예측을 보여줄 때, 가까운 14~16시 plateau overhang만 제한합니다. 올리면 미지원 낮 시간대 plateau에 더 빨리 반응하지만 실제 오후 수요 상승을 누를 수 있습니다. |
| intraday | `afternoon_observed_anchor_cap.severe_overforecast` | enabled | 최신 residual과 평균 residual이 모두 크게 음수일 때만 오후 회복 slope veto를 완화합니다. 점심 이후 반등이 있더라도 hot plateau를 cap할 수 있지만, residual 강도와 보수적 slope 상한으로 제한됩니다. |
| intraday | `morning_warm_lag_overreaction_guard.max_reduction_mw` | 800 | 따뜻해진 오전의 lag/기상 상승 신호가 당일 실측으로 확인되지 않을 때 q50 추가 하방 제동을 제한합니다. 올리면 과대예측 반응은 빨라지지만 실제 냉방 ramp를 누를 수 있습니다. |
| intraday | `morning_positive_residual_carryover_damping.damping_factor` | 0.4 | 오전 초반 과소예측에서 생긴 양수 residual이 target slot의 lag/recent 램프 근거 없이 10~13시로 과전파될 때 일부만 통과시킵니다. 낮추면 과전파를 더 빨리 줄이고, 높이면 실제 램프 모멘텀을 더 보존합니다. |
| intraday | `negative_residual_continuity_floor.max_restore_mw` | 900 | 비영업일 예측선이 안정적인 당일 plateau 아래로 밀렸을 때 되돌릴 수 있는 최대치입니다. 올리면 토요일 plateau 보호가 강해지지만 실제 하락을 늦게 반영할 수 있습니다. |
| intraday | `negative_residual_continuity_floor.floor_slack_mw` | 500 | 최신 실측 plateau보다 어느 정도 낮아져야 floor가 개입할지 정하는 버퍼입니다. 낮추면 더 빨리 개입하고, 높이면 명확한 undercut에서만 작동합니다. |
| intraday | `evening_decline_continuity_guard.level_overhang_enabled` | true | 저녁 하락 국면에서 국소 rebound뿐 아니라 높은 레벨로 버티는 overhang도 제한합니다. 더운 저녁의 실제 수요까지 누르는 경우에만 비활성화를 검토합니다. |
| intraday | `ramp_guard.observed_drop_relaxation` | `min_recent_drop_mw=500`, decline support `[2600, 4800, 6500]` | 실측 수요가 의미 있게 하락을 시작했고 대상 시간의 lag/recent delta가 모두 하락을 지지할 때만 마지막 근거리 drop cap을 완화합니다. cap을 올리면 저녁 급락을 더 보존하고, 낮추면 직전 실측 레벨에 더 가깝게 유지합니다. |
| post-processing | `post_holiday_timeband_guard.daytime.lag24_warm_day_weather_allowance_mw_per_c` | 1200 | 오늘이 전날보다 뚜렷하게 더울 때 warm-day lag24 cap에 추가 여유를 줍니다. 올리면 급격한 기온 상승일의 가짜 골짜기를 줄이고, 낮추면 어제 수요 anchor를 더 엄격하게 적용합니다. |
| post-processing | `analogous_day.enabled` | false | 최근 stage replay에서 MAE와 shape가 악화되어 비활성화했습니다. 영업 구분과 시간대별 shadow 결과가 일관되게 좋아진 뒤 다시 켭니다. |
| post-processing | `business_return_anchor_shortfall.min_shape_shortfall_mw` | 800 | 영업일 복귀 anchor 리프트 전에 예측 램프가 최근 같은 영업 타입 램프보다 충분히 부족한지 확인합니다. 낮추면 더 자주 올리고, 높이면 이미 건강한 raw shape를 과하게 돕는 위험을 줄입니다. |
| post-processing | `business_return_anchor_shortfall.observed_overforecast_veto` | `hour>=7`, lead `1..3`, 오차 `>=1200 MW` | 당일 실측이 큰 과대예측을 확인한 뒤 영업일 복귀 추가 리프트만 취소합니다. 오차 임계값을 낮추면 더 자주 개입하고, lead 범위를 늘리면 정상적인 후반 회복까지 누를 위험이 커집니다. |
| post-processing | `business_declining_analog_uplift_cap.max_allowed_shift_mw` | 100 | 두 수요 shape 기준이 정체/하락하고 당일이 전날보다 더 덥지 않을 때 허용할 최대 유사일 양수 shift입니다. 올리면 유사일 residual을 더 신뢰하고, 내리면 raw LGBM에 더 가깝게 유지합니다. |
| post-processing | `localized_shape_spike_guard.max_reduction_mw` | 700 | intraday 보정 전에 근거 없는 단일 오후 피크를 줄일 수 있는 최대치입니다. 올리면 artifact 제거가 강해지고, 내리면 raw/analog 피크 shape를 더 보존합니다. |
| post-processing | `localized_shape_spike_guard.min_neighbor_excess_mw` | 600 | 양쪽 이웃 시간보다 이 값 이상 높을 때만 guard를 평가합니다. 낮추면 작은 artifact도 잡지만 실제 국소 피크를 건드릴 수 있습니다. |
| forecast snapshots | `retention_days` | 21 | 예측선 변화를 사후 분석할 수 있는 공개 snapshot 보관 기간입니다. |
| calibration snapshots | `retention_days` | 14 | 보정 레이어 원인 분석용 내부 snapshot 보관 기간입니다. 너무 짧으면 장애 원인 추적이 어려워집니다. |
| reserve risk | warning | 92% | TEPCO 기준 경고 구간입니다. 낮추면 경고가 많아지고, 높이면 사전 경보성이 약해집니다. |
| reserve risk | critical | 97% | TEPCO 기준 위험 구간입니다. 운영 UI에서는 warning과 명확히 구분해 표시합니다. |

### 승격과 리플레이 해석

- 주간 학습은 읽기 전용 작업에서 수행하며 운영 ETL은 가중치를 자동 교체하지 않는다.
- 기존 ETL 내부 검증의 28일 창과 주간 후보 평가의 27일 표본은 별개다.
- Challenger 학습은 평가 당일의 부분 실측을 제외하고 `target_date` 이전 데이터만 사용합니다.
- 검증은 timestamp 중복을 제거한 `window_days × 24`시간의 완전한 coverage를 요구합니다.
- 오늘·내일 drift는 실제 서빙과 같은 weather/lag 입력에서 48개 유한값을 요구하며, 누락·`NaN`·무한값은 즉시 승격을 거부합니다.
- 고정 시점 검증은 대상일 수요를 제거하고 모의 capture 시점에 알 수 없던 모든 actual을 마스킹합니다. D0와 D-1의 개발·미사용 holdout을 분리 평가합니다.
- `metrics/operational_replay.json`은 실제 서빙된 예측을 평가하고 TEPCO는 외부 참고 지표로만 표시합니다.
- `metrics/forecast_accuracy.json`은 데이터에 마지막으로 남은 TEPCO 값을 사용하므로 참고 scorecard이지 공식 parity 근거가 아닙니다.
- `metrics/forecast_vintage_accuracy.json`이 공식 동일-capture benchmark입니다. 28/84일 lead bucket coverage와 risk·신뢰구간 gate가 완성될 때까지 `collecting`을 유지합니다.
- Stage replay는 날짜별 최신 calibration snapshot을 사용하므로 모든 Intraday 게시 이력을 완전히 복원한 결과가 아닙니다.
- 기본 복구 경로는 shadow 72시간, 확정 2일, 명시적 승인이 없으면 `shadow_required`를 넘지 못합니다. v14-r2 성능 저하 Champion 경로는 대신 고정 시점 보고서 4개, 정확한 v11 holdout 식별자, 엄격한 drift override 기준, rollback 보존과 확정 3일 검토를 요구합니다.
- TEPCO forecast fallback은 lag 연속성에는 사용할 수 있지만 학습 target과 검증 actual에서는 제외합니다.

### 평가 지표

| 지표 | 정의 | 운영 해석 |
|---|---|---|
| MAE | 평균 절대 오차, MW | 직관적인 평균 오차 |
| WAPE | `sum(abs(error)) / sum(actual)` | 하루 수요 scale 대비 오차율 |
| RMSE | 제곱 평균 오차의 제곱근 | 큰 오차 spike에 민감 |
| Max Error MW | 하루 최대 절대 오차 | 운영 리스크 확인 |
| Dominance Hours | TEPCO보다 오차가 작은 시간 수 | 보조 지표 |

### Known Risks

| 리스크 | 증상 | 대응 |
|---|---|---|
| 계절 전환기 | lag와 오늘 기온 regime 불일치 | `temp_delta`, day-level scale 확인 |
| 점심 dip | 12시 bucket이 너무 평평하거나 과도하게 꺼짐 | midday guard와 q25 delta 확인 |
| 저녁 rebound | 실측 하락 중 예측 반등 | evening decline guard 확인 |
| 월요일 오전 | 일요일 lag가 평일 ramp를 낮춤 | business return anchor shortfall 확인 |
| 토요일 오전 | 금요일 lag가 주말 수요를 높임 | business transition prior 확인 |
| 23시 실측 지연 | 전날 마지막 실측 공백 | fallback source flag 확인 |
| TEPCO ZIP 403 | GitHub Actions ETL 실패 | 로컬 ETL 또는 별도 runner 사용 |
| 기상 API 장애 | 온도/습도 NaN 또는 fallback 과다 | `weather_source` 비율 확인 |
| 요청한 재학습 실패 / 오래된 artifact 위험 | 명시적 요청 또는 활성화된 정기 학습 실행이 실패하거나 승인된 contract와 artifact 식별·최신성 상태가 불일치 | 기존 ETL이 모델을 유지해도 주간 심사가 중단된 것은 아니다. 별도 Actions 실행과 보고서를 확인한다. |

---

## 8. 모델 수정 Runbook

### 피처 추가/변경

- `FEATURE_COLS`에 넣을지 inference-only context로 둘지 먼저 결정합니다.
- 학습 피처라면 결측률과 row 감소량을 확인합니다.
- `build_training_features`와 `build_inference_features` 양쪽에서 동일하게 생성되는지 확인합니다.
- 미래 actual이나 확정 후 데이터가 섞이는 leakage가 없는지 확인합니다.
- 전체 MAE뿐 아니라 시간대별 WAPE/RMSE와 shape 부작용을 확인합니다.
- `lgbm-design.md`, 이 문서, 필요한 model-improvement 문서를 갱신합니다.

### Guard 수정

- raw LightGBM forecast를 직접 바꾸는지, residual carryover만 바꾸는지 구분합니다.
- trigger가 특정 날짜/사건 하드코딩이 아닌지 확인합니다.
- cap, shrinkage, max lead hours를 반드시 둡니다.
- 이미 관측된 과거 forecast freeze 정책을 침범하지 않습니다.
- metadata에 `...Applied`, `...MaxMw`, `appliedRegimeReason`이 남는지 확인합니다.
- 단위 테스트와 운영 snapshot을 함께 확인합니다.

### 사고 대응

| 상황 | 먼저 볼 산출물 |
|---|---|
| 예측선이 갑자기 튐 | `reports/internal/operational-calibration/YYYY-MM-DD.json` |
| TEPCO보다 하루 종일 낮음/높음 | `reports/internal/daily-diagnostics/YYYY-MM-DD.json` |
| 점심만 이상함 | forecast snapshot + midday context |
| 저녁 spike | evening guard metadata |
| 오전 ramp 실패 | business return/morning ramp metadata |
| 밴드가 너무 좁음 | `interval_calibration` |
| AI 리포트가 이상함 | `reports/ai/daily/`, generator metadata |

운영 개선의 기본 원칙은 단순합니다. 먼저 데이터 소스와 residual carryover를 의심하고, 그 다음 feature와 guard를 봅니다. 상방 보정은 보수적으로, residual damping은 근거리 중심으로 적용하며, 모든 guard는 설명 가능한 metadata를 남겨야 합니다.
