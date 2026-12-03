# AgentCAD -- 基于异构 Agent Harness 的自然语言参数化机械设计系统

> **作者：orange** | **内核：CadQuery 2.8 (OpenCASCADE 7.9 B-Rep)** | **协议：MIT License**  
> **真实 B-Rep 几何引擎驱动 | 异构多 Agent 队列协同 | 10 项底层几何验收门禁 | 完整 Vibe Coding 审计链路**

AgentCAD 是一个面向机械零件参数化设计与自然语言增量迭代（Vibe Coding）的工程软件系统。用户无需手工编写全部建模脚本，即可通过自然语言完成 **需求解析 -> 结构化工程参数合成 -> CadQuery 建模代码生成与修改 -> 受限沙箱 OpenCASCADE 几何构建 -> 10 项拓扑与孔位自动验证 -> 零 CDN WebGL 三维交互检视与版本回滚 -> 标准 STEP/STL 导出** 的完整闭环。

![AgentCAD 三轮自然语言迭代真实 OpenCASCADE B-Rep 模型对比](artifacts/deliverables/model_evolution_v1_v2_v3.png)

> **工程边界声明**：本系统生成的三维数模定位为**参数化机械设计演示件**。在投入实际机械加工或生产装配前，必须由工程师完成额定扭矩载荷计算、材料力学强度校核、轴孔公差配合（如 H7/k6）选定及动平衡验证。

---

## 1. 真实运行界面与 Vibe Coding 演化展示

### 1.1 离线 WebGL 三维工程视口与参数增量对比 (Parameter Diff)
内置零外部 CDN 依赖的原生 WebGL 二进制 STL 渲染视口，支持左键旋转、滚轮缩放、右键平移、等轴测/俯视/正视一键切换与网格边线检视；右侧实时展示本轮修改前后参数差异与完整国标孔系参数表：

![WebGL 三维视口与参数对比](artifacts/deliverables/screenshots/ui_01_3d_viewport_and_params.png)

### 1.2 AI 在线生成/修改的 CadQuery 建模源码与 Unified Diff
完整保留每一轮迭代生成的 Python 建模脚本（`model_script.py`）及版本间补丁（`code_diff.patch`），可逐行审计特征增删过程：

![Vibe Coding 代码演化与补丁](artifacts/deliverables/screenshots/ui_02_vibe_code_and_diff.png)

### 1.3 异构 Agent 任务队列与真实 Token / 成本账本
接入自研异构多 Agent 协作底座的 SQLite 状态机，实时记录每次调用的输入/输出 Token、耗时与精确成本（三轮完整在线迭代总消耗仅 `¥0.1549 CNY` / `$0.0212 USD`）：

![异构 Agent 任务队列与成本账本](artifacts/deliverables/screenshots/ui_03_agent_queue_and_telemetry.png)

---

## 2. 系统架构与异构 Agent 分工 (L0-L4)

本项目优先复用自研**异构多 Agent 协作底座（Heterogeneous Multi-Agent Harness）**（包含 SQLite WAL 乐观锁状态机、租约管理、`BudgetLedger` 预算熔断器、`ValidatorRegistry` 确定性验收注册表），同时内置**独立克隆兼容垫片（Standalone Adapter）**，确保外部评审单独 `git clone` 本仓库也能零配置直接运行全部测试与三维界面。

