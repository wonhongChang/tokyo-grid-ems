# Tokyo Grid EMS

東京電力パワーグリッド（TEPCO）が公開する電力需給データと気象の観測値・予報をもとに、**東京エリアの時間帯別の電力需要**を予測します。実績が公表されると、どの時間帯にどれだけ予測が外れたかを確認できます。

[ダッシュボードを開く](https://wonhongchang.github.io/tokyo-grid-ems/) · [English](README.md) · [한국어](README_ko.md)

EMSは **Energy Management System**（エネルギーマネジメントシステム）の略です。このプロジェクトの対象は需要予測と監視で、発電設備や電力系統の制御は行いません。

## 需要予測の見方

**今日**のグラフでは、青い線が運用中のモデル（Champion）による予測、薄い青の帯がその95%予測区間、オレンジの線が現時点までの実績です。TEPCOの予測値がある日は、**TEPCO予測** ボタンで比較用の線を追加できます。

![当日の需要実績、当モデルの予測と予測区間、次の1時間の需要予測の発行履歴](docs/assets/forecast-dashboard-ja.png)

*2026年12月12日（日本時間、JST）。次の1時間の予測にSD-H1-P50を使っていた当時の画面です。14:00から15:00までの平均需要の予測を13:29に発表し、13:33に画面への反映を確認しました。グラフの単位は万kW、発行履歴の単位はMWです（1万kW＝10 MW）。*

**当日予測**（D0）には、2026年12月22日から2027年2月28日まで（日本時間）、条件を満たす場合に[J10+W](docs/ja/model-operations-spec.md)を使います。J10は10年分のデータで学習した冬季用のLightGBMモデルです。従来のT+Wも並行して計算し、12月28日から1月8日まではT+Wを基準とします。2027年1月2日の8時台から19時台、3日の5時台から11時台と14時台から18時台に限り、直近の需要実績に基づき、まだ始まっていない時間帯の予測を[試験的に補正します](docs/ja/model-operations-spec.md)。同じ予測値に2種類の補正を重ねることはありません。翌日予測（D-1）は従来どおりです。

Wは直近3時間の需要実績を数時間先までの予測に反映します。実績が届く前に寒波の影響を見通す機能ではありません。5分値を当日の予測曲線全体に使うT+W+Sは、公開予測とは別に検証しています。

**過去の予測を再現した結果であり、実運用の成績ではありません。** データが届くまでの時間を考慮し、27日分の同じ6,090件を比較しました。平均絶対誤差はT+Wの930.18 MWからJ10+Wの820.57 MWに下がりました。一方、予測を修正してかえって誤差が大きくなったケースでは、誤差の増加分の合計が4.33%増えました。[冬季の運用と切り戻し手順（韓国語）](docs/operations/winter-release.md)。

**次の1時間の需要予測**（H1）は、日別グラフの予測線とは別に表示します。当日の定期更新で条件を満たす場合は、SD-Pulse-L/1 が東京電力の直近の5分値を使い、次の正時から1時間の平均需要を予測します。入力や予測値が基準を満たさない場合は従来の SD-H1-P50 を使います。対象時間の開始前に公開を確認できた最後のH1予測と、同時点の従来モデルおよび **Champion** の予測を、同じ実績値で比較します。

## 1日の予測を振り返る

**需要の減少幅はほぼ予測どおりだったのに、なぜ正午の予測は実績を1,880 MWも上回ったのでしょうか。**

12月22日の11時から正午にかけて、需要の減少幅は実績が3,100 MW、Championの公表予測が3,077.3 MWで、差はわずか22.7 MWでした。正午の誤差の大部分は、**11時の時点ですでに予測が実績を1,857.3 MW上回っていたこと**で説明できます。

![12月22日の運用レポート。正午の予測が実績を上回った背景、需要実績と予測、観測気温の推移](docs/assets/operations-report-ja.png)

*2026年12月22日の確定実績24時間分。平均絶対誤差（MAE）は、予測が実績から平均でどれだけ外れたかを表します。Championは692.2 MW、TEPCOは483.3 MWでした。対象時刻ごとの最終公表値を事後に比較したもので、予測の発表時刻までそろえた評価ではありません。*

[運用レポート](docs/ja/ops-report-tab.md)では、当日のMAEを前日の値や直前7日間・30日間の日別MAEの平均と比べられます。記録がそろっていれば、誤差が最大だった時刻について、予測の更新で誤差が縮まったかも確認できます。予測に使った気温と、事後に確認した気温・日照時間は区別し、気象の変化と誤差が同時に生じても因果関係は断定しません。

| タブ | 確認できる内容 |
|---|---|
| 昨日 | 実績の推移、需要の急変、予測誤差の偏り、予備率に関するアラート |
| 今日 | 当日の暫定実績、予測区間とピーク、次の1時間の需要予測と発行履歴 |
| 明日 | 翌日の時間別予測と予想ピーク |
| 検証 | 日別の精度推移、同時に取得した予測同士の比較、過去データによるバックテスト |
| 運用レポート | 予測と実績の動きが異なる時間帯、繰り返す偏り、気象条件、次に確認すべき点 |
| [カレンダー](docs/operations/calendar-web.md) | 日本の祝日、モデルの営業日判定、比較検証専用の特別日程（案内は韓国語） |

ステータスバーでは、**公開データの更新日時**と**日別実績の確定日**を分けて表示します。当日の暫定実績は後から修正されることがあります。

## アーキテクチャ

![TEPCOと気象のデータから需要を予測し、GitHub Pagesで配信する流れと独立した検証・監視](docs/assets/tokyo-grid-ems-architecture.png)

[原寸で表示](docs/assets/tokyo-grid-ems-architecture.png) · [構成の解説と編集用ソース](docs/architecture/tokyo-grid-ems-architecture.md)

| 工程 | 仕組み |
|---|---|
| データの抽出・変換・格納（ETL） | Windows上でDockerを起動し、TEPCOの月別ZIPから確定実績を更新します。Pythonとpandasで需給データと気象庁（JMA）のデータを整え、湿度や過去の気象データをOpen-Meteoで補います。 |
| 予測・異常検知 | LightGBMで需要を予測し、必要に応じて統計モデルで代替します。当日は直近の予測誤差をもとに補正します。需要の急変や予備率などはルールに基づいて監視します。 |
| 当日更新・配信 | GitHub Actionsで当日のCSVと今日・明日の予測を更新します。`data` ブランチのJSONとReact/Viteの画面をGitHub Pagesで配信するため、推論用のAPIサーバーは不要です。 |
| 追加更新の検証 | データの確認予定時刻は02:20、04:20、14:20、16:20、18:20、20:20、22:20（日本時間）です。需要実績や気象データに変化があった場合のみ、直前に公開した当日予測と同じモデルを自動で選び、再計算します。検証結果は公開グラフには反映しません。 |
| 配信の復旧 | データの更新後にPagesへの配信だけが失敗した場合、自動復旧処理が配信条件を満たす最新版を確認し、予測を再計算せずに再配信します。 |
| 運用レポート | Pythonが指標の計算と判定を行い、3言語の本文を作成します。画面では保存された時間別の数値をもとに主な誤差を解説します。 |
| 独立した検証 | 過去の予測を当時の入力で再現するリプレイと、候補の予測を実際の発行に合わせて記録するシャドー評価を区別します。朝の需要予測に日射量の予報が役立つかどうかも、公開予測を変えずに検証します。 |
| 運用監視 | 独立した読み取り専用の処理で公開データとPagesの更新状況、確定実績に基づく予測精度を確認します。予測処理とは別にOpenTelemetryを介してローカルのGrafanaに表示します。 |

---

## TEPCOデータフォーマット

| 項目 | 内容 |
|------|------|
| 出典 | TEPCO公開 電力需給データ |
| エンコーディング | **cp932 (Shift-JIS)** |
| 単位 | **万kW (= 10 MW)** |
| フォーマット | 複数テーブルが空行で区切られた**マルチセクションCSV** |

---

## リポジトリ構造

```
.
├── python/
│   ├── tepc_parser.py          # TEPCOマルチセクションCSVパーサー
│   ├── etl/
│   │   ├── run_batch.py        # バッチ実行 (CSV → JSON生成)
│   │   ├── fetch_tepco.py      # TEPCO月次ZIP取得
│   │   ├── fetch_today.py      # 当日リアルタイムデータ取得
│   │   └── quality_gate.py     # 品質チェック
│   ├── forecast/              # 需要モデル、補正、予測区間
│   ├── anomaly/               # 異常検知
│   ├── eval/                  # 指標、レポート、replay、Review Bundle、challengerツール
│   └── observability/         # 公開データを読み取る監視処理
├── scripts/                   # ローカル実行制御、データ復元、公開
├── ops/observability/         # 独立した監視環境とGrafanaダッシュボード
├── docker/                    # 分離されたshadowランタイムイメージ
├── docker-compose.yml         # ローカルETLと独立shadowサービス
├── web/                        # React/Vite ダッシュボード
├── docs/
│   ├── en/                     # 英語ドキュメント
│   ├── ko/                     # 韓国語ドキュメント
│   ├── ja/                     # 日本語ドキュメント
│   └── assets/                 # READMEとドキュメント用画像
└── data/
    └── raw/                    # 元CSVデータ（通常はローカル取得、git除外）
        └── YYYY/
            └── YYYYMM_power_usage/
```

---

## クイックスタート

### ダッシュボードのプレビュー

Git、Python 3、Node.jsをインストールし、リポジトリのルートで実行します。

```bash
python scripts/restore_public_from_data_branch.py
cd web
npm ci
npm run dev
```

復元コマンドは `web/public/` を `origin/data` の内容で置き換えます。未公開のローカルファイルは事前に退避してください。プレビューではETLもOpenAIの呼び出しも実行しません。

**公開画面との違い：** Pagesのビルド時に、`status.json` に次の1時間の発行情報（`hourlyNext`）と、確認できた予測の作成時刻（`forecastBuiltAt`）を追加します。運用レポートの気象・比較データもこのときに作成するため、`data` ブランチの復元だけでは一部の情報が表示されない場合があります。

### 運用ETLの実行と公開

Windows上での実行には、Docker Desktop、`py` で起動できるPython 3.14、Gitの認証情報、GitHub Actionsのワークフローを実行する権限が必要です。リポジトリのルートで実行してください。以下のコマンドは実際にデータを公開するため、プレビューには使用しないでください。

```powershell
# 初回手動実行: 確定履歴ETLが必要な場合はイメージをビルド
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\local_etl.ps1 -Build -Publish -AllowOffSchedule

# 以降の手動実行
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\local_etl.ps1 -Publish -AllowOffSchedule
```

ホストは公開済みのデータとモデルの状態を復元します。前日の実績が未確定なら、Dockerで過去データを更新し、結果を検証・公開した後に配信と当日更新を依頼します。既に確定していれば過去データの処理を省略し、未生成のv8レポートのみを復旧できます。`-AllowOffSchedule` は朝の定時実行時間外の手動実行を許可します。公開にはコンテナではなくホストのGit認証情報を使います。

Pythonだけでローカル成果物を再生成する場合は、`requirements.txt`をインストールし、`python python/etl/fetch_tepco.py`、`python python/etl/run_batch.py --input data/raw --out web/public`を順に実行します。モデル・状態の成果物を復元していない新環境では、配備済みChampionの再現は保証されません。

### GitHub Pages デプロイ

[DEPLOY_ja.md](DEPLOY_ja.md) を参照してください。

---

## 静的JSON出力物

`data`から復元する、または該当パイプライン/ツールが生成する`web/public/`の主要成果物です。

| ファイル | 内容 |
|------|------|
| `status.json` | データの更新日時、実績の確定範囲、今日・明日の予測概要。Pagesでは次の1時間の発行状況と履歴も提供 |
| `alerts/YYYY-MM-DD.json` | 異常検知イベント一覧 |
| `forecast/YYYY-MM-DD.json` | 時間別予測値 + 予測区間（95/99%） |
| `actual/YYYY-MM-DD.json` | 時間別需要。23時台の実績が未公表の場合、`actualMw` にTEPCOの予測値が入ることがあります。`actualSource=tepco_forecast_fallback` は実績ではありません。 |
| `ops/hourly-next/` | 次の1時間の予測の発行記録と、同時点のChampionの予測値 |
| `metrics/forecast_accuracy.json` | 当モデルとTEPCOの最終公開値を事後に比較した参考指標 |
| `metrics/forecast_vintage_accuracy.json` | 同時に取得し、対象時間までの残り時間をそろえた当モデルとTEPCOの比較 |
| `reports/daily/*.json` | 検証タブで使用する日次サマリー |
| `reports/ai/daily/{ko,en,ja}/*.json` | 日付別のレポート原本。v8ではPythonが作成した本文と、採用した場合は検証済みの根拠を保存 |
| `reports/weather/YYYY-MM-DD.json` | Pages専用。公表予測に使われた予報気温、東京の観測気温と日照時間 |
| `reports/trend.json` | Pages専用。日別MAEと、記録を確認できた場合は最大誤差の対象時刻より前に保存された最初と最後の予測値 |
| `forecast_snapshots/`、`reports/internal/` | 発行時点ごとの予測、補正段階、診断データ。画面からの直接リンクはありません。 |

バックテスト・replay・昇格の成果物は[モデル運用仕様](docs/ja/model-operations-spec.md)を参照してください。特に`model_contract_comparison.json`は明示的な昇格ツールが作成し、毎回のETLでは再生成しません。`internal`という名前はアクセス制御を意味せず、静的配信に含まれる場合があります。

> 対象時間は日本標準時（JST、UTC+09:00）です。元データの1万kWは10 MWに相当します。

### 運用レポートの生成方法

- v8では予測と実績が24時間分そろうと、需要水準のずれと、1時間の変化幅のずれを分けて解説します。`--status-only` は検証タブの日次サマリーを更新しますが、v8のレポートは生成しません。
- GPT-6 Luna（`none` / `4000`）の利用は任意です。一日の需要の動き、繰り返す偏り、反例を踏まえ、追加で確認する箇所を最大1件選びます。該当がなければ選びません。呼び出しは対象日ごとに最大1回で、Pythonが原本と照合した結果を3言語で共有します。呼び出しや検証に失敗しても主要な解説は表示されます。
- 旧v5はAIが生成した英文を翻訳する方式でした。どちらの方式も需要予測は変更しません。
- ETLで有効化する場合は、起動前に`TOKYO_GRID_EMS_OPENAI_API_KEY`と`OPENAI_DAILY_REPORT_AUTO_ENABLE=true`を設定します。専用レポートCLIでは代わりに`--use-openai`を指定します。`.env`やキーはコミットせず、プロジェクトのレポートに汎用の実行時変数`OPENAI_API_KEY`を使わないでください。

[v8の設定・費用・未生成レポートの復旧](docs/ja/ops-report-tab.md#v8) · [旧v5の検証ルール](docs/ja/ai-report-guardrails.md)

---

## ドキュメント

- [初めて読む人のためのプロジェクトガイド](docs/ja/project-walkthrough.md)
- [LightGBMモデル設計](docs/ja/lgbm-design.md)
- [モデル運用仕様](docs/ja/model-operations-spec.md)
- [モデル昇格および性能低下Championポリシー](docs/ja/model-promotion-policy.md)
- [運用 Runbook](docs/ja/operations-runbook.md)
- [公開データの監視ガイド（韓国語）](ops/observability/README.md): 独立した OpenTelemetry リーダーが公開済みデータをローカルの Grafana に表示します。定期 ETL のトレースは有効になりません。
- モデルレビュー用ツール: [根拠パッケージと読み取り専用 CLI](docs/ja/review-bundle-cli.md)、[検証概要](docs/ja/review-bundle-validation.md)
- 実験用 [学習型 intraday challenger と分離された shadow 評価](docs/ja/learned-intraday-challenger.md)
- 独立 [Docker multi-challenger shadow service](docs/ja/docker-intraday-shadow.md)
- [気温データ連携設計](docs/ja/weather-integration.md)
- [データ保持とアーカイブ戦略](docs/ja/data-retention-strategy.md)
- [モデル評価リポート](docs/ja/model-evaluation.md)
- [異常検知基準](docs/ja/anomaly-criteria.md)
- [運用レポートタブ](docs/ja/ops-report-tab.md)
- [JSONスキーマ契約](docs/ja/json_schema.md)

---

## 主な開発履歴

| 時期（JST） | 主な変更 |
|---|---|
| 2026-05 | プロジェクト開始。LightGBMを導入し、発行時点の予測の保存とローカルのDocker ETLを開始しました。 |
| 2026-08 | 発行条件をそろえた予測の比較を導入し、[v14-r2を運用モデルに採用](docs/ja/model-improvements/model-improvement-2026-08-21-v14-r2-source-robust-day-ahead.md)しました。 |
| 2026-09 – 2026-10 | [週末夕方の補正](docs/ja/model-improvements/model-improvement-2026-09-21-observed-evening-recovery.md)を改善し、発行時点の資料を確認するReview Bundleと独立したシャドー評価を追加しました。 |
| 2026-11-10 | 公開データとPagesの更新状況をOpenTelemetryで監視する仕組みを導入しました。 |
| 2026-11-26 | 3言語のv8運用レポートを導入しました。 |
| 2026-11-28 – 29 | Pagesの自動復旧と次の1時間の独立した予測を追加し、レポートで時間別の誤差を可視化しました。 |
| 2026-12-12 | 当モデルの予測を標準で表示し、TEPCOの予測線は必要に応じて追加できるようにしました。 |
| 2026-12-21 | 次の1時間の予測にTEPCOの5分ごとの需要実績を取り入れました。条件を満たさない場合は従来のH1モデルを使います。 |
| 2026-12-21 | 当日予測に冬季モデルを導入しました。精度の比較や切り戻しに備え、再学習した標準モデルも残しました。 |
| 2026-12-22 | J10+Wを条件付きで導入し、年末年始は従来のT+Wを継続。閲覧専用のカレンダーを追加しました。 |
| 2026-12-23 | 運用レポートで需要水準と変化幅のずれを区別し、気象観測、直前7日間・30日間の成績、予測更新の効果を確認できるようにしました。 |
| 2026-12-25 – 26 | 日射量の予報を使った朝の需要予測の検証を開始。公開処理が成功しても検証記録が欠ける場合に備え、[記録の照合手順](docs/operations/winter-release.md)（韓国語）を追加しました。 |

[過去のモデル改善履歴](docs/ja/model-improvements/README.md) · [モデルの点検記録](docs/ja/model-reviews/README.md)

---

## 作者

- Chang Wonhong
- LinkedIn: https://www.linkedin.com/in/wonhong-chang-6660a0177/

---

## ライセンス

このプロジェクトは [MIT License](LICENSE) の下で公開されています。
