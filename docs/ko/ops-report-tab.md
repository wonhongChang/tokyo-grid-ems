# 운영 리포트 탭 설명

2026-11-26(JST) 대상일부터 새로 생성하는 리포트는 짧은 운영 요약, 펼쳐 보는 상세 근거, 필요한 날만 표시하는 연구 작업표로 구성합니다. 오차는 예측−실측입니다. 공개 예측과 이후 재계산은 한 발행의 연속 보정 단계가 아닙니다.

날짜별 JSON은 기존 필드를 유지합니다. 호환되는 `operationsBrief`가 있으면 새 화면만, 없으면 기존 화면만 표시합니다. 날짜 목록과 리포트는 탭 진입이나 선택 때 캐시를 재검증하며 상시 폴링하지 않습니다. 필수 내용은 Python이 생성합니다. 사용이 허용되고 근거가 있는 경우에만 GPT-6 Luna(none / 4000)의 근거 선택 1회를 언어 간 공유합니다. 응답이 없거나 실패해도 필수 리포트는 남습니다.

GPT-6 Luna가 확인 지점을 골라도 v8 본문 작성자는 Python이다. 새 기록은 `generator.provider=python`이고 `generator.advisory` 및 `operationsBrief.advisoryStatus`가 선택·미채택·미호출·실패를 구분한다. 과거 v8의 일부 기록으로는 실패와 근거 부재를 구분할 수 없다. 정상적인 결정론적 본문은 AI 장애 fallback이 아니다. 실측 확정 여부는 생성 당시 기록이며 24행이 있다는 이유로 추정하지 않는다. 일간 MAE는 사후 비교이지 발행·리드 일치 비교가 아니다. H1은 사전 발행 증명, 같은 확정 실측과 당시 Champion이 있는 대상만 별도 채점하며 표본이 없으면 점수를 표시하지 않는다.

## 일간 결과에서 모델 연구로

일간 해설은 보존된 24개 시간의 실측·공개 예측·오차가 일간 MAE와 일치할 때만 구성합니다. 대표 오차가 난 시간의 **수준과 변화폭**을 나눕니다. 현재 오차 = 직전 오차 + (예측 변화 − 실측 변화)입니다. 같은 방향으로 움직이며 변화폭 차이가 실측 변화폭과 현재 오차의 각각 20% 이내이고 수요 변화가 일간 MAE 이상이면 이전부터 남은 수준 차이를 먼저 설명합니다. 반대 방향, 또는 최대오차의 절반 이상이 같은 방향의 변화폭 차이로 새로 생긴 사례, 피크, 연속 편향도 구분합니다. 두 시각의 최종 공개값은 한 번에 발행한 예측이 아닐 수 있습니다. 다섯 구간의 Champion·TEPCO 비교는 구간별 표에서 확인합니다.

기존 우선 점검·반복 편향이 없고 총 절대오차가 총수요의 1.5% 이내, 매시간 절대오차가 실측의 3% 이내면 안정적으로 설명합니다. 이는 해설 기준이지 운영 판정이 아닙니다. GPT-6 Luna는 24시간 변화와 반복 구간·반례를 고려해 방향 반전 또는 사후 재계산과 비교할 근거를 최대 하나 고릅니다. 선택한 ID와 해석이 일치하지 않으면 추가 해설을 생략합니다.

Pages 전용 `reports/trend.json`은 선택한 리포트의 입력 시점까지 작성된 직전 7일·30일의 24시간 성적이 빠짐없이 있을 때만 해당 기간의 일간 MAE 평균을 계산하는 데 쓰입니다. 대상일은 제외하며 모델이 같다는 뜻은 아닙니다. 최대오차 시각의 수정 효과는 같은 정책의 당일 사전 계산 중 보존된 첫 값과 마지막 값의 절대오차로 확인합니다. 화면 공개 증명이 아니며 사후 재계산과도 다릅니다. 신뢰할 수 있는 달력과 기상 근거가 있을 때만 함께 표시하며 원인을 단정하지 않습니다.

전일 비교에는 선택한 언어의 바로 전날 리포트 한 건만 추가로 읽는다. 두 날짜 모두 대체 실측 없이 24시간 짝이 있고 날짜별 출처가 확인돼야 한다. 전날 리포트가 선택일의 입력 확정 시점보다 늦게 작성됐으면 비교하지 않는다. 빠진 날짜를 최근 목록의 수치나 다른 날로 채우지 않으며, 전일 피크도 당시 근거 행이 검증될 때만 보인다. GPT-6 Luna가 공개선과 재계산 비교를 선택했다면 같은 보존 실행의 절대오차, 연속된 시간대, 가장 가까운 반대 사례를 함께 읽을 수 있다. 이 문맥은 결정론적 대조이지 AI가 알아낸 원인이 아니다. H1과 D-1 정책 시험 성적은 일간 곡선에서 추정하지 않고 동일 발행 조건의 별도 근거로 평가한다.

