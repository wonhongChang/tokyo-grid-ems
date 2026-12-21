# LightGBM 예측 모델 설계

> 현재 운영 설계: 캘린더, 래그, 공휴일, 기상 피처와 운영 보정 레이어를 함께 사용하는 LightGBM quantile regression.

언어: [English](../en/lgbm-design.md) · [日本語](../ja/lgbm-design.md)

운영 참고 문서: [모델 운영 명세](model-operations-spec.md)

---

## 당일 예측의 겨울철 한정 시험

기본 당일 모델(B)과 겨울 모델(T)은 모두 2026년 11월 22일까지의 데이터로 학습했습니다. LightGBM 설정을 유지하고 입력만 바꿨습니다. 내일 예측(D-1) 모델과 H1 입력은 그대로입니다.

- T는 습도·불쾌지수·체감온도 관련 피처 10개를 기온 기반 피처 10개로 교체했습니다. 과거 습도를 복원해 학습하지 않습니다. 공통 당일 보정은 해당 발행 시점의 습도를 사용할 수 있습니다.
- 난방에 쓰인 전력을 별도로 측정하는 대신, 기온이 18℃보다 얼마나 낮은지 `max(18 − 기온, 0)`로 표현합니다. 이 값을 1·2·6·24·168시간 전 및 직전 7일 평균과 비교합니다. 나머지 4개 피처는 13℃ 이하로 내려온 정도, 저온 지속(최대 48시간), 48시간 최저 기온에서 회복한 폭, 전날 대비 기온 변화를 반영합니다. 13℃는 학습 자료에서 추정한 기준점이지 가정에서 난방을 켜는 온도를 뜻하지 않습니다.
- 대상일 직전 168시간과 당일 24시간의 기온이 필요합니다. 미래 시간에는 발행 당시 확보한 예보를 사용합니다. 전체 곡선을 직접 예측하며 H1, W 보정, 5분 수요 모델 S를 끼워 넣지 않습니다.

[시험 결과, 모델 식별 정보 및 복귀 절차](model-operations-spec.md)

## 다음 한 시간 예측(H1): SD-Pulse-L/1과 SD-H1-P50

**SD-Pulse-L/1**은 완료된 시간대의 수요, 과거 유사일, 기온과 함께 현재 시간대의 5분 실측 중 최신값과 지금까지의 평균을 사용한다. 예측 대상은 순간 수요가 아니라 다음 한 시간의 평균 수요다. 첫 배포에는 2026-12-11까지 학습한 2026-12-13 버전을 고정하며 일간 예측선과 예측구간은 변경하지 않는다.

**개발용 재생 결과로, 운영 실적이 아니다.** 다음 한 시간 MAE(SD-H1-P50 → L)는 2026-11-29~12-19 동일 발행 287건에서 563.1 → 351.4 MW였다. 주별 모델을 사용했고 월별 ZIP의 5분 값에 10분 수신 지연을 가정했다. 실제 수신 기록을 사용한 2026-12-20 동일 발행 13건에서는 1,473.7 → 350.3 MW였다. 하루만으로 운영 효과를 판단할 수 없다.

**SD-H1-P50(비교·대체용).** 시간 단위 LightGBM(Huber 손실)이 마지막 완료 시간의 평균 수요를 기준으로 다음 시간까지의 변화를 예측한다. 직전 두 시간 변화, 달력·일본 공휴일·발행 시계를 사용하며, 직접 추정값과 같은 실행의 기존 8월 모델 보정값을 50:50으로 평균한다. 새 D0를 발행할 때도 이 입력은 유지하고, 성적은 실제 공개한 D0와 비교한다. 5분 입력은 쓰지 않는다. H1 입력 기준 모델의 학습 종료 경계는 2026-08-01이다.

과거 재생(2026-10-15~2026-11-27): 44일의 시작 전 발행 651건에서 MAE 594.7 → 445.6 MW, 40/44일 개선. 운영 실적이 아닌 개발 자료 결과다. 한 점을 일간 선에 연결하면 인접 시간의 변화량 오차가 커져 별도로 표시한다. 기록된 구간 폭은 Champion에서 가져온 것으로 독립 보정된 구간이 아니다.

