# 全7Runner約定通知配線 実装計画

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** HYPE H48を含む全7Runnerで、確認済みの新規・部分・決済約定が既存の共有メール通知経路へ入ることを、正式Root配線と回帰テストで保証する。

**Architecture:** 既存の約定イベント生成・共有JSONLスプール・15秒通知timer・Gmail/SendGrid送信を再利用する。HYPE専用operator EnvironmentFileの生成ブロックに、他Runnerと同じ通知有効化・liveモード・共有spool設定を追加し、ソース配線テストで全7Runnerの契約を固定する。本番反映は既存のGitHub/Rootデプロイ経路のみで行う。

**Tech Stack:** BashのRoot runtime wiring、Node.js `node:test`、既存TypeScript/Python約定通知実装、systemd。

**Spec:** `docs/superpowers/specs/2026-12-03-trade-fill-notification-runner-coverage-design.md`

## Global Constraints

- 発注、取消、建玉、STOP、GLOBAL HOLD、Shared Risk、Gross、Margin Guardは変更しない。
- 実注文、実メール送信テスト、秘密情報の出力は禁止する。
- 通知対象は確認済みの`FILLED` / `PARTIALLY_FILLED`かつ実行数量>0のみとする。
- 通知失敗は取引処理を失敗扱いにしない既存契約を維持する。
- 本番変更はGitHub ActionsとRoot正式デプロイ経路だけを使う。

## Review Focus

- HYPEだけ通知環境変数が欠ける配線漏れ：HYPE operator env生成ブロックの契約テストで検出する。
- `live`以外の通知モードや空spool：全Runnerの有効化・モード・共有spoolをテストで固定する。
- Runner識別子の欠落によるメールの誤分類：全Runnerの識別子をテストで要求する。
- 部分約定や決済約定の欠落：既存`trade_fill_notification`テストを再実行し、confirmed fill契約を維持する。
- 通知送信失敗による注文失敗への波及：既存の非致命性テストを再実行する。

---

### Task 1: HYPE配線の失敗テスト

**Files:**
- Create: `tests/hype-fill-notification-wiring.test.mjs`
- Read: `scripts/ops/root/disdex-current-runtime-wiring`

**Interfaces:**
- Consumes: Root wiring source text.
- Produces: A contract test requiring HYPE's generated operator environment to contain the existing notification variables and all seven Runner identifiers.

- [ ] **Step 1: Write the failing test**

  Assert that the HYPE `write_atomic "$HYPE_OPERATOR_ENV_FILE"` block contains:
  `DISDEX_TRADE_FILL_NOTIFICATION_ENABLED=true`,
  `DISDEX_TRADE_FILL_NOTIFICATION_MODE=live`,
  `DISDEX_TRADE_FILL_NOTIFICATION_SPOOL_PATH=${SHARED_ROOT}/trade-fill-notifications/inbox.jsonl`, and
  `DISDEX_TRADE_FILL_STRATEGY_ID=HYPE_LONG`.
  Also assert the six existing Runner strategy identifiers remain present.

- [ ] **Step 2: Run the focused test and verify RED**

  Run: `node --test tests/hype-fill-notification-wiring.test.mjs`

  Expected: FAIL because the current HYPE operator environment block does not contain the notification enable/mode/spool entries.

### Task 2: Minimal Root wiring fix

**Files:**
- Modify: `scripts/ops/root/disdex-current-runtime-wiring` (HYPE operator environment block near the H48 wiring)
- Test: `tests/hype-fill-notification-wiring.test.mjs`

**Interfaces:**
- Consumes: Existing `SHARED_ROOT`, `HYPE_OPERATOR_ENV_FILE`, and `HYPE_LONG` values.
- Produces: HYPE's Root-generated environment with the same shared notification contract as the six existing Runner services.

- [ ] **Step 1: Add only the four notification entries**

  Extend the existing HYPE operator environment string. Do not change HYPE execution flags, permit values, H48 policy, STOP, or order gates.

- [ ] **Step 2: Run the focused test and verify GREEN**

  Run: `node --test tests/hype-fill-notification-wiring.test.mjs`

  Expected: PASS.

- [ ] **Step 3: Run related notification and wiring tests**

  Run: `node --test tests/trade_fill_notification.test.ts tests/direct_trade_fill_notification.test.ts tests/hype-systemd-contract.test.mjs`
  and `python -m unittest tests.test_runtime_wiring_script tests.test_runtime_wiring_hygiene`.

  Expected: all selected tests PASS; no order or safety test is modified.

### Task 3: Commit, CI, and formal production reflection

**Files:**
- Modify: only the Task 1–2 files.
- Record: GitHub PR/CI and the existing production issue/checkpoint.

**Interfaces:**
- Consumes: Passing focused tests and the exact candidate source SHA.
- Produces: A CI-verified release whose HYPE service receives the notification contract.

- [ ] **Step 1: Inspect the diff and ensure unrelated dirty files are not staged**
- [ ] **Step 2: Commit only the wiring and test files**
- [ ] **Step 3: Run the relevant GitHub CI and use the formal HP/Root deployment path**

  Do not send a test email or place a test order. Use the existing production approval scope only for this notification-wiring change; do not reuse an order-enable token for an unrelated purpose.

- [ ] **Step 4: Perform a read-only VPS post-deploy audit**

  Confirm HYPE's effective environment contains the four notification entries, all seven Runner services retain their existing notification settings, the notifier timer is active, and no order/position/STOP/GLOBAL HOLD mutation occurred.
