# 수요 예측 캘린더 조회와 예외 일정 관리

**일본 공휴일을 매년 입력할 필요는 없습니다.** 일본의 공휴일과 대체휴일은 자동으로 판정합니다. 연말 휴업처럼 달력과 실제 기업 활동이 다를 것으로 예상되는 날짜만 [GitHub의 연도별 파일](https://github.com/wonhongchang/tokyo-grid-ems/tree/main/config/calendars)에 등록합니다.

**일정 등록과 운영 예측 변경은 별개입니다.** 현재 예외 일정은 조회 및 비교 평가 전용입니다. 예를 들어 2026년 12월 30일에 ‘휴업 예정’이 표시되어도 운영 모델에는 평소 수요일처럼 영업일로 입력됩니다. 이 날을 비영업일로 취급했을 때의 결과는 비교용입니다. 등록만으로 예측치를 덮어쓰거나 이미 발행한 기록을 다시 계산하지 않습니다.

## 웹에서 확인하기

1. [대시보드](https://wonhongchang.github.io/tokyo-grid-ems/)에서 **캘린더**(カレンダー / Calendar)를 선택합니다. 이 화면은 읽기 전용입니다.
2. 좌우 화살표로 한 달씩 이동하거나 연도와 월을 선택합니다. 선택한 날짜가 다음 달에 없으면 그 달의 마지막 날로 이동합니다. **오늘**은 일본 시간(JST) 기준입니다.
3. 날짜 또는 ‘이번 달과 다음 달의 공휴일 및 예외 일정’ 목록을 누릅니다. 데스크톱에서는 달력 오른쪽, 모바일에서는 달력 아래에 상세 정보가 나옵니다. 오늘은 파란 원, 선택한 날짜는 파란 테두리입니다. 주말은 회색 바탕이고 공휴일과 예외 일정에는 명칭 또는 모바일에서 각각 점과 사각형 표시가 붙습니다.
4. **모델 판정**이 현재 예측에 쓰는 값입니다. **일본 공휴일**과 **기본 분류**는 원래 달력, **등록 구분**은 별도 일정, **비교용 판정**은 그 가정을 적용했을 때의 값입니다. 특별 영업일을 등록해도 법정공휴일 이름은 사라지지 않습니다. 등록 사유와 출처도 확인할 수 있습니다.
5. 하단에 표시된 캘린더 생성 시각과 버전 앞 12자리를 확인합니다. 상단 공개 데이터 갱신 시각과는 별개입니다. 전체 버전은 [calendar.json](https://wonhongchang.github.io/tokyo-grid-ems/calendar.json)의 `version`입니다.

이 화면은 현재 설정을 보여 줍니다. 연도 목록은 기본적으로 생성 시점의 전년부터 다음 해까지이며, 더 먼 해에 예외 일정이 있으면 그 해까지 확장됩니다. 과거 발행 시점의 판정은 아래 ‘실제 반영 확인’ 절차로 조회합니다.

### 연말연시 읽는 예

| 날짜(JST) | 기본 분류 | 등록 구분 | 운영 모델 | 비교용 가정 |
|---|---|---|---|---|
| 2026-12-28~29 | 평일 | 없음 | 영업일 | 기본값 |
| 2026-12-30~31 | 평일 | 휴업 예정 | 영업일 | 비영업일 |
| 2027-01-01 | 일본 공휴일(元日) | 없음 | 비영업일 | 기본값 |
| 2027-01-02~03 | 토·일요일 | 없음 | 비영업일 | 기본값 |
| 2027-01-04 | 평일 | 일부 영업 | 영업일 | 영업일(기본값) |

이는 기업 활동을 예상한 시나리오이며 전국의 휴업 확정 공지가 아닙니다. **일부 영업은 수요를 50%로 낮춘다는 뜻이 아닙니다.**

## GitHub에서 편집하기

저장소 쓰기 권한이 필요합니다. 이름, 사유, 출처, 번역은 **모두 공개**됩니다. 사내 일정 원본, 개인정보, 토큰은 적지 마세요. 예시는 입력 방법을 위한 가상 일정입니다.

### 휴업일 한 건 추가

1. [2026년](https://github.com/wonhongchang/tokyo-grid-ems/blob/main/config/calendars/2026.yaml) 또는 [2027년](https://github.com/wonhongchang/tokyo-grid-ems/blob/main/config/calendars/2027.yaml) 파일을 열고 연필 아이콘 **Edit this file**을 누릅니다.
2. 날짜가 이미 있는지 검색합니다. 예를 들어 2027년 8월 13일 휴업을 검토한다면 `2027.yaml`의 기존 `overrides:` 목록 끝에 아래 **한 묶음만** 덧붙입니다. `overrides: []`처럼 비어 있다면 먼저 `[]`만 지웁니다. 탭 대신 공백을 사용합니다.

```yaml
  - date: "2027-08-13"
    day_type: shutdown
    name: "お盆休業見込み"
    reason: "企業のお盆休業を想定した比較用の予定です。"
    source: operator
    display:
      ko: {name: "오봉 휴업 예상", reason: "기업의 오봉 휴업을 가정한 비교 일정입니다."}
      en: {name: "Possible Obon closure", reason: "Scenario for businesses closing for Obon."}
```

3. `date`, `day_type`, `name`, `reason`, `source`는 필수입니다. `display`는 선택입니다. `ja`, `ko`, `en` 중 번역을 넣는 언어마다 이름과 사유를 함께 적습니다. 번역이 없으면 원문이 표시됩니다. 이름과 사유는 각각 한 줄, 1~240자입니다.
4. **Commit changes…**에서 변경 이유를 적습니다. 새 브랜치를 만들고 **Pull request**를 열어 검증 후 `main`에 병합하는 방법을 권장합니다. 제안 상태에서는 아직 서비스에 반영되지 않습니다.

### 수정·삭제·새 연도

- **수정:** 같은 날짜의 기존 묶음만 편집합니다. 번역도 함께 수정합니다. 여러 날이면 날짜마다 하나씩 적습니다. 기간 필드나 중복 날짜는 허용하지 않습니다.
- **삭제:** 해당 `- date:`부터 다음 날짜 바로 앞까지, 번역을 포함한 묶음 전체를 지웁니다. 마지막 하나를 지웠다면 `overrides: []`로 둡니다. 그 날짜는 자동 판정으로 돌아갑니다.
- **다음 연도:** [config/calendars](https://github.com/wonhongchang/tokyo-grid-ems/tree/main/config/calendars)에서 **Add file → Create new file**을 선택합니다. 파일 이름은 예를 들어 `2028.yaml`입니다. 파일명, `year`, 각 날짜의 연도가 일치해야 합니다. 예외가 없으면 파일 자체가 없어도 됩니다.
- **특별 영업일:** 아래 예시는 원래 공휴일인 2028년 1월 1일을 비교에서만 영업일로 취급합니다. 기존 파일에 추가할 때는 머리말을 반복하지 말고 `- date:` 이하만 붙입니다.

```yaml
schema_version: 1
year: 2028
timezone: Asia/Tokyo
overrides:
  - date: "2028-01-01"
    day_type: special_business
    name: "特別営業の想定"
    reason: "元日に営業した場合と比較します。"
    source: operator
```

| `day_type` | 비교용 의미 |
|---|---|
| `business` / `special_business` | 일반 영업 / 특별 영업. 비교에서는 영업일 |
| `weekend` / `holiday` / `shutdown` | 주말 / 휴일 / 휴업 예상. 비교에서는 비영업일 |
| `partial_business` | 일부 영업. 원래 영업일·비영업일 값을 그대로 사용 |

우선순위는 비교할 때만 예외 일정 → 일본 공휴일 → 주말 → 평일 순입니다. 예외를 `holiday`로 등록한다고 일본의 법정공휴일이 되는 것은 아닙니다.

## 검증과 실제 반영 확인

| 확인할 것 | 어디에서 무엇을 볼까 |
|---|---|
| 입력 검증 | [Actions → CI](https://github.com/wonhongchang/tokyo-grid-ems/actions/workflows/ci.yml)에서 해당 커밋의 **python → Validate annual business calendars**와 테스트를 확인합니다. 로그의 `calendar` 다음 문자열이 버전이며 `exceptions`는 예외 수입니다. 실패 시 파일명, 연도, 윤일, 날짜 중복, 들여쓰기, 필수 항목을 확인하고 수정한 뒤 재검증합니다. |
| 웹 반영 | `main`에 병합한 후 해당 코드가 포함된 **다음 성공한 Pages 배포**부터 보입니다. [Intraday Update](https://github.com/wonhongchang/tokyo-grid-ems/actions/workflows/intraday.yml) 등의 배포 결과를 확인합니다. CI 통과만으로 화면이 바뀌지 않습니다. 즉시 웹만 갱신해야 한다면 권한자가 [Deploy Only](https://github.com/wonhongchang/tokyo-grid-ems/actions/workflows/deploy.yml)에서 `main`, 기본 입력값으로 실행합니다. 예측 재생성은 필요 없습니다. |
| 웹 버전 | 화면을 새로고침하고 날짜를 선택합니다. 하단 버전과 CI 버전 앞 12자리, `calendar.json`의 전체 `version`과 `fallback: false`를 확인합니다. 변경한 일정의 `application: evaluation_only`는 정상적인 **평가 전용** 상태입니다. |
| 실제 발행 | 병합 후 시작한 정규 실행의 [data 브랜치 forecast_snapshots](https://github.com/wonhongchang/tokyo-grid-ems/tree/data/forecast_snapshots)에서 **예측 대상일** 폴더의 개별 발행 JSON을 엽니다. `generatedAt`과 `businessCalendar.version`을 확인합니다. `isBusinessDay`는 실제 모델 입력, `comparisonIsBusinessDay`는 가정입니다. 다른 날짜나 이전 실행의 기록을 최신 설정으로 재해석하지 않습니다. 기존 스냅샷에 해당 필드가 없으면 버전은 미확인입니다. |
| Windows 정기 실행 | 다음 로컬 실행 시 검증한 `main`의 설정 파일만 버전별로 받아 Docker에 읽기 전용으로 연결합니다. 시작 로그의 `[Calendar]` 버전과 같은 커밋 기준 Actions 버전을 대조합니다. 실행 중인 작업의 입력은 중간에 바뀌지 않습니다. |

**복구:** 실수한 일정은 해당 묶음을 되돌리거나 삭제한 후 같은 CI·배포·발행 확인을 반복합니다. 설정 오류 시 기본 공휴일 판정으로 복귀했다는 경고와 `fallback: true`가 표시될 수 있습니다. Windows 동기화 실패 시 고정 릴리스의 캘린더를 사용하므로 `fallback: false`여도 최신 버전과 다를 수 있습니다. 이 경우 경고 로그와 실제 버전을 대조하고 다음 정상 동기화를 확인합니다. 화면에서 캘린더 자체를 읽을 수 없다면 ‘예외 없음’으로 추정하지 말고 페이지 배포와 JSON을 확인하세요.

## 유지보수자 참고

- 자동 판정은 [공통 모듈](../../python/forecast/business_calendar.py)과 `jpholiday==1.0.3`에 고정됩니다. [공개 JSON 내보내기](../../scripts/calendar_export.py), [Windows 동기화](../../scripts/sync_business_calendar.py), [웹 조회](../../web/src/components/CalendarPanel.tsx)는 동일한 규칙을 사용하며 브라우저는 공휴일을 자체 계산하지 않습니다.
- 캘린더 버전은 라이브러리 버전과 정규화한 예외 일정 등을 반영한 해시입니다. Git 커밋과 다르며 줄바꿈이나 주석만 바꿔서는 달라지지 않습니다. 과거 버전 확인 시 연도별 파일의 **History**와 해당 시점의 의존성 버전을 함께 봅니다.
- 라이브러리 갱신은 일정 편집과 분리합니다. `requirements.txt`, 배포·복구 워크플로, Windows 실행 전 검사 및 내보내기의 버전 검사를 함께 검토하고, 새 버전과 이전 버전의 공휴일 차이를 과거·현재·다음 해별로 확인합니다. 테스트, 실제 모델 입력 및 과거 재현 영향, Docker 실행 환경과 CI의 버전 일치 여부를 확인한 뒤 승인합니다.
- 검증 명령: `python -m scripts.calendar_export`, `python -m pytest -q tests/test_business_calendar.py`, `npm --prefix web test`, `npm --prefix web run build`. 로컬 화면에 필요한 JSON은 `python -m scripts.calendar_export web/dist/calendar.json`으로 빌드 후 생성합니다. 생성물을 Git에 다시 추가하지 않습니다.
