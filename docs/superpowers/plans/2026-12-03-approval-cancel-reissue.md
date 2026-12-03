# Production Approval Cancel and Reissue Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Ownerが詰まったPENDING/OTP_SENT承認を監査可能に取消し、同じSHA/planの新しいHP承認申請を正式経路で発行できるようにする。

**Architecture:** 既存のproduction-approval POST routeにowner-session保護されたcancel intentを追加し、既存CAS storeでFAILED/OWNER_CANCELLEDへ遷移させる。HPページにはcancel formを追加し、再発行そのものは既存のIssue commentとGitHub Actions publish経路に委ねる。

**Tech Stack:** Next.js App Router, TypeScript, Node test, existing deployment approval store and GitHub Actions.

**Spec:** `docs/superpowers/specs/2026-12-03-approval-cancel-reissue-design.md`

## Global Constraints

- 承認ストアを直接削除・編集しない。
- APPROVED/DISPATCHED/REDEEMED/COMPLETEDは取消対象にしない。
- 注文・取消注文・建玉・STOP・GLOBAL HOLD・Trading runtimeを変更しない。
- 新規申請は既存の正式GitHub Actions発行経路を使う。

## Review Focus

- OTP_SENTのcookie欠落: cancel後にcookieを削除し、次のPENDING申請で新cookieを発行できること。
- APPROVED申請: cancel intentが拒否され、証明書を無効化しないこと。
- 同時更新: CAS競合時に成功を偽装せず、既存storeエラーを返すこと。
- UI状態: PENDING/OTP_SENTだけに取消ボタンが表示されること。
- Trading境界: 変更ファイルに発注・建玉・STOP・Kill Switch操作がないこと。

### Task 1: Regression contract tests

**Files:**
- Create: `tests/production-approval-cancel-reissue.test.mjs`
- Test: same file

**Interfaces:**
- Consumes: route/page source text and existing approval policy constants.
- Produces: failing assertions for the cancel contract.

- [ ] **Step 1: Write failing source-contract tests** for the cancel intent, OWNER_CANCELLED marker, cookie deletion, approved-state rejection, and UI cancel forms.
- [ ] **Step 2: Run** `node --test tests/production-approval-cancel-reissue.test.mjs` and observe the expected failures because the intent/UI do not exist.

### Task 2: Implement Owner cancellation

**Files:**
- Modify: `app/api/production-approval/route.ts`
- Modify: `app/production-approval/page.tsx`

**Interfaces:**
- Consumes: Task 1 failing contract.
- Produces: `intent=cancel` for PENDING/OTP_SENT, redirecting with a cancellation message and deleting the OTP cookie.

- [ ] **Step 1: Implement the minimal route branch** before request-otp; require existing session/origin checks, allow only PENDING/OTP_SENT, mutate atomically to FAILED with `lastError: "OWNER_CANCELLED"`, clear OTP fields, and delete the cookie.
- [ ] **Step 2: Add the cancel form** for PENDING and OTP_SENT only, with copy that explains the current request is kept in history and a new request must be issued through the official path.
- [ ] **Step 3: Run** the focused test and verify it passes.

### Task 3: Verification and release record

**Files:**
- Modify: `docs/superpowers/plans/2026-12-03-approval-cancel-reissue.md` (ledger only if needed)

- [ ] **Step 1: Run** `node --test tests/production-approval-cancel-reissue.test.mjs tests/auth-boundary-source.test.mjs tests/deploy-approval-direct-writer.test.mjs`.
- [ ] **Step 2: Run** `npx tsc --noEmit`.
- [ ] **Step 3: Inspect `git diff --check` and confirm only the intended API/UI/tests/docs changes are staged.
- [ ] **Step 4: Commit the verified logical change; do not deploy or merge implicitly.**
- [ ] **Step 5: After CI, use the formal HP UI deployment workflow, then cancel the current request and issue one new exact request comment.