첫 화면에서 실측 피크, Champion·TEPCO의 평균 절대오차(MW), Champion 오차가 가장 컸던 시각과 방향을 확인한다. 수요 곡선과 0선 기준 오차 막대는 선택한 리포트에 이미 보존된 시간별 근거를 사용한다. 시각을 고르면 원래 표의 해당 행까지 볼 수 있다. 결측은 0으로 그리지 않으며 부분 관측일에 일간 판정을 내리지 않는다. 서로 다른 시점의 최종 공개값을 비교하는 것이므로 발행·리드 일치 검증은 아니다. 재계산, 예측구간, 사전 발행 H1 성적은 별도 모집단이다.

기록된 선택, 모델 ID, 채택된 주장과 근거 링크가 일치할 때만 **GPT-6 Luna** 분석 지원을 표시한다. 생성·호출 정보는 접힌 영역에서 확인한다. 모델의 기여는 확인 지점을 고르는 것이며 원인 확정, 수치 생성, 학습 정답 제공이 아니다.

실측·예측·발행 이력·보정 스냅샷은 [읽기 전용 Review Bundle](review-bundle-cli.md)과 [후보 연구](learned-intraday-challenger.md)에서도 사용한다. 예를 들어 11월 26일 16~18시 반복 편향은 data 리비전, 실측 기준 시각, 리포트의 원본 경로부터 고정한다. 해당 날짜가 포함된 번들에서 기존 CLI의 `hour-review @query --scope primary --date 2026-11-26 --hours 16,17,18 --expand-provenance`로 시작한다. 양의 리드를 맞춘 정상일·반대 부호 사례와 비교하고 원천·보정 전·보정 후는 같은 실행에서만 대조한다. 원 발행·당시 입력이 없으면 사후 재계산으로 채우거나 원인을 단정하지 않는다. 리포트의 정규화 JSON 지문과 번들의 파일 바이트 SHA는 다른 값이다. 화면 조회는 replay를 실행하거나 보존 범위를 바꾸지 않는다.

## v8

### 생성과 비용

- **본문과 운영 판정은 Python이 담당합니다.** `--status-only`는 검증 탭의 `reports/daily/` 요약을 갱신할 수 있지만, 운영 리포트 탭의 v8 본문을 다시 만들지 않습니다.
- **선택적 분석 지원:** 일반 ETL에서 사용하려면 프로젝트 전용 키 `TOKYO_GRID_EMS_OPENAI_API_KEY`와 `OPENAI_DAILY_REPORT_AUTO_ENABLE=true`가 모두 필요합니다. 키와 로컬 `.env`는 저장소에 올리지 마세요.
- 기본적으로 가장 최근 대상일만 검토합니다. 하루치 근거가 완전하고 예측의 발행 시점이나 곡선 모양을 비교할 자료가 있으며 언어·예산 조건을 충족할 때만 GPT-6 Luna(`gpt-6-luna`, `none`, 최대 4,000 출력 토큰)에 요청합니다. 날짜당 요청은 최대 1회이고 자동 재시도는 없습니다. `OPENAI_DAILY_REPORT_TIMEOUT_SECONDS`의 기본값은 90초입니다.
- 공통 실행 예산(`OPENAI_DAILY_REPORT_MAX_CALLS_PER_RUN`, 기본 2)은 상한입니다. v8이 두 번 요청하거나 번역 비용이 별도로 든다는 의미가 아닙니다. Python이 확인한 근거를 최대 1건 채택해 세 언어에서 공유합니다. 미호출·미채택·실패는 본문 생성 실패와 다릅니다.

### 누락된 리포트 복구

기존 일일 자료가 있을 때 저장소 루트에서 다음 명령으로 **API 호출 없이** 누락된 리포트를 생성할 수 있습니다. 로컬 파일과 인덱스를 작성하므로 읽기 전용 미리보기가 아닙니다. ETL이나 게시 작업은 실행하지 않습니다.

```bash
python -m python.eval.ai_daily_report --public-dir web/public --languages ko,en,ja --no-openai
```

전용 CLI는 ETL과 달리 키만으로도 호출할 수 있습니다. 비용을 허용할 때만 `--no-openai` 대신 `--use-openai`를 지정하세요. Windows의 리포트 전용 복구는 전날 실측이 확정된 뒤 별도로 동작하며 `--use-openai --openai-max-calls 2`를 사용합니다.