## 시스템에서의 역할

이 모델은 Tokyo Grid EMS의 시간별 전력 수요를 예측합니다.

- 오늘 예측
- 내일 예측
- 대시보드의 예측 밴드
- 이상탐지에서 사용하는 기대 수요

LightGBM을 사용할 수 없거나, 학습 데이터가 부족하거나, 예측 중 오류가 나면 `baseline_dow_hour_mean` 통계 모델로 fallback합니다.

---

## 모델 구조

운영 v14-r2 artifact는 절대수요 quantile 모델 3개와 lag-24 잔차, 비영업일 레짐, source-robust feature view, lag가 없는 D-1 추론을 위한 q50 보조 모델을 포함합니다.

| 모델 | 역할 |
|---|---|
| q025 | p95 하단 구간 추정 |
| q50 | 중심 예측값 |
| q975 | p95 상단 구간 추정 |
| q50 lag24 residual | `actual_mw - lag_24h`의 중앙값 추정 |
| q50 non-business | 토요일·일요일·공휴일 중심선의 보조 추정 |
| q50 source views | 과거 습도 delta 등 출처가 불안정한 필드를 제외한 병렬 추정 |
| q50 lag-unavailable | 아직 확정되지 않은 수요 lag 없이 생성하는 D-1 추정 |
| q50 lag-unavailable non-business | 같은 D-1 정보 집합을 쓰는 주말·공휴일 전용 추정 |

일반 D0 행의 q50은 절대수요, `lag_24h + 예측 잔차`, 비영업일 전용 구조를 유지합니다. 두 개의 source view가 과거에 희소한 습도와 단기 기상 필드 의존도를 낮추며, 최종 변화량은 기존 중심선에서 최대 500MW로 제한됩니다.

D-1 시점에는 대상일의 `lag_24h`와 최근 영업 타입 수요가 정의상 아직 없을 수 있습니다. v14-r2는 이런 행을 감지해 확정되지 않은 수요 lag 피처 6개와 발행 시점에 일관되게 재구성할 수 없는 기상 입력을 제외한 전용 모델을 사용합니다. 비영업일 specialist는 가중치 1.0을 사용합니다. 별도의 same-regime calibrator는 최근 확정 3일 잔차의 25%를 +/-1,000MW 안에서 반영하고 대상일은 학습에서 제외합니다.

대시보드는 최종 q50을 예측선으로 사용합니다. 모델의 native q025/q975 밴드는 sanity 보정과 1.25배 폭 확대를 거치며, 확대 전 반폭 상한은 3,000MW, 확대 후 상한은 3,750MW입니다.

최종 서빙에는 `served_interval_calibration`의 `lead_aware_conformal_target_width` 모드를 적용합니다. 최근 28일의 호환되는 사전 발행 이력을 리드 구간과 대상 시간대로 나누며, 유효한 집계에는 최소 24표본·4개 날짜가 필요합니다. 같은 레짐/전체 레짐 중 유효한 오차 q95의 큰 값에 safety 1.05를 곱해 p95 반폭을 대칭으로 대체합니다. 근거 부족·비호환 또는 필요 반폭 3,750MW 초과 시 native 밴드의 정규화·상한 처리를 유지합니다. 이미 관측된 시간의 밴드는 발행 정책에 따라 보존할 수 있습니다. p99 스타일 구간은 휴리스틱으로 파생하며, 구간 처리는 q50을 바꾸거나 실측 포함률 95%를 보장하지 않습니다. 자세한 조건은 [서빙 보정 계약](model-improvements/model-improvement-2026-09-09-serving-calibration-contracts.md)을 참고합니다.

최소 학습 데이터:

```text
90일 * 24시간
```

조건을 만족하지 못하면 baseline으로 돌아갑니다.

---

## 피처

피처 엔지니어링은 `python/forecast/feature_builder.py`에 있습니다.

