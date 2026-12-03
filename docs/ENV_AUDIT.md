# P0 环境与异构 Agent Harness 只读审计报告

_审计时间：2026-12-03 | 审计执行者：Antigravity (L4)_

本报告基于对本机工作区 `d:\hunter` 及运行环境的真实只读检查生成，严格区分**已实现能力**、**当前离线资源**与**本次需新增的最小兼容模块**。

---

## 1. 已有 Agent Harness 底座审计（`d:\hunter`）

| 审计维度 | 现状核查结果（真实状态） | 复用策略 |
|---|---|---|
| 核心架构 (`hunter/core/`) | **已实现并通过 38/38 单测**。包含统一任务模型 `Task` (`models.py`)、乐观锁状态机与租约管理 `TaskStateMachine` (`state.py`)、预算账本与熔断器 `BudgetLedger` (`budget.py`)、内容哈希缓存 `AnalysisCache` (`cache.py`)、确定性验收注册表 `ValidatorRegistry` (`validator.py`)、通用异构调度器 `Dispatcher` (`dispatcher.py`)。 | **100% 原生复用**，不重复造轮子；严格遵守 `hunter/core/` 不反向导入业务模块（`intel/` 或 `agentcad/`）的红线。 |
| 状态存储 (`data/home.db`) | SQLite WAL 模式，包含 `tasks`、`task_attempts`、`leases`、`workers`、`artifacts`、`llm_calls`、`budget_state`、`analysis_cache` 表。 | 复用同一套 Schema；测试与演示支持独立 SQLite 文件（如 `artifacts/agentcad_tasks.db`）或直接挂载 `d:\hunter\data\home.db`。 |
| 任务队列与跨 Agent CLI | `hunter task create/list/claim/heartbeat/submit/validate/release/recover` 及 `ManualAdapter`（导出 `work/<task_id>/TASK.md`）均已可用。 | 高能力 Agent（`codex_exec` / `antigravity_manual`）直接通过现有队列与 `TASK.md` 最小上下文协议领取复杂几何/排障任务。 |
| Worker 适配器 (`hunter/adapters/`) | 已实现 `OpenAICompatAdapter`、`GeminiAPIAdapter`（强制走 `BudgetedGenAI` `$0.50/天` 硬限额）、`CodexExecAdapter`（官方 `codex.exe` CLI 只读沙箱）、`DshHeadlessAdapter`、`ManualAdapter`。 | 直接复用 `GeminiAPIAdapter`、`CodexExecAdapter`、`OpenAICompatAdapter` 与 `ManualAdapter`。 |
| 路由配置 (`ROUTING.yaml` / `cli.py`) | **当前仅注册了 `intel.*` 竞赛情报任务类型**；`hunter/cli.py` 中 `_build_dispatcher` 仅加载了 `hunter.intel` 的提示词与 Schema 校验器。 | 在 `MODEL_REGISTRY.yaml` / `ROUTING.yaml` 增补 `cad.*` 任务类型，并在 `agentcad/agents/harness_bridge.py` 构建面向 CAD 任务的 `Dispatcher` 装配器（最小兼容适配器）。 |

---

## 2. 本地与远程模型算力审计

1. **实验室本地集群（`lab_qwen3_8b` L1 / `lab_qwen3_32b` L2）**：
   - 注册于 `http://127.0.0.1:18280/v1`。
   - **实测状态**：当前家庭端 `18280` SSH 隧道端口未开启（`PORT_18280_OPEN: False`）。遵循全局安全红线（未经授权不主动连接或改动实验室主机），不触碰实验室隧道，保留 `OpenAICompatAdapter` 自动探测能力（隧道开启时零成本优先路由，未开启时自动回退）。
2. **低成本在线模型（`gemini_flash` — `gemini-3.5-flash-lite`）**：
   - **实测状态**：环境变量 API Key 已就绪（未回显明文），`gemini_budget_guard.py` 状态正常（当日已用 `$0.00 / $0.50 USD`，未熔断）。单次 CAD 参数提取仅消耗约 `500~1200` Tokens（折合人民币 `< ¥0.01`），适合作为当前家庭端在线低成本 Agent 执行自然语言参数提取与迭代代码生成。
3. **高能力订阅模型（`codex_exec` L3 & `gemini_pro` L3 & `antigravity_manual` L3/L4）**：
   - **实测状态**：本机已安装 `OpenAI.Codex_26.1120.6357.0`（`codex.exe`），走 ChatGPT 订阅额度（增量 API 费用 `¥0.00`）；`gemini_pro` 亦处于可用状态。
4. **未启用渠道**：
   - `deepseek_flash_api` / `deepseek_reasoner_api` / `dsh_headless` 在 `MODEL_REGISTRY.yaml` 中因单价留 `null` 处于 `enabled: false`，严格按规范不予调用。

---

## 3. Python、Git 与 CAD 软件环境审计

- **Python 环境**：`d:\hunter\.venv` 为 `Python 3.12.10 (AMD64)`，已有 `pydantic 2.14.4`、`PyYAML 6.0.4`、`google-genai 3.6.1`、`openai 3.60.0`、`pytest 9.2.0`。
- **开源参数化 CAD 内核**：PyPI `cp312-win_amd64` 预编译二进制包完备，选定 **CadQuery 2.8.0 (`cadquery-ocp 7.9.3` OpenCASCADE B-Rep 内核)** 作为唯一参数化几何建模引擎，辅以 `Pint`（量纲单位转换）与 `trimesh`（STL 水密性与网格核验）。不重复引入 `build123d` 或 `FreeCAD`。
- **前端展示框架**：选定 **Streamlit** 作为唯一轻量 Web 交互框架，内嵌离线可用的 WebGL STL 三维工程视口组件（支持鼠标旋转/缩放/线框切换/尺寸标注检视），不混用 Gradio 等重复框架。
- **本机商业 CAD 软件**：检测到已安装 **SOLIDWORKS**（含 `eDrawings`，位于 `D:\Program Files\SOLIDWORKS Corp`）及 **AutoCAD 2024**（位于 `C:\Program Files\Autodesk\AutoCAD 2024`）。本项目导出的标准 ISO 10303-21 `.step` 与 `.stl` 文件可直接被上述商业软件无缝打开验证，但**系统运行零依赖商业 CAD 软件**。
- **Git 版本控制**：本机已装 `git.exe`；上层 `d:\hunter` 未初始化 Git。为确保真实保留 Vibe Coding 逐步提交证据且严格隔离上层 `secrets/` 与竞赛数据库，在独立子目录 `d:\hunter\agentcad` 初始化独立 Git 仓库。
