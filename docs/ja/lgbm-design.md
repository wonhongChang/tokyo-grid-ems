# LightGBM 予測モデル設計

> 現在の運用設計: カレンダー、ラグ、祝日、気象特徴量、運用補正レイヤーを組み合わせたLightGBM quantile regression。

言語: [English](../en/lgbm-design.md) · [한국어](../ko/lgbm-design.md)

運用参考文書: [モデル運用仕様](model-operations-spec.md)

---

## 当日予測の冬季限定試験

通常の当日予測モデル（B）と冬季モデル（T）は、いずれも2026年11月22日までのデータで学習しています。LightGBMの設定は変えず、入力する特徴量を見直しました。翌日予測（D-1）のモデルとH1の入力は変更しません。

- Tでは、湿度・不快指数・体感温度に関する10個の特徴量を、気温に基づく10個の特徴量に置き換えます。過去の湿度を復元して学習に使うことはありません。ただし、共通の当日補正では予測時点の湿度を使う場合があります。
- 暖房用の電力消費量を直接測定するのではなく、気温が18℃を何度下回るかを `max(18 − 気温, 0)` で表します。これを1・2・6・24・168時間前の値および直前7日間の平均と比較します。残る4つの特徴量は、13℃以下への冷え込み、低温の継続時間（上限48時間）、過去48時間の最低気温からの上昇幅、前日との気温差を捉えます。13℃は学習データから推定した値で、家庭で暖房を使い始める温度を示すものではありません。
- 対象日の直前168時間と当日24時間分の気温が必要です。先の時間帯には予測時点で入手済みの気温予報を使います。予測曲線全体を算出し、H1、W補正、5分値を使うモデルSは組み込みません。

[試験結果・モデルの識別情報・切り戻し手順](model-operations-spec.md)

## 次の1時間の需要予測（H1）：SD-Pulse-L/1 と SD-H1-P50

**SD-Pulse-L/1** は、直前までの完了した時間帯の需要、過去の類似日、気温に加え、進行中の時間帯の5分値（直近値とここまでの平均）を使う。予測対象は瞬時値ではなく次の1時間の平均需要。初回は2026-12-11までのデータで学習した2026-12-13版を固定し、日別の予測線と予測区間は変更しない。

**開発時の再現評価であり、運用実績ではない。** 次の1時間の MAE（SD-H1-P50 → L）は、2026-11-29～12-19の同一発行287件で563.1 → 351.4 MW。週ごとのモデルを使い、月別ZIPの5分値に10分の受信遅延を仮定した。実際の受信記録を使った2026-12-20の13件では1,473.7 → 350.3 MW。1日分では運用時の効果は判断できない。

**SD-H1-P50（比較・代替用）。** 時間単位の LightGBM（Huber 損失）が、直近の完了時間帯の平均需要から対象時間帯までの変化を予測する。直近2区間の増減、暦・日本の祝日・発行時刻を使い、直接予測と同時に算出した従来の8月モデルの補正後予測を50:50で平均する。当日予測を切り替えてもこの入力は維持し、成績の比較には実際に公表した当日予測を使う。5分値は使わない。 H1の入力に使う従来モデルの学習期限は2026-08-01。

過去リプレイ（2026-10-15～2026-11-27）では44日、対象開始前の651発行で MAE 594.7 → 445.6 MW、40/44日で改善した。これは開発データの結果であり、運用実績ではない。予測線の一点を置換すると前後の変化量誤差が増えるため別表示とする。保存する区間幅は Champion 由来で、独立に較正していない。

## システム内の役割

このモデルはTokyo Grid EMSの時間別電力需要を予測します。

- 今日の予測
- 明日の予測
- ダッシュボードの予測バンド
- 異常検知で使う期待需要

LightGBMが利用できない場合、学習データが不足する場合、または予測時に失敗した場合は、`baseline_dow_hour_mean` 統計モデルへfallbackします。

---

## モデル構造

運用v14-r2 artifactは絶対需要quantileモデル3つに加え、lag-24残差、非営業日regime、source-robust feature view、lag未確定D-1推論用のq50補助モデルを含みます。

