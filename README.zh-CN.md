# ContractBI

[English](README.md)

**一个围绕「显式指标合同、确定性 SQL 编译与工作区级权限控制」构建的本地可治理 BI 工作台。**

大多数自然语言 BI 演示直接让大模型生成原始 SQL——很容易把不可加的存量读数跨日误求和、把缺失记录静默填成 `0`，或绕过行列权限返回越权数据。**ContractBI** 将语义治理与需求理解彻底解耦：

1. **显式指标合同**：每个指标在发布前都必须明确定义聚合口径（流量 `sum`、存量期末 `period_end` 或计数 `count`）、单位、时间粒度与缺测策略，经人工确认后才进入可用目录。
2. **大模型不写生产 SQL**：结构化表单、离线预设与可选的 HTTPS 大模型都只能产出受约束的逻辑需求 `RequestProposal` IR；后端确定性编译器据此生成参数化 DuckDB SQL，经 `sqlglot` AST 白名单二次校验后，在隔离的只读子进程中执行。
3. **真实服务端 RBAC（默认拒绝 `default=deny`）**：按角色限制可见指标、列与数据行，在执行前与提交结果前双重校验权限（执行中途撤权也会拦截）。
4. **诚实的缺测与覆盖完整度**：原始数据缺失绝不静默补 `0`，折线图显式断线并标注缺测数；存量期末查询显式报告「实报 / 应报」站点覆盖率。
5. **不可变看板版本与脱敏溯源**：改标题或切换柱图/折线/表格会生成新的不可变版本，复用原查询结果（零重复查库），乐观锁 `409` 防覆盖；**来源**抽屉按授权展示指标合同与 AST 哈希，同时隐藏物理表 SQL（`redacted: true`）。

![ContractBI 核心流程演示](docs/assets/demo-walkthrough.gif)

---

## 3 分钟快速开始（无需 API Key）

### 方式一：Docker Compose（推荐，开箱即用）

```sh
git clone https://github.com/lsgggggg/contractbi.git
cd contractbi
docker compose up --build
```

打开浏览器访问 **http://127.0.0.1:18080**。结束时运行 `docker compose down`（已保存看板保留在命名卷 `contractbi_demo_energy_v1_data` 中）。

### 方式二：本地 Python（`uv` 或 `pip`）

支持 Python **3.12 / 3.13**；源码构建另需 Node.js **24** 与 pnpm **12.8.1**（直接安装 GitHub Releases 预构建 Wheel 则无需 Node.js）。

```sh
# 安装 Release 预构建 Wheel（无需 Node.js）：
python3 -m pip install ./contractbi-0.1.0-py3-none-any.whl
contractbi demo

# 或从源码构建并启动：
uv sync --locked
pnpm --dir web install --frozen-lockfile
uv run python scripts/build_wheel.py
uv run contractbi demo
```

打开 **http://127.0.0.1:18080**，60 秒体验核心治理链路：
1. 以默认的**全量演示者**（`demo_editor`）点击 **各站用电量** → ECharts 6.1 矢量柱图展示 6 座站点，全月合计 **`107,707.42 kWh`**。
2. 点击 **30 天用电趋势** → 清晰看到 **9 月 15 日显式断线缺口**（状态标为不完整、缺测单元格 `1`，绝不补零）。
3. 点击 **月末各站期末电表读数** 并打开右上角 **来源** 抽屉 → 查看 `period_end` 存量口径规则、**`5 / 6`** 站点覆盖告警、白名单 AST 哈希及 `物理 SQL 已脱敏隐藏（redacted: true）`。
4. 在右上角切换为**受限分析师**（`demo_analyst`）再跑同一用电量查询 → 服务端行过滤自动收窄为 **`North-A` 与 `North-B` 两站（`27,588.20 kWh`）**，期末读数指标不可用，且尝试编辑或直接打开全量角色保存的看板均被服务端 `404 / access_denied` 拒绝。

前台演示按 `Ctrl+C` 停止；后台启动的演示可执行：

