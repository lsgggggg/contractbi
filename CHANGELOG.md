# Changelog

All notable changes to ContractBI are documented in this file.

## [0.1.0] - 2026-12-16

Initial public release of **ContractBI** under the Apache License 2.0.

### Added
- **Explicit Metric Contracts & Controlled Onboarding**: Local CSV/DuckDB registration with SHA-256 verification, physical schema snapshots, full-scan evidence, and an explicit confirmation gate before catalog publishing.
- **Deterministic SQL Compiler & Isolated Execution**: Parameterized DuckDB SQL compilation with `sqlglot` AST allowlist re-verification, read-only query worker subprocesses, and bounded row/memory/timeout limits for single-metric `sum`, `count`, and stock `period_end`.
- **Workspace-Scoped RBAC & Sessions**: `default=deny` policy engine supporting metric, column, and row-level filters; `HttpOnly`/`SameSite=Strict` cookies with CSRF and strict loopback origin checks; dual pre-execution and pre-commit authorization checks.
- **One-Command Interactive Demo (`contractbi demo` & `docker compose up --build`)**: Zero-configuration offline synthetic showcase (`energy-showcase`: 6 stations × 30 days) with live bidirectional switching between **Full Demo** (`demo_editor`) and **Restricted Analyst** (`demo_analyst`), completely isolated from production `contractbi up`.
- **Governed ECharts 6.1 Workbench**: Warm-paper editorial React 19 + TypeScript UI using ECharts 6.1 SVG vector rendering, exact decimal string truth in tooltips and accessible data tables, explicit missing-data gap rendering (`connectNulls: false`), entity coverage completeness badges, immutable dashboard versioning without re-querying (`409` conflict guard), and an authorized **Sources** provenance drawer with redacted physical SQL.
- **Optional HTTPS Live LLM Support**: `contractbi init-config --mode live`, `config/live.example.json`, and verified HTTPS OpenAI-compatible chat completions integration with repair-once, timeout, cancellation, and clarification handling.
- **Packaging, Container & CI**: Self-contained Python wheel (`contractbi` CLI + embedded web UI + schemas + synthetic sample packs), non-root read-only multi-stage `Dockerfile` and `compose.yaml`, automated GitHub Actions CI (`ubuntu-latest`, Python 3.12/3.13, Node 24, wheel & Docker verification), and `THIRD_PARTY_LICENSES.md`.
