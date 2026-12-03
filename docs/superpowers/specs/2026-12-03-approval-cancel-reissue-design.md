# Production Approval Cancel and Reissue

## Intent

Ownerが、OTP cookieを失ったまま`OTP_SENT`で固定されたProduction承認申請を、監査証跡を残して正式に失効できるようにする。その後、同一のoperation / scope / source SHA / plan SHA-256をGitHub Actions経由で再発行し、別ブラウザでもOTP開始が可能な`PENDING`申請に戻す。

## Goals

- `PENDING`または`OTP_SENT`の現在申請をOwnerの同一オリジンPOSTで取消す。
- 取消は削除ではなく`FAILED`と`lastError=OWNER_CANCELLED`で履歴へ残す。
- OTP challenge cookieを取消レスポンスで削除する。
- HPに取消ボタンを表示し、OTP_SENTでも再発行前の詰まりを解消する。
- 注文、建玉、STOP、GLOBAL HOLD、Runner、Trading runtimeを変更しない。

## Non-goals

- 承認済み・Redeemed・Completed申請の取消。
- OTP検証の省略、署名済み承認証明の発行、注文権限の付与。
- 承認ストアの直接ファイル編集やRedisの直接削除。

## Approach

1. APIにOwner-session保護された`intent=cancel`を追加し、CAS mutationで現行のPENDING/OTP_SENTだけをFAILEDへ遷移させる。
2. UIに取消フォームを追加する。取消後の新規申請は既存のIssue comment → GitHub Actions → HP publish経路を使う。
3. ソース契約テストで、許可状態・履歴保存・cookie削除・Trading非変更を固定する。

## Safety constraints

- 同一オリジン検証と既存owner session検証を必須にする。
- 取消対象はPENDING/OTP_SENTのみ。APPROVED以降はFail Closedで拒否する。
- 取消は`mutateDeploymentApprovalAtomic`だけで行い、ストアの直接書込みを追加しない。
- 新規申請は既存の正式GitHub Actions経路で発行する。

