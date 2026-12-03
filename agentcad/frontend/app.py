"""AgentCAD Streamlit Engineering Workbench."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

from agentcad.agents.harness_bridge import AgentCADHarnessBridge
from agentcad.core.schema import PARAM_LABELS_ZH, FlangeCouplingParams
from agentcad.core.session import DesignSessionManager, DesignVersionRecord
from agentcad.frontend.viewer3d import build_webgl_stl_viewer_html

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
HUNTER_ROOT = PROJECT_ROOT.parent
SESSIONS_ROOT = PROJECT_ROOT / "artifacts" / "sessions"

PRESET_PROMPTS: list[tuple[str, str]] = [
    (
        "1. 初始设计 (d=20, D=80, 4孔)",
        "设计一个轴径20mm、法兰外径80mm、4个均布螺栓安装孔的法兰联轴器。",
    ),
    (
        "2. 尺寸扩容 (d=25, D=100, 6孔)",
        "将轴径增加至25mm，法兰外径增加至100mm，螺栓孔数量增加至6个。",
    ),
    (
        "3. 特征深化 (加长轮毂+边缘倒角)",
        "增加轮毂长度，并为法兰外缘、轮毂端面及轴孔口添加1.2mm倒角。",
    ),
]


def _list_existing_sessions() -> list[str]:
    SESSIONS_ROOT.mkdir(parents=True, exist_ok=True)
    names = sorted(
        p.name for p in SESSIONS_ROOT.iterdir() if p.is_dir() and (p / "manifest.json").exists()
    )
    if "showcase_flange_coupling" not in names:
        names.insert(0, "showcase_flange_coupling")
    return names


def _params_to_dataframe(params: FlangeCouplingParams) -> pd.DataFrame:
    dump = params.model_dump(mode="json")

    def _get(d: dict[str, Any], path: str) -> Any:
        cur: Any = d
        for seg in path.split("."):
            if not isinstance(cur, dict):
                return None
            cur = cur.get(seg)
        return cur

    rows = []
    for key_path, (label_zh, unit) in PARAM_LABELS_ZH.items():
        val = _get(dump, key_path)
        rows.append(
            {
                "参数标识符": key_path,
                "工程名称": label_zh,
                "当前数值": str(val) if val is not None else "-",
                "单位": unit,
            }
        )
    rows.append(
        {
            "参数标识符": "derived.total_length_mm",
            "工程名称": "总轴向高度 (Tf + Lh)",
            "当前数值": str(params.total_length_mm),
            "单位": "mm",
        }
    )
    rows.append(
        {
            "参数标识符": "derived.hub_wall_thickness_mm",
            "工程名称": "轮毂径向壁厚",
            "当前数值": str(params.hub_wall_thickness_mm),
            "单位": "mm",
        }
    )
    return pd.DataFrame(rows)


def main() -> None:
    st.set_page_config(
        page_title="AgentCAD - 参数化机械设计工作台",
        layout="wide",
        initial_sidebar_state="expanded",
    )

    st.markdown(
        """
        <style>
        .block-container { padding-top: 1.2rem; padding-bottom: 1.5rem; }
        .eng-banner {
            background: #1e293b;
            color: #f8fafc;
            padding: 12px 18px;
            border-left: 4px solid #3b82f6;
            border-radius: 4px;
            margin-bottom: 12px;
        }
        .disclaimer-box {
            background: #fffbeb;
            color: #92400e;
            border: 1px solid #f59e0b;
            padding: 8px 12px;
            border-radius: 4px;
            font-size: 0.88rem;
            margin-bottom: 12px;
        }
        </style>
        <div class="eng-banner">
            <h3 style="margin:0;">AgentCAD | 基于异构 Agent Harness 的自然语言参数化机械设计系统</h3>
            <div style="font-size:0.86rem; color:#cbd5e1; margin-top:4px;">
                内核: CadQuery 2.8 (OpenCASCADE 7.9 B-Rep) | 调度底座: Hunter SQLite 状态机 + BudgetedGenAI 守卫 | 零件: 参数化凸缘法兰联轴器
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    with st.sidebar:
        st.subheader("工程会话与调度配置")
        sessions = _list_existing_sessions()
        selected_session = st.selectbox("当前设计会话 (Session)", options=sessions, index=0)
        new_sess_name = st.text_input("或新建会话名称", value="", placeholder="例如: coupling_exp_02")
        active_session_id = new_sess_name.strip() if new_sess_name.strip() else selected_session

        use_online_llm = st.toggle(
            "启用 Hunter 在线异构 Agent (gemini_flash / L3 升级)",
            value=True,
            help="开启后通过 Hunter Dispatcher 调用受 $0.50/天预算守卫保护的在线模型执行参数提取与 Vibe Coding；关闭则使用零 Token 确定性工程语义引擎。",
        )

        bridge = AgentCADHarnessBridge(hunter_root=HUNTER_ROOT)
        mgr = DesignSessionManager(
            session_dir=SESSIONS_ROOT / active_session_id,
            bridge=bridge,
            hunter_root=HUNTER_ROOT,
        )
        telemetry = bridge.get_telemetry_overview()

        st.divider()
        st.subheader("版本历史与一键回滚")
        versions = mgr.manifest.versions
        selected_view_vid: str | None = mgr.manifest.active_version_id
        if versions:
            ver_options = [
                f"{v.version_id} | {v.intent_type} | {'PASS' if v.validation.passed else 'FAIL'}"
                for v in reversed(versions)
            ]
            ver_ids_rev = [v.version_id for v in reversed(versions)]
            chosen_idx = st.selectbox(
                "检视版本快照",
                options=range(len(ver_options)),
                format_func=lambda idx: ver_options[idx],
            )
            selected_view_vid = ver_ids_rev[chosen_idx]

            if len(versions) >= 2:
                rb_target = st.selectbox(
                    "选择回滚目标版本",
                    options=[v.version_id for v in versions[:-1]],
                )
                if st.button("执行零 Token 版本回滚", use_container_width=True):
                    rb_rec = mgr.rollback_to(rb_target)
                    st.success(f"已回滚至 {rb_target}，生成新审计快照 {rb_rec.version_id}")
                    st.rerun()
        else:
            st.info("当前会话尚无模型版本，请在右侧输入自然语言需求生成 v001。")

        st.divider()
        st.subheader("预算与 Token 实时计量")
        usd_guard = telemetry.get("gemini_usd_guard") or {}
        spent_usd = float(usd_guard.get("spent_usd", 0.0))
        if spent_usd == 0.0 and isinstance(usd_guard.get("days"), dict) and usd_guard["days"]:
            latest_day = sorted(usd_guard["days"].keys())[-1]
            spent_usd = float((usd_guard["days"].get(latest_day) or {}).get("spent_usd", 0.0))
        limit_usd = float(usd_guard.get("daily_limit_usd", 0.5))
        c1, c2 = st.columns(2)
        c1.metric("今日 USD 消耗", f"${spent_usd:.4f}", f"上限 ${limit_usd:.2f}")
        c2.metric(
            "累计 Tokens",
            f"{telemetry['total_prompt_tokens'] + telemetry['total_completion_tokens']:,}",
            f"CNY {telemetry['total_cost_cny']:.4f}",
        )

    # Natural Language Vibe Coding Input Bar
    st.subheader("1. 自然语言工程需求输入与 Vibe Coding 迭代")
    preset_cols = st.columns(len(PRESET_PROMPTS))
    if "nl_prompt_box" not in st.session_state:
        st.session_state["nl_prompt_box"] = PRESET_PROMPTS[0][1]

    for idx, (btn_label, sample_txt) in enumerate(PRESET_PROMPTS):
        if preset_cols[idx].button(btn_label, use_container_width=True):
            st.session_state["nl_prompt_box"] = sample_txt

    with st.form("vibe_input_form", clear_on_submit=False):
        prompt_text = st.text_area(
            "输入初始设计要求或增量修改指令（系统将自动保留未被提及的原有工程参数）",
            key="nl_prompt_box",
            height=78,
        )
        submitted = st.form_submit_button(
            "执行需求解析 -> 代码生成 -> B-Rep 实体构建 -> 10 项门禁验收",
            type="primary",
            use_container_width=True,
        )

    if submitted and prompt_text.strip():
        with st.spinner("正在调度 Agent 解析工程意图并在受限沙箱运行 OpenCASCADE 实体建模..."):
            new_ver = mgr.run_iteration(prompt_text.strip(), use_llm=use_online_llm)
        if new_ver.validation.passed:
            st.success(
                f"构建成功: {new_ver.version_id} ({new_ver.code_origin}) | 10/10 自动验证门禁全部通过!"
            )
        else:
            st.error(f"构建警告: {new_ver.version_id} 存在未通过验证项，请查看下方验证报告。")
        st.rerun()

    view_ver: DesignVersionRecord | None = (
        mgr.get_version(selected_view_vid) if selected_view_vid and mgr.manifest.versions else None
    )

    if view_ver is None:
        mgr.close()
        bridge.close()
        return

    st.markdown(
        f'<div class="disclaimer-box"><b>工程边界声明 ({view_ver.version_id})</b>: {view_ver.params.design_disclaimer}</div>',
        unsafe_allow_html=True,
    )

    # Top Row: 3D CAD Viewport + Export & Core Metrics + Parameter Table
    col_3d, col_params = st.columns([1.25, 1.0], gap="medium")

    with col_3d:
        st.subheader(f"2. 真实三维 CAD 模型视口 ({view_ver.version_id})")
        stl_file = mgr.resolve_artifact_path(view_ver.version_id, view_ver.stl_path)
        step_file = mgr.resolve_artifact_path(view_ver.version_id, view_ver.step_path)
        script_file = mgr.resolve_artifact_path(view_ver.version_id, view_ver.script_path)

        if stl_file.exists():
            viewer_html = build_webgl_stl_viewer_html(
                stl_file,
                title=f"{view_ver.params.part_name} ({view_ver.version_id})",
                height_px=455,
            )
            components.html(viewer_html, height=465, scrolling=False)
        else:
            st.warning("STL 网格文件不存在。")

        metrics = view_ver.validation.measured_metrics
        m1, m2, m3, m4 = st.columns(4)
        bbox = metrics.get("bbox_mm") or [0, 0, 0]
        m1.metric("实测外包络 (mm)", f"{bbox[0]:.0f}x{bbox[1]:.0f}x{bbox[2]:.1f}")
        m2.metric("B-Rep 精确体积", f"{metrics.get('volume_mm3', 0):,.0f} mm^3")
        m3.metric("参考理论质量", f"{metrics.get('estimated_mass_g', 0):.1f} g")
        m4.metric("实测均布安装孔", f"{metrics.get('detected_bolt_hole_count', 0)} 个")

        st.markdown("**标准工程文件导出**")
        dl1, dl2, dl3, dl4 = st.columns(4)
        if step_file.exists():
            dl1.download_button(
                "导出 STEP (.step)",
                data=step_file.read_bytes(),
                file_name=step_file.name,
                mime="application/step",
                use_container_width=True,
            )
        if stl_file.exists():
            dl2.download_button(
                "导出 STL (.stl)",
                data=stl_file.read_bytes(),
                file_name=stl_file.name,
                mime="model/stl",
                use_container_width=True,
            )
        dl3.download_button(
            "导出参数 (.json)",
            data=view_ver.params.model_dump_json(indent=2).encode("utf-8"),
            file_name=f"params_{view_ver.version_id}.json",
            mime="application/json",
            use_container_width=True,
        )
        if script_file.exists():
            dl4.download_button(
                "导出脚本 (.py)",
                data=script_file.read_bytes(),
                file_name=f"flange_coupling_{view_ver.version_id}.py",
                mime="text/x-python",
                use_container_width=True,
            )

    with col_params:
        st.subheader("3. 当前结构化工程参数与修改对比")
        st.caption(f"本轮用户指令: {view_ver.user_prompt}")
        st.info(f"意图解析摘要: {view_ver.intent_summary_zh} | 代码来源: `{view_ver.code_origin}`")

        if view_ver.param_diffs:
            st.markdown("**本轮修改前后参数差异 (Parameter Diff)**")
            diff_rows = [
                {
                    "工程参数": d.label_zh,
                    "修改前": str(d.old_value),
                    "修改后": str(d.new_value),
                    "变化量 (Delta)": (
                        f"{d.delta:+.2f} {d.unit}".strip() if d.delta is not None else "状态变更"
                    ),
                }
                for d in view_ver.param_diffs
            ]
            st.dataframe(pd.DataFrame(diff_rows), use_container_width=True, hide_index=True)
        else:
            st.caption("当前为初始基准版本 (v001) 或无参数数值变更。")

        st.markdown("**完整统一参数配置表 (区分公称直径 / 底孔 / GB/T 5277 间隙孔)**")
        st.dataframe(
            _params_to_dataframe(view_ver.params),
            use_container_width=True,
            hide_index=True,
            height=330,
        )

    st.divider()
    tab_val, tab_code, tab_hist, tab_agent = st.tabs(
        [
            "4. 自动几何验收报告 (10 Gates)",
            "5. AI 生成建模代码与版本 Diff",
            "6. 迭代历史记录",
            "7. Hunter Agent 队列与成本账本",
        ]
    )

    with tab_val:
        val_rows = [
            {
                "门禁 ID": c.gate_id,
                "检验项目": c.name_zh,
                "结果": c.status.value,
                "实测值": c.measured,
                "验收标准": c.expected,
                "诊断说明": c.message,
            }
            for c in view_ver.validation.checks
        ]
        st.dataframe(pd.DataFrame(val_rows), use_container_width=True, hide_index=True)
        st.markdown("**需人工机械工程师复核事项**")
        for notice in view_ver.validation.manual_review_items:
            st.warning(f"**[{notice.code}] {notice.category_zh}**: {notice.reason_zh}")

    with tab_code:
        c_left, c_right = st.columns([1.15, 0.85])
        with c_left:
            st.markdown(f"**当前版本可执行 CadQuery 源代码 (`{view_ver.version_id}/model_script.py`)**")
            code_txt = script_file.read_text(encoding="utf-8") if script_file.exists() else ""
            st.code(code_txt, language="python", line_numbers=True)
        with c_right:
            st.markdown("**相对上一版本的代码变更补丁 (`code_diff.patch`)**")
            diff_file = mgr.resolve_artifact_path(view_ver.version_id, view_ver.code_diff_path)
            patch_txt = diff_file.read_text(encoding="utf-8") if diff_file.exists() else ""
            st.code(patch_txt or "# 无差异", language="diff")

    with tab_hist:
        hist_rows = [
            {
                "版本": v.version_id,
                "父版本": v.parent_version_id or "-",
                "时间 (UTC)": v.created_at[:19],
                "意图类型": v.intent_type,
                "代码来源": v.code_origin,
                "验收状态": "PASS" if v.validation.passed else "FAIL",
                "沙箱耗时(ms)": v.sandbox_elapsed_ms,
                "自然语言指令": v.user_prompt,
            }
            for v in mgr.manifest.versions
        ]
        st.dataframe(pd.DataFrame(hist_rows), use_container_width=True, hide_index=True)

    with tab_agent:
        st.markdown("**Hunter SQLite 状态机任务队列记录 (`tasks` 表)**")
        if telemetry["tasks"]:
            st.dataframe(pd.DataFrame(telemetry["tasks"]), use_container_width=True, hide_index=True)
        else:
            st.info("暂无任务记录。")
        st.markdown("**真实模型调用与 Token 计量明细 (`llm_calls` 表)**")
        if telemetry["llm_calls"]:
            st.dataframe(pd.DataFrame(telemetry["llm_calls"]), use_container_width=True, hide_index=True)
        else:
            st.caption("当前仅运行了零 Token 确定性 L0 流程，尚未产生在线模型费用。")

    mgr.close()
    bridge.close()


if __name__ == "__main__":
    main()