| モデル | 役割 |
|---|---|
| q025 | p95下側区間推定 |
| q50 | 中心予測値 |
| q975 | p95上側区間推定 |
| q50 lag24 residual | `actual_mw - lag_24h`の中央値推定 |
| q50 non-business | 土日祝日の中心線を補助する推定 |
| q50 source views | 過去湿度deltaなどソースが不安定なfieldを除外した並列推定 |
| q50 lag-unavailable | 未確定需要lagを使わないD-1推定 |
| q50 lag-unavailable non-business | 同じD-1情報集合を使う土日祝日specialist |

通常のD0行では、q50は絶対需要、`lag_24h + 予測残差`、非営業日専用構造を維持します。二つのsource viewが過去に疎な湿度と短期気象fieldへの依存を下げ、最終変化量を従来中心線から最大500MWに制限します。

D-1時点では対象日の`lag_24h`や直近営業type需要が定義上まだ存在しない場合があります。v14-r2は該当行を検出し、未確定需要lagの6特徴量と発行時点に一貫して再構築できない気象入力を除外した専用モデルを使います。非営業日specialistはweight 1.0です。別のsame-regime calibratorは直近3確定日の残差の25%を+/-1,000MW以内で反映し、対象日は学習しません。

ダッシュボードは最終q50を予測線に使います。モデルのnative q025/q975 bandにはsanity補正と1.25倍の幅調整を適用し、scale前の半幅上限は3,000MW、scale後は3,750MWです。

最終配信では`served_interval_calibration`の`lead_aware_conformal_target_width`モードを適用します。直近28日の互換性のある事前発行履歴をlead区分と対象時間帯で集計し、有効な集計には24標本・4日以上が必要です。同regime/全regimeの有効な誤差q95の大きい値にsafety 1.05を掛け、p95半幅を対称に置き換えます。証拠不足・非互換、または必要半幅が3,750MWを超える場合はnative bandの正規化・上限処理を維持します。観測済み時間のbandは発行方針に従って保存できます。p99風の区間はheuristicで派生し、区間処理はq50を変更せず、実測包含率95%も保証しません。詳しくは[配信補正契約](model-improvements/model-improvement-2026-09-09-serving-calibration-contracts.md)を参照してください。

最小学習データ:

```text
90日 * 24時間
```

この条件を満たさない場合はbaselineへ戻ります。

---

## 特徴量

特徴量エンジニアリングは `python/forecast/feature_builder.py` にあります。

| グループ | 例 | 理由 |
|---|---|---|
| カレンダー | 時刻、曜日、月、週末、祝日 | 日・週単位の需要リズムを表す |
| ラグ | 24h, 48h, 168h, 336h | 電力需要の慣性を表す |
| ローリング統計 | 直近4週の同曜日・同時刻平均と標準偏差 | 安定した過去基準を与える |
| 祝日補正 | 直前平日、連続休日数、休日終了後日数 | 連休直後の過少予測を抑える |
| 気象 | 気温、湿度、体感温度、不快指数、設定可能な冷房/暖房degree、気温偏差、1時間/2時間/24時間/168時間の気温・冷房変化量、24時間の湿度/不快指数変化量、3時間/6時間/72時間の熱慣性 | 冷暖房需要、高湿度の体感負荷、気象変化方向、前日比/前週比のレジーム変化を反映する |
| 交互作用 | holiday x heat, post-holiday x heat | GW後などの復帰需要を補正する |
| 営業/気象交互作用 | business-morning x 気温/湿度/不快指数変化、business-daytime x 不快指数、late-afternoon x 気温・冷房変化 | 朝のramp-up、高湿度の日中負荷、午後の冷房減衰、同じ気温でも上昇局面と下降局面で異なる需要を表す |
| ラグ文脈 | lag_24h_dsh, lag_24h_consec, lag_168h_dsh, lag_24h営業/非営業mismatch, 直近同営業タイプ平均, lag-to-anchor gap | ラグ値が休日需要に影響されたか、または営業/非営業境界をまたいだかを伝える |

統合q50、lag-24残差、interval modelは63特徴量を使用し、非営業日専用q50はそのうち59個を使用します。

冷房/暖房degreeの基準温度は `config.yaml` で設定します。

```yaml
weather_features:
  cooling_base_temp_c: 22.0
  heating_base_temp_c: 18.0
```

