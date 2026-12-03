# AgentCAD -- 基于异构 Agent Harness 的自然语言参数化机械设计系统

> **真实 B-Rep 几何内核驱动 | 复用 Hunter 异构多 Agent 调度底座 | 10 项确定性工程验收门禁 | 完整 Vibe Coding 审计链路**

AgentCAD 是一个面向机械零件参数化设计与自然语言迭代（Vibe Coding）的工程软件模块。用户无需手工编写繁琐的三维特征脚本，即可通过自然语言完成**需求解析 -> 统一工程参数合成 -> CadQuery 建模代码生成与增量修改 -> 受限沙箱 OpenCASCADE 几何构建 -> 10 项拓扑与尺寸自动验证 -> WebGL 三维交互检视与版本回滚 -> 标准 STEP/STL 导出**的完整工程闭环。

> **工程边界声明**：本系统生成的三维数模定位为**参数化机械设计演示件**。在投入实际机械加工或生产装配前，必须由工程师完成额定扭矩载荷计算、材料力学强度校核、轴孔公差配合（如 H7/k6）选定及动平衡验证。

---

## 1. 系统架构与异构 Agent 分工 (L0-L4)

本项目没有重复造一套孤立的多 Agent 框架，而是作为专业能力模块原生接入本机已有的 **Hunter 异构 Agent Harness**（直接复用 `hunter.core` 的 SQLite WAL 乐观锁状态机、租约管理、`BudgetLedger` 预算熔断器、`AnalysisCache` 缓存、`ValidatorRegistry` 确定性验收注册表以及 `BudgetedGenAI` 每日 `$0.50 USD` 硬限额守卫）。

```mermaid
flowchart LR
    NL["用户自然语言需求 / 修改指令"] --> BRIDGE["AgentCAD Harness Bridge<br/>(复用 hunter.core 任务状态机)"]
    BRIDGE -->|L1/L2 cad.vibe_turn| LOW["低成本 Agent<br/>lab_qwen3_8b (本地隧道) /<br/>gemini_flash (BudgetedGenAI)"]
    LOW --> PARAMS["统一工程参数模型<br/>FlangeCouplingParams + Pint 单位换算"]
    PARAMS --> PRE["L0 前置机械约束检查<br/>壁厚 / PCD 孔位干涉 / 孔径规格防混用"]
    PRE -->|参数冲突/建模失败| L3["L3 高能力诊断队列 cad.diagnose_repair<br/>codex_exec / gemini_pro / TASK.md"]
    PRE -->|通过| SANDBOX["L0 受限子进程 CAD 沙箱<br/>AST 静态白名单 + CadQuery 2.8 (OpenCASCADE 7.9)"]
    L3 -->|最小侵入参数/代码修复| SANDBOX
    SANDBOX --> VAL["L0 十项几何与拓扑门禁<br/>B-Rep 有效性 / 精确体积 / 圆柱孔轴线检测 / 水密 STL"]
    VAL --> UI["Streamlit 工程工作台<br/>离线 WebGL 3D 视口 + 代码 Diff + 版本回滚 + STEP/STL 导出"]
```

| 层级 | 执行主体 | 核心职责 | Token 消耗 |
|---|---|---|---|
| **L0** | 确定性 Python + OpenCASCADE | `Pint` 单位换算、GB/T 5277 孔系防混用校验、壁厚与 PCD 防干涉不等式、AST 安全沙箱执行、B-Rep 拓扑/包围盒/体积/圆柱孔计数核验、STEP/STL 导出、版本 Diff 与一键回滚 | **0 Token** |
| **L1/L2** | `lab_qwen3_8b` / `gemini_flash` (+ 离线语义规则兜底) | 自然语言工程意图识别、增量参数补丁提取（严格保留未提及参数）、参数化 CadQuery 建模代码生成与演化 | 极低成本（受双重预算熔断守卫） |
| **L3** | `codex_exec` / `gemini_pro` / 手动任务包 (`TASK.md`) | 通过 Hunter 队列自助领取参数几何冲突消解、复杂倒角/布尔失败根因诊断与代码级修复任务 | 仅在异常升级时按需触发 |
| **L4** | Antigravity | 整体系统架构设计、机械工程标准制定、模块解耦集成与端到端质量验收 | 架构与验收层 |

---

## 2. 机械工程严谨性设计（以凸缘法兰联轴器为例）

