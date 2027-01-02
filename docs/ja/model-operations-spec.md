# モデル運用仕様

> TokyoGridEMSのLightGBM予測モデルを運用、点検、変更するときに参照するモデル運用仕様書です。

言語: [English](../en/model-operations-spec.md) · [한국어](../ko/model-operations-spec.md)

構造別の参考: [運用モデル設計](lgbm-design.md) · [Read-only Review Bundle](review-bundle-cli.md) · [Challenger研究](learned-intraday-challenger.md) · [Lead別Shadow研究](lead-aware-intraday-shadow.md) · [Docker Shadow runtime](docker-intraday-shadow.md)。Review Bundleは任意で使うローカル証拠ツールで、replay実行・昇格判断エンジンではありません。研究・Shadow成果物は本番予測の入力やモデルの自動昇格には使いません。

---

## 当日予測と比較用の記録

通常の当日予測モデル（B）と[冬季モデル（T）](lgbm-design.md)は、2026年11月22日までのデータで学習した。翌日予測（D-1）とH1の基準値には従来モデル（A）を引き続き使う。Tを選択できるのは、2026年12月21日から2027年2月28日まで（両日を含む、日本時間）の当日予測の定時更新に限る。GitHub ActionsとWindowsの運用環境で、それぞれ `TGEMS_D0_REFIT=1` と `TGEMS_D0_WINTER=1` の両方が必要となる。

**当日予測への条件付き導入（J10+W/1）。** J10の学習期間は2016-11-23から2026-11-22まで。`TGEMS_J10_MODE=live` かつ `TGEMS_D0_W=1` の場合、2026-12-22から2027-02-28まで（日本時間）、検証を通過したJ10を公開し、同時に計算したT+Wを比較用に保存する。2026-12-28から2027-01-08まで（両日を含む）、またはJ10の検証に失敗した場合は従来のT+Wを使う。Wの適用は実績が条件を満たす場合に限る。T+W+Sの並行検証は引き続きT+Wを基準とする。J10のみを停止するには、GitHubで `TGEMS_J10_MODE=off` を設定し、Windowsで `data/raw/.j10.disabled` を作成する。Wは有効のままにする。[冬季の運用と切り戻し](../operations/winter-release.md) · [カレンダーと検証専用の特別日程](../operations/calendar-web.md)（いずれも韓国語）。

**年始限定の試験運用（`NY-Limited/1-E`）。** 対象は2027年1月2日の8時台から19時台、3日の6時台から11時台（日本時間）のうち、まだ始まっていない時間帯。直近3時間について、需要実績から各時間帯の開始前に最後に算出したT+Wの予測値を引く。差の中央値と年始モデルKが示す補正の向きが一致した場合に限り、最大500 MWまで補正する。比較用のT+Wと予測区間の幅は維持し、根拠が不足した場合は補正しない。過去のシミュレーションに基づく2日間の試験で、恒久的な切り替えではない。停止時はGitHubで `TGEMS_NY_E=off` を設定し、Windowsで `data/raw/.ny-e.disabled` を作成する。

3日朝のKによる補正は、5時台の更新では6・7時台、6時台の更新では7時台のみが追加対象となる。8時台以降の停止基準は変わらない。過去5年の1月3日の再現検証で、早朝にKが働いたのはいずれも過大予測を抑えたケースで、需要の急回復時にも有効とは限らない。GitHubで `TGEMS_NY_EARLY=off` を設定し、Windowsで `data/raw/.ny-early.disabled` を作成すると、早朝の追加分と次の試験がともに停止する。

**1月3日限定の需要変化に基づく補正（`NY-Rebound/1-S`）。** 5時台から7時台と14時台から18時台のうち、次の正時から3時間分を対象とする。直近3時間の実績値それぞれに、過去10年（2017～2026年）の1月3日に同じ時間帯から予測対象までに生じた需要変化の中央値を加える。3通りの試算値がすべてT+Wを上回るか、すべて下回る場合に限り、最も近い試算値との差の半分を反映する（上限500 MW）。Kで補正した値には重ねて適用しない。予測区間の幅と比較用の予測値を維持し、誤差の拡大を監視する。[過去の再現検証](../operations/winter-release.md)は運用実績ではない。この補正だけを停止するには `TGEMS_NY_REBOUND=off` と `data/raw/.ny-rebound.disabled` を使う。

**予測の記録と精度の評価は別の段階である。** 冬季の補正候補はJ10+Wの定時更新に合わせて別途記録し、日射量の予報を使う朝の候補は公開処理の終了後に計算する。どちらも公開予測には反映しない。気象データの受信やPagesへの配信が成功しても、候補の予測値が保存されたとは限らない。同じ発行回の公開予測と照合し、対象時間の開始前に候補の予測値が保存されたことを確かめたうえで、需要実績の確定後に誤差を比較する。記録の欠落、遅延、基準となる公開予測による代替は[それぞれの検証手順](../operations/winter-release.md)（韓国語）に従って区別する。

更新のたびにモデルファイル、設定、入力、24時間分の予測値と予測区間を検証する。Tの検証に失敗した場合は同時に計算したBを、Bの検証にも失敗した場合はAを使う。実績が届いた時間帯の予測値と区間は変更しない。Tの採用時は、比較用のBを `d0Refit.baselineSeries`、H1の入力用のAを `d0Refit.referenceSeries` に分けて保存する。予測区間の補正は切り替え前の履歴から始め、その後は各モデルの予測誤差を使う。

**開発時の再現評価であり、運用実績ではない。** 2026年11月24日から12月20日までの27日間に発行した457回分、対象時間帯の開始前の予測6,090件で、平均絶対誤差（MAE）はAが1,096.35 MW、Bが1,017.76 MW、Tが960.82 MWだった。TはBより5.59%改善したが、12月20日を除くと改善率は2.72%だった。日別で改善したのは27日中13日で、日単位で算出したMAEの比（T/B）の95%信頼区間（0.8874～1.0067）には1が含まれる。今後の改善を保証するものではない。