気象補強では最近の観測にJMA AMeDASを優先し、欠落をOpen-Meteo archiveで補います。古い期間や広い期間の過去取得はOpen-Meteo archiveを直接使います。未来気温はJMA公式予報を使い、Open-Meteo JMAは気温を上書きせず湿度だけを補います。湿度は短期AMeDAS persistence、Open-Meteo JMA、季節平均の順に補完します。公式予報の取得に失敗するとETLの予報拡張は既存cacheを維持し、Open-Meteo予報気温に置き換えません。当日最初のJMA予報が最近のAMeDAS trendと大きく不連続な場合、capとdecayを持つ連続性補正をメモリ上のモデル入力だけに適用します。

`temp_delta_24h` と `cooling_delta_24h` は、今日の天候が前日同時刻から変わった場合に、前日需要ラグをどの程度信頼するかをモデルに伝える特徴量です。`temp_delta_168h` と `cooling_delta_168h` は、前週同時刻の需要に対して同じ役割を持ちます。`temp_delta_1h`、`temp_delta_2h`、`apparent_temp_delta_1h`、`cooling_delta_1h` は短期の気象変化方向を表します。`cooling_degree_3h_mean`、`cooling_degree_6h_mean`、`heating_degree_3h_mean`、`heating_degree_6h_mean`、`temp_72h_mean`、`cooling_degree_72h_mean`、`heating_degree_72h_mean` は、持続的な暑さや寒さの蓄積効果を反映します。`apparent_temp_c` と `apparent_cooling_degree` は、データソースが体感温度を提供する場合に補助信号として使います。

`humidity_pct`、`discomfort_index`、`humidity_delta_24h`、`discomfort_delta_24h` は、湿って暑い日の体感負荷を体感温度だけに依存せず直接渡します。24時間変化量は、fallback湿度のnoiseがモデルを支配しないようにclippingします。

`business_morning_x_temp_delta_24h`、`business_morning_x_temp_anomaly_7d`、`business_morning_x_temp_anomaly_doy` は、営業日の朝rampが気象レジーム変化に反応するための特徴量です。`business_morning_x_humidity_delta_24h`、`business_morning_x_discomfort_delta_24h`、`business_daytime_x_discomfort_index` は、湿度の高い朝と日中の文脈を直接追加します。`business_late_afternoon_x_temp_delta_1h` と `business_late_afternoon_x_cooling_delta_1h` は、午後の気温上昇局面と下降局面を同じ需要状態として扱わないための信号です。

`lag_24h_business_type_mismatch` と `lag_24h_mismatch_x_business_hour` は、金曜→土曜、日曜→月曜のように前日ラグが営業/非営業境界をまたぐ場合をモデルに伝えます。特に日中の業務需要差を慎重に扱うための信号です。`recent_same_business_type_mean`、`lag_24h_to_last_biz_gap`、`lag_24h_to_same_business_type_gap`、`lag_24h_gap_x_business_hour` は、直近同営業タイプの同時刻平均とgap基準を与えます。

`lag_24h_hourly_delta`、`lag_168h_hourly_delta`、`recent_same_business_type_delta_mean`、`recent_same_business_type_delta_q25`、当日最新実績時刻/傾き、昼休み遷移interaction contextは、内部診断と局所shape guard向けの推論専用contextとして生成します。検証では、グローバルなhourly-deltaを学習特徴量に入れると無関係な午前時間帯も揺れる可能性があったため、LightGBM学習特徴量には含めていません。

---

## Intraday補正

`python/forecast/intraday_correction.py` は当日の実績が積み上がると、残り時間の予測を補正します。

```text
residual = actualMw - modelForecastMw
```

直近の実績残差を平均し、shrinkageと最大補正幅を適用したうえで、未来時間ほど補正を弱めます。

現在のintraday補正は単純な残差carry-overだけではなく、以下の運用補正レイヤーを含みます。

- TEPCO予測fallback行を除外する日付境界の残差carry-over
- 過熱したlagと低下した当日気温が衝突する場合のday-level scale bias
- 営業/非営業遷移priorと実績ベースの遷移補正
- 過熱した週末rampを持ち上げないためのpositive residual mitigation
- 非営業日需要がanchorへ回復する場合に負の残差伝播を弱めるnegative residual recovery damping
- 実績需要が折り返す場合に正の残差伝播を弱めるpositive residual slope damping
- 営業日朝の近距離dipを防ぐmorning ramp continuity guard
- 夕方の下落局面で近距離の反発spikeを抑えるevening decline continuity guard

