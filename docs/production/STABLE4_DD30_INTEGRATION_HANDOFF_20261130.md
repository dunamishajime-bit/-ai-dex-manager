# STABLE4 DD30 統合候補ハンドオフ（2026-11-30）

## 結論

GPT01〜GPT04の研究成果を、現行masterを起点とした単一の監査可能な統合候補へ整理した。V4の期限判定修正はテスト先行で実装し、候補台帳・オフライン監査・Runnerゲート・fail-closed preflightを追加した。

この成果物は、正式Production LIVE注文権限を付与しない。`orderAuthority=false`、`ordersEnabled=false`、`releaseRecommended=false` を維持する。GLOBAL HOLD、Kill Switch、STOP、建玉、未約定注文、VPS実装は変更していない。

## 固定ソース

- 研究基準：`41a7674285f6db85714d7030beac9c7c458655ff`
- GPT01：`2e15f95b0951748f0b1ae48c95c8be1303233014` / CI `46384572641`
- GPT02：`da2ba1fa537efb637d28495403086fbe82269cc4` / CI `46384956620`
- GPT03：`fd6ff9eeb46339e9a90e853fa65d7ee457e56852` / CI `46381936473`
- GPT04：`cc5c7715fb3235ad67f8460a76ff3508a198ec85` / CI `46382097620`
- 統合起点master：`97ef8e69500e5e875228f062ecd2d94cc1f830cf`
- 統合候補ブランチ：`codex/stable4-dd30-integration-20261130`
- 最終handoff前候補HEAD：`7645150044cabd073775587d72681367c72030d5`

## 実装完了

1. V4 `assertV4EntryObservation()` を追加し、15分以内の境界、期限超過、未来／時刻逆行を分離した。
2. V4 engineで、数量正規化前後・authority前後に期限を再検証するようにした。
3. 期限超過は `V4_ENTRY_ADMISSION_HOLD:ENTRY_LIVE_OBSERVATION_EXPIRED` として新規入口だけを停止し、既存出口・STOP経路は維持する。
4. V4 BTC gapの復元候補を安定キーで重複排除し、V4 union 1,481件、追加17件、遅延観測1件、native internal error 34件を記録した。
5. PENGUは旧76件を最新80件へ置換する分類を記録し、重複appendを禁止した。
6. Q102、HYPE、V52、IDLE、FET、公式MTMの認証ゲートをRunner別に登録した。

## オフライン検証

- 固定期間：2025-10-01 00:00 UTC〜2026-10-01 00:00 UTC（終端除外）
- 初期資金：10,000 JPY
- 手数料：10bps／30bps
- Gross：Crypto 3.0x、Stock 4.0x、Total 4.25x
- Shared Risk日次損失上限：7.5%
- V4新規注文DD停止：30%
- Q102：942 ready、7,818 unavailable、strict期限決済34件のterminal equity未確定
- V52：同期済みL2不足。Yahooはreference-only
- HYPE：61/61はmock coordinator testのみ。正式数量・targetGross provenance未確定
- 公式MTM：owner-certified private raw export未取得
- DD overshootは隠さず保持し、最大DD30%保証とは扱っていない
- 独立Runnerのequityは共通walletへ合算していない

## テスト結果

- Python統合テスト：7件 PASS
- V4 lifecycle：18/18 PASS
- V4 runner engine：18/18 PASS
- TypeScript型検査：`tsc --noEmit` PASS
- 監査スクリプトの `py_compile`：PASS
- V4 RED→GREEN：現行masterでは遅延観測が `V4_ENTRY_ACCOUNT_LEDGER_REFRESH_REQUIRED` へ流れた。修正後は期限holdへ分類され、dispatcher submission 0件を確認した。

## 正式認証・本番反映

- 統合候補の正式GitHub Actions CI：未実行（候補ブランチでありmaster releaseではない）
- Owner goal／exact SHA signed token：未成立
- GitHub Environment承認：未実行
- Root preflight：未実行
- Signed venue GET：この統合候補では未実行（0回を成功扱いしない）
- preflight記録：`docs/production/STABLE4_DD30_INTEGRATION_PREFLIGHT_20261130.json`
- preflight状態：`BLOCKED`
- mutation counters：orders=0、cancels=0、positionChanges=0
- GLOBAL HOLD digest：変更なしとして記録。ただし本番GETで再証明したものではない
- VPS／本番Runner：変更なし

## 未解決ブロッカー

1. `Q102_STRICT_EXIT`
2. `H48_SIZING`
3. `V52_L2`
4. `OFFICIAL_MTM`
5. `RISK_OUTCOME`
6. `V4_NATIVE_INTERNAL_ERRORS`

## 本番適用可否

| 区分 | 判定 |
|---|---|
| 実装完了 | 完了（統合候補ブランチのみ） |
| オフライン検証 | 完了（不足・未確定を明示） |
| 正式認証 | 未完了 |
| データ不足 | Q102／IDLE／V52／公式MTM |
| 仕様未確定 | HYPE数量、FET残余ポリシー、Q102 strict exits |
| リスク基準未達 | DD overshoot／RISK_OUTCOME未達 |
| monitor-only本番切替 | 別途exact SHA・CI・Root preflightが必要 |
| LIVE注文切替 | 不可。別目的のOwner承認と全安全ゲートが必要 |

本handoffは、旧monitor-only承認や過去SHAの署名をLIVE注文承認へ流用しない。次の段階は、上記ブロッカーを正式に解消または対象外化し、exact candidate CI、Owner goal、GitHub Environment、Root／venue／STOP／Shared Risk／GLOBAL HOLD preflightを別途成立させることである。

