# STABLE4 DD30 統合候補設計（2026-11-30）

## 目的

GPT01〜GPT04が残した研究成果を、採用済み仕様を変更せずに一つの監査可能な統合候補へ整理する。今回の成果物はオフライン検証と正式認証準備までを対象とし、本番注文権限・GLOBAL HOLD解除・Kill Switch解除・VPSの取引実装変更は行わない。

基準は研究ベースSHA `41a7674285f6db85714d7030beac9c7c458655ff`、統合候補の起点は現行master `97ef8e69500e5e875228f062ecd2d94cc1f830cf` とする。

## 既存証跡

- GPT01 core: `2e15f95b0951748f0b1ae48c95c8be1303233014` / CI `46384572641`
- GPT02 secondary: `da2ba1fa537efb637d28495403086fbe82269cc4` / CI `46384956620`
- GPT03 data infrastructure: `fd6ff9eeb46339e9a90e853fa65d7ee457e56852` / CI `46381936473`
- GPT04 annual integration: `cc5c7715fb3235ad67f8460a76ff3508a198ec85` / CI `46382097620`

4ブランチは研究・証跡・テストのみで、現行本番Runnerの `lib/` 実装を直接置き換えない。既存ファイルを上書きせず、統合候補用のmanifestと証跡を追加する。

## 選択する方式

### 推奨：単一の統合候補＋採用範囲固定

1. 最新masterを起点に、4担当の成果物をSHA付きmanifestへ登録する。
2. 採用済み仕様（V4 R21、PENGU R26/P91、Q102 D126、IDLE R26、FET残余ルート、HYPE H48候補、V52参照モデル）の出典と未確定事項を分離する。
3. V4の期限判定修正は、まず失敗テストを追加し、候補パッチを最小範囲で適用してfocused testを通す。15分の候補有効期限とRunner周期を混同せず、通常の期限超過は admission hold、時刻逆行・古いjournalは fail-closed とする。
4. BTC無効足の復元候補は、既存台帳とキー（symbol/route/side/entryTs/eventId）で重複排除した監査台帳として保存する。出口・Funding・資金拘束・DDが未再現の候補は「未検証」のまま保持する。
5. 年間7Runner BTは既存成果物を再利用し、再計算が必要な差分だけをrun-specific output root（`DisDex_AI_Files\\01_BT_Research\\YYYY-MM-DD_...`）へ出力する。Q102の7818 unavailable、IDLEのTAO H1欠損、V52のL2欠損、公式MTM未取得は結果から除外せず明示する。
6. candidate CIと監査用テストを通過させ、monitor-onlyの正式preflightに限定して認証準備を行う。

### 採用しない方式

- 4ブランチの一括merge：古いcheckpointや研究専用コードが本番実装へ混入する。
- VPSへの直接patch：Git SHA、rollback、CI、承認証跡が不連続になる。
- 不足データのBinance/Yahoo代替を正式データと見なす、期限超過proxyを正式採用する、HYPE 1.5x capを固定数量と解釈する、公式MTMを推定する：いずれも採用条件を満たさない。

## コンポーネントと不変条件

- V4: R21 OLD24/NEW48、1枠、STOP8、TP、時間決済、cooldown、15分entry windowを維持。BTC gap 81時点＋17新規＋1遅延観測は候補台帳へ統合するが、34 native internal errorは解消証明まで未採用。
- PENGU: 旧76を最新80へ置換する台帳差分のみ。DD30超過の単独BT結果は隠さず、P91のASTER確認・部分決済・STOP・Gross・DDを採用仕様と照合する。
- Q102: ASTER-first 942 ready / 7818 blocked、旧38の置換を維持。strict期限決済34件は正式ライフサイクルが確立するまで非採用。
- IDLE/FET: 取得不足やH48/D126の混同を避け、原本で確認できた仕様だけを保持。
- HYPE: H48 coordinatorはcandidateとしてのみ検証。targetGross、equity、価格、精度、数量、署名receipt、DD永続化がそろうまで未認証。
- V52: Yahooは参考価格モデルであり、L2約定・注文権限・公式MTMには使わない。
- 全体: Crypto Gross 3.0x、Stock 4.0x、Total 4.25x、Shared Risk 7.5%、DD30新規停止、既存STOP/出口、Fail Closedを変更しない。

## 検証ゲート

1. source/manifestのSHA・blob digest一致。
2. focused unit tests（V4 lifecycle/engine、台帳dedupe、HYPE coordinator、GPT03/04 validators）。
3. TypeScript、Python、統合CI。
4. オフラインBT出力の期間・初期資金・bps・Gross・DD停止・未確定決済の監査。
5. 必要な場合のみ、現行VPSを読み取り専用で照合（Runner SHA、heartbeat、Shared Risk、Margin Guard、HOLD、STOP、建玉、注文）。
6. formal preflightはmonitor-only、注文・取消・建玉変更は0件。
7. LIVE/order-enableは本設計の対象外。別目的のOwner承認、exact SHA/plan token、GitHub Environment、Root preflightが別途必要。

## 明示的なブロッカー

GPT04 closureの以下は統合候補で解消したことにしない。

- Q102 strict exitの年間terminal equity未確定
- H48数量の外部provenance未確定
- V52同期L2不足
- 公式MTM/private raw export未取得
- synthetic/native risk outcome未達（Q102 cumulative DDおよびaccount DDが30%超）

したがって、候補の完了判定は「オフライン統合・検証証跡の完成」であり、「正式Production認証」や「注文権限付与」ではない。最終報告では実装完了、オフライン検証、正式認証、データ不足、仕様未確定、リスク未達、本番反映可否を別々に記載する。