1. **统一参数源驱动**：轴径 `bore_diameter_mm`、法兰外径 `flange_outer_diameter_mm`、法兰盘厚 `flange_thickness_mm`、轮毂外径 `hub_outer_diameter_mm`、轮毂伸出长度 `hub_length_mm`、螺栓孔数 `bolt_hole_count`、分布圆直径 `bolt_circle_diameter_mm`、外缘/轮毂/轴孔倒角、根部应力缓解圆角 `neck_fillet_mm` 及可选 **GB/T 1095 平键槽**全部由单一 `FlangeCouplingParams` 驱动，建模脚本内零散落硬编码常数。
2. **严格区分螺纹公称直径、攻丝底孔与装配间隙通孔**：
   - 内置 **GB/T 5277 (ISO 273)** 与 **GB/T 196** 标准紧固件孔系表（M4-M20）。
   - 例如选用 `M8` 螺栓连接时，系统明确区分：**公称螺纹外径 `8.0 mm`**、**粗牙攻丝底孔 `6.8 mm`**、**H13 中等装配间隙通孔 `9.0 mm`**。若在间隙通孔模式下误传 `8.0 mm` 或 `6.8 mm`，L0 Schema 校验器将立即抛出孔径混用错误并拦截。
3. **十项确定性自动验收门禁 (`G01` - `G10`)**：
   - 不仅检查文件非空，更通过 `OCP.BRepAdaptor` 直接遍历生成 STEP 模型的底层圆柱面（`GeomAbs_Cylinder`），实测核对**实际钻削圆孔数量、孔径、分布圆半径（PCD/2）与等角分布间距**，并将 B-Rep 积分精确体积与解析几何理论切削公式体积（偏差 `< 0.1%`）及 STL 水密网格体积做三重交叉比对。

---

## 3. 快速开始与常用命令

### 环境准备
在已配置好的虚拟环境（Python 3.12）中运行：

```powershell
# 1. 运行全套单元与集成测试（含 Hunter 底座回归测试）
& "d:\hunter\.venv\Scripts\pytest.exe" -q "d:\hunter\tests" "d:\hunter\agentcad\tests"

# 2. 启动三维交互工程界面 (默认 http://127.0.0.1:8505)
powershell -ExecutionPolicy Bypass -File "d:\hunter\agentcad\start_agentcad.ps1"
```

### CLI 自然语言 Vibe Coding 迭代示例

```powershell
# 第一轮：初始自然语言设计
& "d:\hunter\.venv\Scripts\python.exe" -m agentcad.cli vibe --session my_coupling --prompt "设计一个轴径20mm、法兰外径80mm、4个均布螺栓安装孔的法兰联轴器。"

# 第二轮：自然语言增量修改（自动保留未提及的法兰盘厚与轮毂长度）
& "d:\hunter\.venv\Scripts\python.exe" -m agentcad.cli vibe --session my_coupling --prompt "将轴径增加至25mm，法兰外径增加至100mm，螺栓孔数量增加至6个。"

# 第三轮：相对尺寸调整与多边缘倒角特征追加
& "d:\hunter\.venv\Scripts\python.exe" -m agentcad.cli vibe --session my_coupling --prompt "增加轮毂长度8mm，并为法兰外缘、轮毂端面及轴孔口添加1.2mm倒角，同时启用平键槽。"

# 零 Token 历史版本一键回滚
& "d:\hunter\.venv\Scripts\python.exe" -m agentcad.cli rollback --session my_coupling --to v001

# 查看会话状态、Hunter 任务队列及真实 Token/费用账本
& "d:\hunter\.venv\Scripts\python.exe" -m agentcad.cli status --session my_coupling
```

---

## 4. 核心交付物索引

- **真实 CAD 成果与对比图**：`artifacts/deliverables/`（含初始 `v001` 与迭代后 `v003` 的 `.step`、`.stl`、`params.json`、`model_script.py`、10 项验证报告及三阶段模型演进对比图 `model_evolution_v1_v2_v3.png`）。
- **完整三轮 Vibe Coding 会话记录**：`artifacts/sessions/showcase_flange_coupling/`（含每轮 `code_diff.patch`、`param_diff.json`、`agent_turn.json` 与 `validation_report.md`）。
- **环境审计与架构决策**：`docs/ENV_AUDIT.md`、`ARCHITECTURE.md`、`DECISIONS.md`。
- **岗位投递项目展示帖与演示视频脚本**：`docs/PORTFOLIO_SHOWCASE.md`、`docs/VIDEO_SCRIPT_90S.md`。