| 그룹 | 예시 | 이유 |
|---|---|---|
| 캘린더 | 시간, 요일, 월, 주말, 공휴일 | 일/주 단위 수요 리듬 반영 |
| 래그 | 24h, 48h, 168h, 336h | 전력 수요의 관성 반영 |
| 롤링 통계 | 최근 4주 같은 요일/시간 평균과 표준편차 | 안정적인 과거 기준 제공 |
| 공휴일 보정 | 직전 평일, 연속 휴일 수, 휴일 종료 후 경과일 | 연휴 직후 과소예측 완화 |
| 기상 | 기온, 습도, 체감온도, 불쾌지수, 설정 가능한 냉방/난방 degree, 기온 이상치, 1시간/2시간/24시간/168시간 기온·냉방 변화량, 24시간 습도/불쾌지수 변화량, 3시간/6시간/72시간 열 관성 | 냉난방 수요, 고습 체감 부하, 기상 변화 방향, 전일/전주 대비 레짐 변화 반영 |
| 교호작용 | holiday x heat, post-holiday x heat | 골든위크 이후 복귀 수요 보정 |
| 영업/기상 교호작용 | business-morning x 기온/습도/불쾌지수 변화, business-daytime x 불쾌지수, late-afternoon x 기온·냉방 변화 | 오전 램프업, 고습 낮 부하, 오후 냉방 둔화, 같은 기온에서도 상승기/하강기가 다른 수요 패턴 반영 |
| 래그 컨텍스트 | lag_24h_dsh, lag_24h_consec, lag_168h_dsh, lag_24h 영업/비영업 mismatch, 최근 같은 영업타입 평균, lag-to-anchor gap | 래그값이 휴일 수요에 오염됐거나 영업/비영업 경계를 건넜는지 알려줌 |

통합 q50, lag-24 잔차 및 밴드 모델은 63개 피처를 사용하고, 비영업일 전용 q50은 그중 59개를 사용합니다.

냉방/난방 degree의 기준온도는 `config.yaml`에서 설정합니다.

```yaml
weather_features:
  cooling_base_temp_c: 22.0
  heating_base_temp_c: 18.0
```

기상 보강은 최근 관측에 JMA AMeDAS를 우선하고 공백은 Open-Meteo archive로 보완합니다. 오래되거나 넓은 범위의 과거 조회는 Open-Meteo archive를 직접 사용합니다. 미래 기온은 JMA 공식 예보를 사용하며, Open-Meteo JMA는 해당 기온을 덮어쓰지 않고 습도만 보완합니다. 습도는 짧은 AMeDAS persistence, Open-Meteo JMA, 계절 평균 순서로 보완합니다. 공식 예보 취득 실패 시 ETL의 예보 확장은 기존 캐시를 유지하며 Open-Meteo 예보 기온으로 대체하지 않습니다. 첫 당일 JMA 예보가 최근 AMeDAS 추세와 크게 단절되면 cap과 decay가 있는 연속성 보정을 메모리의 모델 입력에만 적용합니다.

`temp_delta_24h`와 `cooling_delta_24h`는 오늘 날씨가 어제 같은 시간과 달라졌을 때, 전날 수요 lag를 얼마나 믿을지 모델에 알려주는 피처입니다. `temp_delta_168h`와 `cooling_delta_168h`는 전주 같은 시간대 수요에 대해 같은 역할을 합니다. `temp_delta_1h`, `temp_delta_2h`, `apparent_temp_delta_1h`, `cooling_delta_1h`는 단기 기상 변화 방향을 반영합니다. `cooling_degree_3h_mean`, `cooling_degree_6h_mean`, `heating_degree_3h_mean`, `heating_degree_6h_mean`, `temp_72h_mean`, `cooling_degree_72h_mean`, `heating_degree_72h_mean`은 지속적인 더위나 추위의 누적 효과를 반영합니다. `apparent_temp_c`와 `apparent_cooling_degree`는 데이터 소스가 체감온도를 제공할 때 이를 보완 신호로 사용합니다.

`humidity_pct`, `discomfort_index`, `humidity_delta_24h`, `discomfort_delta_24h`는 습하고 더운 날의 체감 부하를 체감온도에만 의존하지 않고 직접 제공합니다. 24시간 변화량은 fallback 습도 noise가 모델을 지배하지 않도록 clipping합니다.

