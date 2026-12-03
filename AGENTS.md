# AGENTS.md — AgentCAD 协作规范

## 1. 安全与真实性红线
- **严禁伪造建模结果**：所有三维模型、STEP/STL 文件、体积/包围盒/孔位指标必须由真实 OpenCASCADE (`CadQuery`) 内核计算生成，禁止用图像生成模型或硬编码假数据伪造。
- **严禁混用孔径概念**：螺栓孔必须明确区分 **螺纹公称直径（Nominal Thread Diameter）**、**攻丝底孔直径（Tap Drill Diameter）** 与 **装配间隙通孔直径（Clearance Hole Diameter，GB/T 5277 / ISO 273）**。
- **工程边界声明**：所有生成模型定位为**参数化机械设计演示件**；未经材料力学强度校核、扭矩载荷计算、公差配合设计及疲劳验证前，必须在报告与界面显式标记“需人工工程校核，不可直接用于实际生产”。
- **受限代码执行**：CAD 建模代码只能在受控子进程沙箱（超时限制、受限工作目录、AST 危险模块静态拦截）中运行；严禁将外部自然语言直接 `eval/exec`，严禁访问实验室资源（`maize`）、密钥明文或其他无关目录。
- **预算红线**：传统确定性代码（L0）能完成的绝不调用大模型；所有 Gemini 调用强制经过 `gemini_budget_guard.py`（`$0.50 USD/天`）与 Hunter `BudgetLedger` 双重守卫。

## 2. 分级职责（L0–L4）
- **L0（确定性程序，`0 Token`）**：单位换算（`Pint`）、Pydantic 参数范围校验、机械干涉几何不等式检查、受限沙箱执行 CadQuery 代码、OpenCASCADE B-Rep 拓扑与圆柱孔特征检验、Trimesh 水密检验、STEP/STL 导出、版本 Diff 与回滚、回归测试。
- **L1（低成本 Agent：`lab_qwen3_8b` 优先 / `gemini_flash` 在线兜底）**：自然语言需求提取为结构化工程参数补丁（JSON Patch）、简单参数修改意图解析、标准特征代码与注释生成。
- **L2/L3（高能力 Agent：`codex_exec` / `gemini_pro` / `antigravity_manual`）**：通过 Hunter 任务队列领取复杂几何结构合成、多参数冲突消解、布尔/倒角/圆角建模失败根因分析与代码修复任务。
- **L4（Antigravity）**：整体系统架构、工程标准制定、模块集成调度与端到端验收。

## 3. 阅读顺序与状态事实来源
1. 先读 `HANDOFF.md` 与 `DECISIONS.md`；
2. 领取队列任务时只读对应 `work/<task_id>/TASK.md` 最小上下文包，不传递完整历史对话；
3. 任务状态以 SQLite（`hunter.core`）为准，设计版本历史以 `artifacts/sessions/<session_id>/manifest.json` 为准。