**数時間先の予測（T+W/1）。** `TGEMS_D0_W=1` の場合、通常の補正を終えた T と SD-Departure/2-W を組み合わせます。直近の連続した3時間の実績と、営業日・非営業日の区分が同じ過去8日間の需要の動きを比較します。直近の実績が得られた時間帯の終了から1〜6時間後に始まる区間のうち、まだ始まっていないものだけが対象です。T の予測区間の幅、前日からの繰越の基準、H1 の入力、T と B の成績比較は変えません。入力不足や W の検証失敗時は T を使います。[配信と監視](../operations/public-freshness-and-pages.md#d0-tracking)。

開発時に同じ6,090件を再現した結果、MAE は T の960.82 MWから T+W の930.18 MWに、各時間帯が始まる直前の621件では669.45 MWから499.92 MWに下がりました。修正幅の95パーセンタイルは542.8 MWから580.2 MWに上昇しました。運用開始後の成績ではありません。

**J10の再現評価。** 実運用でデータが届くまでの時間を考慮し、同じ27日分の6,090件を比較した。MAEはT+Wの930.18 MWからJ10+Wの820.57 MWに低下したが、予測の修正による誤差拡大分の合計は4.33%増加した。実運用の成績でも、日次レポートのTとBの比較でもない。

**再評価。** Tの発行記録がある日のレポートでは、各時間帯の開始前に生成・保存された最後のTと同時点のBを、確定実績に照らして比較する。BとAの比較は合算せず、画面への公開時刻も保証しない。確定実績が7日分以上、比較可能な対象時間帯が100時間分以上そろったら再評価する。同一時間帯の予測は重複して数えない。非営業日、8時台、更新によって誤差が拡大した事例は個別に確認する。試験は自動延長しない。

**切り戻し。** Bに戻す場合は、GitHubの変数を `TGEMS_D0_WINTER=0` に設定し、Windowsの運用ルートに `data/raw/.d0-winter.disabled` を作成する。再学習モデルは有効のままにする。Aに戻す場合は `TGEMS_D0_REFIT=0` に設定し、`data/raw/.d0-refit.disabled` を作成する。次の定時更新でモデルのSHA、実績取得済みの時間帯の予測値、H1の発行記録を確認する。過去の発行記録は書き換えない。

## 次の1時間の需要予測（H1）：SD-Pulse-L/1 と SD-H1-P50

定時発行のときだけ、`TGEMS_H1_ISSUE` の未設定・空値は既定で有効、`0` は無効、不正値は安全側で無効とする。待機・無効・発行欠落・開始前の発行確認はPages配信の正常性と別である。該当実行の記録がない場合は未確認とし、遅延した記録を遡及発行・採点しない。


`TGEMS_H1_LEVEL=1` の場合も、まず SD-H1-P50 を計算する。SD-Pulse-L/1 を採用できるのは、JST 03時、05～13時、15時、17時、19時、21時の定期 `intraday` 実行のみ。当日0時から直前までの各時間帯の実績、気象データ（次の2時間は気象庁の予報）、既存の東京電力の応答に含まれる毎正時から連続した5分値が1点以上必要。予測生成時点までに受信済みで、最新の観測時刻から受信までが20分以内、予測生成までが25分未満であること。入力不足・異常、対象外の時間帯、モデル障害時には従来の H1 を使う。H2 は変更しない。

当日の定時発行のみ、直前の完了時間帯の実績があり対象開始前である場合に、次の正時から1時間を発行する（JST）。D-1、preview、Champion の状態と区間学習は変わらない。対照値は**同じ発行**の Champion。運用 MAE は対象ごとに開始前の確認済み最終発行を選び、同じ観測実績で比較する。暫定実績は改訂され得る。対応する実績がなければ採点しない。

`hourlyNext.rows[].selection` に採用モデルと予測値、代替理由、受信時刻、標本数を記録する。外側の `forecastMw` は常に SD-H1-P50 の値で、`selection` がない場合はこれを表示する。運用レポートでは代替を含む公表値を従来の H1、Champion と比較する。L 採用時の比較では従来の H1 も同じ時間帯に絞る。

発行時が JST の01～22時、毎時10分以降で、直前の完了時間帯（m−1）の観測平均がある場合に限り、次の時間帯（m+1）を対象とする。開始前の公開を確認できない記録は以前の発行を置換せず、採点から除外する。

## 1. モデル概要

### タイムゾーン運用原則

システム全体の基準時刻はJST(UTC+9)に統一します。TEPCOとJMAのデータは日本時間基準で提供されますが、GitHub ActionsのcronはUTC基準で動作するため、スケジュール表現とデータ処理時刻を分けて管理します。

運用ルール:

- データrowのtimestamp、forecast date、actual dateはJSTで解釈します。
- GitHub Actions cronはUTCで記述し、コメントや文書ではJST実行時刻を併記します。
- ETL、intraday update、daily report、snapshot生成はJST日付で評価します。
- 日付境界のresidual carry-overはUTC深夜ではなくJST日付境界を使います。

| 項目 | 現在値 |
|---|---|
| 運用モデル | LightGBM quantile regression |
| 実装 | `python/forecast/lgbm_model.py` |
| 特徴量生成 | `python/forecast/feature_builder.py` |
| 後処理 | `python/forecast/adjustment.py`, `python/forecast/intraday_correction.py` |
| 運用contract | `v14-r2-source-robust-day-ahead` |
| Interval contract | `q025_q50_q975_p95_v14_source_robust_day_ahead` |
| D-1 / H1 reference | SHA-256 `c2914b699dc306c61c6eb8f777d99fdebf1f7336dbf83bd01d851156e8b0cdd3` |
| D0 (B) · `v14-r2-d0-20261122` | SHA-256 `b49443e66c1dcc5517aa2a1f33d0f8a860c5f4ec7dfe3811c9727e3d3c555f27` |
| D0 (T) · `v14-r2-d0-heat-20261122` | SHA-256 `0acd60c5520a8d81c2b7c99d7a2a5a85fd6404596459109887c57cecf0b8f31b` |
| D0 (J10) · `v14-r2-d0-j10-20261122` | SHA-256 `e7cfc9dd8fc42b336070426d6eaabe11993fd6db6a871a2f47c16dbf80070f06` |
| Rollback artifact | v11 SHA-256 `28b75352b8b13713aba04880111dd11b3450864a3580f355081072af4266a640` |
| 最小学習量 | `90 * 24 = 2160` hourly rows |
| fallback | `baseline_dow_hour_mean` |

モデルは時間別の電力需要を予測し、今日/明日の予測線、p95/p99予測バンド、異常検知用のexpected demandを生成します。

運用v14-r2 artifactは絶対需要quantile regressor 3つと複数のq50補助経路を含みます。

| モデル | alpha | 役割 |
|---|---:|---|
| `q025` | 0.025 | p95下側推定 |
| `q50` | 0.50 | 中心予測線 |
| `q975` | 0.975 | p95上側推定 |
| `q50_lag24_residual` | 0.50 | `actual_mw - lag_24h`の中央値推定 |
| `q50_non_business` | 0.50 | 土日祝日の中心線を補助する推定 |
| `q50_feature_views` | 0.50 | 不安定な気象入力を減らしたsource-robust並列推定 |
| `q50_lag_unavailable` | 0.50 | 未確定需要lag特徴量を除外したD-1推定 |
| `q50_lag_unavailable_non_business` | 0.50 | 土日祝日D-1 specialist |

通常のD0推論は絶対q50、lag-24残差、非営業日構造を維持します。source viewは500MW trust regionに制限されます。D-1行で`lag_24h`または直近営業type需要がない場合、LightGBM欠損分岐ではなく縮小情報集合の専用モデルを使います。非営業日specialistはweight 1.0です。

Same-regime補正はJSTで前日に発行するD-1予測にのみ適用します。同一レジームの直近3確定日の日平均残差の中央値に25%を掛け、+/-1,000MWに制限します。不変のD-1発行本がある残差のみを使用し、D0 seedと古い同一レジーム標本を除外します。別レジームの新しい記録では代替しません。当日D0ではこのD-1補正を再利用せず、従来のintraday補正を維持します。

最終p95 targetは直近28日の事前発行本をリード区分と対象時間帯で集計します。互換性のある各集計には24標本・4日以上が必要で、有効な同一レジーム/全レジーム誤差q95の大きい方に1.05を掛けます。証跡不足、artifact・政策不一致、必要半幅3,750MW超過の場合はnative区間の正規化・上限制御を維持します。政策fingerprintのない過去発行本は新集計を初期化できず、導入直後は区間が広がる可能性があります。代替区間やp95という名称だけでは実測包含率95%を保証できません。[配信補正契約の改善](model-improvements/model-improvement-2026-09-09-serving-calibration-contracts.md)に詳細を記載しています。

---

## 2. データソースと優先順位

### 電力データ

| 優先 | データ | 役割 | 運用メモ |
|---:|---|---|---|
| 1 | TEPCO月次ZIP CSV | 確定済み過去実績、学習target | 通常は翌朝更新。GitHub-hosted runnerでは403の可能性 |
| 2 | TEPCO intraday CSV | 当日実績補完 | ライブ画面とintraday residual correctionで使用 |
| 3 | `actual/YYYY-MM-DD.json` | 月次ZIP更新前のgap補完 | ETL遅延時にcacheを補強 |
| 4 | TEPCO forecast fallback | 23時など未確定実績の一時入力 | lag入力安定化用。検証actual扱いは禁止 |

TEPCO forecast fallbackは継続性のための一時入力です。lag構築には使えますが、residual計算、モデル検証、異常検知actual判定からは除外します。

### 気象データ

| 時間範囲 | 気温優先順位 | 湿度優先順位 | 運用メモ |
|---|---|---|---|
| 最近の観測取得 | JMA AMeDAS優先、欠落はOpen-Meteo archive | JMA AMeDAS優先、欠落はarchive | 開始日と終了日の差が3日以下で、終了日が今日-2日以降ならAMeDAS優先 |
| 古い/広い期間の過去取得 | Open-Meteo archive | Open-Meteo archive | 未来湿度補完用のOpen-Meteo JMAとは別経路 |
| 近未来 | JMA公式予報 | 最新AMeDAS湿度forward fill | 気温はJMA forecastを信頼 |
| 未来湿度補完 | JMA forecast temperature維持 | Open-Meteo JMA、その後は季節湿度平均 | Open-Meteo JMAは予報湿度だけを補完 |
| 公式予報取得失敗 | ETL予報拡張で既存cacheを維持 | 既存cacheを維持 | 別の予報気温で代替せず、未来入力の欠落が残る場合あり |

`fetch_forecast_temps`は公式気温の取得失敗や空の結果に例外を出し、ETL予報拡張はそれを受けて既存cacheを維持します。季節湿度平均は予報湿度の最終補完値で、気温の代替値ではありません。`weather_source`は予測線が急に変化した時の重要な診断フィールドです。

### 観測入力の欠落と外部benchmarkの文脈

2026-08-21のcache監査は、2023-01-01から現在の予測horizonまで31,897時間行を対象としました。気温は完全でしたが、`humidity_pct`、`discomfort_index`、`weather_source`は全履歴の93.0%が欠落し、直近60日だけ3項目が完全でした。LightGBMは欠損値を扱えますが、この履歴では季節をまたぐ安定した湿度反応を学習しにくい状態です。

| 欠落 | 現在のproject入力 | より豊富な運用文脈を示す公開根拠 | 優先度 |
|---|---|---|---:|
| 時間解像度 | 1時間需要 | TEPCO AREA実績ファイルは30分需要・発電・再エネ出力を提供 | 高 |
| 気象空間場 | 東京AMeDAS 1地点 | 広域需要は供給地域内の気象差に反応し得る | 高 |
| 予報vintage | 過去replayに最終観測気象を使用 | 実際の発行時点で利用可能だった気象予報を保存していない | 最優先 |
| 再エネ文脈 | 運用featureなし | AREAファイルには再エネ出力がある。5個のlag feature実験は28日のみ改善し56/84日を悪化させたため棄却 | 中、再設計必要 |
| 運用文脈 | calendarと祝日 | 産業稼働予定、大規模event、demand response、系統運用signalなし | 研究 |

TEPCOの非公開production featureは不明です。特定の非公開入力を使うという説明は事実ではなく推定として扱います。projectが先に解消できる欠落は発行時点weather vintageの保存で、その後に地域気象と30分shape featureを同じ28/56/84日gateで評価します。

---

## 3. LightGBMハイパーパラメータ

表は主な時間別trainerの既定値と区間設定であり、すべての補助モデル・保存boosterのパラメータ一覧ではありません。候補overrideは別途確認します。現在の本番configは主trainerの`subsample_freq`を上書きしません。

| パラメータ | 現在値 | 意図 |
|---|---:|---|
| `objective` | `quantile` | 予測バンド生成 |
| `alpha` | `0.025 / 0.50 / 0.975` | 下側/中心/上側モデル |
| `n_estimators` | `500` | 非線形需要パターンを十分に学習 |
| `learning_rate` | `0.05` | 安定したboosting step |
| `num_leaves` | `31` | 中程度の木の複雑度 |
| `min_child_samples` | `20` | 小さなsplitの過学習防止 |
| `subsample` | `0.8` | 設定上の行比率。`subsample_freq=0`では適用しない |
| `subsample_freq` | `0` (LightGBM既定値) | 行baggingは無効。正のfrequencyが必要 |
| `colsample_bytree` | `0.8` | 特定lag群への依存を緩和 |
| `min_p95_half_width_mw` | `500` | 非現実的に狭いバンドを防止 |

運用上は、LightGBMの複雑度を変える前に、データ品質、lag regime、calibration挙動を先に確認します。

Challenger実験では、`forecast.training_window_days`、`forecast.n_estimators`、`forecast.learning_rate`、`forecast.lightgbm_params`を任意で指定できます。これらは再現可能な候補実験用であり、現在の本番設定では有効化していません。`training_window_days`は90日以上、`lightgbm_params`は実装が許可した正則化・複雑度キーだけを受け付けます。変更した候補は、同一cutoffのChampion replayと28/56/84日検証を再度通過するまで運用モデルへ反映しません。

---

## 4. 特徴量カタログ

統合q50、lag-24残差、q025/q975モデルは63特徴量を使用します。非営業日専用q50はsource-sensitive delta 4個を除いた59特徴量を使用します。現在の実装ではLightGBMに`categorical_feature`を明示的に渡しておらず、多くの特徴量はnumeric matrixとして入力されます。そのため「論理型」は人間が解釈する意味、「モデル入力型」はモデルに渡る形式を表します。

### カレンダー

| No. | 特徴量 | 論理型 | モデル入力型 | 出所 | 意味 | 運用メモ |
|---:|---|---|---|---|---|---|
| 1 | `hour` | categorical-like integer | Integer/Numeric | timestamp | 0-23時 | 日内需要リズムの中心 |
| 2 | `dayofweek` | categorical-like integer | Integer/Numeric | timestamp | 曜日 | 平日/週末パターン |
| 3 | `month` | categorical-like integer | Integer/Numeric | timestamp | 月 | 季節性 |
| 4 | `is_holiday` | binary flag | Integer/Numeric | `jpholiday` | 日本の祝日 | 祝日需要の変化 |
| 5 | `is_weekend` | binary flag | Integer/Numeric | timestamp | 土日 | 非営業日需要 |
| 6 | `is_non_business_day` | binary flag | Integer/Numeric | weekend or holiday | 非営業日統合flag | 遷移ロジックの主要gate |

### Lagとrolling統計

| No. | 特徴量 | 論理型 | モデル入力型 | 出所 | 意味 | 運用メモ |
|---:|---|---|---|---|---|---|
| 7 | `lag_24h` | continuous lag | Float/Numeric | actual cache | 前日同時刻需要 | 強い短期慣性。営業/非営業境界で汚染されやすい |
| 8 | `lag_48h` | continuous lag | Float/Numeric | actual cache | 2日前同時刻需要 | 前日が異常な場合の補完 |
| 9 | `lag_168h` | continuous lag | Float/Numeric | actual cache | 1週前同時刻需要 | 週間リズム。祝日/天候差に弱い |
| 10 | `lag_336h` | continuous lag | Float/Numeric | actual cache | 2週前同時刻需要 | 安定した曜日/季節基準 |
| 11 | `roll_4w_mean` | rolling statistic | Float/Numeric | actual cache | 直近4週同曜日/同時刻平均 | 安定したanchor |
| 12 | `roll_4w_std` | rolling statistic | Float/Numeric | actual cache | 直近4週の変動性 | パターン不安定性 |

### 祝日/営業日文脈

| No. | 特徴量 | 論理型 | モデル入力型 | 出所 | 意味 | 運用メモ |
|---:|---|---|---|---|---|---|
| 13 | `lag_last_biz_hour` | continuous lag | Float/Numeric | actual + calendar | 直前営業日同時刻需要 | 連休後復帰を補完 |
| 14 | `lag_last_nonhol_hour` | continuous lag | Float/Numeric | actual + calendar | 直前非祝日同時刻需要 | 祝日歪みを緩和 |
| 15 | `consec_holiday_len` | ordinal count | Integer/Numeric | calendar | 直前連続休日数 | GW/連休後文脈 |
| 16 | `days_since_holiday_end` | ordinal count | Integer/Numeric | calendar | 休日終了後日数 | 復帰1日目/2日目の分離 |
| 17 | `major_holiday_season` | categorical-like integer | Integer/Numeric | date range | GW/Obon/New Year zone | 大型連休周辺の処理 |

### 気象/環境

| No. | 特徴量 | 論理型 | モデル入力型 | 出所 | 意味 | 運用メモ |
|---:|---|---|---|---|---|---|
| 18 | `temp_c` | continuous weather | Float/Numeric | JMA/AMeDAS | 気温 | 冷暖房需要の基本driver |
| 19 | `cooling_degree` | continuous derived | Float/Numeric | derived | `max(0, temp_c - 22)` | 冷房需要 |
| 20 | `heating_degree` | continuous derived | Float/Numeric | derived | `max(0, 18 - temp_c)` | 暖房需要 |
| 21 | `apparent_temp_c` | continuous weather | Float/Numeric | humidity-derived | 体感温度 | 湿度影響 |
| 22 | `apparent_cooling_degree` | continuous derived | Float/Numeric | derived | 体感冷房degree | 高湿度日の冷房信号 |
| 23 | `temp_anomaly_7d` | continuous delta | Float/Numeric | weather history | 直近7日平均との差 | 急な暑さ/寒さ |
| 24 | `temp_anomaly_doy` | continuous delta | Float/Numeric | month/hour baseline | 季節基準偏差 | 季節外れの気温 |
| 25 | `temp_delta_24h` | continuous delta | Float/Numeric | weather lag | 前日同時刻との差 | `lag_24h`信頼度調整 |
| 26 | `cooling_delta_24h` | continuous delta | Float/Numeric | weather lag | 前日冷房degreeとの差 | 前日慣性を調整 |
| 27 | `temp_delta_168h` | continuous delta | Float/Numeric | weather lag | 前週同時刻との差 | `lag_168h`信頼度調整 |
| 28 | `cooling_delta_168h` | continuous delta | Float/Numeric | weather lag | 前週冷房degreeとの差 | 週間天候差 |
| 29 | `temp_delta_1h` | continuous delta | Float/Numeric | weather sequence | 1時間気温変化 | 朝上昇/午後下降 |
| 30 | `temp_delta_2h` | continuous delta | Float/Numeric | weather sequence | 2時間気温変化 | 短期方向安定化 |
| 31 | `apparent_temp_delta_1h` | continuous delta | Float/Numeric | weather sequence | 1時間体感温度変化 | 湿度込み方向 |
| 32 | `cooling_delta_1h` | continuous delta | Float/Numeric | weather sequence | 1時間冷房degree変化 | 冷房負荷方向 |
| 33 | `cooling_degree_3h_mean` | rolling weather | Float/Numeric | rolling weather | 3時間冷房蓄積 | 短期熱慣性 |
| 34 | `cooling_degree_6h_mean` | rolling weather | Float/Numeric | rolling weather | 6時間冷房蓄積 | 半日熱慣性 |
| 35 | `heating_degree_3h_mean` | rolling weather | Float/Numeric | rolling weather | 3時間暖房蓄積 | 短期寒さ慣性 |
| 36 | `heating_degree_6h_mean` | rolling weather | Float/Numeric | rolling weather | 6時間暖房蓄積 | 半日寒さ慣性 |
| 37 | `temp_72h_mean` | rolling weather | Float/Numeric | rolling weather | 72時間平均気温 | 熱メモリ |
| 38 | `cooling_degree_72h_mean` | rolling weather | Float/Numeric | rolling weather | 72時間冷房蓄積 | 猛暑継続 |
| 39 | `heating_degree_72h_mean` | rolling weather | Float/Numeric | rolling weather | 72時間暖房蓄積 | 寒波継続 |

### Interactionとlag context

| No. | 特徴量 | 論理型 | モデル入力型 | 出所 | 意味 | 運用メモ |
|---:|---|---|---|---|---|---|
| 40 | `business_morning_x_temp_delta_24h` | interaction | Float/Numeric | derived | 営業日朝 x 24h気温変化 | 朝rampの気象反応 |
| 41 | `business_morning_x_temp_anomaly_7d` | interaction | Float/Numeric | derived | 営業日朝 x 直近偏差 | 急な冷暖房負荷 |
| 42 | `business_morning_x_temp_anomaly_doy` | interaction | Float/Numeric | derived | 営業日朝 x 季節偏差 | 季節外れ冷暖房 |
| 43 | `business_late_afternoon_x_temp_delta_1h` | interaction | Float/Numeric | derived | 営業日午後 x 気温方向 | 上昇/下降午後を分離 |
| 44 | `business_late_afternoon_x_cooling_delta_1h` | interaction | Float/Numeric | derived | 営業日午後 x 冷房方向 | 冷房負荷の減少/増加 |
| 45 | `holiday_x_heat` | interaction | Float/Numeric | derived | 休日長 x 暑さ | 暑い休日の歪み |
| 46 | `post_holiday_x_heat` | interaction | Float/Numeric | derived | 休日後 x 暑さ | 復帰日の熱負荷 |
| 47 | `business_hour_x_post_holiday_heat` | interaction | Float/Numeric | derived | 営業時間 x 休日後 x 暑さ | 日中復帰需要 |
| 48 | `lag_24h_dsh` | ordinal context | Integer/Numeric | calendar lag | 前日の休日終了後日数 | lag汚染文脈 |
| 49 | `lag_24h_consec` | ordinal context | Integer/Numeric | calendar lag | 前日の連続休日数 | 前日holiday regime |
| 50 | `lag_168h_dsh` | ordinal context | Integer/Numeric | calendar lag | 前週の休日終了後日数 | 週lag汚染 |
| 51 | `lag_24h_business_type_mismatch` | binary flag | Integer/Numeric | calendar | 当日と前日の営業タイプ差 | Fri->Sat, Sun->Mon |
| 52 | `lag_24h_mismatch_x_business_hour` | interaction | Float/Numeric | derived | mismatch x 営業時間 | 日中遷移差 |
| 53 | `recent_same_business_type_mean` | anchor statistic | Float/Numeric | actual history | 同営業タイプanchor | 営業/非営業基準 |
| 54 | `lag_24h_to_last_biz_gap` | continuous gap | Float/Numeric | derived | 直前営業日需要 - `lag_24h` | 復帰shortfall |
| 55 | `lag_24h_to_same_business_type_gap` | continuous gap | Float/Numeric | derived | 同営業タイプanchor - `lag_24h` | business return guard入力 |
| 56 | `lag_24h_gap_x_business_hour` | interaction | Float/Numeric | derived | gap x 営業時間 | 日中lag gap |
| 57 | `humidity_pct` | continuous weather | Float/Numeric | JMA/AMeDAS or fallback | 相対湿度 | 高湿度負荷の直接信号 |
| 58 | `discomfort_index` | continuous derived | Float/Numeric | temp + humidity | 湿度考慮の不快指数 | 暖かく湿った日の需要信号 |
| 59 | `humidity_delta_24h` | continuous delta | Float/Numeric | weather lag | 前日同時刻からの湿度変化 | 統合modelでは使用、非営業日専用q50では除外 |
| 60 | `discomfort_delta_24h` | continuous delta | Float/Numeric | weather lag | 前日からの不快指数変化 | 統合modelでは使用、非営業日専用q50では除外 |
| 61 | `business_morning_x_humidity_delta_24h` | interaction | Float/Numeric | derived | 営業日朝 x 湿度変化 | 統合modelでは使用、非営業日専用q50では除外 |
| 62 | `business_morning_x_discomfort_delta_24h` | interaction | Float/Numeric | derived | 営業日朝 x 不快指数変化 | 統合modelでは使用、非営業日専用q50では除外 |
| 63 | `business_daytime_x_discomfort_index` | interaction | Float/Numeric | derived | 営業日日中 x 不快指数 | 高湿度日中レベル文脈 |

---

## 5. Inference-only ContextとGuard変数

これらはLightGBM学習特徴量ではなく、推論時の診断とguard判定に使います。

| 変数 | 用途 |
|---|---|
| `lag_24h_hourly_delta` | 前日同日内の時間変化 |
| `lag_168h_hourly_delta` | 前週同日内の時間変化 |
| `recent_same_business_type_delta_mean` | 直近同営業タイプの平均時間変化 |
| `recent_same_business_type_delta_q25` | 同営業タイプ変化の下位quantile |
| `same_day_latest_actual_hour` | 当日最新実績hour |
| `same_day_latest_actual_mw` | 近距離guardの証拠に使用する当日最新実績需要 |
| `same_day_latest_hourly_delta` | 最新当日実績slope |
| `same_day_recent_hourly_delta_mean` | 直近当日平均slope |
| `business_midday_x_lag_24h_delta` | 営業日昼 x lag24 slope |
| `business_midday_x_recent_delta_mean` | 営業日昼 x 最近平均slope |
| `business_midday_x_recent_delta_q25` | 営業日昼 x 下位quantile slope |
| `business_midday_x_same_day_recent_delta_mean` | 営業日昼 x 当日最近slope |

---

## 6. 後処理レイヤー

### 実行順序

後処理は直列パイプラインです。各段階の出力が次の段階の入力になるため、順序は提供される予測線のshapeに直接影響します。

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

現在の`run_batch.py`のstage名は`raw_lgbm`、`same_regime_level_calibrated`、`analog_adjusted`、`post_holiday_guarded`、`midday_guarded`、`localized_shape_guarded`、`pre_calibration`です。Intraday補正は`pre_calibration`の後に実行します。その内部の終段shape/ramp guardは`shapeGuardDeltaMw`、`rampGuardDeltaMw`として別記録するため、この変動を残差伝播だけに帰属させてはいけません。

上記は配信順序であり、すべての証拠を最後に記録するという意味ではありません。同一runのoperational calibration snapshotはintraday補正中、観測済み時間の保存と最終配信bandの構築より前に記録します。published/issuance予測とsame-run stageは別の評価母集団として扱います。D-1予測は当日のintraday補正をスキップし、区間補正自体はq50を変更しません。

| レイヤー | 実装 | 目的 |
|---|---|---|
| Analogous day | `AnalogousDayAdjuster` | 直近replayの悪化により現在は迂回（`analogous_day.enabled: false`）。shadow確認用のstage計測は維持 |
| Post-holiday timeband | `PostHolidayTimeBandGuard` | 類似日補正の誤方向shiftを制限 |
| 観測に基づく週末朝shape floor | `PostHolidayTimeBandGuard` | 営業区分mismatchで、guard前の連続二観測が既存250MW slack以内で予測水準を支持するときのみ同区分傾きを優先。それ以外は既存防御を維持 ([9月13日契約](model-improvements/model-improvement-2026-09-13-observed-weekend-shape-support.md)) |
| Business return anchor shortfall | `PostHolidayTimeBandGuard` | 予測shapeも不足している場合のみ、非営業日lagが営業日朝を下げすぎる問題を緩和 |
| Declining-shape analog uplift cap | `PostHolidayTimeBandGuard` | 通常営業日の午後にlag/recent shapeと気象が上方を支持しない場合、正の類似日shiftを制限 |
| Midday transition guard | `MiddayTransitionGuard` | 営業日12時のlunch dip形状を復元 |
| Localized shape spike guard | `LocalizedShapeSpikeGuard` | intraday residual適用前に、根拠の弱い1時間だけの午後ピークを減衰 |
| Intraday residual correction | `IntradayResidualCorrector` | 当日実績residualを未来時間へ反映 |
| Day-boundary carryover | intraday calibration | 最後の実績residualを日付境界で弱くcarry-over |
| Business transition prior | intraday calibration | 観測不足時の営業/非営業遷移prior |
| Negative residual recovery damping | intraday calibration | 非営業日回復時の負residual過剰伝播を防止 |
| Negative residual continuity floor | intraday calibration | 非営業日序盤の負residualが安定した当日plateauを実績水準より押し下げすぎることを防止 |
| Near-term negative residual floor | intraday calibration | 履歴支持を実測水準と変化幅も裏付けられた上昇余裕に制限し、負の補正の最大700MW復元を維持 ([9月10日契約](model-improvements/model-improvement-2026-09-10-observed-support-floor.md)) |
| 継続低下時の復元緩和 | 同じnear-term floor | 真の実測二区間がともに低下し合計500MW以上の低下、かつ未来全区間の両履歴deltaが低下を支持する場合に復元の25%のみ維持。対象時間の追加なし ([9月11日点検](model-improvements/model-improvement-2026-09-11-review-and-sustained-decline.md)) |
| Positive residual slope damping | intraday calibration | 実績slope鈍化時の正residual伝播を抑制 |
| 実測に基づく夕方の回復 | 非営業日の正残差減衰 | 連続三実測の残差が正、最新/平均傾き600/300MW、対象の過去支持が非負の場合、最後の実測から三時間以内のこの減衰だけ省略 ([9月21日の契約](model-improvements/model-improvement-2026-09-21-observed-evening-recovery.md)) |
| Morning ramp continuity guard | intraday calibration | 営業日朝の近距離dipを防止 |
| Morning observed ramp floor | intraday calibration | 当日実績がすでに強い朝rampを示した場合、次の1-2時間の営業日朝予測を保守的に支える |
| Evening decline continuity guard | intraday calibration | 夕方下落時の近距離反発spikeと高水準overhangを制限 |

各guardにはcap、shrinkage、metadataを持たせます。

---

## 7. Configと検証

### 主要config

| 領域 | Config Key | 現在値 | 運用ガイド |
|---|---|---:|---|
| forecast | `lag24_residual_ensemble.weight` | 0.5 | 上げるほど前日差残差モデルを重視し、下げるほど絶対需要モデルの性質を維持します。version-aware rolling replayとfrozen-origin holdoutを両方通過した場合のみ調整します。 |
| forecast | `lag24_residual_ensemble.transition_cooling_attenuation` | 有効 | 急な冷房需要低下遷移でlag-24残差影響を減衰します。閾値変更は運用contractを変えるため、新しいfixed-origin replayが必要です。 |
| forecast | `q50_regime_model.weight` | 0.5 | 非営業日専用q50の反映比率です。上げると週末特化が強くなり、下げると統合q50のshapeをより維持します。非営業日MAEとshapeを同時に検証します。 |
| forecast | `q50_feature_view_ensemble` | 有効、湿度縮小share 0.50、非営業日full share 0.40、500MW cap | ソースが不安定な履歴fieldへの依存を減らしつつ、並列viewが中心線を書き換えないようにします。fixed-origin最大誤差が改善した場合だけcap引上げを検討します。 |
| forecast | `partial_lag_q50_fallback.lag_unavailable_models_enabled` | true、非営業日weight 1.0 | 需要lagがないD-1行を同じ縮小情報集合で学習したモデルへ送ります。無効化すると構造的に弱いv11欠損分岐へ戻ります。 |
| forecast | `same_regime_day_level_calibration` | 3日、shrinkage 0.25、1000MW cap | 確定した同レジーム日の持続的な日次biasだけを補正します。期間を延ばすと安定し、shrinkageを上げると速い一方regime遷移遅延が増えます。 |
| serving calibration | `same_regime_day_level.max_state_lag_days` | 2日 | 発行日基準の全体freshnessと、日本の営業日・休日暦に照らした同一レジーム標本の新しさを確認します。該当日が欠ければ補正を省略し、上限を上げると古い証跡を許容します。 |
| serving calibration | `same_regime_day_level.application`, `require_day_ahead_origin` | `day_ahead_only`, true | 不変D-1残差をD-1予測にのみ使用します。リード一致検証なしにD0適用やD0 seedを復活させません。 |
| promotion | `scheduled_challenger_training_enabled`, `retrain_weekday` | false、0（月曜） | ETL 内での自動学習・置換のみ無効です。候補の学習は[週次審査](model-promotion-policy.md)で別途実行します。 |
| promotion | `validation_window_days` | 28 | 評価ごとに直近の確定28日を使います。28日ごとに一度だけ再学習する意味ではありません。 |
| promotion | 絶対品質上限 | MAE 1000、WAPE 3.0%、shape 750、最大誤差6500 MW | 弱いbaselineを上回っても運用品質が低いモデルを拒否します。segment上限はMAE 1500、shape 1100 MWです。 |
| promotion | 予測drift上限 | 平均900、時間最大2500 MW | 全データ学習Challengerが今日・明日の曲線をChampionから過度に変える場合は昇格を拒否します。 |
| promotion | Champion相対gate | MAE改善5%、重要segment退行最大5% | 現行モデルが弱い、または絶対上限が緩いという理由だけで候補を通さないため、同一cutoffで両契約を再現します。 |
| promotion | 性能低下Champion復旧 | 28日MAE/WAPE 8%改善、56/84日非退行 | 8%基準はsegment、最大誤差、shape、正確なartifact、smoke、drift gateをすべて通過した場合だけ有効で、この条件だけでは配備を承認しません。 |
| promotion | 復旧shadow証拠 | 72 forecast-hour、確定2日 | `metrics/model_shadow_evaluation.json`が欠落または不足ならfail-closedです。通過後も明示的承認が必要です。 |
| promotion | fixed-origin復旧 | D0・D-1 development/holdout 4件、正確なv11 holdout SHA | 両exact-Champion holdoutがstrict recoveryを通過しD0 8%、D-1 20% MAE改善を超えた場合だけ大規模driftを承認します。rollback保持と明示承認は必須です。 |
| benchmark | `forecast_vintages`資格 | 28/84日、coverage 80%、MAE/WAPE 1.10 | 同一captureのTEPCO/モデル値を使います。RMSE比率1.15、最大誤差・segment比率1.25、paired bootstrap MAE比率上限1.10も要求します。 |
| weather | `cooling_base_temp_c` | 22.0 | 下げると冷房感度が早く立ち上がり、上げると初夏の過反応を抑えます。暖候期全体で検証します。 |
| weather | `heating_base_temp_c` | 18.0 | 上げると暖房信号が強くなり、下げると冬の過敏反応を抑えます。 |
| weather bias | `min_abs_bias_c` | 1.5 | 下げるとAMeDAS-JMA連続性補正が頻繁に作動し、上げると小さなsource境界noiseを無視します。低すぎると気象noiseを追います。 |
| weather bias | `max_abs_bias_c`, `shrinkage`, `decay_per_hour` | 2.5, 0.7, 0.6 | source境界差をcapし、一部だけ反映して減衰します。値を上げると反応は速くなりますが、妥当なJMA regime変化まで歪める可能性があります。 |
| interval | `min_p95_half_width_mw` | 500 | 狭すぎるbandを防ぎます。上げると安定しますがalert感度が下がる場合があります。 |
| interval | `max_p95_half_width_mw`, `p95_half_width_scale` | 3000、1.25 | sanity補正half-widthを先に制限してcoverage scaleを適用し、最終上限は3,750MWです。scaleを下げるとcoverageが減り、上げると中心線誤差を広いbandで隠す場合があります。 |
| interval | `max_p95_asymmetry_ratio` | 2.5 | 上側/下側tailの非対称を制限します。下げるとbandはより対称的になり、上げるとモデルが推定したskewをより保持します。 |
| interval | `rolling_conformal_floor` | 旧設定維持、目標包含率95% | 運用ではlead-aware分岐が旧final-served集計に優先します。事後公開線の包含率を固定発行本の包含率と解釈したり、旧モードを簡易rollbackとして復活させたりしません。 |
| served interval | `served_interval_calibration` | `lead_aware_conformal_target_width`、28日、24標本、4日、safety 1.05、上限3,750MW | artifact・q50政策・リード区分・時間帯を一致させます。必要標本の増加は起動を遅らせ、safety低下は区間と包含率を下げる可能性があります。証跡不足や上限超過はnative幅維持として明記します。学習artifact fingerprintとは別の政策です。 |
| intraday | `lookback_hours` | 3 | 短いほど反応が速く、長いほど滑らかですが遅れます。 |
| intraday | `decay_per_hour` | 0.92 | 高いほどresidualが遠い時間まで残り、低いほど近距離中心になります。shape汚染時は引き下げを検討します。 |
| intraday | `max_abs_adjustment_mw` | 1200 | 当日residual補正のhard capです。上げると大きなmissに追従しやすい一方、overshootリスクが増えます。 |
| intraday | `morning_observed_ramp_floor.max_lift_mw` | 1200 | 当日実績のramp証拠が強い場合だけ、08-11時の近距離営業日朝予測を支えます。上げると急なramp過小予測に強くなりますが、一時的な実績急騰を過度に追う可能性があります。 |
| intraday | `morning_observed_ramp_floor.non_business_floor_basis` | latest | 非営業日の遅いrampでは、最新slopeが2,000 MW以上かつ平均slopeが1,200 MW以上のとき、2区間平均ではなく最新実績slopeをfloor基準にします。週末朝を無条件に上げないよう `non_business_max_lift_mw` は保守的に維持します。 |
| intraday | `morning_observed_anchor_cap.max_reduction_mw` | 1000 | 当日実績がすでにモデルの過大予測を示し、lag/recent shape が公開予測レベルを説明できない場合に、近い 09-13 時の予測だけを制限します。 |
| intraday | `morning_observed_anchor_cap.non_business_extension` | enabled、shrinkage 0.75、cap 1000 MW | 08時または09時の非営業日朝に、最新の負residualで過大予測が確認された場合だけobserved anchorを拡張します。最新ramp 4,000MWのvetoで実際の遅い急騰を保護し、09時以降は自動的に引き継ぎます。 |
| intraday | `morning_observed_anchor_cap.support_overhang` | enabled | 最新観測 residual が中立でも、暑い日の 09-10 時予測ジャンプが観測 ramp support を大きく超える場合に、狭い cap を許可します。実際の強い朝 ramp を抑えないよう overhang しきい値は高く保ちます。 |
| intraday | `morning_observed_anchor_cap.ramp_veto` | enabled | 直近の当日rampが非常に強く、2区間平均rampも強く、shape supportが十分で、直近over-forecastが小さい場合にcapをスキップします。実際の朝ramp-upを守りつつ、深刻な過大予測防御は維持します。 |
| intraday | `afternoon_observed_anchor_cap.max_reduction_mw` | 1200 | 午後の当日実績が継続的な過大予測を示す場合に、近い 14-16 時の plateau overhang だけを制限します。上げると unsupported daytime plateau に速く反応しますが、実際の午後需要上昇を抑えるリスクがあります。 |
| intraday | `afternoon_observed_anchor_cap.severe_overforecast` | enabled | 最新 residual と平均 residual がどちらも大きな負の場合だけ、午後の回復 slope veto を緩和します。昼後に反発があっても hot plateau を cap できますが、residual の強さと保守的な slope 上限で制限されます。 |
| intraday | `morning_warm_lag_overreaction_guard.max_reduction_mw` | 800 | 暖かくなった朝のlag/気象上昇シグナルが当日実績で確認されない場合のq50追加下方ブレーキを制限します。上げると過大予測への反応は速くなりますが、実際の冷房rampを抑える可能性があります。 |
| intraday | `morning_positive_residual_carryover_damping.damping_factor` | 0.4 | 朝の早い時間帯の過少予測から生じた正の residual が、対象slotのlag/recent ramp根拠なしに10-13時へ過伝播する場合、一部だけ通過させます。下げると過伝播を速く抑え、上げると実際のramp momentumをより保持します。 |
| intraday | `negative_residual_continuity_floor.max_restore_mw` | 900 | 非営業日の予測線が安定した当日plateauより下へ押された場合に戻せる最大値です。上げると土曜plateau保護は強くなりますが、実際の下落反映が遅れる場合があります。 |
| intraday | `negative_residual_continuity_floor.floor_slack_mw` | 500 | 最新実績plateauよりどれだけ下がったらfloorを作動させるかのbufferです。下げると早めに介入し、上げると明確なundercut時だけ作動します。 |
| intraday | `evening_decline_continuity_guard.level_overhang_enabled` | true | 夕方下落局面で局所的なreboundだけでなく、高水準に残るoverhangも制限します。暑い夕方の実需要まで抑える場合だけ無効化を検討します。 |
| intraday | `ramp_guard.observed_drop_relaxation` | `min_recent_drop_mw=500`, decline support `[2600, 4800, 6500]` | 実績需要が意味のある下落を始め、対象時間の lag/recent delta がともに下落を支持する場合だけ、最終の近距離 drop cap を緩和します。cap を上げると夕方の急落をより保持し、下げると直近実績レベルに近く保ちます。 |
| post-processing | `post_holiday_timeband_guard.daytime.lag24_warm_day_weather_allowance_mw_per_c` | 1200 | 当日が前日より明確に暑い場合、warm-day lag24 cap に追加余裕を与えます。上げると急な昇温日の偽の谷を減らし、下げると前日需要 anchor をより厳格に適用します。 |
| post-processing | `analogous_day.enabled` | false | 直近stage replayでMAEとshapeが悪化したため無効化しています。営業区分・時間帯別shadow結果が一貫して改善した後に再有効化します。 |
| post-processing | `business_return_anchor_shortfall.min_shape_shortfall_mw` | 800 | 営業日復帰anchorのリフト前に、予測ランプが最近の同営業タイプランプより十分に不足しているかを確認します。下げるとリフト頻度が増え、上げると健全なraw shapeを過剰に支援するリスクを抑えます。 |
| post-processing | `business_return_anchor_shortfall.observed_overforecast_veto` | `hour>=7`, lead `1..3`, 誤差 `>=1200 MW` | 当日実績が大きな過大予測を確認した後、営業日復帰の追加リフトだけを取り消します。誤差閾値を下げると介入が増え、lead範囲を広げると正当な後半回復まで抑えるリスクが高まります。 |
| post-processing | `business_declining_analog_uplift_cap.max_allowed_shift_mw` | 100 | 2つの需要shape基準が横ばい/下落し、当日が前日より暖かくない場合に許容する正の類似日shift上限です。上げると類似日residualをより信頼し、下げるとraw LGBMに近く保ちます。 |
| post-processing | `localized_shape_spike_guard.max_reduction_mw` | 700 | intraday補正前に、根拠の弱い単独午後ピークを減らせる最大値です。上げるとartifact除去が強くなり、下げるとraw/analogピークshapeをより保持します。 |
| post-processing | `localized_shape_spike_guard.min_neighbor_excess_mw` | 600 | 両隣の時間よりこの値以上高い場合だけguardを評価します。下げると小さなartifactも拾いますが、正当な局所ピークに触れる可能性があります。 |
| forecast snapshots | `retention_days` | 21 | 公開lead-time forecast履歴の保持期間です。 |
| calibration snapshots | `retention_days` | 14 | 内部calibration履歴です。短すぎると障害分析が難しくなります。 |
| reserve risk | warning | 92% | TEPCO基準のwarning thresholdです。下げると警告が増え、上げると早期警戒性が弱まります。 |
| reserve risk | critical | 97% | TEPCO基準のcritical thresholdです。warningと視覚的に明確に分けます。 |

### 昇格とreplayの解釈

- 週次の学習は読み取り専用ジョブで行う。運用ETLによる自動置き換えは行わない。
- 従来の ETL 内部検証の28日間と、週次審査の評価対象27日間は別です。
- Challenger学習は評価当日の部分実績を除外し、`target_date`より前のデータだけを使用します。
- 検証はtimestamp重複を除いた正確な`window_days × 24`時間のcoverageを要求します。
- 今日・明日のdriftは実配信相当のweather/lag入力で48個の有限値を要求し、欠落・`NaN`・無限値は昇格を拒否します。
- fixed-origin検証は対象日需要を除去し、模擬capture時点で利用できなかった全actualをmaskします。D0とD-1のdevelopment・未使用holdoutを分離評価します。
- `metrics/operational_replay.json`は実際に配信した予測を評価し、TEPCOは外部参考指標としてのみ表示します。
- `metrics/forecast_accuracy.json`はデータに最後に残ったTEPCO値を使うため参考scorecardであり、正式parity証拠ではありません。
- `metrics/forecast_vintage_accuracy.json`が正式な同一capture benchmarkです。28/84日lead bucket coverageとrisk・信頼区間gateが完了するまでは`collecting`です。
- Stage replayは日付別の最新calibration snapshotを利用するため、全Intraday公開履歴の完全な再現ではありません。
- 通常の復旧経路はshadow 72時間、確定2日、明示承認がなければ`shadow_required`を超えません。v14-r2性能低下Champion経路は代わりにfixed-origin report 4件、正確なv11 holdout識別子、厳格なdrift override基準、rollback保持と確定3日reviewを要求します。
- TEPCO forecast fallbackはlag連続性には使えますが、学習targetと検証actualから除外します。

### 指標

| 指標 | 定義 | 用途 |
|---|---|---|
| MAE | 平均絶対誤差, MW | 直感的な平均誤差 |
| WAPE | `sum(abs(error)) / sum(actual)` | 需要scaleに対する日次誤差 |
| RMSE | 二乗平均平方根誤差 | 大きなmissリスク |
| Max Error MW | 最大絶対誤差 | 運用tail risk |
| Dominance Hours | TEPCOより誤差が小さい時間数 | 補助比較 |

### Known Risks

| リスク | 症状 | 対応 |
|---|---|---|
| 季節遷移 | lag regimeと当日天候が合わない | `temp_delta`とday-level scaleを確認 |
| 昼休みdip | 12時bucketが平坦または過度に低い | midday guardとq25 deltaを確認 |
| 夕方rebound | 実績下降中に予測が反発 | evening decline guardを確認 |
| 月曜朝 | 日曜lagが営業日rampを下げる | business return anchor shortfallを確認 |
| 土曜朝 | 金曜lagが非営業日朝を過熱させる | business transition priorを確認 |
| 23時実績遅延 | 前日最終実績が欠ける | fallback source flagを確認 |
| TEPCO ZIP 403 | GitHub Actions ETLが月次CSVを取得できない | ローカルETLまたは別runnerを使う |
| 気象API障害 | 気温/湿度NaNまたはfallback過多 | `weather_source`比率を確認 |
| 要求した再学習の失敗 / 古いartifactのリスク | 明示要求または有効な定期学習が失敗する、あるいは承認contractとartifactの識別・鮮度が不一致 | ETL で現行モデルが維持されても、週次審査の停止を意味しません。Actions の実行結果と報告書を確認します。 |

---

## 8. 変更Runbook

特徴量変更:

- `FEATURE_COLS`に入れるかinference-only contextにするか決めます。
- 欠損率と学習row減少を確認します。
- training/inferenceの特徴量生成を揃えます。
- future actualや確定後データのleakageを避けます。
- 時間帯別WAPE/RMSEとshape副作用を確認します。
- `lgbm-design.md`、この文書、必要なmodel-improvement noteを更新します。

Guard変更:

- raw model変更とresidual carryover変更を分離します。
- 特定日hardcodingを避けます。
- cap、shrinkage、max lead-timeを維持します。
- TEPCO forecastを直接追従しません。
- observed past hourのforecast freezeを尊重します。
- `...Applied`、`...MaxMw`、`appliedRegimeReason` metadataを記録します。
- unit testとoperational calibration snapshotを確認します。

最初に見る診断:

| 症状 | 最初に見る成果物 |
|---|---|
| 予測線が急に跳ねる | `reports/internal/operational-calibration/YYYY-MM-DD.json` |
| 1日中高い/低い | `reports/internal/daily-diagnostics/YYYY-MM-DD.json` |
| 昼だけおかしい | forecast snapshot と midday context |
| 夕方spike | evening guard metadata |
| 朝ramp miss | business return / morning ramp metadata |
| bandが狭い | `interval_calibration` |
| AI reportがおかしい | `reports/ai/daily/` generator metadata |

基本方針は、まずデータソース品質とresidual carryoverを確認し、次に特徴量、最後にモデル複雑度を見ることです。