`business_morning_x_temp_delta_24h`, `business_morning_x_temp_anomaly_7d`, `business_morning_x_temp_anomaly_doy`는 평일 오전 램프가 기상 레짐 변화에 반응하도록 돕습니다. `business_morning_x_humidity_delta_24h`, `business_morning_x_discomfort_delta_24h`, `business_daytime_x_discomfort_index`는 습한 오전과 습한 낮 시간대 문맥을 직접 추가합니다. `business_late_afternoon_x_temp_delta_1h`와 `business_late_afternoon_x_cooling_delta_1h`는 오후 기온 상승 국면과 하강 국면을 같은 수요 상태로 보지 않도록 돕습니다.

`lag_24h_business_type_mismatch`와 `lag_24h_mismatch_x_business_hour`는 금요일→토요일, 일요일→월요일처럼 전날 lag가 영업/비영업 경계를 건너는 경우를 모델에 알려줍니다. 특히 낮 시간대 업무 수요 차이를 조심해서 보게 하는 신호입니다. `recent_same_business_type_mean`, `lag_24h_to_last_biz_gap`, `lag_24h_to_same_business_type_gap`, `lag_24h_gap_x_business_hour`는 최근 같은 영업 타입의 같은 시간대 평균과 gap 기준선을 제공합니다.

`lag_24h_hourly_delta`, `lag_168h_hourly_delta`, `recent_same_business_type_delta_mean`, `recent_same_business_type_delta_q25`, 당일 최신 실측 시간/기울기, 점심 전환 interaction context는 내부 진단과 국소 shape guard를 위한 추론 전용 context로 생성합니다. 검증 결과 전역 hourly-delta를 학습 피처에 넣으면 무관한 오전 시간대까지 흔들 수 있어 LightGBM 학습 피처에는 포함하지 않았습니다.

---

## Intraday 보정

`python/forecast/intraday_correction.py`는 당일 실측이 쌓이면 남은 시간의 예측을 보정합니다.

```text
residual = actualMw - modelForecastMw
```

최근 실측 잔차를 평균내고, shrinkage와 최대 보정폭 제한을 적용한 뒤, 미래 시간으로 갈수록 보정 강도를 줄입니다.

현재 intraday 보정은 단순 잔차 이월만이 아니라 다음 운영 보정 레이어를 포함합니다.

- TEPCO 예측 fallback 행을 건너뛰는 날짜 경계 잔차 이월
- 과열된 lag와 더 낮아진 당일 기온이 충돌할 때의 day-level scale bias
- 영업/비영업 전환 prior와 실측 기반 전환 보정
- 과열된 주말 램프를 올리지 않도록 하는 positive residual mitigation
- 비영업일 수요가 anchor로 회복될 때 음수 잔차 전파를 줄이는 negative residual recovery damping
- 실측 수요가 꺾일 때 양수 잔차 전파를 줄이는 positive residual slope damping
- 영업일 오전 근거리 dip을 막는 morning ramp continuity guard
- 저녁 하락 국면에서 근거리 반등 spike를 제한하는 evening decline continuity guard

시간별 residual carry-over와 guard metadata는 operational calibration snapshot에 저장되어 일일 AI/Ops 리포트가 예측선 변화를 설명할 수 있게 합니다.

늦은 실측 보강 workflow는 23:50 JST에 예약되어 있습니다. 실제 실행 시에도 마지막 23:00 실측이 없으면 TEPCO 예측값을 표시된 임시 입력으로 사용할 수 있습니다.

```json
{
  "actualSource": "tepco_forecast_fallback"
}
```

이 값은 운영 예측 입력에는 쓰지만, 모델 검증 지표와 이상탐지의 실측 판정에서는 제외합니다.

---

## 주간 고온 보호 보정

`python/forecast/adjustment.py`는 intraday 보정 전에 보수적인 후처리 보호 장치를 적용합니다. 영업일에 같은 시간대 168시간 래그가 휴일 또는 주말을 가리키고, 현재 주간 기온 편차가 높은 경우 유사일 보정이 낮 시간대 예측을 아래로 끌어내리지 못하게 막습니다. 또 휴일 래그가 없어도 계절 대비 따뜻한 평일 낮에는 더 작은 일반 고온 guard를 적용합니다. 비영업일의 더위 효과는 수동 상향 guard가 아니라 LightGBM 날씨 피처에 맡깁니다.

