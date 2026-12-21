# 겨울 D0 운영 기준 및 복귀 절차 (2026/27, JST)

[모델과 SHA-256](../ko/model-operations-spec.md) · [일정 편집 및 웹 조회](calendar-web.md) · [연말 자동 평가](year-end.md) · [Actions](https://github.com/wonhongchang/tokyo-grid-ems/actions)

## 공개 예측의 주인

| 대상 | 실제 결정 | 이력 |
|---|---|---|
| D-1 (내일) | 기존 A, v14-r2-source-robust-day-ahead | 최초 발행 원점과 이후 발행 유지. D0 전환 대상 아님 |
| D0 (오늘) | 2026-12-22~2027-02-28 J10+W/1 조건부, **12/28~1/8은 T+W/1** | 같은 원점의 T+W, T, B, A를 분리. 겨울 종료 뒤 기존 B 경로 |
| 근거리 | H1은 A를 기준으로 SD-H1-P50, 적격 시에만 SD-Pulse-L/1. H2 연구 계약 불변 | 공개 D0 비교값은 실제 서비스 모델. 시간 시작 후 재발행으로 채우지 않음 |
| 평가 | T+W+S는 계속 T+W와 비교 | J10+W와 섞지 않음. 5분 자료는 이 실험 및 기존 L 용도이며 J10의 입력이 아님 |

J10은 T와 동일한 63열 겨울 LightGBM 입력과 학습 설정을 쓴다. 2016-11-23~2026-11-22의 10년 창이며 첫 336시간은 시차 준비용이다. 모델을 새로 학습하는 작업이 아니다. 재학습 후보는 매주 월요일 11:45에 별도로 훈련·심사하고 자동 교체하지 않는다. 매주 공개 모델의 가중치가 갱신되는 것이 아니다.

같은 날 완료 수요가 세 시간 연속 쌓이고 신선도와 이력 조건을 만족해야 W가 향후 최대 여섯 시간에 개입한다. 모델 선택과 실제 W 적용은 별개다. 심야의 `missing_completed_hours`와 `end_of_day`는 정상적으로 나올 수 있다. `fallback_*` 또는 `longFallback`은 오류다.

## 왜 조건부인가

운영 시차를 적용한 과거 27일 동일 6,090행에서 T+W 대비 MAE 930.18 → 820.57 MW, 직전 499.92 → 462.92 MW였다. 같은 목표의 수정으로 절대오차가 커진 부분의 합은 4.33% 증가했다. 과거 원점을 다시 사용한 개발 결과다. 10년 학습창을 구성할 수 있었던 11~12월 06시대 50일 850행 원천 비교는 1,072.42 → 950.44 MW였다. 봄과 여름에는 최대오차가 각각 561.2, 801.5 MW 커져 전 계절 적용 근거가 없다.

과거 두 겨울의 10년 창은 미확인이다. 각 당시까지의 최장 학습 자료로 수행한 12개 대체 검사는 통과했으나 직접 검증으로 바꾸어 쓰지 않는다. 연말의 실제 기업 휴업 범위도 미확인이다. 과거 휴업 모사에서 꼬리 손실과 복귀기 악화가 관측되어 예외는 평가용으로만 기록한다.

## 정규 발행 점검

1. [공개 marker](https://wonhongchang.github.io/tokyo-grid-ems/ops/pages_release.json)의 data SHA와 [data](https://github.com/wonhongchang/tokyo-grid-ems/tree/data)의 같은 커밋을 대조한다. Pages의 `forecast/YYYY-MM-DD.json`에서 `model.version`, `model.artifactSha256`, `model.tracking`을 확인한다. J10은 `v14-r2-d0-j10-20261122`, T는 `v14-r2-d0-heat-20261122`다.
2. `d0Refit.issuedAt`, `d0Refit.j10.served`, `status`, `twSeries`, `longSeries`, `preW`와 원본 스냅샷을 확인한다. `d0Refit.version`은 기존 T/B 대조 계약이다. 그 필드 하나로 공개 모델을 식별하지 않는다. A·B·T·J의 전일 잔차를 분리하며, 첫 J 발행 전의 관측 구간은 J의 발행 이력으로 소급 사용하지 않는다.
3. J의 구간은 해당 모델의 사전 발행 pre-W와 확정 실측만 사용한다. `insufficient_history`면 모델 자체 구간을 쓴다. W는 구간을 평행 이동한다. 기동 모사에서 초기 6일 95% 구간의 실제 포함률은 92.73%였다. 95% 보장으로 안내하지 않는다. T와 B의 기존 대조 리포트는 J의 성능표가 아니다.
4. 스냅샷의 `businessCalendar.version`과 [배포 캘린더](https://wonhongchang.github.io/tokyo-grid-ems/calendar.json)의 버전을 비교한다. 설정 변경 직후라면 다음 정상 발행에서 일치하는지 본다. 기본 판정만 사용하는 학습·과거 재생은 현재 예외 목록의 영향을 받지 않는다.
5. [Intraday Update](https://github.com/wonhongchang/tokyo-grid-ems/actions/workflows/intraday.yml)의 tracking-audit 산출물을 확인한다. Git에 대상 시작 전 동결된 기록이 증거다. Pages 공개 시각이나 미래 성능의 증거와는 구분한다.

## 심사와 복구

- `forecast-audit-*`: 12/22부터 J10+W 대 T+W를 활성/비활성 및 계약별로 구분한다. 7개 확정일·서로 다른 100개 시간 이상에서 누적 또는 최근 7일 MAE나 해로운 수정 손실이 5% 넘게 증가하면 복귀 검토. 선행시간·최대 과대 및 과소·구간 포함률·누락도 확인한다. 숫자가 부족하면 미확인이다. 자동 승격하지 않는다.
- `tracking-*`: T+W+S의 12/22 시작을 초기화하지 않는다. 21개 활성 확정일, 1,000개 적격행, 예정 슬롯 성공률 90% 이상, 기존 일반 심사·직전 정확도·수정 손실·연결·수정 p95 기준을 확인한다. 가장 빠른 검토는 1/12이며 데이터가 모자라면 이후다. 공개 모델이 J10인 기간에도 비교 대상은 동시 계산 T+W다. J10+S 성적이 아니다.
- 잘못된 모델 해시·시각·입력 스키마나 추론 예외가 있으면 J10 경로만 중단한다. 이미 발행한 시간과 증거는 수정하지 않는다. S 또는 추가 평가 오류는 서비스 발행과 별개다. 예측은 정상이지만 Pages만 실패하면 기존 Pages Recovery 또는 Deploy Only를 사용한다. 실측 확정 지연을 재예측으로 메우지 않는다.

| 독립 스위치 | GitHub [Actions 변수](https://github.com/wonhongchang/tokyo-grid-ems/settings/variables/actions) | Windows 운영 루트 기준 파일 |
|---|---|---|
| J10 공개 (기본) | TGEMS_J10_MODE = live | 아래 두 파일 없음 |
| T+W 공개, J10 비교만 | TGEMS_J10_MODE = shadow | data/raw/.j10.shadow |
| J10 완전 중단 | TGEMS_J10_MODE = off | data/raw/.j10.disabled (우선) |
| W 중단, T 경로 복귀 | TGEMS_D0_W = 0 | data/raw/.d0-w.disabled |
| T까지 중단, B 복귀 | TGEMS_D0_WINTER = 0 | data/raw/.d0-winter.disabled |
| 재학습 경로 중단, A 복귀 | TGEMS_D0_REFIT = 0 | data/raw/.d0-refit.disabled |

두 실행기의 설정을 모두 바꾼다. Windows의 파일은 빈 파일이다. 해제할 때 해당 표시 파일만 없애고 GitHub 값을 원복한다. J10만 중단할 때 W를 끄지 않는다. 설정은 다음 실행부터 반영되며 진행 중인 발행을 소급 변경하지 않는다. Windows 릴리스 자체 장애 시 검증을 마친 이전 고정 릴리스의 local_d1_release.ps1로 작업의 실행 경로만 되돌린다. 예약 시각과 운영 루트는 유지한다. 복구 직후에는 모델 ID와 대조열, 캘린더 해시, 오류 필드, 실제 공개 SHA를 다시 확인한다.

발행 원장은 공개 data에 남지만 원본 가중치·개인 연구 폴더와 혼합하지 않는다. ops/forecast-audit 및 ops/d0-shadow는 Pages 패키지에서 제외한다. 연말 비교 계산은 1/8 대상까지, 겨울 비교 산출물은 3/7까지 생성하며 개별 Actions 평가 파일은 60일 보관한다. 장기 판단은 확인한 SHA 및 당시 확정 실측을 함께 보관한다.
