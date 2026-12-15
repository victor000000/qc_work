# C0 margin diagnostics 0.9.3

The observer records named dollar amounts and position-group reserves around a planned margin event. QuantConnect accepted the final format on LEAN 2.5.0.0.18276. The two minute observations used six extra statistics and preserved all 40 control statistics. The November 2026 C0 replay completed with zero native margin orders. [Design review and acceptance findings](../../research/design_20261120_v093/DESIGN.md)

From the workspace root, build a new bundle and review a downloaded run with these commands. Supply the exact settlement module used by the chosen base.

```bash
.venv/bin/python -m strategies.sstrangle.poc.v093.build_probe \
  --base /path/to/frozen/main.py \
  --extra /path/to/frozen/official_settlement_values.py \
  --plan strategies/sstrangle/poc/v093/c0_plan.json \
  --out /path/to/new/bundle
.venv/bin/python -m strategies.sstrangle.poc.v093.receipt \
  --run /path/to/archived/run \
  --plan strategies/sstrangle/poc/v093/c0_plan.json
```

The builder retains the 0.9.2 static callback validation, embeds the plan and hashes every project file. Its generated entry and return paths preserve the native strategy's order handling. Source assembly writes local files. [Builder](build_probe.py)

The reader expects `backtest.json`, `raw_order_pages_manifest.json` and the referenced files under `raw_order_pages/`. It validates the terminal order count, project and backtest IDs, page hashes, unique order/event identities and exact checkpoint fields. A checkpoint's observation marker carries the callback name and algorithm time. The C0 plan uses New York time. Two accounting residuals show how closely the reported values reconcile to the cent. [Reader](receipt.py)

Market-data receipts are mandatory. The reader marks a missing margin callback as unobserved when the complete native tape has no corresponding event in its window. A corresponding native event with a missing receipt fails verification. A single-request receipt includes the signed quantity and symbol. Multiple requests retain their count. A fill receipt must identify a native margin-call order and its nonzero fill. Order ID, symbol, quantity and price must match exactly; the times must agree to within one second, because the two sources can record different precision. Positive cloud validation of the liquidation callbacks still requires a native intervention.

Each market-data observation uses three readable statistics. Each margin request or fill adds a fourth statistic. The supplied four-checkpoint plan uses at most 14 custom statistics. Each value is bounded to 200 characters. The earlier field-per-statistic 0.9.3 candidate can also be read from its archive. The frozen 0.9.2 release has its own strict checksum rules. [Capture plan](c0_plan.json)

## Forced margin-call check

[callback_fixture.py](callback_fixture.py) is a one-day account that tests the two liquidation callbacks. It is not a strategy and its result has no performance meaning. It sells one SPXW put at 13:30 on November 15, 2022, then withdraws cash at 13:40 until equity is half the used margin. LEAN's own scan must then request and fill the buyback. Build it with [callback_plan.json](callback_plan.json), which allows ten minutes for the scan. No `--extra` file is needed. A passing review reports all four checkpoints as `observed`. It has not yet been run on QuantConnect.