같은 후처리 단계에는 `LocalizedShapeSpikeGuard`도 포함됩니다. 이 가드는 점심 가드 이후, intraday 보정 이전에 작동하며, 주변 시간과 lag shape, 최근 같은 영업 타입 shape, 당일 실측 기울기, 기상 delta가 실제 국소 피크를 지지하지 않을 때만 한 시간짜리 오후 spike를 감쇠합니다.

자세한 사고 분석, 구현 내용, 검증 결과는 [2026-05-13 주간 고온 보호 보정](model-improvements/model-improvement-2026-05-13-daytime-heat-guard.md)에 정리했습니다.

후속 일반화 내용은 [2026-05-14 따뜻한 낮 시간대 과소예측 보정](model-improvements/model-improvement-2026-05-14-warm-daytime-bias-guard.md)에 정리했습니다.

피처 측면의 후속 개선은 [2026-05-14 전주 대비 기온 변화 피처](model-improvements/model-improvement-2026-05-14-lag-temperature-regime-features.md)에 정리했습니다.

다음 피처 개선은 [2026-05-15 전일 대비 날씨 변화와 체감온도 피처](model-improvements/model-improvement-2026-05-15-24h-weather-apparent-features.md)에 정리했습니다.

주말/평일 전환 개선은 [2026-05-16 영업 타입 전환 lag 피처](model-improvements/model-improvement-2026-05-16-business-type-lag-features.md)에 정리했습니다.

12:00 시간 전환 개선은 [2026-05-20 점심 시간대 전환 guard](model-improvements/model-improvement-2026-05-20-midday-transition-features.md)와 [2026-05-27 점심 전환 가드 재활성화](model-improvements/model-improvement-2026-05-27-midday-transition-guard-reenabled.md)에 정리했습니다.

최신 운영 보정 및 데이터 연속성 레이어는 [2026-05-25 영업일 복귀 anchor 부족분 가드](model-improvements/model-improvement-2026-05-25-business-return-anchor-shortfall.md), [2026-05-25 양수 잔차 슬로프 감쇠](model-improvements/model-improvement-2026-05-25-positive-residual-slope-damping.md), [2026-05-27 오전 램프 연속성 가드](model-improvements/model-improvement-2026-05-27-morning-ramp-continuity-guard.md), [2026-05-27 저녁 하락 연속성 가드](model-improvements/model-improvement-2026-05-27-evening-decline-continuity-guard.md), [2026-05-30 음수 잔차 연속성 floor](model-improvements/model-improvement-2026-05-30-negative-residual-continuity-floor.md), [2026-06-03 예측 구간 상단 tail 안정화](model-improvements/model-improvement-2026-06-03-forecast-interval-tail-sanity-guard.md), [2026-06-04 오전 warm-lag 과반응 가드](model-improvements/model-improvement-2026-06-04-morning-warm-lag-overreaction-guard.md), [2026-06-05 오전 양수 잔차 carryover 감쇠](model-improvements/model-improvement-2026-06-05-morning-positive-carryover-damping.md), [2026-06-07 actual JSON 캐시 영속화](model-improvements/model-improvement-2026-06-07-actual-cache-persistence.md), [2026-06-11 습도/불쾌지수 피처와 국소 shape spike 가드](model-improvements/model-improvement-2026-06-11-humidity-discomfort-shape-spike-guard.md), [2026-06-12 오전 실측 램프 floor와 밴드 tail 축소](model-improvements/model-improvement-2026-06-12-morning-ramp-floor-and-band-tail-tightening.md), [2026-06-13 비영업일 analog 및 carryover 가드](model-improvements/model-improvement-2026-06-13-non-business-analog-and-carryover-guards.md)에 정리했습니다.

비영업일 전용 q50 구조와 승격 검증은 [2026-07-31 비영업일 레짐 q50 앙상블](model-improvements/model-improvement-2026-07-31-regime-aware-non-business-q50.md)에 정리했습니다.

