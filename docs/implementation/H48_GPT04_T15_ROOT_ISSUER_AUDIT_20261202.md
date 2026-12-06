# T15 - Root issuer isolation audit
Status: BLOCKED for complete protected issuer integration; publication kernel fixture tests PASS.
Source requires Linux root, exact mode/source/run args, reviewed immutable release and plan pins, root-owned non-writable ancestors and files, no symlink, bounded sizes, exact SHA256 and fresh HP redemption. REVIEWS empty; issue path unconditionally fails PROTECTED_WORKFLOW_AND_ACTIVE_RUNTIME_ATTESTATION_NOT_CONNECTED even if review pins changed. No production issue workflow is registered in this candidate. Do not change guards or use old TIME_ONLY/Python issuer as substitute. Root readback/owner checks require separate Linux integration evidence; Windows temp tests cannot establish Linux root ownership.
Directly reviewed GPT01 commit 36e64a5f26745b27f64691d2cd6a5031923310d8 manifest formalDdAdmissible=false and GPT02 T05 f785cce9855fab05cadc50f22eead2a3a6e0fdc6 source audit: modeled 1.5x and cap only, formalTargetGross=null, notional/slippage/certificate TTL unapproved. GPT02 remote then moved to 4cd6e8d9019dd9a95db473fd83faafc6c3a83d06; full latest contract not reviewed in this checkpoint. GPT03 T09 6cb713b0963250c3922ebe57f0a17db71a7badff adds historical golden fixture/parity test, not independently authenticated active Native runtime. No substitute zero DD or formal release assumption.
VPS read-only SSH deploy@professional-dismanager.net returned publickey denial; current active SHA not independently verified. Last reported c43ec8588fcd38a8882beed945e8d6d72cae2ed4 was legacy TREND SHADOW per earlier PR comment, not current evidence. No writes, service or permission changes.

## 2026-12-03 additional verification
Local isolated temporary certificate kernel: 12/12 PASS, including concurrent publication (one success/one rejection, exact plan and receipt digest, no permit, lock removed) and path alias collision (no files created). Added dedicated branch-push-only Ubuntu CI with read-only contents permission, no persisted credentials or production secrets. Linux issuer negative preflight tests expect non-root rejection and root rejection at empty reviewed pins before staging paths; never use issue mode. No Linux CI result yet; actual trusted directory/owner and protected workflow integration remain BLOCKED. No WSL distribution or Docker command available on owner PC; no installation attempted. Do not merge this test-only workflow into production without GPT05 review.

## 2026-12-03 protected input filesystem fixtures
Extracted the issuer's actual read-only directory/immutable input checks into a shared module, preserving root UID/GID, ancestor, link, mode and size rejection. Added O_NONBLOCK to avoid FIFO wait and expanded post-read metadata checks (device, inode, ownership, mode, link count and ctime). No issue path or reviewed pins changed. Eight Linux-only tests exercise genuine root-owned isolated /root temporary fixtures: readback, writable ancestor, wrong directory UID/GID, symlink ancestor/input, writable/wrong-owner file, hardlink, empty/oversized input, directory/FIFO. No real production staging paths, keys or certificates. Windows regression 12/12 PASS, Linux-only 8 skipped, tsc exit0; dedicated CI now executes the eight as root on the ephemeral hosted runner. Prior Linux CI 46966129561 success directly confirmed; new Linux results pending. Formal protected workflow and active runtime attestation remain BLOCKED.

## 2026-12-06 dedicated Root layout source correction

The previous VPS metadata audit (2026-12-05; PR712 comment 7438610196) found
`/var/lib/disdex` owned by UID/GID 1000:1000, mode 0700. Its Root-owned
`unified-deploy` child and 0444 public key do not repair that untrusted ancestor.
This is the reason the old fixed receipt/key/staging paths cannot satisfy the
recursive Root trust contract. That observation is historical metadata, not a
claim about a new production deployment.

The new fixed layout is centralized in `lib/hype-h48-stop8-root-layout.ts` and
shared by the verifier and blocked issuer. There is no legacy fallback or
caller/environment path override.

| Purpose | Path under /var/lib/disdex-h48-stop8 | Owner / mode |
| --- | --- | --- |
| Dedicated root and public root | `.`, `public` | root:root 0755 |
| Certificate, exact plan and separate permit | `public/certificates/<sourceSha>.*` | directory 0755; files 0444, single link |
| Issuance receipt | `public/receipts/<sourceSha>.json` | directory 0755; file 0444, single link |
| Owner verification public key | `public/owner-approval-public.pem` | root:root 0444, single link |
| Private issuance root | `private` | root:root 0700 |
| Protected HP redemption inputs | `private/protected-input/<sourceSha>/<runId>` | directories 0700; immutable bounded files |
| Reviewed release | `private/reviewed-release/<sourceSha>` | directories 0700; immutable pinned files |
| Exclusive issuance lock | `private/issuance-locks/<sourceSha>.lock` | directories 0700 |

Public readback retains all existing Root UID/GID, complete ancestor, symlink,
hardlink, writability, size and post-read stability checks. It now also requires
other-user traversal on every ancestor and read access on the public file,
even when the checking process itself is Root. Private `immutable()` reads
continue to accept 0700 ancestors and 0400 files. The read-only layout checker
requires the exact public/private directory modes; it never repairs ownership.

The independent Owner key trust anchor is
`H48_STOP8_REVIEWED_OWNER_KEY_SPKI_SHA256 = null`. The production key reader
therefore rejects before reading any key. Future reviewed evidence must bind
SHA-256 of the Ed25519 **SPKI DER** representation; LF/CRLF differences in PEM
do not alter identity. A substituted key that can verify its own signatures
still fails the independent digest check. Private-key PEM, non-Ed25519 keys,
multiple PEM blocks and oversized inputs are rejected.

Do not populate the pin from the legacy VPS file or from caller CLI/env input.
The existing protected `disdex-production` Environment uses
`DISDEX_HP_APPROVER_PUBLIC_KEY_PEM`, but neither that value's digest nor its
match to the current official HP signer was independently established here.
The HP deploy-approval route inspected in source has no public-key/fingerprint
read endpoint. Do not run a redemption/issuance workflow merely to obtain a
fingerprint. Reconcile independent official HP and protected-Environment
evidence first, then record the reviewed pin in source.

Reproduction evidence: test-only source `88df77484e91e2295828ad47b80a98be90f43618`,
Linux run 47664877408, directly observed 11 passing and 2 failing tests.
Both failures are the intended missing rejection of a 0700 public ancestor and
0400 public artifact. The real reader executed as UID/GID 65534 successfully
read the public fixture and could not read the private fixture. The later fix
must pass all Linux fixtures on its exact commit; Windows skips are not Linux
evidence. Fixtures live only in unique temporary directories, never the fixed
production hierarchy. The non-root child executes an exact copy of the actual
protected-input source with Node type stripping, avoiding the private CI home.

`REVIEWS` remains empty and issuance still unconditionally rejects at
`PROTECTED_WORKFLOW_AND_ACTIVE_RUNTIME_ATTESTATION_NOT_CONNECTED`. The generic
publication kernel remains fixture-tested only; it must not be exposed or
connected before fixed layout, independent key, reviewed source/plan, fresh HP
redemption and active runtime attestations are complete. No provisioning,
migration, certificate, permit, service or trading action is included.
