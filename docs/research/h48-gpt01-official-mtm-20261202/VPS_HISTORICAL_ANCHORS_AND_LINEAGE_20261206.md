# GPT①: VPS保存観測と会計基準値の追加監査

## 結論

VPSに保存されていた口座診断・GET配列wrapper・実行ログを回収し、**18の異なる保存時点**を固定済みの条件付き復元と照合した。USDT残高は**延べ72/72照合**、符号付き建玉は**延べ36/36照合**で完全一致した。比較範囲は **2026-09-18 12:44:43.550 JST〜2026-11-05 07:45:36.828 JST**。

別に、STABLE4の基準値・台帳・7Runner×2runtimeの対応表、計16ファイルを回収し、観測時の会計源・基準時刻・writer・対応表の整合を確認した。ただし、この基準時刻は **2026-12-06 18:50:48.606 JST** で、歴史検証期間末尾の **2026-11-28 16:34:34.918 JST** より後である。基準値自身も `historicalRunnerPnlCertified=false` と宣言している。

**歴史開始状態、旧V12の財務継承、Runner帰属、正式DD、注文権限は成立扱いにしていない。** 保存観測の一致は、対応する時点で条件付き復元が矛盾しないことの裏付けであり、開始条件や連続観測の独立証明ではない。

## 1. 追加した歴史観測

| 原本の分類 | 有効な固有ファイル | 保存観測数 | 取扱い |
|---|---:|---:|---|
| 正規化済み口座診断JSON | 8 | 8 | status・変更件数0・時計・残高・建玉を検査 |
| Native GET配列を含む保存wrapper | 7 | 7 | schema・status・残高asset一意・建玉行一意・flatの宣言と内容を検査 |
| 成功した3回診断のフレーム付き標準出力 | 1 | 3 | CHECK番号、ISO時刻、JSON、RC=0の12行を検査 |
| esbuild起動失敗ログ | 0 | 0 | SHAと失敗内容を確認し、口座観測から除外 |

固定したファイルは17個、そのうち有効16個。成功ログは2か所に同じバイト列が保存されていたため、SHAで1個として処理した。18観測の保存時刻と時計ペアはそれぞれ18種類で、時刻重複は0だった。

Native wrapper 7件はそれぞれ残高35行・建玉644行を含み、USDT残高行は1行、非ゼロ建玉とopenOrdersはいずれも0だった。これらの保存wrapperを、HTTPステータスや転送バイト列の由来まで保存されたAPI応答原本とは分類していない。**既存のAPI応答原本460件へ追加計上しない。**

### 照合方法

既存のMTM 109,895点と相対イベント470件を、次の固定SHA256で読み込む。

| 入力 | SHA256 |
|---|---|
| 条件付き1分足MTM | `f29f065a001b66eef45a14317cc7ed30adfde3478c349b4f3681acc21cc579a7` |
| 相対口座イベント | `e2f61d3d78f417bfe1f0dfc82aa30f9852f41aa49389402f2d0c20d9b5ae3deb` |

各保存観測について、保存側の時計と取引所時計を別々に使い、その前後の分足2点とUSDT残高を比較する。両時計を含む比較区間に保存済みイベントがないことも確認する。建玉は、開始時の建玉をゼロと置く既存の条件付き復元と同じ仮定の下で、FILLの符号付き数量を各時計まで累積して比較する。

比較は `Decimal` / `Fraction` による厳密な値比較で、許容誤差による一致ではない。今回の実データでは、派生MTMの `walletUSDT` 全109,895点が整数比 `n/d` 形式だったため、派生wallet専用の読み取り関数を用意した。API原本の数値とFILL数量はdecimal形式の検査を維持した。

- 残高: 18観測 × 2時計 × 前後2点 = **延べ72照合**。
- 建玉: 18観測 × 2時計 = **延べ36照合**。
- 比較に使った固有の条件付き分足は22点。72点の独立した口座観測が増えたという意味ではない。
- 時計差5秒以内という検査は、この固定バッチの比較範囲であり、正式証跡の受入基準には転用しない。逐次取得の原子的な同時観測も証明しない。

entry cost、mark price、未実現損益、非USDT資産価値、open orderのidentityは今回の照合対象外。完全な外部資金移動、6月の歴史開始状態、Runner帰属、旧V12からの財務継承も証明していない。

機械可読結果: [aster-vps-historical-anchors-review.json](aster-vps-historical-anchors-review.json)

## 2. 現在のSTABLE4基準値と対応表