v13 영업 전환 계약, 기상 출처 연속성 replay와 당시 승격 상태는 [2026-08-04 영업 전환일 냉방 감쇠와 기상 연속성 보강](model-improvements/model-improvement-2026-08-04-transition-cooling-and-weather-continuity.md)에 정리했습니다.

폐기한 v14-r1 경로는 [2026-08-21 v14 Champion 보존형 보정](model-improvements/model-improvement-2026-08-21-v14-champion-preserving-calibration.md)에, 운영 계약과 고정 시점 근거는 [2026-08-21 v14-r2 출처 강건형 다음날 예측 Champion](model-improvements/model-improvement-2026-08-21-v14-r2-source-robust-day-ahead.md)에 정리했습니다.

---

## 학습과 추론 흐름

1. ETL이 TEPCO 월별 ZIP에서 확정 이력 데이터를 읽습니다.
2. 최근 JMA AMeDAS 실측, 과거 Open-Meteo archive 값, JMA 공식 예보 기온, 습도 fallback 필드를 붙입니다.
3. 주간 학습은 읽기 전용 작업에서 수행하며 운영 ETL은 가중치를 자동 교체하지 않는다.
4. 기존 D-1 및 H1 기준 파일은 `web/public/.lgbm_model.pkl`이다. D0는 검증된 별도 파일을 읽는다.
5. 월별 ZIP이 아직 갱신되지 않은 구간은 최근 actual JSON으로 cache를 보강하고 저장해 다음 실행의 lag 연속성을 유지합니다.
6. 오늘 예측을 만들고 intraday residual correction을 적용합니다.
7. 같은 cache로 내일 예측도 만듭니다.
8. 발행 정책에 따라 이미 관측된 시간을 보존하고 최종 밴드를 리드별 보정으로 정규화한 뒤 `web/public/forecast/` 아래에 JSON을 씁니다.

## 분리된 점검·연구·Shadow 경로

- [Review Bundle / read-only batch CLI](review-bundle-cli.md)는 동결된 로컬 입력에서 deterministic 근거를 정리합니다. replay 실행이나 승격 판단을 대신하지 않으며 일반 점검 자동화에 연결되어 있지 않습니다.
- [Learned Intraday Challenger](learned-intraday-challenger.md)와 [Lead-Aware Intraday Shadow](lead-aware-intraday-shadow.md)는 격리된 학습·시간순 검증·전향적 후보 근거 수집을 설명하며, 운영 모델 교체 경로가 아닙니다.
- [Docker Multi-Challenger Shadow](docker-intraday-shadow.md)는 `data` 브랜치의 발행 시점 calibration snapshot, actual, ETL state를 읽습니다. 예측·평가는 shadow 전용 저장소에 남고 공개 예측에 입력되거나 모델을 자동 승격하지 않습니다.

---

## 평가

세 가지 리포트를 생성합니다.

- `metrics/model_backtest.json`: train/test 분리를 지킨 LightGBM vs baseline 오프라인 백테스트
- `metrics/forecast_accuracy.json`: 운영 중 TEPCO 공식 예측과 자체 모델의 오차 비교. MAE, WAPE, RMSE, 우세 시간 수, 최대 오차 리스크를 포함합니다.
- `metrics/operational_replay.json`: 실제 서빙 예측, stage shadow, 밴드 포함률, TEPCO 참고 성능의 rolling 진단

모델 승격 결정과 rolling 검증 근거는 `metrics/model_promotion.json`에 저장합니다.

정상 승격과 성능 저하 Champion의 복구 경로는 [모델 승격 및 성능 저하 Champion 정책](model-promotion-policy.md)에 정리했습니다. 코드는 동일 cutoff 계약 재현, recovery gate, shadow/rollback artifact, 명시적 승인을 구현했으며 matched-vintage TEPCO 이력은 아직 수집 중입니다.

TEPCO 예측은 내부 정보가 반영될 수 있는 강한 기준선입니다. 이 프로젝트의 목적은 TEPCO를 항상 이긴다고 주장하는 것이 아니라, 공개 데이터만으로 만든 모델을 투명하게 비교하고 운영하는 것입니다.
