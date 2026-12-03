# DECISIONS.md — AgentCAD 关键技术决策

- **CAD-D01 建模内核唯一选型为 CadQuery 2.8 (`cadquery-ocp` OpenCASCADE 7.9)**：本机 Python 3.12 (`win_amd64`) 具备官方预编译二进制 Wheel，支持精确 B-Rep 布尔运算、边选择倒角/圆角及标准 ISO 10303-21 STEP 与 STL 导出，导出的 STEP 可直接被本机已安装的 SOLIDWORKS / eDrawings 打开；不混用 `build123d` 或 `FreeCAD` 以避免重复依赖。— **已确认**
- **CAD-D02 第一阶段标杆零件选定为“参数化凸缘（法兰）联轴器（Flange Coupling）”**：契合机械工程与农机传动轴系常见零件场景，兼具回转体阶梯（法兰盘+轮毂）、中心配合轴孔（可选平键槽）、极坐标均布孔系、根部过渡圆角与多位置引导倒角，能完整检验自然语言增量修改、孔系防干涉验证与 B-Rep 拓扑计数。— **已确认**
- **CAD-D03 严格区分螺纹公称直径、攻丝底孔直径与装配间隙通孔直径**：依据 GB/T 5277（中等装配系列 H13）与 GB/T 196，内置 M4–M20 标准紧固件孔系表。当用户描述“M8 螺栓安装孔”时，默认采用中等间隙通孔（`9.0 mm`），同时在结构化配置中显式记录 `nominal_thread_diameter_mm=8.0`、`tap_drill_diameter_mm=6.8`、`clearance_diameter_mm=9.0`，严禁混用。— **已确认**
- **CAD-D04 复用 `hunter.core` 异构调度底座，采用“在线低成本模型 + 确定性规则双保险”**：当前家庭端实验室隧道 `18280` 未开启，在线模式通过 `hunter` 的 `GeminiAPIAdapter`（`gemini_flash`，受 `$0.50/天` `BudgetedGenAI` 硬限额保护）执行自然语言参数提取，复杂排障升级至 `codex_exec`（订阅零增量成本）或手动队列；同时提供零 Token 确定性中文工程语义解析器作为离线回退与交叉校验。— **已确认**
- **CAD-D05 受限子进程沙箱执行 CAD 脚本**：所有生成或修改后的 CadQuery Python 脚本均先经 AST 语法树安全审计（拦截 `os/subprocess/socket/shutil/open` 等危险调用，仅放行 `cadquery/math/json/pathlib` 受控注入），再在独立子进程中带超时（默认 `45s`）与工作目录隔离运行，绝不在主进程裸 `exec` 外部输入。— **已确认**
- **CAD-D06 独立子目录 Git 仓库管理**：由于上层 `d:\hunter` 未初始化 Git 且包含 `secrets/` 与竞赛运行库，在 `d:\hunter\agentcad` 初始化独立 Git 仓库，既真实记录 P1–P8 每个里程碑的 Vibe Coding Commit 历史，又确保对外投递发布时仓库干净、零敏感信息泄露。— **已确认**