観測記録の `capturedAt` は `2026-12-06T15:01:19.662Z`（JST換算 `2026-12-07 00:01:19.662`）。これは保存された時計値であり、現在の状態を継続して保証するものではない。

| 項目 | 観測・検証結果 |
|---|---|
| 基準値 | `stable4-live-baseline/v1`、1ファイル |
| 基準の意味 | `FIRST_NATIVE_ACCOUNTING_ACTIVATION_FLAT` |
| 歴史Runner損益の認証フラグ | `historicalRunnerPnlCertified=false` |
| 台帳 | `stable4-cumulative-dd-ledger/v1`、1ファイル |
| 対応表 | `stable4-live-dd-source-binding/v1`、7Runner×2runtime = 14ファイル |
| 合計 | **16ファイル / 6,066 bytes**、SHA・byte数を検証 |
| 会計source SHA | `2609d22c25e20ea048eb6eca5be477c88597ff9c` |
| 対応するruntime SHA | `2543f5c53c8da47c01d08be0999fa7513cf75525`、`11aae8ed3f5bad555dd71cb997c27a28b51b8fc3` |
| writer観測 | source一致、active/running、再起動回数0、台帳更新から5,120 ms |
| 台帳のliveEvidence件数 | openPositions=0、ownedFills=0、incomeRows=0 |
| 対応表の権限 | 全件 `orderAuthority=false`、`resetsAccounting=false` |

discoveryファイルの独立保存済みSHA256 `fbc5cf0071b684a2dba0c02213c86c7eafb02606cff93dbae27630c68f38d0b4` を指定し、自己申告hashだけで検証を完結させない。さらに原本内外の重複JSON key、NaN/Infinity、bool日時・bool数値、余分/欠落/重複path、不整合なsource・ownerGoalId・runner・runtime・時刻を拒否する。

ただし、単一snapshotではcarry前後の非resetは証明できない。baseline生成時のsigned観測原本はこの16ファイルには含まれず、uid/gid/modeの観測も全祖先のtrust検証ではない。private book・intentを使う財務再計算も、この16ファイルの検査には含めていない。

source側でも、baseline作成は現在のflat観測を用い、writerはbaselineより後のintent/fill/Incomeを取り込む設計だった。旧V12の過去PnL・peak・最大DDを移入する対応表は、この経路では確認できない。

