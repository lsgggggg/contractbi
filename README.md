# ContractBI

[简体中文](README.zh-CN.md)

**A local, governed multi-chart BI workbench built around explicit metric contracts, deterministic SQL compilation, and workspace-scoped permissions.**

Most natural-language BI prototypes ask an LLM to write raw SQL directly against a database—making it easy to sum non-additive stock metrics across days, silently treat missing readings as zero, or leak unauthorized rows. **ContractBI** separates semantic governance from query generation:

1. **Explicit Metric Contracts**: Every metric declares its aggregation semantics (flow `sum`, stock `period_end`, or `count`), unit, time grain, and null policy before publishing.
2. **Zero LLM-Authored Production SQL**: Forms, offline presets, and optional HTTPS LLMs only emit a constrained logical `RequestProposal` IR. A deterministic compiler builds parameterized DuckDB SQL and re-verifies the AST against an allowlist (`sqlglot`) before executing in an isolated read-only worker.
3. **Real Server-Side RBAC (`default=deny`)**: Policies filter metrics, columns, and rows on the server—checked before execution and re-checked before committing results. Switching personas live updates the entire multi-card board and locks unauthorized metric cards with zero client data leakage.
4. **Honest Missing-Data & Coverage Semantics**: Missing readings break trend lines explicitly (`connectNulls: false`), appear as an isolated missing-cell layer on heatmaps instead of turning into `0`, and period-end stock queries report `observed / expected` entity coverage (`5 / 6`).
5. **Zoomable Multi-Chart ECharts 6.1 Board & Redacted Provenance**: Opens directly into a 7-card 12-column overview board with collapsible sidebar, edge-to-edge wide canvas / fullscreen mode, three layout densities, and a native `<dialog>` Focus Lightbox for lossless SVG zoom, variant switching (bar, horizontal ranking, semantics-gated donut, area + `dataZoom`, heatmap, multi-station line, exact table), SVG/PNG export, immutable version history (`409`), and redacted SQL provenance (`redacted: true`).

![ContractBI multi-chart interactive walkthrough](docs/assets/demo-walkthrough.gif)

---

## Quickstart (3 Minutes, No API Key Required)

### Option 1: Docker Compose (Recommended)

```sh
git clone https://github.com/lsgggggg/contractbi.git
cd contractbi
docker compose up --build
```

Once the container is running, open `http://127.0.0.1:18080` in your local browser. Stop with `docker compose down` (saved dashboards persist in the Compose named volume `contractbi_demo_energy_v1_data`).

### Option 2: Local Python (`uv` or `pip`)

Requires Python **3.12 or 3.13**, Node.js **24**, and pnpm **12.8.1** (or install a prebuilt wheel from GitHub Releases without Node.js).

```sh
# From a Release wheel (no Node.js needed):
python3 -m pip install ./contractbi-0.2.0-py3-none-any.whl
contractbi demo

# Or from source checkout:
uv sync --locked
pnpm --dir web install --frozen-lockfile
uv run python scripts/build_wheel.py
uv run contractbi demo
```

Once `contractbi demo` is running, open `http://127.0.0.1:18080` in your local browser and try the 60-second multi-chart governance tour:
1. **Explore the 7-card Overview Board** as **Full Demo** (`demo_editor`) → 3 KPI cards (`107,707.42 kWh` monthly reported usage, `180` station-day records, `5 / 6` period-end station coverage) + 4 ECharts 6.1 charts (6-station bar, 30-day area trend with `dataZoom` and explicit **September 15 gap**, 180-cell **station × date heatmap** flagging `East-D · 09-15` outside the color scale, and closing meter horizontal ranking).
2. **Expand the Board & Zoom Any Card** → collapse the sidebar and toggle **Wide canvas / Fullscreen**, or click **Enlarge** on any card to open the native `<dialog>` Focus Lightbox, switch chart variants (try **Reported shares** donut on flow usage, notice non-additive **Closing meter** stock blocks donut automatically), inspect **Sources and metric contract** (`redacted: true`), or download **SVG / PNG**.
3. **Switch to Restricted Analyst (`demo_analyst`)** in the top right → the prior view clears immediately, authorized cards narrow to **`North-A` and `North-B` (`27,588.20 kWh`)** with a 2-station heatmap, and the 3 unauthorized cards (`m_rows`, `m_meter_end`) switch to explicit **Restricted metric** locked cards with zero queries submitted.
4. **Author & Version** → run any preset or structured query and click **Add to board**, toggle `6 / 12` column width, or open **Single View** to edit titles/styles and inspect immutable version history (`409` optimistic lock, zero extra SQL execution).

Stop a foreground demo with `Ctrl+C`, or a detached demo with:

```sh
contractbi stop --data-dir ~/.local/share/contractbi/demo-energy-showcase-v1
```

---

## Visual Highlights

### 7-Card Wide-Canvas Governed Overview Board (Full Demo · 6 Stations)
![7-card wide-canvas overview board](docs/assets/board-mega-full.png)