```sh
contractbi stop --data-dir ~/.local/share/contractbi/demo-energy-showcase-v1
```

---

## 系统架构

![ContractBI 系统架构图](docs/assets/architecture.svg)

| 分层 | 核心职责 | 关键工程机制 |
| --- | --- | --- |
| **契约层** | 领域模型、HTTP 与前端类型的唯一事实源 | Pydantic v2 模型 → JSON Schema 2020-12 + OpenAPI + 严格 TypeScript 类型 |
| **数据接入层** | 受控本地 CSV/DuckDB 注册、扫描与确认 | 文件 SHA-256 校验、全表扫描证据、显式人工确认门后发布目录 |
| **权限与会话** | 工作区隔离与默认拒绝（`default=deny`） | HttpOnly/SameSite Cookie、CSRF、精确回环 Origin 校验、执行前与提交前双校验 |
| **编译与执行** | 安全确定性分析查询 | `sqlglot` AST 白名单复核、参数化 DuckDB 只读子进程（超时/行数/内存受限） |
| **前端工作台** | 编辑部风格分析界面与版本管理 | React 19 + TypeScript + ECharts 6.1（SVG 渲染）、原始十进制字符串真值展示、乐观锁 `409` |

---

## 界面实拍

| 全量演示者（6 座站点 · 可编辑看板） | 受限分析师（仅北区 2 站 · 只读受限） |
| --- | --- |
| ![全量演示者 6 站柱图](docs/assets/workbench-full-demo.png) | ![受限分析师 2 站柱图](docs/assets/workbench-restricted-analyst.png) |

| 缺测显式断线与完整度告警（9 月 15 日） | 授权合同与脱敏溯源抽屉 |
| --- | --- |
| ![30 天折线图与 9 月 15 日缺测断线](docs/assets/workbench-line-gap.png) | ![来源与指标合同溯源抽屉](docs/assets/workbench-source-drawer.png) |

---

## 进阶使用指南

- **接入真实大模型（HTTPS OpenAI 兼容端点）**：见 [config/README.md](config/README.md) 与 [config/live.example.json](config/live.example.json)。通过 `contractbi init-config --mode live ...` 生成配置，并用环境变量 `OPENBI_MODEL_KEY_PRIMARY` 提供密钥（不落盘进配置文件）。*出站边界说明：Live 模式仅将提问文本与当前角色获准的逻辑指标/维度名发往所配模型，原始数据行、物理表名与 SQL 全部留在本地。*
- **导入自己的 CSV 数据**：见 [samples/IMPORT_CSV.md](samples/IMPORT_CSV.md)（附完整可运行的 CLI 端到端示例，基于 [samples/parcel-demo](samples/parcel-demo/README.zh-CN.md) 验证）。
- **可复现展示样例数据**：见 [samples/energy-showcase/README.md](samples/energy-showcase/README.md)。随仓提供的全部样例均为 100% 合成数据，按 Apache-2.0 开源。

---

## 当前能力边界与路线图

ContractBI 坚持先守住可验证边界，再扩展能力面：

- **当前已实现并实测通过（`v0.1.0`）**：
  - 单指标 **`sum`**（流量求和）、**`count`**（记录计数）与 **`period_end`**（存量期末读数）；
  - 本地 CSV 与 DuckDB 只读分析源、SQLite 事务状态存储；
  - 零密钥离线演示模式、结构化查询表单、HTTPS OpenAI 兼容 Live 模式（支持澄清追问）；
  - 基于 ECharts 6.1（SVG）的柱图/折线图、表格与大数卡片、不可变看板版本与工作区 RBAC。
- **后续路线图（当前尚未接入执行引擎）**：
  - 复合与派生算子（`ratio_of_sums`、`weighted_mean`、`distinct_count` 目前仅存在于类型定义中）；
  - 多指标组合查询与远端只读数据源（PostgreSQL / MySQL）；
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

# 前端类型检查、Vitest 与生产构建
pnpm --dir web run typecheck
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