- [baseline生成ソース（会計source固定）](https://github.com/dunamishajime-bit/-ai-dex-manager/blob/2609d22c25e20ea048eb6eca5be477c88597ff9c/lib/stable4-live-dd-baseline.ts)
- [writerソース（会計source固定）](https://github.com/dunamishajime-bit/-ai-dex-manager/blob/2609d22c25e20ea048eb6eca5be477c88597ff9c/lib/stable4-live-dd-writer.ts)
- [prepare/carryソース（調査時のmaster固定）](https://github.com/dunamishajime-bit/-ai-dex-manager/blob/cd1823a52044b84428bc2892ad11505edae03f1b/scripts/ops/deploy/disdex_stable4_live_dd_prepare.py)

機械可読結果: [aster-vps-baseline-lineage-review.json](aster-vps-baseline-lineage-review.json)

## 3. 旧Runner移行記録と探索の範囲

9月28日付ディレクトリの `before-migration` / `formal-migration` という名前の保存ファイルを確認した。

| 保存state | 2ファイルのバイト列 | 今回検査した財務項目 |
|---|---|---|
| 旧V12 (`v12-x1-all`) | 同一 | PnL・peak・DD等の対象keyなし |
| Q102 (`quality102-causal-v1`) | 同一 | 同上 |
| FET (`fet-brk48-residual`) | 同一 | 同上 |

これらはruntime SHA、strategy ID、処理時刻、冪等性・reconciliation等の稼働stateである。保存名の `formal` は正式認証を意味しない。対象財務項目の欠落をゼロ扱いせず、**財務継承は未検証**とした。baseline起動scriptが確認する旧DD候補3パスも観測時には存在しなかったが、それを歴史的な非存在の証明には使わない。

### 限定探索の実績

| 探索 | 解析できた対象 | 保存した固有source（探索ごと） | エラー記録 | 制限記録 |
|---|---:|---:|---:|---:|
| shared、旧Runner、ops/deploy backups、snapshots等 | 1,127ファイル | 160 | 15 | capture上限等137 |
| deployment backups、ops/audit、rollback等 | 693ファイル | 51 | 28 | depth上限2 |
| `.json.before` 等のbackup接尾辞 | 526ファイル | 51 | 0 | 0 |
| retention圧縮アーカイブ3件 | 833 member中、条件に合う93 JSON | 28 | 0 | 0 |

各探索のsource集合は重複する。SHAでまとめた保存済み構造化sourceは236個、別途の固有ログは2個。これは口座証跡だけの数ではなく、稼働stateや研究用parity資料等も含む。各sourceのbyte数とSHAを検証した。

エラー記録は、JSON解析11、size上限10、node上限8、symlink読取拒否14の計43イベント。depth制限2とcapture制限137は別カテゴリであり、互いに独立した欠落ファイル数とは断定しない。JSON解析で弾かれた3ログ参照は別の厳密フレーム検査へ回し、成功ログの複製2参照を1原本へ統合、失敗ログ1参照を除外した。

圧縮アーカイブの選択member内では新たな残高・建玉付きaccount候補を検出しなかった。元の未回収export hash `8c25bd7daae376d4c75e570d70f5cc3a7a5154262c109c27800789bcd1593c10` も、今回保存して検証したsource集合に一致しなかった。**探索対象外・サイズ/深さ/node制限・未保存候補が残るため、VPS全体に証跡が存在しないとは結論しない。**

機械可読結果: [aster-vps-bounded-scan-review.json](aster-vps-bounded-scan-review.json)。取得記録5ファイルをSHAで固定し、探索scope・失敗・制限・重複・旧state3組を再計算できる。

## 4. 検証と再実行

| 検証 | 結果 |
|---|---|
| historical anchors fixture | **52/52 PASS** |
| historical anchors private replay | **18観測、wallet 72/72、position 36/36** |
| baseline lineage self-test | **32/32 PASS** |
| baseline lineage private replay | **16/16ファイル、14/14対応表** |
| bounded scan summary | 固定capture・保存source・旧state3組の整合確認成功 |

最初の実replayは、派生walletの `n/d` 表現をdecimal専用関数が拒否して停止した。派生wallet専用パーサーを追加した後、固定原本から再実行して上記結果を得た。原本や既存復元値を変更して検査を通したものではない。fixtureの反復実行を新しい独立テストとして累積しない。

```text
python scripts/research/gpt01-h48-vps-historical-anchors-20261206.py --fixture-only
python scripts/research/gpt01-h48-vps-historical-anchors-20261206.py --root PRIVATE_ROOT
python scripts/research/gpt01-h48-vps-baseline-lineage-20261206.py --self-test
python scripts/research/gpt01-h48-vps-baseline-lineage-20261206.py --discovery DISCOVERY_JSON --expected-discovery-sha256 fbc5cf0071b684a2dba0c02213c86c7eafb02606cff93dbae27630c68f38d0b4
python scripts/research/gpt01-h48-vps-scan-summary-20261206.py --root PRIVATE_ROOT
```

`PRIVATE_ROOT` は既存の所有者PC上のprivate evidence root。`DISCOVERY_JSON` はその中の `vps-financial-lineage-review-20261206/private-vps-lineage-discovery.json`。監査スクリプトはネットワーク要求・注文・VPS変更を行わず、公開出力へ残高額、口座alias、秘密情報を出さない。

## 5. 統合と残課題

GPT⑤の `65cc9ea7531acb042e105031a597bffadcd9c140` に対応する [Run 47524324440](https://github.com/dunamishajime-bit/-ai-dex-manager/actions/runs/47524324440) は、今回も `integrated-offline` / `offline-only` の成功を確認した。GPT④の [Run 47498768895](https://github.com/dunamishajime-bit/-ai-dex-manager/actions/runs/47498768895) も成功。ただし、これらは今回の新規3スクリプトを含むCIではない。

今回の7ファイルをGPT⑤の次回統合対象とし、公開fixture2経路とprivate replay3経路を区別する。前回依頼済みの10月9日anchor・前期間約定/10月24日位置の成果も、⑤の現先端へは未収録だった。GPT①から②〜⑤の実装や認証設定を直接変更していない。

残る正式認証には、少なくとも独立した歴史開始状態、十分な期間を覆う公式履歴と外部資金移動、旧V12と各Runnerの財務帰属・損益/手数料/資金調達/還付の継承、正式MTM/DD入力の受入が必要である。今回の補強だけでいずれも成立扱いにしない。

本作業のVPS操作は保存ファイル・metadataの読取りのみ。ローカルのprivate証跡保存とGPT①研究ブランチの変更を実施した。本番、注文、認証、証明書、DD設定、HOLDを変更していない。
