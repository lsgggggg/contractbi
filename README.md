# ContractBI

[简体中文](README.zh-CN.md)

**A local, governed BI workbench built around explicit metric contracts, deterministic SQL compilation, and workspace-scoped permissions.**

Most natural-language BI prototypes ask an LLM to write raw SQL directly against a database—making it easy to sum non-additive stock metrics across days, silently treat missing readings as zero, or leak unauthorized rows. **ContractBI** separates semantic governance from query generation:

1. **Explicit Metric Contracts**: Every metric declares its aggregation semantics (flow `sum`, stock `period_end`, or `count`), unit, time grain, and null policy before publishing.
2. **Zero LLM-Authored Production SQL**: Forms, offline presets, and optional HTTPS LLMs only emit a constrained logical `RequestProposal` IR. A deterministic compiler builds parameterized DuckDB SQL and re-verifies the AST against an allowlist (`sqlglot`) before executing in an isolated read-only worker.
3. **Real Server-Side RBAC (`default=deny`)**: Policies filter metrics, columns, and rows on the server—checked before execution and re-checked before committing results.
4. **Honest Missing-Data & Coverage Semantics**: Missing readings break trend lines explicitly instead of turning into `0`, and period-end stock queries report `observed / expected` entity coverage.
5. **Immutable Dashboard Versions & Redacted Provenance**: Editing a title or switching bar/line/table creates a new immutable version reusing the pinned query result (zero extra query execution), while the **Sources** drawer exposes contract rules and AST hashes with physical SQL redacted (`redacted: true`).

![ContractBI interactive walkthrough](docs/assets/demo-walkthrough.gif)

---

## Quickstart (3 Minutes, No API Key Required)

### Option 1: Docker Compose (Recommended)

```sh
git clone https://github.com/lsgggggg/contractbi.git
cd contractbi
docker compose up --build
```

Open **http://127.0.0.1:18080**. Stop with `docker compose down` (saved dashboards persist in the Compose named volume `contractbi_demo_energy_v1_data`).

### Option 2: Local Python (`uv` or `pip`)

Requires Python **3.12 or 3.13**, Node.js **24**, and pnpm **12.8.1** (or install a prebuilt wheel from GitHub Releases without Node.js).

```sh
# From a Release wheel (no Node.js needed):
python3 -m pip install ./contractbi-0.1.0-py3-none-any.whl
contractbi demo

# Or from source checkout:
uv sync --locked
pnpm --dir web install --frozen-lockfile
uv run python scripts/build_wheel.py
uv run contractbi demo
```

Open **http://127.0.0.1:18080** and try the 60-second governance tour:
1. Click **Energy use by station** as **Full Demo** (`demo_editor`) → 6 stations, ECharts 6.1 vector bar chart, monthly total **`107,707.42 kWh`**.
2. Click **30-day energy trend** → see the explicit **September 15 gap** (`Incomplete · Missing cells: 1`, never imputed to zero).
3. Click **Closing meter by station**, then open **Sources** → verify the `period_end` stock rule, **`5 / 6`** station coverage notice, validated AST hash, and `Physical SQL is hidden (redacted: true)`.
4. Switch the top-right persona to **Restricted Analyst** (`demo_analyst`) and re-run **Energy use by station** → server-side row filter narrows the result to **`North-A` and `North-B` (`27,588.20 kWh`)**, **Closing meter** locks out, and attempting to edit or open Full Demo's saved dashboard returns `404 / access_denied`.

Stop a foreground demo with `Ctrl+C`, or a detached demo with:

```sh
contractbi stop --data-dir ~/.local/share/contractbi/demo-energy-showcase-v1
```

---

## Architecture

![ContractBI System Architecture](docs/assets/architecture.svg)

| Layer | Responsibility | Key Mechanism |
| --- | --- | --- |
| **Contracts** | Single source of truth for domain, HTTP, and UI types | Pydantic v2 models → JSON Schema 2020-12 + OpenAPI + strict TypeScript |
| **Onboarding** | Controlled local CSV/DuckDB registration & review | SHA-256 resource pinning, full-scan evidence, explicit human confirm gate |
| **Policy & Auth** | Workspace isolation & `default=deny` RBAC | HttpOnly/SameSite cookies, CSRF, loopback Origin validation, pre-exec + pre-commit checks |
| **Compiler & Execution** | Safe deterministic analytics | `sqlglot` AST allowlist re-verification, parameterized DuckDB read-only subprocess with timeout/memory/row caps |
| **Workbench UI** | Editorial analytical interface & versioning | React 19 + TypeScript + ECharts 6.1 (SVG renderer), exact decimal string tooltips/tables, optimistic locking (`409`) |

---

## Visual Highlights

| Full Demo (6 Stations · Editable) | Restricted Analyst (North-A & North-B · Read-Only) |
| --- | --- |
| ![Full Demo 6 stations](docs/assets/workbench-full-demo.png) | ![Restricted Analyst 2 stations](docs/assets/workbench-restricted-analyst.png) |

| Explicit Missing-Data Gap (Sept 15) | Authorized Provenance & Redacted SQL Drawer |
| --- | --- |
| ![30-day trend with Sept 15 gap](docs/assets/workbench-line-gap.png) | ![Sources and contract provenance drawer](docs/assets/workbench-source-drawer.png) |

---

## Guides & Configuration

- **Optional Live LLM Mode (HTTPS OpenAI-Compatible)**: See [config/README.md](config/README.md) and [config/live.example.json](config/live.example.json). Run `contractbi init-config --mode live ...` and export `OPENBI_MODEL_KEY_PRIMARY` without storing keys in config files. *Privacy boundary: Live mode sends only your question text and authorized logical metric/dimension names; raw data rows, physical table names, and SQL stay local.*
- **Import Your Own CSV**: See [samples/IMPORT_CSV.md](samples/IMPORT_CSV.md) for the complete end-to-end CLI workflow (tested against [samples/parcel-demo](samples/parcel-demo/README.md)).
- **Reproducible Showcase Dataset**: See [samples/energy-showcase/README.md](samples/energy-showcase/README.md). All shipped sample packs are 100% synthetic data under Apache-2.0.

---

## Current Scope & Roadmap

ContractBI prioritizes verifiable guarantees over a broad but unchecked feature surface:

- **Supported today (`v0.1.0`)**:
  - Single-metric **`sum`** (flow), **`count`** (records), and **`period_end`** (closing balance for stock metrics);
  - Local CSV & DuckDB read-only analytical sources, SQLite transactional state;
  - Offline showcase mode, structured query form, and HTTPS OpenAI-compatible Live LLM mode (with clarification support);
  - Bar, line, table, and KPI number views via ECharts 6.1 (SVG), immutable dashboard versions, and workspace RBAC.
- **Planned (not yet in the execution surface)**:
  - Composite / derived metric operators (`ratio_of_sums`, `weighted_mean`, `distinct_count` exist in schema definitions only);
  - Multi-metric queries and remote read-only connectors (PostgreSQL / MySQL);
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

# Frontend typecheck, Vitest, and production bundle
pnpm --dir web run typecheck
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
