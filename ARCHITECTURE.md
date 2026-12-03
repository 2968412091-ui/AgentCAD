# ARCHITECTURE.md — AgentCAD 系统架构

## 1. 总体数据流与异构分级协同

```mermaid
flowchart TD
    U["用户自然语言需求 / 迭代修改指令"] --> BRIDGE["AgentCAD Orchestrator<br/>(复用 hunter.core 队列 + 预算账本)"]
    BRIDGE -->|cad.extract_params L1/L2| W_LOW["低成本 Agent<br/>lab_qwen3_8b / gemini_flash<br/>(+ 离线确定性正则兜底)"]
    W_LOW --> PATCH["结构化工程参数 & 增量 Patch<br/>FlangeCouplingParams (Pydantic + Pint)"]
    PATCH --> L0_PRE["L0 前置工程约束验证器<br/>壁厚 / PCD 干涉 / 螺纹孔与间隙孔区分 / 倒角边界"]
    L0_PRE -->|参数冲突超限| ESC["升级 L3 任务队列 (cad.diagnose_repair)<br/>codex_exec / gemini_pro / manual"]
    L0_PRE -->|通过| CODEGEN["参数驱动 CadQuery 代码生成器<br/>(统一 JSON 参数注入，关键尺寸零硬编码)"]
    CODEGEN --> SANDBOX["L0 受限子进程 CAD 沙箱<br/>(AST 白名单 + 超时保护 + OpenCASCADE 执行)"]
    SANDBOX -->|建模异常/布尔失败| ESC
    ESC -->|修复参数或建模脚本| SANDBOX
    SANDBOX -->|生成 STEP + STL| L0_GEO["L0 几何与拓扑验收引擎<br/>B-Rep 有效性 / 单一连通实体 / 包围盒 / 体积核对 / 圆柱孔位计数"]
    L0_GEO --> VER["版本仓库 & 差异引擎<br/>保存 v1, v2, v3... 支持对比与一键回滚"]
    VER --> UI["Streamlit 工程交互工作台<br/>三维 WebGL 视口 + 代码与 Diff + 验证报告 + Token 账本 + STEP/STL 导出"]
```

## 2. 目录结构

```text
d:\hunter\agentcad\
├── agentcad/
│   ├── __init__.py
│   ├── cli.py                  # 命令行入口：建模、自然语言迭代、验证、队列调度、界面启动
│   ├── core/
│   │   ├── schema.py           # 统一参数模型 FlangeCouplingParams、螺栓孔标准表、版本快照与 Diff
│   │   ├── units.py            # 基于 Pint 的长度/角度量纲归一化工具
│   │   └── session.py          # 多轮设计会话管理、真实 Vibe Coding 历史记录与版本回滚
│   ├── cad_engine/
│   │   ├── templates.py        # 统一参数驱动的 CadQuery 建模代码生成器（支持动态特征开关）
│   │   ├── sandbox.py          # AST 安全检查 + 独立子进程超时沙箱执行器 + STEP/STL 导出
│   │   └── inspector.py        # OpenCASCADE B-Rep 拓扑、包围盒、体积、实际圆柱孔位提取
│   ├── validators/
│   │   └── cad_validator.py    # L0 10 项全量自动验证器 + 人工工程审核项标记
│   ├── agents/
│   │   ├── prompts.py          # L1 参数提取 / L2 代码迭代 / L3 几何排障最小上下文 Prompt
│   │   ├── nl_parser.py        # LLM 结构化提取 + 确定性工程语义规则引擎（支持零成本/离线回退）
│   │   └── harness_bridge.py   # 对接 hunter.core (Database, TaskStateMachine, BudgetLedger, Dispatcher)
│   └── frontend/
│       ├── app.py              # Streamlit 工程设计界面
│       └── viewer3d.py         # 内嵌 Three.js / WebGL 二进制 STL 三维交互视口组件
├── skills/
│   └── parametric-cad/SKILL.md # 参数化机械零件建模与公差孔系规范技能包
├── examples/                   # 标准示例参数配置与三轮自然语言迭代演示脚本
├── tests/                      # L0 参数、CAD 建模、几何验收、NL 迭代、Hunter 队列集成全套单测
├── artifacts/                  # 真实生成的 STEP、STL、JSON、Python 建模代码、验证报告、截图
└── docs/                       # 环境审计报告、投递展示文案、60-120s 演示视频脚本
```

## 3. 与 Hunter 基础设施的边界契约
- `hunter/core/` 保持 100% 业务无关。
- `agentcad/agents/harness_bridge.py` 直接导入 `hunter.core.{db, config, models, state, budget, cache, validator, dispatcher}` 与 `hunter.adapters.{gemini_api, codex_exec, openai_compat, manual}`，将每一次自然语言参数提取（`cad.extract_params`）、Vibe Coding 代码生成/修改（`cad.codegen`）及复杂几何诊断修复（`cad.diagnose_repair`）作为标准 `Task` 写入 SQLite 状态机，自动记录真实 Token 与 CNY/USD 成本。