```mermaid
flowchart LR
    NL["用户自然语言需求 / 修改指令"] --> BRIDGE["AgentCAD Harness Bridge<br/>(异构任务状态机 / 独立兼容垫片)"]
    BRIDGE -->|L1/L2 cad.vibe_turn| LOW["低成本 Agent<br/>lab_qwen3_8b / gemini_flash<br/>(+ 确定性工程语义引擎)"]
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
| **L1/L2** | 低成本模型层 (+ 离线工程语义规则引擎) | 自然语言工程意图识别、增量参数补丁提取（严格保留未提及参数）、参数化 CadQuery 建模代码生成与演化 | 极低成本（双重预算熔断守卫） |
| **L3** | 高能力推理层 / 手动任务包 (`TASK.md`) | 通过任务队列自助领取参数几何冲突消解、复杂倒角/布尔失败根因诊断与代码级修复任务 | 仅异常升级时按需触发 |
| **L4** | 首席架构与验收层 | 整体系统架构设计、机械工程标准制定、模块解耦集成与端到端质量验收 | 架构与验收层 |

---

## 3. 机械工程严谨性设计（凸缘法兰联轴器）

1. **统一参数配置驱动**：轴径 `bore_diameter_mm`、法兰外径 `flange_outer_diameter_mm`、法兰盘厚 `flange_thickness_mm`、轮毂外径 `hub_outer_diameter_mm`、轮毂伸出长度 `hub_length_mm`、螺栓孔数 `bolt_hole_count`、分布圆直径 `bolt_circle_diameter_mm`、多位置引导倒角、根部过渡圆角 `neck_fillet_mm` 及可选 **GB/T 1095 平键槽** 均由统一参数配置驱动，建模脚本内零散落硬编码常数。
2. **严格区分螺纹公称直径、攻丝底孔与装配间隙通孔**：
   - 内置 **GB/T 5277 (ISO 273)** 与 **GB/T 196** 标准紧固件孔系表（M4-M20）。
   - 例如选用 `M8` 螺栓连接时，明确区分：**公称螺纹外径 `8.0 mm`**、**粗牙攻丝底孔 `6.8 mm`**、**H13 中等装配间隙通孔 `9.0 mm`**。若在间隙通孔模式下混入 `8.0 mm` 或 `6.8 mm`，Schema 校验器立即报错拦截。
3. **十项确定性自动验收门禁 (`G01` - `G10`)**：
   - 通过 `OCP.BRepAdaptor` 直接读取导出 STEP 模型的底层圆柱曲面（`GeomAbs_Cylinder`），实测核对**实际钻削圆孔数量、孔径、分布圆半径（PCD/2）与等角间距**；
   - 将 OpenCASCADE 精确积分体积与解析几何理论切削体积（偏差 `< 0.05%`）及 Trimesh 水密网格体积做三重交叉验证。

---

## 4. 快速开始（独立克隆开箱即用）

### 4.1 安装依赖与运行测试

```bash
git clone <仓库地址> AgentCAD
cd AgentCAD

python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"

# 运行自动化测试套件（涵盖单位换算、孔径防混用、AST 沙箱拦截、三轮 B-Rep 建模与回滚）
pytest -q
```

### 4.2 启动三维可视化工程界面

```powershell
# Windows 一键启动 (默认监听 http://127.0.0.1:8505，已预载三轮完整实测模型 v001-v003)
.\start_agentcad.ps1

# 或跨平台命令行启动
agentcad ui --port 8505
```

### 4.3 CLI 自然语言迭代与一键回滚

```bash
# 第一轮：初始自然语言设计 (单独克隆环境可加 --deterministic 零配置离线运行)
agentcad vibe --session demo_part --deterministic --prompt "设计一个轴径20mm、法兰外径80mm、4个均布螺栓安装孔的法兰联轴器。"

# 第二轮：增量修改（自动保留未提及的法兰盘厚与轮毂长度）
agentcad vibe --session demo_part --deterministic --prompt "将轴径增加至25mm，法兰外径增加至100mm，螺栓孔数量增加至6个。"

# 第三轮：相对尺寸调整与多边缘倒角 + 平键槽特征追加
agentcad vibe --session demo_part --deterministic --prompt "增加轮毂长度8mm，并为法兰外缘、轮毂端面及轴孔口添加1.2mm倒角，同时启用平键槽。"

# 零 Token 历史版本回滚
agentcad rollback --session demo_part --to v001
```

---

## 5. 仓库核心成果索引

- **标准 CAD 模型与验证报告**：[`artifacts/deliverables/`](artifacts/deliverables/)
  - 初始模型：[`initial_v001_flange_coupling.step`](artifacts/deliverables/initial_v001_flange_coupling.step) / [`.stl`](artifacts/deliverables/initial_v001_flange_coupling.stl)
  - 迭代后模型：[`final_v003_flange_coupling.step`](artifacts/deliverables/final_v003_flange_coupling.step) / [`.stl`](artifacts/deliverables/final_v003_flange_coupling.stl)（可直接导入 SOLIDWORKS / AutoCAD / FreeCAD）
  - 建模源码与参数：[`final_v003_model_script.py`](artifacts/deliverables/final_v003_model_script.py)、[`final_v003_params.json`](artifacts/deliverables/final_v003_params.json)
  - 十项几何验收报告：[`final_v003_validation_report.md`](artifacts/deliverables/final_v003_validation_report.md)
- **三轮完整 Vibe Coding 历史记录**：[`artifacts/sessions/showcase_flange_coupling/`](artifacts/sessions/showcase_flange_coupling/)（含每轮 `code_diff.patch`、`param_diff.json`、`agent_turn.json`）
- **架构、决策与展示文档**：[`ARCHITECTURE.md`](ARCHITECTURE.md)、[`DECISIONS.md`](DECISIONS.md)、[`docs/PORTFOLIO_SHOWCASE.md`](docs/PORTFOLIO_SHOWCASE.md)、[`docs/VIDEO_SCRIPT_90S.md`](docs/VIDEO_SCRIPT_90S.md)
