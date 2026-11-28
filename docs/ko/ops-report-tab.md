# 운영 리포트 탭 설명

2026-11-26(JST) 대상일부터 새로 생성하는 리포트는 짧은 운영 요약, 펼쳐 보는 상세 근거, 필요한 날만 표시하는 연구 작업표로 구성합니다. 오차는 예측−실측입니다. 공개 예측과 이후 재계산은 한 발행의 연속 보정 단계가 아닙니다.

날짜별 JSON은 기존 필드를 유지합니다. 호환되는 `operationsBrief`가 있으면 새 화면만, 없으면 기존 화면만 표시합니다. 날짜 목록과 리포트는 탭 진입이나 선택 때 캐시를 재검증하며 상시 폴링하지 않습니다. 필수 내용은 Python이 생성합니다. 사용이 허용되고 근거가 있는 경우에만 GPT-6 Luna(none / 4000)의 근거 선택 1회를 언어 간 공유합니다. 응답이 없거나 실패해도 필수 리포트는 남습니다.

GPT-6 Luna가 확인 지점을 골라도 v8 본문 작성자는 Python이다. 새 기록은 `generator.provider=python`이고 `generator.advisory` 및 `operationsBrief.advisoryStatus`가 선택·미채택·미호출·실패를 구분한다. 과거 v8의 일부 기록으로는 실패와 근거 부재를 구분할 수 없다. 정상적인 결정론적 본문은 AI 장애 fallback이 아니다. 실측 확정 여부는 생성 당시 기록이며 24행이 있다는 이유로 추정하지 않는다. 일간 MAE는 사후 비교이지 발행·리드 일치 비교가 아니다. H1은 사전 발행 증명, 같은 확정 실측과 당시 Champion이 있는 대상만 별도 채점하며 표본이 없으면 점수를 표시하지 않는다.

## 일간 결과에서 모델 연구로

검증 탭이 성능 지표를 추적한다면, 일간 리포트는 평균에 가려진 차이를 설명한다. Python이 계산한 다섯 시간대의 공개 예측 MAE를 같은 척도로 그린다. 두 예측의 강점이 엇갈리면 각각 평균 오차 차이가 가장 큰 구간을, 한쪽이 다섯 구간에서 모두 앞서면 그 사실을 보여준다. 모델 채택 판정은 아니다. 하루 절대오차 상위 세 시간이 연속이고 부호가 같으며 4위와 동률이 아닐 때만 한 사건으로 묶는다. 최대 수요 상승폭은 인접한 두 시각의 실측을 기준으로 한다.

전일 비교에는 선택한 언어의 바로 전날 리포트 한 건만 추가로 읽는다. 두 날짜 모두 대체 실측 없이 24시간 짝이 있고 날짜별 출처가 확인돼야 한다. 전날 리포트가 선택일의 입력 확정 시점보다 늦게 작성됐으면 비교하지 않는다. 빠진 날짜를 최근 목록의 수치나 다른 날로 채우지 않으며, 전일 피크도 당시 근거 행이 검증될 때만 보인다. GPT-6 Luna가 공개선과 재계산 비교를 선택했다면 같은 보존 실행의 절대오차, 연속된 시간대, 가장 가까운 반대 사례를 함께 읽을 수 있다. 이 문맥은 결정론적 대조이지 AI가 알아낸 원인이 아니다. H1과 D-1 정책 시험 성적은 일간 곡선에서 추정하지 않고 동일 발행 조건의 별도 근거로 평가한다.

첫 화면에서 실측 피크, Champion·TEPCO의 평균 절대오차(MW), Champion 오차가 가장 컸던 시각과 방향을 확인한다. 수요 곡선과 0선 기준 오차 막대는 선택한 리포트에 이미 보존된 시간별 근거를 사용한다. 시각을 고르면 원래 표의 해당 행까지 볼 수 있다. 결측은 0으로 그리지 않으며 부분 관측일에 일간 판정을 내리지 않는다. 서로 다른 시점의 최종 공개값을 비교하는 것이므로 발행·리드 일치 검증은 아니다. 재계산, 예측구간, 사전 발행 H1 성적은 별도 모집단이다.

기록된 선택, 모델 ID, 채택된 주장과 근거 링크가 일치할 때만 **GPT-6 Luna** 분석 지원을 표시한다. 생성·호출 정보는 접힌 영역에서 확인한다. 모델의 기여는 확인 지점을 고르는 것이며 원인 확정, 수치 생성, 학습 정답 제공이 아니다.

실측·예측·발행 이력·보정 스냅샷은 [읽기 전용 Review Bundle](review-bundle-cli.md)과 [후보 연구](learned-intraday-challenger.md)에서도 사용한다. 예를 들어 11월 26일 16~18시 반복 편향은 data 리비전, 실측 기준 시각, 리포트의 원본 경로부터 고정한다. 해당 날짜가 포함된 번들에서 기존 CLI의 `hour-review @query --scope primary --date 2026-11-26 --hours 16,17,18 --expand-provenance`로 시작한다. 양의 리드를 맞춘 정상일·반대 부호 사례와 비교하고 원천·보정 전·보정 후는 같은 실행에서만 대조한다. 원 발행·당시 입력이 없으면 사후 재계산으로 채우거나 원인을 단정하지 않는다. 리포트의 정규화 JSON 지문과 번들의 파일 바이트 SHA는 다른 값이다. 화면 조회는 replay를 실행하거나 보존 범위를 바꾸지 않는다.

## 이전 리포트 읽기

아래는 보존된 기존 서술형 리포트에 관한 설명입니다.