時間別のresidual carry-overとguard metadataはoperational calibration snapshotに保存され、日次AI/Opsレポートが予測線の変化を説明できるようにしています。

遅い実績の補完workflowは23:50 JSTに予約されています。実際の実行時にも最後の23:00実績が未公開なら、TEPCO予測値を明示された一時入力として使用できます。

```json
{
  "actualSource": "tepco_forecast_fallback"
}
```

この値は運用予測の入力には使いますが、モデル検証指標と異常検知の実績判定からは除外します。

---

## 日中高温ガード

`python/forecast/adjustment.py` はintraday補正の前に、保守的な後処理ガードを適用します。営業日に同時刻168時間ラグが祝日または週末を指し、現在の日中気温偏差が高い場合、類似日補正が日中予測を下方向へ押し下げることを防ぎます。また、祝日ラグがない場合でも、季節に対して暖かい平日の日中には小さめの通常高温ガードを適用します。非営業日の暑さ効果は手動の上方向ガードではなく、LightGBMの気象特徴量に任せます。

同じ後処理段階には `LocalizedShapeSpikeGuard` も含まれます。このガードは昼休みガードの後、intraday補正の前に動作し、前後時間、lag shape、直近同営業タイプshape、当日実績slope、気象deltaが実際の局所ピークを支持しない場合だけ、1時間の午後spikeを減衰します。

詳しい事象分析、実装内容、検証結果は [2026-05-13 日中高温ガード改善](model-improvements/model-improvement-2026-05-13-daytime-heat-guard.md) に整理しています。

後続の一般化は [2026-05-14 暖かい日中の過少予測補正](model-improvements/model-improvement-2026-05-14-warm-daytime-bias-guard.md) に整理しています。

特徴量側の後続改善は [2026-05-14 前週比気温変化特徴量](model-improvements/model-improvement-2026-05-14-lag-temperature-regime-features.md) に整理しています。

次の特徴量改善は [2026-05-15 前日比気象変化と体感温度特徴量](model-improvements/model-improvement-2026-05-15-24h-weather-apparent-features.md) に整理しています。

週末/平日遷移の改善は [2026-05-16 営業タイプ遷移lag特徴量](model-improvements/model-improvement-2026-05-16-business-type-lag-features.md) に整理しています。

12:00の時間遷移改善は [2026-05-20 昼時間帯の遷移ガード](model-improvements/model-improvement-2026-05-20-midday-transition-features.md) と [2026-05-27 昼休み遷移ガード再有効化](model-improvements/model-improvement-2026-05-27-midday-transition-guard-reenabled.md) に整理しています。

最新の運用補正およびデータ連続性レイヤーは [2026-05-25 営業日復帰 anchor 不足分 guard](model-improvements/model-improvement-2026-05-25-business-return-anchor-shortfall.md)、[2026-05-25 正の残差スロープ減衰](model-improvements/model-improvement-2026-05-25-positive-residual-slope-damping.md)、[2026-05-27 朝ランプ継続ガード](model-improvements/model-improvement-2026-05-27-morning-ramp-continuity-guard.md)、[2026-05-27 夕方下落継続ガード](model-improvements/model-improvement-2026-05-27-evening-decline-continuity-guard.md)、[2026-05-30 負の残差連続性 floor](model-improvements/model-improvement-2026-05-30-negative-residual-continuity-floor.md)、[2026-06-03 予測区間の上側 tail 安定化](model-improvements/model-improvement-2026-06-03-forecast-interval-tail-sanity-guard.md)、[2026-06-04 朝の warm-lag 過反応ガード](model-improvements/model-improvement-2026-06-04-morning-warm-lag-overreaction-guard.md)、[2026-06-05 朝の正の残差 carryover 減衰](model-improvements/model-improvement-2026-06-05-morning-positive-carryover-damping.md)、[2026-06-07 actual JSON キャッシュ永続化](model-improvements/model-improvement-2026-06-07-actual-cache-persistence.md)、[2026-06-11 湿度/不快指数特徴量と局所shape spikeガード](model-improvements/model-improvement-2026-06-11-humidity-discomfort-shape-spike-guard.md)、[2026-06-12 朝の実績ランプ floor と予測バンド tail 縮小](model-improvements/model-improvement-2026-06-12-morning-ramp-floor-and-band-tail-tightening.md)、[2026-06-13 非営業日のanalogおよびcarryoverガード](model-improvements/model-improvement-2026-06-13-non-business-analog-and-carryover-guards.md) に整理しています。

