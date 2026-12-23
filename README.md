# QuantConnect research workspace

A shared Rust executor schedules QuantConnect backtests from independent Python strategy projects. Each strategy has its own DuckDB queue and results. Cloud projects are mutable execution workspaces; the executor reconciles source files before creating each backtest and retains its immutable remote identity for collection/recovery.

The executor is **1.2.0**, the custom-axis feature engine is **0.9.0**, and the C0 margin diagnostics are **0.9.3**. The November 20 replay verified two account snapshots and matched the uninstrumented control across all 1,409 orders. [Diagnostic design and acceptance](strategies/sstrangle/research/design_20261120_v093/DESIGN.md)

## Start here

- [Documentation guide](docs/README.md): navigation and document status.
- [Environment](docs/ENVIRONMENT.md): native Linux/WSL installation and dependency bootstrap.
- [Architecture](docs/ARCHITECTURE.md), [configuration](docs/CONFIGURATION.md), [CLI](USAGE.md).
- [Operations and recovery](docs/OPERATIONS.md): ownership, remote identities and failure handling.
- [Research handbook](docs/PROJECT_HANDBOOK.md): input/output contracts and versioned experiments.
- [Development and CI](docs/CI_CD.md), [documentation audit](docs/DOCUMENTATION_AUDIT.md).

## Install and verify locally

Use Linux or Ubuntu under WSL with the checkout on the Linux filesystem. Install Git, Rustup, a C toolchain and uv. Setup selects Python 3.12 and Rust 1.95.0. Allow registry and GitHub release downloads for the initial build, including the pinned DuckDB library.

```bash
git clone https://github.com/victor000000/qc_work.git
cd qc_work
export CARGO_BUILD_JOBS=1
bash scripts/setup.sh
./target/release/qc-backtest-server --version
./target/release/qc-backtest-server queue --help
bash scripts/check.sh
```

Expect the executor version and Git revision, then the queue options. Help exits before inserting work. Setup installs the locked Python dependencies and editable packages in `.venv` and builds the release binary. Checks use synthetic fixtures, mock HTTP and temporary databases. Leave credentials unset and the two cloud tests ignored.

For a quick documentation check after setup, run `.venv/bin/python scripts/check_docs.py`. See [CI and troubleshooting](docs/CI_CD.md) for the full suite and cache recovery.

### Before using a real queue

Choose a dedicated runtime directory with `--data-dir` or `QC_DATA_DIR` (the flag wins, default `data`). Read [configuration](docs/CONFIGURATION.md) before creating a schema or assigning projects. A running server can submit queued work immediately. The [CLI reference](USAGE.md) lists each command's effects.

## Workspace map

| Path | Ownership |
|---|---|
| `crates/qc-server/` | Generic executor, API client, CLI, queue schema and Rust regressions |
| `qc_storage/` | Python access-lock/transaction adapter for shared DuckDB files |
| `strategies/s001/`, `s002/`, `sml01/` | Independent fundamental, cross-sectional and ML projects |
| `strategies/sstrangle/` | Options research, versioned designs, replay and diagnostics |
| `strategies/ss45dte/` | Separate longer-expiry options research |
| `scripts/` | Setup/checks, exports, migration and explicit operational tools |
| `data/` | Private runtime queues, pool configuration and logs; excluded from Git |

The adjacent provider project owns acquisition, coverage, provenance and publication of market data. This repository consumes pinned deliveries; it does not inherit authorization to replay protected provider requests. The screener's risk/execution interface is separately owned. Historical/nested research projects are not automatically covered by this workspace's CI.

## Execution is an operational action

Read [configuration](docs/CONFIGURATION.md) and [operations](docs/OPERATIONS.md) before configuring a runtime. Use dedicated QC pool projects: their files are reconciled and can be removed. Starting `serve` performs recovery and can cancel an identified in-flight backtest before requeueing it. An API polling error does not establish remote termination.

Commands below describe a deliberately configured runtime; they are not setup smoke tests:

```bash
./target/release/qc-backtest-server --data-dir ./data serve
./target/release/qc-backtest-server --data-dir ./data status
```

Credentials come from environment variables or a private JSON file, never strategy databases. See [credentials](docs/CREDENTIALS.md). Runtime databases, provider data and account archives must remain private.

## Evidence and limitations

Published source includes public synthetic regressions and a reduced calendar reference. Private market data, historical cloud receipts, generated plots and result archives are omitted; links in dated reports may refer to operational-only evidence. See [publication boundaries](PUBLICATION.md).

The November 7 diagnostic candidate passed local supported suites (749 Python and 75 Rust tests; two credentialed cloud tests ignored). The native-cache correction was subsequently published as `8c29672d76968b1bd18c31fb3bc3dc33d75d3c2e`; [its seven-job hosted run](https://github.com/victor000000/qc_work/actions/runs/42367520420) passed. Those checks establish the tested source/CI scope, not cloud research parity, strict provider readiness, live trading safety or investment performance. The C0 margin trigger, historical IV cause, full sidecar/feature parity and economic acceptance remain open.

[Current work](docs/CURRENT_WORK.md) and [next steps](docs/TODO.md) preserve dated research results with their limits. [Changelog](CHANGELOG.md) preserves earlier implementation history.
