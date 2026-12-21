# 運用 Runbook

[English](../en/operations-runbook.md) | [한국어](../ko/operations-runbook.md) | **日本語**

本書はTokyoGridEMSを安定運用し、障害から復旧するための標準手順を定義します。モデル内部と特徴量の詳細は[モデル運用仕様](model-operations-spec.md)を参照してください。

## 次の1時間の需要予測（H1）：SD-Pulse-L/1 と SD-H1-P50

Windowsの発行処理は復元に使ったdataコミットを計算前に固定し、その子コミットのみをGit leaseで発行する。競合時は停止して最新の入力を復元し直す。古い生成物を新しいtipに重ねない。配信のみ失敗した場合はDeploy Onlyを使う。[配信・復旧手順](../operations/public-freshness-and-pages.md)を参照。


**L のみを停止する場合：** Actions のリポジトリ変数を `TGEMS_H1_LEVEL=0` に設定し、Windows の運用チェックアウトに `data/raw/.hourly-level.disabled` を作成する。次の対象発行で `selection` のない SD-H1-P50 に戻ることを確認する。再開時は `TGEMS_H1_LEVEL=1` とし、同ファイルを削除する。ジョブの成否だけでなく、新しい発行記録の `selection.model`、`fallback`、`reason`、`delaySeconds` で L の採用と自動切り替えを区別する。

**H1 全体の停止。** 新規発行を止めるには、Actions のリポジトリ変数を `TGEMS_H1_ISSUE=0` に設定し、Windows の運用チェックアウトに `data/raw/.hourly-next.disabled` を作成する。両方を解除すると再開する。既発行の記録は削除しない。ローカル実行環境の切り戻しは予約時刻を変えずに直前のタスク操作のみ復元する。画面は ETL を再実行せず Deploy Only で更新できる。

## 1. 運用原則

- すべての日付と運用判断はJST（UTC+9）を基準とします。
- 前日確定実績と当日intradayデータは、別の収集経路で管理します。
- TEPCO予測は外部比較値であり、モデル入力や補正目標には使用しません。ただし23時実績が未公開の場合に限り、出所を明示したfallbackを一時的なlag入力として使用できます。
- データやコードの欠陥が確定していない限り、1日の誤差だけでモデルやguardの閾値を変更しません。同じregimeの複数日とoperational replayを確認します。
- ChallengerはChampionを無条件に上書きしません。時系列検証、絶対品質上限、segment退行、予測driftの全gateを通過する必要があります。
- v8ではLunaは任意です。追加解釈がなくてもETLを再実行したり、完成した言語別レポートを再生成したりしません。

## 2. 運用フロー

```mermaid
flowchart TD
    A["ローカルscheduler<br/>07:30 / 08:30 / 09:30 JST"] --> B{"前日24時間実績が確定済み?"}
    B -- "いいえ" --> C["TEPCO月次ZIP取得<br/>Docker historical ETL"]
    B -- "はい" --> D["Heavy ETLをskip"]
    C --> E["モデル・評価・運用レポート生成"]
    D --> F{"AIレポート復旧が必要?"}
    F -- "はい" --> E
    F -- "いいえ" --> G["Intraday Updateをdispatch"]
    E --> H["data branchを公開"]
    H --> I["Deploy Onlyをdispatch"]
    I --> G
    G --> J["当日実績・予測・status更新"]
    J --> K["GitHub Pagesへdeploy"]
```

GitHub-hosted runnerではTEPCO月次ZIPがHTTP 403になる場合があるため、定期historical ETLはローカルDocker batchが担当します。`Manual ETL + Deploy`にscheduleはなく、緊急時の手動実行専用です。

## 3. 日次運用

### 3.1 朝の確定ETL

ローカルschedulerは07:30、08:30、09:30 JSTに実行されます。

1. `origin/data`の最新公開状態を`web/public`へ復元します。
2. 前日actual JSONにfallbackではない24時間の観測値があるか確認します。
3. 未確定ならTEPCO月次ZIPを再取得し、historical ETLを実行します。
4. 前日の運用レポートを生成し、`data` branchへ公開します。
5. `Deploy Only`の後に`Intraday Update`を呼び、当日chartも更新します。

最初の実行で前日が確定すれば、後続実行はheavy ETLをskipします。レポートだけが劣化状態ならレポートを再試行し、正常ならintraday更新だけを呼びます。

### 3.2 当日Intraday更新

定期Intraday scheduleの目的は次のとおりです。

- 00:10 JST: dashboardの日付切替
- 01:20、03:20、05:20 JST: 深夜更新
- 06:20 JSTとローカルETL 07:30、08:30、09:30 JST: 朝rampの補強
- 10:20から21:20 JST: おおむね2時間ごとの更新
- 12:05 JST: 11:20実行の遅延・欠落補完
- 23:50 JST: 22時実績の遅延再取得