기본 경로에서는 이미 발행한 날짜별 파일을 유지합니다. 완성된 v8은 AI 호출 실패만으로 다시 쓰지 않습니다. 일부 언어만 누락된 경우에는 이전 입력과 선택을 다시 검증하고, 일치할 때만 추가 호출 없이 복구합니다. 일치하지 않으면 해당 날짜의 보완을 보류합니다.

[생성 조건](../../python/eval/ai_daily_report.py) · [근거 검증과 언어 간 공유](../../python/eval/luna_brief/dashboard.py) · [Windows 복구](../../scripts/local_etl.ps1)

## JSON 경로

운영 리포트 탭이 사용하는 주요 경로입니다.

```text
web/public/reports/ai/daily/index.json
web/public/reports/ai/daily/ko/index.json
web/public/reports/ai/daily/en/index.json
web/public/reports/ai/daily/ja/index.json
web/public/reports/ai/daily/{locale}/YYYY-MM-DD.json
```

루트 경로 `reports/ai/daily/YYYY-MM-DD.json`는 하위 호환용 한국어 리포트입니다.

## 이전 v5 리포트 읽기

보관된 v5의 서술형 본문과 번역 방식입니다. 원인과 개선안은 당시의 가설이지 검증된 결론이 아닙니다. 아래의 영문 생성·번역 단계와 설정은 v8에 적용되지 않습니다.

<details>
<summary>v5의 생성 과정과 화면 구성 보기</summary>

## 화면의 목적

이 탭의 목적은 모델 예측 결과를 운영 관점에서 복기하는 것입니다.

- 전날 모델과 TEPCO 예측의 성능 차이를 요약
- 가장 크게 빗나간 시간대와 time band를 표시
- lag, 날씨, 영업일/비영업일 전환, intraday 보정 레이어와 관련된 원인 가설을 제시
- 다음 모델 개선 후보를 자동 적용이 아닌 검토 항목으로 남김

운영 리포트는 예측 모델을 직접 바꾸지 않습니다. 화면에 표시되는 해설과 추천은 분석 참고용입니다.

---

## 데이터 생성 흐름

운영 리포트는 ETL 실행 시점에 생성됩니다.

```text
TEPCO CSV / forecast JSON / actual JSON
  -> reports/daily/YYYY-MM-DD.json
  -> reports/internal/daily-diagnostics/YYYY-MM-DD.json
  -> reports/internal/operational-calibration/YYYY-MM-DD.json
  -> reports/ai/daily/{ko,en,ja}/YYYY-MM-DD.json
  -> Dashboard Ops Report tab
```

기본적으로 최신 확정 일자, 보통 어제 데이터만 OpenAI 리포트 생성 대상입니다. 같은 날짜/언어 리포트가 이미 있으면 다시 생성하지 않아 API 비용이 반복 발생하지 않습니다.

Intraday/status-only 실행은 오늘 데이터와 예측선을 갱신하지만, 운영 리포트 본문은 다시 쓰지 않습니다.

---

## 리포트 생성 방식

운영 리포트는 두 가지 방식으로 생성될 수 있습니다.

| 방식 | 조건 | 설명 |
|------|------|------|
| deterministic fallback | OpenAI 키가 없거나 호출하지 않을 때 | Python 규칙 기반으로 성능 지표와 주요 오차를 요약 |
| OpenAI 해설 | `TOKYO_GRID_EMS_OPENAI_API_KEY`가 있을 때 | 압축된 fact packet을 바탕으로 자연어 원인 분석과 개선 후보를 생성 |

OpenAI를 사용하는 경우에도 성능 수치, 입력 파일 참조, 데이터 품질 정보, 커버리지 구분, stage attribution, controller diagnosis, band quality는 Python 코드가 고정합니다. OpenAI는 이 숫자들을 다시 계산하지 않고 해설 레이어만 생성합니다.

---

## 오차 방향 규칙

리포트 생성기는 OpenAI가 문장을 작성하기 전에 fact packet에 부호 방향을 명시합니다.

- `modelErrorMw = modelForecastMw - actualMw`
- `modelBiasMw = mean(modelForecastMw - actualMw)`
- 양수는 과대예측, 즉 예측값이 실측보다 높은 상태입니다.
- 음수는 과소예측, 즉 예측값이 실측보다 낮은 상태입니다.

OpenAI가 이 부호 규칙과 충돌하는 원인 가설을 반환하면, 해당 가설은 폐기하고 deterministic 문구로 fallback합니다.

---

## 다국어 처리

OpenAI 리포트는 비용과 품질을 위해 2단계로 처리합니다.

1. 영어 마스터 분석 생성
2. 영어 마스터를 기준으로 한국어/일본어 현지화

