# GPT② T06/T07/T08: archived anchors and cumulative DD boundary

Review date: 2026-12-06 (JST). Runtime baseline: GPT②
`35c1aea1b33cd33f7ba595e4723a2d70e49b4321`.
Evidence source: GPT① `6fb6ac7ee9cfc1340f600b284bd5e3023d23e517`.

## Independent result

The pinned saved files and canonical Git blob agree with the archived
observations. This corroborates the conditional reconstruction and a bounded
quantity transition. It does not establish formal cumulative DD.

| Check | Independently reproduced result |
| --- | --- |
| Saved conditional minute points / captured economic events | 109,895 / 470; exact input SHA256 matches |
| Oct 9 observation | 2026-10-09 09:35:46.708 UTC; venue clock difference 59 ms |
| Oct 9 wallet / FLAT / zero unrealized PnL | All three agree at both bracketing minute points, 2/2 each |
| Oct 9 clock and event boundary | Both clocks strictly inside the same minute; no captured event in the full bracket |
| Oct 9 to Oct 24 quantity transition | 89 captured economic events, including 30 fills in 9 symbols |
| Oct 24 observation | 2026-10-24 00:30:55.418 UTC; venue clock difference 2,235 ms |
| Ending signed quantities | Exactly match both archived nonzero positions, 2/2; zero-quantity symbols also reconciled |

The quantity transition starts with the Oct 9 archived FLAT state and sums only
the captured fills between the two observations. It therefore does not require
a zero-position assumption at historical inception. A separate positive fixture
changes pre-Oct 9 positions and confirms that this bounded transition is
unaffected. The script's additional zero-opening prefix comparison remains
explicitly labelled conditional.

The Oct 9 source is a normalized diagnostic whose `usdtBalance` field retains
balance strings, without the raw API asset column. The independent parser
preserves decimal tokens and rejects an explicitly contradictory asset label.
The Oct 24 source is a position-only normalized diagnostic. Neither artifact
provides retained raw signed account pages or independent account identity proof.

The complete, value-redacted output is
[archived-anchor-dd-boundary-review.json](archived-anchor-dd-boundary-review.json).
It records all input hashes. No account balances, position quantities, raw
private pages or credentials are committed in this review.

## Why this does not initialize or reset DD

Matching quantities at two observations does not prove that all intervening
round trips, cash flows, costs, marks, historical position modes or Runner
ownership were captured. The Oct 24 record contains no ending wallet balance.
The prior cumulative peak and old financial-state inheritance remain unverified.

The report retains all seven formal Runner MTM values as `null`. Formal DD,
DD calculation, historical opening-state verification, ownership, financial
inheritance, a new DD initialization anchor, reset and order authority all remain
false. The new TypeScript regressions pass the report's null values to the actual
DD initializer and updater, require rejection, and verify that the existing state
is unchanged. Passing the report directly as a sizing receipt is also rejected
in both LIVE and OFFLINE_REPLAY modes.

## Reproduced clock-boundary case

The pinned GPT① Oct 9 comparator checks the minute bracketing `observedAt` but
does not require `venueTime` to be inside that minute. With `observedAt=60010`,
`venueTime=59950`, minute points `[60000,120000]`, and an event at `59980`, that
comparator reports no event inside its bracket even though an event occurred
between the two clocks.

This does not invalidate the pinned real Oct 9 result: both real clocks are
inside the same minute. The independent GPT② audit requires that condition and
rejects both event-bearing and event-free clock crossings. Peer source files
are not modified by this review.

## DD reason contract and integration handoff

The runtime implementation remains GPT② `35c1aea1`; no production source is
changed by this audit commit. The added test file preserves this contract:

| Invalid evidence | Common DD gate | H48 sizing boundary |
| --- | --- | --- |
| FET index or tiny negative maximum DD | `RUNNER_DD_STATE_INVALID` | `RUNNER_LEDGER_STATE_INVALID:FET` |
| HYPE index | `RUNNER_DD_STATE_INVALID` | `RUNNER_DD_STATE_INVALID` |
| Missing or extra Runner index rows | `RUNNER_DD_STATE_INVALID` | `RUNNER_LEDGER_STATE_INVALID:PORTFOLIO` |

The full seven-Runner validation, DD threshold and mathematical definitions are
unchanged. Valid synthetic evidence still reaches a non-authorizing candidate,
so unconditional rejection would fail the positive regression.

GPT⑤ legacy baseline `65cc9ea7531acb042e105031a597bffadcd9c140` used a blanket
PORTFOLIO reason. Latest integration `119c8e0dbd55ac98dedbe1ef849f948969cf7872`
now contains both GPT② runtime blobs exactly and retains the two Native fixtures
with the reconciled expected reasons:

- `negative other runner maximum DD`: exact `RUNNER_LEDGER_STATE_INVALID:FET`.
- `malformed HYPE index`: exact `RUNNER_DD_STATE_INVALID`.

GPT③'s existing exact FET regex from `843cadee7d0fb43bc8dad9b4f1d1e71e91e6bd3a`
is compatible. The integrated suite also adds an extra-Runner-row PORTFOLIO case.
The exact integration CI [47664894859](https://github.com/dunamishajime-bit/-ai-dex-manager/actions/runs/47664894859)
completed successfully in both jobs. The four files in this new audit are not
included in that existing CI result.

Independently, a temporary copy of the legacy GPT⑤ test blob
`cb538068e1a22f72fbde77b2ef89e3263737e6d3`, with these three expected-reason changes,
was tested against GPT②'s runtime and removed afterward. This local compatibility
run and the exact latest upstream CI are separate validation results.

## Validation and reproduction

- Private input audit: PASS; synthetic audit fixtures: 21/21.
- Existing GPT②/DD/Native regressions: 59; new boundary tests: 5.
- GPT⑤ Native compatibility copy: 40. Together the Node run reports 104/104,
  with no failures or skips. The 40 include 38 cases repeated from the original
  Native suite; 104 must not be described as 104 distinct scenarios.
- Repository TypeScript check and the explicit new-script type check are run
  with the existing dependency installation whose lockfile matches this worktree.
  Temporary dependency links, test copies and typecheck configuration are removed.

The default repository TypeScript configuration excludes `scripts`; the explicit
new-script check is necessary to cover the added test's types.

Without private inputs or historical Git objects:

```bash
python scripts/research/gpt02-h48-archived-anchor-dd-boundary-20261206.py --fixture-only
node --import tsx --test scripts/research/gpt02-h48-dd-reason-compatibility-20261206.test.ts
```

To reproduce the private audit, supply the existing private evidence root and
the saved position archive explicitly. The script requires the exact hashes
recorded in the JSON report and the fixed Git objects for the Oct 9 source and
GPT① aggregate reviews. It performs no network capture or runtime operation.

```text
python scripts/research/gpt02-h48-archived-anchor-dd-boundary-20261206.py --root "PRIVATE_EVIDENCE_ROOT" --position-archive "SAVED_POSITION_ARCHIVE"
```

The integration CI should add the Python fixture-only command and the new
TypeScript test path, then verify its own exact merged SHA. Existing green CI
on GPT⑤'s previous SHA does not establish that result.