GitHubのscheduleは遅延・欠落する場合があります。1回の欠落だけでモデル障害と判断せず、次の実行、workflow状態、公開JSONの`generatedAt`を合わせて確認します。

### 3.3 日末確認

- 当日actualの最新観測時刻が妥当か確認します。
- fallbackは`actualSource`で実測と区別されている必要があります。
- 23時実績がなくてもpipelineを停止しませんが、翌朝のhistorical ETLで確定実績に置換される必要があります。
- 異常なserved curveが出た場合は`forecast_snapshots`とoperational calibration snapshotを保存します。

## 4. 日次確認artifact

| Artifact | 確認内容 | 正常基準 |
|---|---|---|
| `status.json` | 公開データ範囲と生成状態 | `availability: ok`、最新の日付範囲 |
| `actual/YYYY-MM-DD.json` | 前日確定実績 | fallbackを除く24時間 |
| `forecast/YYYY-MM-DD.json` | 今日・明日予測 | 各24時間 |
| `reports/ai/daily/YYYY-MM-DD.json` | 前日運用解説 | 日付・言語・入力の指紋・必須本文を確認。Lunaの成功は必須ではない |
| `ops/local_etl_status.json` | 最新local batch状態 | publish、deploy、intraday段階を確認 |
| `metrics/model_promotion.json` | Champion/Challenger結果 | 下表のstatusで判断 |
| `metrics/model_shadow_evaluation.json` | 復旧候補の実運用証拠 | 承認前に`passed: true`、72時間以上、確定2日以上 |
| `metrics/operational_replay.json` | 最近のserved性能 | 期間、segment誤差、interval coverage |
| `metrics/forecast_vintage_accuracy.json` | 公平なTEPCO benchmark | 28/84日window完成までは`collecting`。合格と解釈しない |

ETL コンテナにはプロジェクトのレポート用キーと明示した設定だけを渡します。ソースと設定は読み取り専用で、元 CSV と公開成果物のディレクトリのみ読み書き可能です。実行ログは非公開の `logs/` 配下に保存します。`--skip-validation` でも公開時のセキュリティ検査は無効になりません。ファイル・リンク・認証情報のパターンで停止した場合はローカルで原因を確認し、流出したキーを更新してから再実行してください。Pages からモデル・キャッシュのバイナリを除外しても、別の data ブランチが非公開になったり履歴が消えたりするわけではありません。

## 5. モデル候補運用

毎週月曜 11:45（日本時間）に `Weekly challenger review` が実行されます。`scheduled_challenger_training_enabled: false` は ETL 内の置換を防ぐ設定です。手動実行も同じ読み取り専用ワークフローを使います。失敗時は現行モデルを維持し、発行履歴、確定実績、SHA、`report.json` の除外理由を確認します。必要なモデルと検証記録は90日以内に保管します。停止する際はこのワークフローだけを無効にします。

