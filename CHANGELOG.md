# Changelog

All notable changes to ContractBI are documented in this file.

## [0.2.0] - 2026-12-16

### Added
- **7-Card Governed Overview Board (`contractbi demo` & `docker compose up --build`)**: Opens directly into a 12-column multi-chart analytical board combining three KPI cards (`107,707.42 kWh` monthly reported total, `180` station-day records, `5 / 6` period-end station coverage), reported usage by station, 30-day energy trend with `dataZoom` and explicit September 15 gap, 180-cell station × date heatmap, and closing meter register horizontal ranking—each backed by real server-side deterministic SQL and RBAC without modifying `openbi/*/v1` wire contracts.
- **Two-Level Zoom & Focus Lightbox**: Collapsible query sidebar, edge-to-edge wide canvas and fullscreen board modes, three real layout densities (`Compact`, `Standard`, `Inspect`), and a native `<dialog>` per-card Focus Lightbox with enlarged ECharts 6.1 SVG rendering, variant switching, collapsible exact-decimal tables, embedded redacted Sources provenance, and CSP-compliant SVG + Canvas-rasterized PNG export.
- **Expanded ECharts 6.1 Chart Gallery**: Added horizontal ranking bars (exact decimal sorting), semantics-gated donut share charts (`sum_confirmed_flow` only; blocked for non-additive stock metrics, negative/missing/truncated results), area line charts with `dataZoom`, station × date heatmaps with an isolated missing-cell layer outside `visualMap`, and multi-station trend comparisons.
- **Interactive Board Authoring & Partitioned Persistence**: Pin new governed query results to the overview board, toggle `6 / 12` column widths, remove cards, or restore the default 7-card layout; local storage saves references and display preferences only (partitioned by origin/workspace/actor) and re-authenticates every card against the backend on reload.
- **Role-Aware Multi-Card RBAC**: Switching to **Restricted Analyst** (`demo_analyst`) clears prior views immediately, crops authorized cards to `North-A` and `North-B` (`27,588.20 kWh`), and renders explicit locked governance cards for unauthorized metrics (`m_rows`, `m_meter_end`) with zero stale data leakage.

### Fixed
- **Release Container Pipeline**: Switched `.github/workflows/release.yml` to explicit `docker buildx build --platform linux/amd64 --provenance=false` with OCI repository/license/version/revision labels and post-push manifest inspection.
- **Scalar Truncated Consistency**: Aligned frontend `NumberRenderer` with backend presentation rules so `truncated` scalars are hidden alongside `incomplete` and `coverage_unknown`.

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