운영 리포트 탭은 전날 전력 수요 예측 결과를 사람이 읽기 쉬운 형태로 정리하는 일일 해설 화면입니다. 검증 탭이 MAE/WAPE/RMSE 같은 정량 지표를 중심으로 보여준다면, 운영 리포트 탭은 그 지표를 바탕으로 **왜 그런 오차가 발생했는지**, **어떤 보정 레이어가 관련됐는지**, **다음에 무엇을 검토할 수 있는지**를 설명합니다.

---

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

기본 모델:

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

## 활성화와 리포트 전용 복구

리포트 키만으로 `run_batch.py`의 AI 호출이 활성화되지는 않습니다. Python ETL에서는 시작 전에 실행 프로세스의 환경변수로 활성화 플래그를 설정합니다.

```powershell
$env:TOKYO_GRID_EMS_OPENAI_API_KEY='YOUR_REPORT_KEY'
$env:OPENAI_DAILY_REPORT_AUTO_ENABLE='true'
python python/etl/run_batch.py --input data/raw --out web/public
```

Docker ETL에서는 두 변수와 값을 로컬 `.env`에 설정하면 Compose가 컨테이너에 전달합니다. `.env`와 인증 정보는 커밋하지 않습니다. 프로젝트 리포트 키는 일반 런타임 변수 `OPENAI_API_KEY`가 아닌 `TOKYO_GRID_EMS_OPENAI_API_KEY`입니다.

기존 일일 근거가 있다면 전용 CLI로 ETL을 재실행하지 않고 최신 누락/fallback 리포트를 복구할 수 있습니다.

```bash
python -m python.eval.ai_daily_report --public-dir web/public --languages ko,en,ja --use-openai --openai-max-calls 2
```

이 명령은 로컬 리포트·index를 작성하지만 게시하지는 않습니다. 명시적인 덮어쓰기 요청이 없으면 성공한 기존 OpenAI 리포트는 유지하며, 최신 fallback은 호출 성공 시 교체할 수 있습니다. 로컬 호스트 실행 제어도 전날 실측이 확정되면 이 리포트 전용 복구 경로를 사용합니다. 위 명령은 API 비용이 발생할 수 있으며 대시보드 미리보기 명령이 아닙니다.

## 비용 제어

OpenAI 비용을 막기 위해 다음 제어를 둡니다.

- 최신 확정 일자만 OpenAI 대상
- 생성 실행의 기본 예산은 논리 호출 2회입니다. 영어 마스터 1회와 한국어/일본어 현지화 1회이며, 두 모델 모두 `gpt-4o-mini`가 기본입니다.
- 성공한 기존 OpenAI 리포트는 유지하고 누락/최신 fallback 리포트는 복구할 수 있습니다.
- OpenAI의 일시적인 HTTP 500/502/503/504 오류는 기본 1회 재시도합니다. 첫 아침 ETL에서 전날 리포트가 fallback으로 남으면 08:30/09:30 로컬 스케줄이 historical ETL 전체를 다시 돌리지 않고 리포트만 재시도하며, 성공 시 data branch와 Pages에 반영합니다.
- 전체 시간별 원천 산출물 대신 압축된 fact packet과 제한된 주요 구간 근거를 전달
- fact packet에는 `controllerDiagnosis`, `stageAttribution`, `bandQuality`, `freezeImpact`, `coverageContext`, `rollingPatternContext` 같은 계산 완료 필드를 포함
- 자연어 fallback 문장, 전체 hourly row, SHA fingerprint, 파일 path 등은 프롬프트에서 제외

관련 기본값:

```text
OPENAI_DAILY_REPORT_MAX_CALLS_PER_RUN=2
OPENAI_DAILY_REPORT_LATEST_ONLY=true
OPENAI_DAILY_REPORT_MODEL=gpt-4o-mini
OPENAI_DAILY_REPORT_LOCALIZATION_MODEL=gpt-4o-mini
OPENAI_DAILY_REPORT_HTTP_ATTEMPTS=2
OPENAI_DAILY_REPORT_TIMEOUT_SECONDS=90
OPENAI_DAILY_REPORT_LOCALIZATION_TIMEOUT_SECONDS=180
```

논리 예산과 HTTP 시도 횟수는 다릅니다. `OPENAI_DAILY_REPORT_HTTP_ATTEMPTS=2`는 논리 호출 안에서 재시도 가능한 HTTP 응답에 대해 1회 재시도를 허용합니다. 이 전송 시도는 별도의 논리 예산을 차감하지 않으므로 논리 예산은 실제 요청 횟수나 과금의 하드 상한선이 아닙니다. 추가 현지화/검증 재시도는 논리 슬롯을 더 사용하며, 예산을 3으로 설정하는 등 남은 슬롯이 있을 때만 가능합니다. 예산 증가는 기본 동작이 아니라 운영자의 명시적 선택입니다.

GitHub Actions의 repository secret 이름은 `OPENAI_API_KEY`를 유지해도 되지만, workflow 안에서는 프로젝트 전용 런타임 변수인 `TOKYO_GRID_EMS_OPENAI_API_KEY`로 매핑합니다. 모델·예산·timeout은 workflow의 repository variables로 전달할 수 있습니다. ETL 활성화 플래그도 `run_batch.py` 프로세스에 도달해야 하며 키 주입만으로 이 조건이 대체되지는 않습니다.

---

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

---

## 주의할 점

- 운영 리포트는 모델 개선 후보를 제안하지만 자동 적용하지 않습니다.
- OpenAI 해설은 deterministic 지표를 기반으로 하지만, 최종 판단은 검증 탭의 수치와 원천 JSON을 함께 봐야 합니다.
- 중간 intraday 실행 이력이 보존되지 않은 날짜는 일부 원인 가설이 `not_observed`로 표시될 수 있습니다.
- 번역 실패 시 리포트가 비어 있지 않도록 영어 마스터를 fallback으로 표시합니다.