| Enlarged Focus Lightbox (Station × Date Heatmap) | Semantics-Gated Donut & Embedded Sources |
| --- | --- |
| ![Enlarged heatmap focus dialog](docs/assets/board-mega-focus-heatmap.png) | ![Donut share variant and redacted sources](docs/assets/board-mega-focus-donut.png) |

### Live Server-Side RBAC Crop (Restricted Analyst · North-A & North-B + 3 Locked Cards)
![Restricted analyst cropped board with locked metric cards](docs/assets/board-mega-restricted-analyst.png)

---

## Architecture

![ContractBI System Architecture](docs/assets/architecture.svg)

| Layer | Responsibility | Key Mechanism |
| --- | --- | --- |
| **Contracts** | Single source of truth for domain, HTTP, and UI types | Pydantic v2 models → JSON Schema 2020-12 + OpenAPI + strict TypeScript |
| **Onboarding** | Controlled local CSV/DuckDB registration & review | SHA-256 resource pinning, full-scan evidence, explicit human confirm gate |
| **Policy & Auth** | Workspace isolation & `default=deny` RBAC | HttpOnly/SameSite cookies, CSRF, loopback Origin validation, pre-exec + pre-commit checks |
| **Compiler & Execution** | Safe deterministic analytics | `sqlglot` AST allowlist re-verification, parameterized DuckDB read-only subprocess with timeout/memory/row caps |
| **Governed Multi-Chart UI** | Editorial wide-canvas BI board & lossless zoom | React 19 + TypeScript + ECharts 6.1 (SVG renderer: bar/hbar/donut/area/line/heatmap/multi-line), exact decimal string truth, native `<dialog>` zoom + SVG/PNG export, optimistic locking (`409`) |

---

## Guides & Configuration

- **Optional Live LLM Mode (HTTPS OpenAI-Compatible)**: See [config/README.md](config/README.md) and [config/live.example.json](config/live.example.json). Run `contractbi init-config --mode live ...` and export `OPENBI_MODEL_KEY_PRIMARY` without storing keys in config files. *Privacy boundary: Live mode sends only your question text and authorized logical metric/dimension names; raw data rows, physical table names, and SQL stay local.*
- **Import Your Own CSV**: See [samples/IMPORT_CSV.md](samples/IMPORT_CSV.md) for the complete end-to-end CLI workflow (tested against [samples/parcel-demo](samples/parcel-demo/README.md)).
- **Reproducible Showcase Dataset**: See [samples/energy-showcase/README.md](samples/energy-showcase/README.md). All shipped sample packs are 100% synthetic data under Apache-2.0.

---

## Current Scope & Roadmap

ContractBI prioritizes verifiable guarantees over a broad but unchecked feature surface:

- **Supported today (`v0.2.0`)**:
  - Single-metric **`sum`** (flow), **`count`** (records), and **`period_end`** (closing balance for stock metrics), up to 2 grouping dimensions;
  - Local CSV & DuckDB read-only analytical sources, SQLite transactional state;
  - Zero-key offline showcase multi-chart board, structured query form, and optional HTTPS OpenAI-compatible Live LLM mode (with clarification support);
  - 7-card zoomable overview board powered by ECharts 6.1 (SVG): KPI cards, bar, horizontal ranking, semantics-gated donut, area + `dataZoom`, line, 2D heatmap with isolated NULL layer, multi-station line, exact decimal table, SVG/PNG export, immutable dashboard versions, and workspace RBAC.
- **Planned (not yet in the execution surface)**:
  - Composite / derived metric operators (`ratio_of_sums`, `weighted_mean`, `distinct_count` exist in schema definitions only);
  - Server-persisted multi-query board snapshots and remote read-only connectors (PostgreSQL / MySQL);
  - Automated semantic contract inference adapters.

---

## Development & Testing

```sh
uv sync --locked
pnpm --dir web install --frozen-lockfile
pnpm --dir web exec playwright install chromium --only-shell

# Backend unit, contract, security, and Chromium E2E suites
uv run pytest

# Contract OpenAPI & cross-runtime schema compatibility
uv run python tools/contracts/check_openapi.py
uv run python tools/contracts/check.py --compatibility

# Frontend typecheck, Vitest (including real Chromium SVG/PNG export), and production bundle
pnpm --dir web run typecheck
pnpm --dir web exec tsc --noEmit -p tsconfig.tools.json
pnpm --dir web test
pnpm --dir web build

# Build & independently verify wheel (includes web UI, schemas, and samples)
uv run python scripts/build_wheel.py
```

---

## License & Security

- Licensed under the [Apache License 2.0](LICENSE). See [NOTICE](NOTICE) and [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md) for bundled Python and frontend dependencies.
- For security architecture details and vulnerability reporting, see [SECURITY.md](SECURITY.md).
- For contribution workflow and release notes, see [CONTRIBUTING.md](CONTRIBUTING.md) and [CHANGELOG.md](CHANGELOG.md).