`departure.json` の `legacy` は同じ発行時点の W 適用前の値、`served` は W の試算値です。実際の公開値は明細の `issuedMw` で確認します。8時台と対象時間に入った時点の修正による損失に注意してください。[切り戻しと監視](../operations/public-freshness-and-pages.md#d0-tracking)。週次学習の `latest` に `evaluated` の成績は引き継げません。

学習・評価が完了し、W だけが失敗した場合は同じ週に手動実行で `shadow_only` を選択します。W の検証結果のみを保存するため、学習済みモデルと成績は元の実行から取得し、両方の `labelSha` が一致することを確認します。

性能低下Championの復旧昇格は[モデル昇格および性能低下Championポリシー](model-promotion-policy.md)に従います。temporal recovery gate、補助window、drift、shadow証拠、明示承認をすべて要求するfail-closed経路です。

### 5.1 Promotion status

| `status` | 意味 | 運用対応 |
|---|---|---|
| `promoted` | 全validation・drift gate通過 | 新Championのcurveとmetadataを確認 |
| `recovery_promoted` | 承認済み性能低下Champion復旧完了 | rollback artifactと安定化指標を即時確認 |
| `recovery_candidate_ready` | replayと必須shadow証拠を通過し、手動承認のみ残る | 運用者が復旧を明示承認するまでChampionを維持 |
| `recovery_approval_rejected` | 欠落・古い・不十分なshadow証拠に対して承認を要求 | Champion維持、証拠contractを修復し迂回しない |
| `shadow_required` | driftが大きい、または復旧shadow証拠が欠落・不足 | 昇格せず、保存済みshadow artifactと証拠failureを確認 |
| `rejected` | 品質またはdrift gate失敗 | Championを維持し、失敗項目を実験候補として記録 |
| `champion_retained` | 再学習予定日ではない | 正常。強制再学習しない |
| `gate_error` | 評価実行自体が失敗 | Champion継続を確認後、logと入力を復旧 |

### 5.2 Promotionの証拠

現在のgateは次を組み合わせます。

- 直近28確定日の時系列validation
- baselineに対するMAE改善
- MAE、WAPE、shape delta MAE、最大誤差の絶対上限
- 時間帯、営業日・非営業日segmentの退行
- Championに対する今日・明日予測の平均・最大drift
- 対象日actualを除去したD0・D-1 development/holdout report 4件
- 両holdout baselineの正確な配備Champion artifact識別子

運用中のv14-r2復旧昇格は確定運用3日後にreviewします。それまでは`.lgbm_model.rollback.pkl`とmetadataを保持します。データソース整合性の失敗、非有限・不完全予測、またはv11 shadowに対する有意な退行は直ちにrollback reviewの対象です。

TEPCOは学習・補正targetには使用しません。`forecast_accuracy.json`は最新値の参考であり、完成した`forecast_vintage_accuracy.json`だけがparity資格根拠になります。

### 5.3 強制再学習

`TOKYO_GRID_EMS_FORCE_MODEL_TRAIN=1`はv14-r2 fixed-origin昇格経路ではなく汎用trainerを実行します。通常運用では設定せず、次の統制された場合に限ります。

- 学習特徴量またはモデル構造を変更した
- Champion artifactが欠落・破損した
- promotion経路を統制された実験で検証する

当日の誤差が大きいだけでは強制再学習せず、漏洩防止D0・D-1 contract replayなしにその出力を昇格しません。

## 6. Operational Replayの読み方

`metrics/operational_replay.json`は、実際に公開されたserved forecastを最近の確定日で再評価します。

- `served`: モデルのMAE、WAPE、RMSE、shape誤差
- `reference.tepco`: 同一時間のTEPCO比較値
- `interval`: 予測bandのcoverageと幅
- `stages`: snapshotがある日のraw・後処理段階別性能
- `analogShadow`: Analogous Day適用時のshadow性能
- `coverage`: 評価時間数とstage snapshot欠落日

`missingStageSnapshotDates`は日次実績coverage不足を意味しません。その日の段階別原因分析が制限されるという意味です。

## 7. 変更判断ルール

| 状況 | 即時修正 | 観測後に修正 |
|---|---|---|
| JSON欠落、actual source誤り、日付境界バグ | はい | |
| deploy、schedule、認証失敗 | はい | |
| 再現可能な異常spikeとコード原因が確定 | はい、回帰test必須 | |
| 1日のMAE悪化、TEPCOより低い性能 | | 最低3つの同条件日とreplayを確認 |
| 新feature、guard、threshold案 | | 時系列backtestとsegment退行を確認 |
| 1回のband逸脱・幅異常 | | 複数確定日のcoverageと幅を評価 |

モデル変更には仮説、反証条件、影響segment、rollback基準を記録します。観測後に同じ時間の予測を合わせる行為は、予測改善とはみなしません。

## 8. 障害対応

| 症状 | 最初に確認 | 対応 |
|---|---|---|
| TEPCO historical fetch 403 | local fetch log、URLアクセス | hosted runnerのproxy化ではなくlocal Docker ETLを再実行 |
| 前日actualが24時間未確定 | `.etl_state.json`、actual source | 朝のwindowで再試行し、手動確定しない |
| Intraday workflow失敗 | Actions状態、data push競合 | GitHub障害なら次回待機、継続時は手動dispatch |
| AIレポート失敗 | provider、HTTP status、project専用key | 予測dataを先に公開し、レポートだけ再生成 |
| `gate_error` | 学習量、config、artifact互換性 | Champion継続を確認してから原因復旧 |
| Pagesが古いdataを表示 | 最新`data` commit、Deploy Only | data公開成功後に再deploy |
| bandが狭すぎる・広すぎる | coverage、tail診断 | 1日を整形せずcalibration shadowを評価 |

## 9. 復旧とRollback

1. 収集、学習、後処理、deployのどこで失敗したか分離します。
2. 最後の正常な`data` commitと現在を比較します。
3. モデル障害ではGit履歴から`.lgbm_model.pkl`と`.lgbm_model_meta.json`を復元します。
4. public JSONを手編集せず、同じ入力からETLを再実行します。
5. promotion gateとpublic artifact検証通過後に再公開します。
6. 原因と再発防止testを文書化します。

## 10. 公開情報と非公開情報

本Runbook、promotion基準、schedule、障害対応原則は再現性と運用信頼性のため公開します。

次はcommitしません。

- API key、GitHub token、credential
- 個人PCのユーザー名と絶対path
- Windows scheduled taskの実行account
- local `.env`内容と認証log

実機固有の登録・削除commandとlog pathは、別の非公開local運用メモで管理します。