v5에 사용한 모델 설정 예시:

```text
OPENAI_DAILY_REPORT_MODEL=gpt-4o-mini
OPENAI_DAILY_REPORT_LOCALIZATION_MODEL=gpt-4o-mini
```

번역이 실패하거나 timeout되면 해당 언어 경로는 영어 마스터 본문을 보여주며, JSON에는 다음 상태가 기록됩니다.

```json
{
  "contentLanguage": "en",
  "generator": {
    "localizationStatus": "fallback_en",
    "localizationFallback": "en"
  }
}
```

UI는 이 상태를 감지해 "영어 원문 표시" 배지를 보여줍니다.

---

## 주요 UI 구성

### 1. 헤더

선택된 날짜, 리포트 생성 방식, 심각도, 모델 판정 결과를 표시합니다.

- `provider: "fallback"`: 시스템 자동 진단
- `provider: "openai"`: AI 운영 분석
- `contentLanguage !== language`: 영어 원문 fallback 표시

### 2. 요약 카드

모델과 TEPCO의 주요 성능 지표를 비교합니다.

- MAE
- WAPE
- RMSE
- 최대 오차
- TEPCO 대비 성능 우위 시간 수

전력 단위는 UI locale의 표시 규칙을 따릅니다. 일본어 UI에서는 TEPCO 기준에 맞춰 `万kW`를 사용합니다.

### 3. 운영 진단

`diagnosticContext`가 있는 리포트는 운영 진단 요약을 함께 표시합니다.

- 확정 실측 커버리지
- 보정 컨트롤러의 기준 보정량
- 예측 밴드 품질
- 발표 예측선 보존 정책으로 인한 영향

이 영역은 일반 사용자에게 긴 내부 로그를 그대로 노출하기보다, 운영자가 하루의 예측 곡선이 왜 그렇게 보였는지 빠르게 확인할 수 있도록 압축된 요약 카드로 구성합니다. Stage attribution과 freeze 관련 세부값은 접을 수 있는 상세 영역에 둡니다.

### 4. 원인 가설

`rootCauseHypotheses[]`를 카드 형태로 표시합니다. 각 가설은 다음 정보를 포함합니다.

- 제목과 설명
- 메커니즘: 입력 feature, 보정 레이어, 서빙 정책이 오차를 만들 수 있는 경로
- 다음 확인: 코드 수정 전에 확인할 replay, 진단 필드, snapshot
- 관련 시간대
- 관련 feature 또는 보정 레이어
- evidenceStatus
- counterEvidence

`evidenceStatus`는 가설의 근거 품질을 나타냅니다.

| 값 | 의미 |
|----|------|
| `confirmed` | 입력 JSON에 직접적인 보정 플래그나 수치가 있음 |
| `partial` | 지표/피처상 강한 정황은 있지만 직접 플래그는 없음 |
| `not_observed` | 덮어쓰기 구조 등으로 중간 이력을 확인할 수 없음 |

`not_observed`는 confidence를 낮게 표시해, 확인되지 않은 내용을 단정하지 않도록 합니다.

### 5. 개선 후보

`featureRecommendations[]`는 다음에 검토할 수 있는 모델/보정 개선 후보입니다.

중요한 원칙:

```json
{
  "autoApply": false
}
```

즉, 운영 리포트는 개선 방향을 제안할 뿐 자동으로 모델 설정을 바꾸지 않습니다.

UI에서는 각 후보를 다음처럼 실험 티켓에 가까운 형태로 나눠 표시합니다.

- 실험 후보
- 기대 효과
- 주의점
- 검증 방법

따라서 문장은 production command가 아니라 backtest/replay 후보 톤을 유지해야 합니다.

### 6. 날짜 선택 콤보박스

운영 리포트 탭은 `reports/ai/daily/{locale}/index.json`를 읽어 날짜 목록을 만듭니다.

표시 예:

```text
2026-05-22
2026-05-23
2026-05-24
```

UI는 전체 파일 목록을 직접 훑지 않고 index만 읽습니다. 기본 생성 범위는 최근 14일이므로 콤보박스가 무한히 길어지지 않습니다.

---

### 7. 운영 메모와 기술 상세

일반 운영 메모는 그대로 표시하고, 보정 신호 카탈로그는 기본 접힌 `기술 상세 · 보정 신호 목록`에 표시합니다. 키보드로 펼치거나 접을 수 있으며 긴 변수명은 모바일에서도 줄바꿈됩니다. 기존 한국어·영어·일본어 카탈로그 문구를 분류하되, 알 수 없는 문구는 숨기지 않습니다. 원본 JSON이나 AI 생성 내용은 변경하지 않습니다.

</details>
