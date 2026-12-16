# ContractBI

[English](README.md)

**一个围绕「显式指标合同、确定性 SQL 编译与工作区级权限控制」构建的本地多图可治理 BI 看板工作台。**

大多数自然语言 BI 演示直接让大模型生成原始 SQL——很容易把不可加的存量读数跨日误求和、把缺失记录静默填成 `0`，或绕过行列权限返回越权数据。**ContractBI** 将语义治理与需求理解彻底解耦：

1. **显式指标合同**：每个指标在发布前都必须明确定义聚合口径（流量 `sum`、存量期末 `period_end` 或计数 `count`）、单位、时间粒度与缺测策略，经人工确认后才进入可用目录。
2. **大模型不写生产 SQL**：结构化表单、离线预设与可选的 HTTPS 大模型都只能产出受约束的逻辑需求 `RequestProposal` IR；后端确定性编译器据此生成参数化 DuckDB SQL，经 `sqlglot` AST 白名单二次校验后，在隔离的只读子进程中执行。
3. **真实服务端 RBAC（默认拒绝 `default=deny`）**：按角色限制可见指标、列与数据行，执行前与提交结果前双重校验。切换角色时整张多图综合看板立即清屏重构，无权指标原地呈现锁定态，零越权数据残留。
4. **诚实的缺测与覆盖完整度**：原始数据缺失绝不静默补 `0`——折线图显式断线（`connectNulls: false`）、热力矩阵将缺测格置于独立图层排在色标之外，存量期末查询显式报告「实报 / 应报」站点覆盖率（`5 / 6`）。
5. **可放大的 7 卡 ECharts 6.1 综合看板与脱敏溯源**：打开即见 12 列 7 卡能源治理综合看板，支持折叠侧栏、全宽画布/全屏模式、三档排版密度，以及原生 `<dialog>` 单卡无损放大灯箱（自由切换柱图/水平排行/受语义门控的占比环图/带 `dataZoom` 的面积折线/二维热力矩阵/多站对比折线/精确数据表、一键导出 SVG/PNG、不可变版本与 `409` 乐观锁、隐藏物理 SQL 的 `redacted: true` 来源抽屉）。

![ContractBI 多图综合看板演示](docs/assets/zh-CN/demo-walkthrough.gif)

---

## 3 分钟快速开始（无需 API Key）

### 方式一：Docker Compose（推荐，开箱即用）

```sh
git clone https://github.com/lsgggggg/contractbi.git
cd contractbi
docker compose up --build
```

容器启动后，在本机浏览器打开 `http://127.0.0.1:18080`。结束时运行 `docker compose down`（已保存看板保留在命名卷 `contractbi_demo_energy_v1_data` 中）。

### 方式二：本地 Python（`uv` 或 `pip`）

支持 Python **3.12 / 3.13**；源码构建另需 Node.js **24** 与 pnpm **12.8.1**（直接安装 GitHub Releases 预构建 Wheel 则无需 Node.js）。

```sh
# 安装 Release 预构建 Wheel（无需 Node.js）：
python3 -m pip install ./contractbi-0.2.0-py3-none-any.whl
contractbi demo

# 或从源码构建并启动：
uv sync --locked
pnpm --dir web install --frozen-lockfile
uv run python scripts/build_wheel.py
uv run contractbi demo
```

`contractbi demo` 启动后，在本机浏览器打开 `http://127.0.0.1:18080`，60 秒体验完整多图治理看板：
1. **浏览 7 卡综合看板**（默认**全量演示者** `demo_editor`）→ 顶排 3 张 KPI 指标卡（全月已报用电 `107,707.42 kWh`、站点-日期总记录数 `180` 条、存量期末覆盖 `5 / 6` 站）+ 4 张 ECharts 6.1 矢量图表（6 站用电柱图、带 `dataZoom` 缩放条与 **9 月 15 日显式断线**的 30 天面积折线、一眼标出 `East-D · 09-15` 缺测格的 180 格**站点×日期热力矩阵**、以及月末期末电表读数水平排行）。
2. **两级放大检视与图型切换** → 折叠左侧查询栏并开启**宽画布 / 全屏**；点击任意卡片的**放大**打开原生 `<dialog>` 焦点灯箱，切换可用图型（流量用电可切**已报构成环图**，而不可加的**月末存量读数**会自动禁用环图），展开内嵌**来源与指标合同**（`redacted: true`），或一键导出 **SVG / PNG**。
3. **切换至受限分析师（`demo_analyst`）** → 页面立即清屏并按服务端权限重构：授权卡片同步收窄为 **`North-A` 与 `North-B` 两站（`27,588.20 kWh`）** 及 2 站热力矩阵，3 张涉及无权指标（`m_rows`、`m_meter_end`）的卡片显式转为**受限指标锁定卡**，不发起越权查询。
4. **编排与版本追溯** → 在左侧运行任意预设或结构化查询并点击**追加到看板**、切换 6/12 列宽，或进入**单图详情**修改样式并查看不可变版本历史（`409` 防覆盖，零重复查库）。

前台演示按 `Ctrl+C` 停止；后台启动的演示可执行：

```sh
contractbi stop --data-dir ~/.local/share/contractbi/demo-energy-showcase-v1
```

---

## 界面实拍

### 7 卡宽画布治理综合看板（全量演示者 · 6 座站点）
![7 卡宽画布能源治理综合看板](docs/assets/zh-CN/board-mega-full.png)

