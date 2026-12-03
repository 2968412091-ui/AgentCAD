"""Deterministic Chinese/English mechanical NL fallback & cross-check parser."""

from __future__ import annotations

import re
from typing import Any

from agentcad.agents.prompts import CADVibeTurnSchema
from agentcad.core.units import to_mm

_UNIT_PAT = r"(?:mm|cm|m|inch|in|毫米|厘米|米|英寸)?"
_NUM_UNIT_GRP = rf"(\d+(?:\.\d+)?\s*{_UNIT_PAT})"


def _extract_mm(pattern: str, text: str, field_name: str) -> float | None:
    m = re.search(pattern, text, flags=re.IGNORECASE)
    if not m:
        return None
    return to_mm(m.group(1), field_name=field_name)


def parse_nl_deterministically(
    user_prompt: str,
    *,
    is_initial: bool = True,
) -> CADVibeTurnSchema:
    """Extract mechanical parameters & relative deltas from natural language without LLM tokens.

    Used in offline/deterministic mode and as a safety cross-check so explicit numeric specs
    in the user's prompt are never lost.
    """
    txt = user_prompt.strip()
    patch: dict[str, Any] = {}
    rel_adj: dict[str, float] = {}
    notes: list[str] = []

    # 1. Bore diameter (轴径 / 轴孔直径 / 内孔直径 / bore)
    bore = _extract_mm(
        rf"(?:轴径|轴孔直径|轴孔|内孔直径|中心孔径|bore(?:\s*diameter)?)\s*(?:增加至|增大至|减小至|改为|设为|调整为|为|是|=|:|：)?\s*{_NUM_UNIT_GRP}",
        txt,
        "bore_diameter_mm",
    )
    if bore is not None:
        patch["bore_diameter_mm"] = bore

    # 2. Flange outer diameter (法兰外径 / 外径)
    flange_od = _extract_mm(
        rf"(?:法兰外径|法兰盘外径|凸缘外径|flange\s*(?:outer\s*)?diameter)\s*(?:增加至|增大至|减小至|改为|设为|调整为|为|是|=|:|：)?\s*{_NUM_UNIT_GRP}",
        txt,
        "flange_outer_diameter_mm",
    )
    if flange_od is not None:
        patch["flange_outer_diameter_mm"] = flange_od

    # 3. Flange thickness (法兰厚度 / 盘厚)
    flange_t_rel = re.search(
        rf"(?:法兰厚度|盘厚)\s*(增加|加厚|增大|减小|减薄)\s*(?!(?:至|到)){_NUM_UNIT_GRP}?",
        txt,
    )
    flange_t_abs = _extract_mm(
        rf"(?:法兰厚度|盘厚|flange\s*thickness)\s*(?:增加至|增大至|减小至|改为|设为|调整为|为|是|=|:|：)\s*{_NUM_UNIT_GRP}",
        txt,
        "flange_thickness_mm",
    )
    if flange_t_abs is not None:
        patch["flange_thickness_mm"] = flange_t_abs
    elif flange_t_rel:
        sign = -1.0 if flange_t_rel.group(1) in ("减小", "减薄") else 1.0
        delta = to_mm(flange_t_rel.group(2), field_name="flange_thickness_mm") if flange_t_rel.group(2) else 3.0
        rel_adj["flange_thickness_mm"] = sign * delta
    else:
        flange_t_plain = _extract_mm(
            rf"(?:法兰厚度|盘厚)\s*{_NUM_UNIT_GRP}", txt, "flange_thickness_mm"
        )
        if flange_t_plain is not None:
            patch["flange_thickness_mm"] = flange_t_plain

    # 4. Hub outer diameter & Hub length (轮毂外径 / 轮毂长度)
    hub_od = _extract_mm(
        rf"(?:轮毂外径|凸台外径|hub\s*(?:outer\s*)?diameter)\s*(?:增加至|增大至|减小至|改为|设为|调整为|为|是|=|:|：)?\s*{_NUM_UNIT_GRP}",
        txt,
        "hub_outer_diameter_mm",
    )
    if hub_od is not None:
        patch["hub_outer_diameter_mm"] = hub_od

    hub_l_abs = _extract_mm(
        rf"(?:轮毂长度|轮毂伸出长度|轮毂高|hub\s*length)\s*(?:增加至|增大至|加长至|减小至|缩短至|改为|设为|调整为|为|是|=|:|：)\s*{_NUM_UNIT_GRP}",
        txt,
        "hub_length_mm",
    )
    if hub_l_abs is not None:
        patch["hub_length_mm"] = hub_l_abs
    else:
        # Relative patterns: "增加轮毂长度", "将轮毂长度增加8mm", "轮毂加长10mm"
        m_hub_rel1 = re.search(
            rf"(?:增加|加长|延长|增大)\s*(?:轮毂长度|轮毂高|轮毂)\s*{_NUM_UNIT_GRP}?",
            txt,
        )
        m_hub_rel2 = re.search(
            rf"(?:轮毂长度|轮毂高|轮毂)\s*(?:增加|加长|延长|增大)(?!(?:至|到))\s*{_NUM_UNIT_GRP}?",
            txt,
        )
        m_hub_dec = re.search(
            rf"(?:缩短|减小)\s*(?:轮毂长度|轮毂)|(?:轮毂长度|轮毂)\s*(?:缩短|减小)(?!(?:至|到))\s*{_NUM_UNIT_GRP}?",
            txt,
        )
        if m_hub_rel1 or m_hub_rel2:
            m_use = m_hub_rel1 or m_hub_rel2
            raw_delta = m_use.group(1) if m_use and m_use.lastindex and m_use.group(1) else None
            rel_adj["hub_length_mm"] = to_mm(raw_delta, field_name="hub_length_mm") if raw_delta else 8.0
            notes.append(f"轮毂伸出长度相对增加 +{rel_adj['hub_length_mm']} mm")
        elif m_hub_dec:
            raw_delta = m_hub_dec.group(1) if m_hub_dec.lastindex and m_hub_dec.group(1) else None
            rel_adj["hub_length_mm"] = -(to_mm(raw_delta, field_name="hub_length_mm") if raw_delta else 5.0)
        else:
            hub_l_plain = _extract_mm(rf"(?:轮毂长度)\s*{_NUM_UNIT_GRP}", txt, "hub_length_mm")
            if hub_l_plain is not None:
                patch["hub_length_mm"] = hub_l_plain

    # 5. Bolt hole count (螺栓孔数量增加至6个 / 4个均布螺栓安装孔 / 6孔)
    m_cnt1 = re.search(
        r"(?:螺栓孔数量|安装孔数量|螺栓孔数|孔数|bolt\s*holes?)\s*(?:增加至|增大至|减少至|改为|设为|调整为|为|是|=|:|：)?\s*(\d+)\s*(?:个)?",
        txt,
        flags=re.IGNORECASE,
    )
    m_cnt2 = re.search(r"(\d+)\s*个?\s*(?:均布)?\s*(?:M\d+\s*)?(?:螺栓|安装|连接)?(?:安装)?(?:通|底|螺)?孔", txt, flags=re.IGNORECASE)
    if m_cnt1:
        patch["bolt_hole_count"] = int(m_cnt1.group(1))
    elif m_cnt2:
        patch["bolt_hole_count"] = int(m_cnt2.group(1))

    # 6. Bolt circle diameter PCD (分布圆直径 / 节圆直径 / PCD)
    pcd = _extract_mm(
        rf"(?:螺栓分布圆直径|分布圆直径|节圆直径|中心圆直径|PCD)\s*(?:增加至|增大至|减小至|改为|设为|调整为|为|是|=|:|：)?\s*{_NUM_UNIT_GRP}",
        txt,
        "bolt_circle_diameter_mm",
    )
    if pcd is not None:
        patch["bolt_circle_diameter_mm"] = pcd

    # 7. Fastener standard vs explicit hole diameter (区分公称螺纹 / 底孔 / 间隙孔!)
    m_metric = re.search(r"\b(M(?:4|5|6|8|10|12|16|20))\b", txt, flags=re.IGNORECASE)
    is_tapped = bool(re.search(r"(?:攻丝|底孔|螺纹底孔|tapped)", txt, flags=re.IGNORECASE))
    is_fine = bool(re.search(r"(?:精装配|细间隙|H12)", txt, flags=re.IGNORECASE))
    hole_dia = _extract_mm(
        rf"(?:螺栓孔直径|安装孔直径|螺栓孔径|通孔直径)\s*(?:增加至|改为|设为|为|是|=|:|：)?\s*{_NUM_UNIT_GRP}",
        txt,
        "bolt_hole_diameter_mm",
    )
    if m_metric:
        std_code = m_metric.group(1).upper()
        patch["fastener_standard"] = std_code
        if is_tapped:
            patch["hole_type"] = "tapped_pilot"
            notes.append(f"采用 {std_code} 攻丝底孔规格 (tapped_pilot)")
        elif is_fine:
            patch["hole_type"] = "clearance_fine"
            notes.append(f"采用 {std_code} GB/T 5277 H12 精装配间隙孔规格")
        else:
            patch["hole_type"] = "clearance_medium"
            notes.append(f"采用 {std_code} GB/T 5277 H13 中等装配间隙通孔规格（区分于公称直径与底孔）")
    elif hole_dia is not None:
        patch["bolt_hole_diameter_mm"] = hole_dia
        patch["hole_type"] = "custom_through"

    # 8. Chamfers & Fillets (法兰外缘 / 轮毂端面 / 轴孔口 / 指定边缘倒角 / 根部圆角)
    fillet_val = _extract_mm(
        rf"(?:根部圆角|过渡圆角|圆角(?:半径|尺寸)?|fillet)\s*(?:改为|设为|为|=|:|：|R)?\s*{_NUM_UNIT_GRP}",
        txt,
        "neck_fillet_mm",
    )
    if fillet_val is not None:
        patch["neck_fillet_mm"] = fillet_val

    if "倒角" in txt or "chamfer" in txt.lower():
        m_c_val = re.search(rf"(?:C|倒角\s*(?:尺寸|大小|为|设为)?\s*){_NUM_UNIT_GRP}", txt, flags=re.IGNORECASE)
        m_pre_val = re.search(rf"{_NUM_UNIT_GRP}\s*(?:的)?\s*45[°度]?\s*倒角|{_NUM_UNIT_GRP}\s*(?:的)?倒角", txt, flags=re.IGNORECASE)
        raw_c = None
        if m_c_val and m_c_val.group(1):
            raw_c = m_c_val.group(1)
        elif m_pre_val:
            raw_c = m_pre_val.group(1) or m_pre_val.group(2)
        c_val = to_mm(raw_c, field_name="chamfer_mm") if raw_c else 1.2

        mentioned_outer = any(k in txt for k in ("法兰外缘", "外圆", "外缘", "法兰边"))
        mentioned_hub = any(k in txt for k in ("轮毂端面", "轮毂外端", "轮毂边缘", "凸台端面"))
        mentioned_bore = any(k in txt for k in ("轴孔", "内孔", "孔口"))

        if mentioned_outer or mentioned_hub or mentioned_bore:
            if mentioned_outer:
                patch["outer_chamfer_mm"] = c_val
            if mentioned_hub:
                patch["hub_chamfer_mm"] = min(c_val, 1.5)
            if mentioned_bore:
                patch["bore_chamfer_mm"] = min(c_val, 1.5)
        else:
            # e.g. "为指定边缘添加倒角" / "添加倒角" -> apply balanced lead-in chamfers on outer rim, hub end, and bore mouth
            patch["outer_chamfer_mm"] = c_val
            patch["hub_chamfer_mm"] = round(min(c_val, 1.0), 2)
            patch["bore_chamfer_mm"] = round(min(c_val, 1.0), 2)
            notes.append(
                f"为法兰外缘({c_val}mm)、轮毂端面({patch['hub_chamfer_mm']}mm)与轴孔口({patch['bore_chamfer_mm']}mm)添加引导倒角"
            )

    # 9. Keyway feature (平键槽 / 键槽)
    if re.search(r"(?:取消|移除|不带|关闭)\s*(?:平)?键槽", txt):
        patch["keyway_enabled"] = False
    elif re.search(r"(?:键槽|keyway)", txt, flags=re.IGNORECASE):
        patch["keyway_enabled"] = True
        notes.append("按 GB/T 1095 标准匹配轴径启用轮毂平键槽")

    has_feature_add = any(
        k in patch for k in ("outer_chamfer_mm", "hub_chamfer_mm", "bore_chamfer_mm", "keyway_enabled")
    )
    if is_initial:
        intent = "initial_design"
    elif has_feature_add:
        intent = "feature_addition"
    else:
        intent = "parameter_update"

    changed_keys = list(patch.keys()) + [f"{k}(Δ)" for k in rel_adj.keys()]
    summary = (
        f"解析自然语言需求（{intent}）：提取关键参数 {', '.join(changed_keys) if changed_keys else '保持默认基准'}"
    )
    return CADVibeTurnSchema(
        intent_type=intent,
        intent_summary_zh=summary,
        parameter_patch=patch,
        relative_adjustments_mm=rel_adj,
        cadquery_code=None,
        engineering_notes=notes,
    )
