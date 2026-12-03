# P0 环境与异构多 Agent 协作底座只读审计报告

_审计时间：2026-12-03 | 审计执行者：L4 架构层_

本报告基于对本机已有异构多 Agent 工程底座及运行环境的真实只读检查生成，严格区分**已实现能力**、**当前离线资源**与**本次新增的最小兼容模块**。

---

## 1. 已有异构 Agent Harness 底座审计

| 审计维度 | 现状核查结果（真实状态） | 复用策略 |
|---|---|---|
| 核心调度内核 (`core/`) | **已实现并通过 38/38 单测**。包含统一任务模型 `Task`、乐观锁状态机与租约管理 `TaskStateMachine`、预算账本与熔断器 `BudgetLedger`、内容哈希缓存 `AnalysisCache`、确定性验收注册表 `ValidatorRegistry`、通用异构调度器 `Dispatcher`。 | **100% 原生复用**，不重复造轮子；严格遵守通用调度内核不反向导入具体业务模块的解耦规范。 |
| 状态存储 (SQLite WAL) | 包含 `tasks`、`task_attempts`、`leases`、`workers`、`artifacts`、`llm_calls`、`budget_state`、`analysis_cache` 表。 | 复用同一套 Schema；同时内置独立克隆轻量垫片 `_StandaloneTaskStore`，支持脱离上层环境独立运行。 |
| 任务队列与跨 Agent 协议 | 任务创建/领取/续租/回填/确定性校验 CLI 协议及 `ManualAdapter`（导出 `work/<task_id>/TASK.md`）均已就绪。 | 高能力 Agent（`codex_exec` / 手动审查流）直接通过现有队列与 `TASK.md` 最小上下文协议领取复杂几何/排障任务。 |
| Worker 适配器 (`adapters/`) | 已实现 `OpenAICompatAdapter`、`GeminiAPIAdapter`（强制走 `BudgetedGenAI` `$0.50/天` 硬限额）、`CodexExecAdapter`（官方 `codex.exe` CLI 只读沙箱）、`DshHeadlessAdapter`、`ManualAdapter`。 | 直接复用上述适配器处理 L1/L2/L3 任务。 |
| 路由扩展 | 原路由配置未包含机械 CAD 专用任务类型。 | 新增注册 `cad.vibe_turn`、`cad.diagnose_repair` 及 L0 `cad.validate/export/rollback`，并在 `agentcad/agents/harness_bridge.py` 构建面向 CAD 任务的调度桥接器。 |

---

## 2. 本地与远程模型算力审计

1. **本地多卡推理算力池（`lab_qwen3_8b` L1 / `lab_qwen3_32b` L2）**：
   - 注册于本地转发端口 `http://127.0.0.1:18280/v1`。
   - **实测状态**：当前家庭端 `18280` 隧道端口未开启（`PORT_18280_OPEN: False`）。保留自动探测能力（隧道开启时零成本优先路由，未开启时自动回退在线低成本模型）。
2. **低成本在线模型（`gemini_flash` -- `gemini-3.5-flash-lite`）**：
   - **实测状态**：API 凭据就绪，`BudgetedGenAI` 状态正常（每日硬上限 `$0.50 USD`）。单次 CAD 参数提取与脚本生成仅耗数千 Tokens（折合人民币约 `0.05` 元），适合作为在线低成本 Agent 执行自然语言参数提取与迭代代码生成。
3. **高能力订阅模型（`codex_exec` L3 & `gemini_pro` L3）**：
   - **实测状态**：本机已安装官方 `Codex` CLI，走订阅额度（增量 API 费用 `¥0.00`），按需承担 L3 复杂约束诊断任务。

---

## 3. Python、Git 与 CAD 软件环境审计

- **Python 环境**：`Python 3.12.10 (AMD64)`，具备 `pydantic 2.14`、`PyYAML`、`google-genai`、`openai`、`pytest 9.2`。
- **开源参数化 CAD 内核**：PyPI `cp312-win_amd64` 预编译二进制包完备，选定 **CadQuery 2.8.0 (`cadquery-ocp 7.9.3` OpenCASCADE B-Rep 内核)** 作为唯一参数化几何建模引擎，辅以 `Pint`（量纲单位转换）与 `trimesh`（STL 水密性与网格核验），不重复引入 `build123d` 或 `FreeCAD`。
- **前端展示框架**：选定 **Streamlit** 作为唯一轻量 Web 交互框架，内嵌零 CDN 原生 WebGL STL 三维工程视口组件，不混用 Gradio 等重复框架。
- **本机商业 CAD 互操作**：检测到本机已安装 **SOLIDWORKS**（含 `eDrawings`）及 **AutoCAD 2024**。本项目导出的标准 ISO 10303-21 `.step` 与 `.stl` 文件可直接被商业 CAD 无缝打开检视，且**系统运行本身零依赖商业 CAD 软件**。