非営業日専用q50構造と昇格検証は [2026-07-31 非営業日レジームq50アンサンブル](model-improvements/model-improvement-2026-07-31-regime-aware-non-business-q50.md) に整理しています。

v13営業日遷移契約、気象source連続性replay、当時の昇格状態は [2026-08-04 営業日遷移の冷房減衰と気象連続性](model-improvements/model-improvement-2026-08-04-transition-cooling-and-weather-continuity.md) に整理しています。

棄却したv14-r1経路は[2026-08-21 v14 Champion保持型キャリブレーション](model-improvements/model-improvement-2026-08-21-v14-champion-preserving-calibration.md)に、運用contractとfixed-origin証拠は[2026-08-21 v14-r2 データソース耐性型D-1予測 Champion](model-improvements/model-improvement-2026-08-21-v14-r2-source-robust-day-ahead.md)に整理しています。

---

## 学習と推論の流れ

1. ETLがTEPCO月次ZIPから確定済み履歴データを読み込みます。
2. 最近のJMA AMeDAS観測、過去のOpen-Meteo archive値、JMA公式予報気温、湿度fallbackフィールドを付与します。
3. 週次の学習は読み取り専用ジョブで行う。運用ETLによる自動置き換えは行わない。
4. 従来のD-1とH1の基準は `web/public/.lgbm_model.pkl`。D0には検証済みの別ファイルを使う。
5. 月次ZIPがまだ更新されていない期間は、直近のactual JSONでcacheを補完して保存し、次回実行のlag連続性を維持します。
6. 今日の予測を生成し、intraday residual correctionを適用します。
7. 同じcacheから明日の予測も生成します。
8. 発行方針に従って観測済み時間を保存し、最終bandをlead別補正で正規化してから`web/public/forecast/`以下にJSONを保存します。

## 分離されたレビュー・研究・Shadow経路

- [Review Bundle / read-only batch CLI](review-bundle-cli.md)は凍結したローカル入力からdeterministicな証拠を整理します。replay実行や昇格判断を代行せず、通常のレビュー自動化には接続していません。
- [Learned Intraday Challenger](learned-intraday-challenger.md)と[Lead-Aware Intraday Shadow](lead-aware-intraday-shadow.md)は、隔離した学習・時系列検証・前向き候補証拠の収集を説明し、本番モデルの置換経路ではありません。
- [Docker Multi-Challenger Shadow](docker-intraday-shadow.md)は`data` branchの発行時点calibration snapshot、actual、ETL stateを読みます。予測・評価はshadow専用storageに保存し、公開予測の入力やモデルの自動昇格には使いません。

---

## 評価

3種類のレポートを生成します。

- `metrics/model_backtest.json`: train/test分離を守ったLightGBM vs baselineのオフラインバックテスト
- `metrics/forecast_accuracy.json`: 運用中のTEPCO公式予測と自社モデルの誤差比較。MAE、WAPE、RMSE、優位時間数、最大誤差リスクを含みます。
- `metrics/operational_replay.json`: 実配信予測、stage shadow、band coverage、TEPCO参考性能のrolling診断

モデル昇格判断とrolling検証根拠は`metrics/model_promotion.json`に保存します。

通常昇格と性能低下Championの復旧経路は[モデル昇格および性能低下Championポリシー](model-promotion-policy.md)に整理しています。コードは同一cutoff契約replay、recovery gate、shadow/rollback artifact、明示承認を実装済みで、matched-vintage TEPCO履歴は収集中です。

TEPCO予測は内部情報を反映している可能性がある強い基準線です。このプロジェクトの目的はTEPCOに常に勝つことではなく、公開データだけで構築したモデルを透明に比較し、運用することです。