| 单卡无损放大灯箱（站点 × 日期热力矩阵） | 受语义门控的占比环图与脱敏溯源 |
| --- | --- |
| ![热力矩阵放大灯箱](docs/assets/zh-CN/board-mega-focus-heatmap.png) | ![占比环图与指标合同溯源](docs/assets/zh-CN/board-mega-focus-donut.png) |

### 实时服务端 RBAC 看板裁剪（受限分析师 · 北区 2 站 + 3 张锁定卡）
![受限分析师看板裁剪与锁定卡](docs/assets/zh-CN/board-mega-restricted-analyst.png)

---

## 系统架构

![ContractBI 系统架构图](docs/assets/zh-CN/architecture.svg)

| 分层 | 核心职责 | 关键工程机制 |
| --- | --- | --- |
| **契约层** | 领域模型、HTTP 与前端类型的唯一事实源 | Pydantic v2 模型 → JSON Schema 2020-12 + OpenAPI + 严格 TypeScript 类型 |
| **数据接入层** | 受控本地 CSV/DuckDB 注册、扫描与确认 | 文件 SHA-256 校验、全表扫描证据、显式人工确认门后发布目录 |
| **权限与会话** | 工作区隔离与默认拒绝（`default=deny`） | HttpOnly/SameSite Cookie、CSRF、精确回环 Origin 校验、执行前与提交前双校验 |
| **编译与执行** | 安全确定性分析查询 | `sqlglot` AST 白名单复核、参数化 DuckDB 只读子进程（超时/行数/内存受限） |
| **多图可治理工作台** | 宽屏编辑部大看板与无损放大检视 | React 19 + TypeScript + ECharts 6.1（SVG：柱/条/环/面积/折线/热力/多站对比）、原始十进制真值、`<dialog>` 灯箱与 SVG/PNG 导出、乐观锁 `409` |

---

## 进阶使用指南

- **接入真实大模型（HTTPS OpenAI 兼容端点）**：见 [config/README.md](config/README.md) 与 [config/live.example.json](config/live.example.json)。通过 `contractbi init-config --mode live ...` 生成配置，并用环境变量 `OPENBI_MODEL_KEY_PRIMARY` 提供密钥（不落盘进配置文件）。*出站边界说明：Live 模式仅将提问文本与当前角色获准的逻辑指标/维度名发往所配模型，原始数据行、物理表名与 SQL 全部留在本地。*
- **导入自己的 CSV 数据**：见 [samples/IMPORT_CSV.md](samples/IMPORT_CSV.md)（附完整可运行的 CLI 端到端示例，基于 [samples/parcel-demo](samples/parcel-demo/README.zh-CN.md) 验证）。
- **可复现展示样例数据**：见 [samples/energy-showcase/README.md](samples/energy-showcase/README.md)。随仓提供的全部样例均为 100% 合成数据，按 Apache-2.0 开源。

---

## 当前能力边界与路线图

ContractBI 坚持先守住可验证边界，再扩展能力面：

- **当前已实现并实测通过（`v0.2.0`）**：
  - 单指标 **`sum`**（流量求和）、**`count`**（记录计数）与 **`period_end`**（存量期末读数），支持最多两维分组；
  - 本地 CSV 与 DuckDB 只读分析源、SQLite 事务状态存储；
  - 零密钥离线多图综合演示看板、结构化查询表单、可选 HTTPS OpenAI 兼容 Live 模式（支持澄清追问）；
  - 基于 ECharts 6.1（SVG）的 7 卡可放大综合看板：KPI 卡、柱图、水平排行、受语义门控的占比环图、带 `dataZoom` 面积/折线图、独立缺测层二维热力矩阵、多站趋势对比、精确小数表、SVG/PNG 导出、不可变看板版本与工作区 RBAC。
- **后续路线图（当前尚未接入执行引擎）**：
  - 复合与派生算子（`ratio_of_sums`、`weighted_mean`、`distinct_count` 目前仅存在于类型定义中）；
  - 服务端持久化多查询综合看板快照与远端只读数据源（PostgreSQL / MySQL）；
  - 自动化语义合同推断插件。

---

## 本地开发与测试

```sh
uv sync --locked
pnpm --dir web install --frozen-lockfile
pnpm --dir web exec playwright install chromium --only-shell

# 后端单元、契约、安全与真实 Chromium 端到端测试
uv run pytest

# OpenAPI 注册与跨运行时契约兼容性检验
uv run python tools/contracts/check_openapi.py
uv run python tools/contracts/check.py --compatibility

# 前端类型检查、Vitest（含真实 Chromium SVG/PNG 导出）与生产构建
pnpm --dir web run typecheck
pnpm --dir web exec tsc --noEmit -p tsconfig.tools.json
pnpm --dir web test
pnpm --dir web build

# 构建并独立校验包含 Web 界面的 Wheel
uv run python scripts/build_wheel.py
```

---

## 许可与安全

- 源码采用 [Apache License 2.0](LICENSE) 开源；附 [NOTICE](NOTICE) 与随包生成的 [第三方依赖许可清单](THIRD_PARTY_LICENSES.md)。
- 安全架构与漏洞披露流程见 [SECURITY.md](SECURITY.md)。
- 贡献指南与版本变更见 [CONTRIBUTING.md](CONTRIBUTING.md) 与 [CHANGELOG.md](CHANGELOG.md)。
