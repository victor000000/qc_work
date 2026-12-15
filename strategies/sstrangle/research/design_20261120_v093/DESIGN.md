# C0 margin diagnostics 0.9.3

## Review of 0.9.2

The archived C0 account on LEAN 2.5.0.0.18226 stopped at its 1,014th order, a margin liquidation. The frozen 0.9.2 replay on build 2.5.0.0.18276 completed with 1,409 orders and zero margin-call orders. Both minute snapshots were readable. Their required SHA256 statistics were absent. The engine log explicitly reports that it ignored an encoded digest because runtime statistics must be human readable. Computing a digest after export cannot establish that the producer published the same bytes.

The 0.9.2 plan required a margin-call receipt even when a replay finished without a liquidation. The observer also passed an empty list to its snapshot routine during the margin callback. A time-only order callback could select the submission or the fill of the same order. The 0.9.2 verifier correctly rejects the November 20 export.

The first 1,009 orders and events agree with the historical account. At 13:30 New York time on November 15, 2022, the old run rejected orders 1010–1013 for insufficient buying power. Its error reported a $2,000 maintenance-margin delta and −$3,831.66 free margin. The new run filled the same four selected contracts. The decision predates the historical 13:41 liquidation. The two engine build IDs establish a version difference. The specific engine code, margin grouping, or input responsible remains unresolved.

## Release design

Publish an account summary, a group-reserve summary and a final observation marker in the strategy's clock. A margin callback adds one readable request or fill summary. Each checkpoint records phase, time, equity, cash, used and remaining margin, group count, total group reserve, and largest reserve. The margin callback adds the native request count and, for a single request, the symbol and signed quantity. Multiple requests retain their count. A fill checkpoint selects a nonzero fill on an order tagged `Margin Call` and records its native order ID, symbol, signed quantity, fill price and UTC timestamp. Each callback observes at entry. The native handler owns its return value and exceptions.

Capture the first matching observation once. Publish a readable state before writing fields and mark it complete last. A retry uses the same captured values. The independent reader requires the phase-specific fields, complete state, finite values, configured time window and expected phase. It reports accounting residuals separately. Completeness and reconciliation are the integrity checks available on the exported statistics. SHA256 identifies downloaded files and frozen source locally.

Market-data checkpoints are required. The independently archived, fully counted order tape determines whether to expect a margin request or fill receipt in its window. A missing conditional callback with zero corresponding native events is reported as unobserved. Missing evidence for an actual intervention, a partial receipt in any phase, or an incomplete order archive fails review. An observed request is useful even if it never fills. A valid fill receipt must match the native tape.

## Acceptance and scope

Use the exact archived C0 baseline, settlement input, funding and order guard. Compare an uninstrumented control, 0.9.2 and 0.9.3 on the same dedicated project. Verify source readbacks, engine builds, complete orders and events, net fill cash, sampled equity and terminal outcomes. Compare the archive through its last common order and identify the first divergence. Exercise liquidation, single and multiple requests, submission followed by fill, partial publication and retry in local fixtures.

Positive cloud evidence for the liquidation callback requires a native liquidation. A clean replay establishes the observed account path on its recorded engine build. It cannot recover unrecorded native state from 2022's simulated margin scan on the archived engine build. Strategy performance selection and trading changes lie outside this diagnostic release.

## Cloud review and final change

The first 0.9.3 implementation used an individual statistic for each field. It verified both minute receipts but displaced two control fields when QuantConnect reached its limit of 50 custom statistics. The final format uses three short, labelled summaries per market-data checkpoint and four per liquidation checkpoint. The supplied plan can therefore consume at most 14 keys. Local hashes cover the project files and downloaded order pages. The cloud format uses human-readable text throughout.

All four November 20 executions had 1,409 identical orders and 848 identical equity samples. The final 0.9.3 run retained every one of the control's 40 reported statistics, added six named statistics and produced zero ignored-statistic warnings. Its two minute receipts reconcile against the independent native tape. Neither conditional callback was observed. The supported workspace/options suite passed 476 tests, including 13 new diagnostic tests. The four cloud execution IDs, money values and limitations are preserved in the private campaign report. [Implementation and reproduction](../../poc/v093/README.md)
