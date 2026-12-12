# 旧v5運用レポートの検証ルール

**現行のv8：** 指標の計算と本文の作成はPythonが行います。GPT-6 Lunaが選んだ根拠は、元データと照合したうえで表示します。[v8の設定と復旧](ops-report-tab.md#v8)をご覧ください。

以下は、保存済みの **v5** の解説と翻訳を確認するための記録です。当時はPythonで数値を計算し、AIが書いた文章を公開前に検証していました。新規レポートにはこの処理を適用せず、過去分の再生成も行いません。

言語: [English](../en/ai-report-guardrails.md) · [한국어](../ko/ai-report-guardrails.md)

---

## ハードコーディングなのか

いいえ。現在の実装は、特定の日付、予測値、原因、改善結論を固定して埋め込む方式ではありません。

ただし deterministic guardrail は使っています。つまり、指標名、証拠品質、推奨対象、要約の整合性には固定ルールを置きます。実際の数値と判断は、daily report、diagnostics、calibration snapshot、actual、forecast、metrics JSONから計算されます。

整理すると次の通りです。

| 良くないハードコーディング | 現在の設計 |
|---|---|
| 「常にwarm-day biasが原因だと言う」 | 入力証拠がある場合だけ、そのfeature/guardを言及します。 |
| 「常に600MWのfreeze gapを入れる」 | serving lineとrecalculated lineのgapが実測されている場合だけfreezeを説明します。 |
| 「常に自モデルが良く見えるように書く」 | MAE/WAPE/RMSEの事実に基づいてTEPCO比の性能を要約します。 |
| 「OpenAIに指標判断を任せる」 | Pythonが指標を計算し、OpenAIは説明だけを担当します。 |

したがって、deterministicな部分は予測や診断を偽装するハードコーディングではなく、レポート出力契約に近いものです。

---

## パイプライン

```text
日次指標 / 診断 / 補正メタデータ
  -> compact FactPacket
  -> OpenAI English master analysis
  -> 韓国語/日本語ローカライズ
  -> deterministic merge and validation
  -> reports/ai/daily/{ko,en,ja}/YYYY-MM-DD.json
  -> 運用レポートタブ
```

OpenAIは自然言語の説明レイヤーを作ります。最終的な事実判断の所有者ではありません。

最終レポートはPythonの検証ステップを通過し、計算された根拠と矛盾する文言は修正または削除されます。

---

## 役割分担

| レイヤー | 役割 |
|---|---|
| Python fact builder | MAE、WAPE、RMSE、最大誤差、カバレッジ、time-band bias、freeze gap、calibration factsを計算します。 |
| OpenAI master analysis | fact packetを読み、運用者が理解しやすい説明を作成します。 |
| Localization step | English masterを韓国語/日本語へ変換し、数値と構造を維持します。 |
| Merge/guardrail layer | 根拠のない主張の除去、用語修正、推奨対象の検証、出力整合性の強制を行います。 |
| React UI | ブラウザからOpenAIを呼ばず、検証済みJSONだけを表示します。 |

---

## deterministicガードレール

| ガードレール | 目的 |
|---|---|
| 指標用語の修正 | このプロジェクトの公式な百分率誤差指標はWAPEであり、MAPEと誤記しないようにします。 |
| TEPCO用語の修正 | TEPCO値は外部forecast/referenceであり、このプロジェクトのモデルとして扱いません。 |
| 符号検証 | positive errorは過大予測、negative errorは過小予測です。矛盾する仮説は削除します。 |
| 証拠フィルタリング | 仮説にはmiss、diagnostics、calibration、freeze metadataのいずれかの具体的根拠が必要です。 |
| カバレッジ分離 | 確定actual coverageとintraday calibration snapshot coverageを混同しないようにします。 |
| freeze-gap検証 | serving-vs-recalculated gapが実際にある場合だけforecast freezeを言及します。 |
| 推奨対象whitelist | 改善候補は実在するfeatureまたは運用guardのみを対象にします。 |
| 推奨と仮説の接続 | 推奨項目は有効なroot-cause hypothesisと接続されている必要があります。 |
| `autoApply: false` | AI推奨は検討/バックテスト候補であり、自動適用対象ではありません。 |

---

## OpenAIが引き続き担当する部分

ガードレールがあっても、OpenAIの価値が消えるわけではありません。OpenAIは引き続き次を担当します。

- 指標やshape riskを読みやすい文章で説明する。
- 主要な誤差をlag、weather、calendar、calibrationの仮説に結び付ける。
- 韓国語/英語/日本語の運用サマリーを書く。
- 数値診断を実験チケット形式の改善候補に変換する。
- evidenceを`confirmed`、`partial`、`not_observed`として人間が理解しやすく表現する。

目的はレポートを機械的にすることではなく、OpenAIが根拠の範囲内でだけ説明するようにすることです。

---

## 品質基準

良い運用レポートは次を満たす必要があります。

- 日次性能の優劣判断がMAE/WAPEの事実と一致する。
- WAPEをMAPEと呼ばない。
- TEPCOを外部forecast/referenceとして表現する。
- 確定actual coverageとcalibration snapshot coverageを分けて説明する。
- 各root-cause hypothesisに具体的根拠がある。
- 各root-cause hypothesisが原因メカニズムと次の確認点を明示する。
- freeze policyの説明は実際のfreeze gapがある場合だけ出る。
- 改善候補は実在するfeatureまたはpost-processing layerを対象にする。
- 改善候補は単なるreview文ではなく、検証窓、threshold、guard、replay対象を含む。
- 推奨は自動適用ではなくreview/backtest候補として残す。
- 韓国語/日本語レポートがEnglish masterの数値と論理を変えない。

---

## v5の回帰テスト

過去の形式とv8の表示互換性は、テストデータと模擬応答で確認します。保存済みのレポートを上書きしたり、実際のモデルを呼び出したりする必要はありません。

```bash
python -m pytest -q tests/test_ai_daily_report.py tests/test_ops_brief_dashboard.py tests/test_luna_ops_brief.py
```

---

## 運用上のトレードオフ

### 事象文脈と提案の根拠 (2026-09-16)

- 朝という時刻だけで営業区分遷移を原因にしません。既定の調査対象は`lag_24h_hourly_delta`で、同区分anchor・気象・元予測・補正値を比較します。遷移専用の説明には`lag24BusinessTypeMismatch == 1`が必要ですが、この値も因果関係の証明ではありません。
- 夕方低下capの自動候補は、正の予測誤差、`sameDayActualSlopeMw <= -500`、`postCalibrationForecastDeltaMw > 0`がそろう場合に限ります。既存のshape診断基準による**レポート候補選別**であり、新しいモデル制御規則ではありません。欠損や時刻だけでは生成しません。
- 診断値と原因確定を分けます。最終実行のslopeだけでは、それ以前の実行が低下を知っていたとは言えません。調整には対象時間開始前の入力によるreplayが必要です。
- 生成器が補う`mechanism`、`nextCheck`と夕方候補の説明も韓国語・日本語に対応します。十分なAI説明を汎用テンプレートへ置き換えません。
- レポート生成CLIはモデルreplayではないため、`proposedReplayCommand`として提示しません。実際の実験が定義されるまでコマンドを省略します。

検証: `tests/test_ai_report_context_safety.py`、`tests/test_ai_report_ticket_evidence.py`。[9月16日レビュー](model-reviews/model-review-2026-09-16.md)ではネットワーク遮断テスト74件と実入力の三言語文脈確認が通過しました。既存公開レポートは再生成せず、有料API検証は別途承認された呼び出し予算内でのみ実施します。

現在の設計は意図的に保守的です。そのため、完全に自由な文章より少し定型的に見えることがあります。一方で、根拠のない洗練された説明を公開してしまうリスクを下げます。

電力需要予測ダッシュボードでは、このトレードオフは妥当です。レポートは読みやすくあるべきですが、数値と主張は追跡可能でなければならないためです。
