"""章纲、正文与审查共享的确定性上下文读取和格式转换。"""
import json
import re
from typing import Any, Iterable, Mapping

# ── 占位内容识别：章纲规则的**唯一来源** ──
# 有三类文本长得像内容、实际不可用，必须在「生成后校验」和「读回存档」两处用同一份规则拦掉：
#   1. 模板串：prompt 示例里的“场景1/地点1/主视角角色”、字段说明回显“本章目标（20字内）”
#   2. 候选值串：模型把 "quest/fire/constellation" 这类候选表原样抄回来（实测 flash 3/3 都这么干）
#   3. 历史兜底文案：第N章核心剧情推进 / 第N章关键场景（来自已删除的 _fallback_outline）
PLACEHOLDER_PATTERNS = (
    r"第\d+章(?:核心剧情推进|关键场景|挑战)",
    r"^(?:场景|地点|角色|物品|伏笔)\d+$",
    r"^(?:本章目标|本章核心冲突|本章时间点|章内时间跨度|与上章时间间隔|倒计时状态|反派层级)"
    r"(?:（[^）]*）)?$",
    r"^(?:主视角角色|待定|未知|不适用|暂无|N/?A|TODO|TBD|待补充)$",
    r"^主角面临挑战$",
)
_PLACEHOLDER_RES = tuple(re.compile(pattern) for pattern in PLACEHOLDER_PATTERNS)

# 枚举候选串（模型把候选值整串抄回来的兜底识别）
_ENUM_MEMBERS = frozenset({"quest", "fire", "constellation", "强", "中", "弱", "无"})


def looks_like_placeholder(value: Any) -> bool:
    """判断某个章纲字段值是否是占位内容。

    注意：空字符串不算占位（`foreshadowing_plant` 等字段本来就允许为空），
    空值由各字段自己的校验负责。
    """
    if isinstance(value, (list, tuple)):
        return any(looks_like_placeholder(item) for item in value)
    text = str(value or "").strip()
    if not text:
        return False
    if any(regex.search(text) for regex in _PLACEHOLDER_RES):
        return True
    # "quest/fire/constellation"、"强/中/弱/无" 这类候选表整串
    parts = [part.strip().lower() for part in text.split("/")]
    return len(parts) > 1 and all(part in _ENUM_MEMBERS for part in parts)


def find_placeholder_fields(
    outline: Mapping[str, Any],
    keys: Iterable[str] = ("goal", "conflict", "key_scenes", "pov_character", "locations"),
) -> list[str]:
    """列出含占位内容的字段名，供调用方决定报错还是重试。"""
    return [key for key in keys if key in outline and looks_like_placeholder(outline[key])]


def load_project_constraints(db, project_id: str) -> str:
    """完整读取项目大纲和设定，不依赖向量检索；查询失败向调用方抛错。"""
    if db is None:
        return ""
    from app.db.models import Outline, WorldSetting
    lines = ["## 创作依据\n遵守世界规则和本章安排；远期剧情只作方向，不得提前兑现。大纲正文优先于旧结构化摘要；若与设定集冲突须指出，不得自行改写规则。"]
    with db.get_session() as session:
        outline = session.query(Outline).filter_by(project_id=project_id).order_by(Outline.created_at.desc()).first()
        if outline:
            for label, value in (("主题", outline.theme), ("核心冲突", outline.core_conflict), ("总纲正文", outline.content)):
                if value:
                    lines.append(f"### {label}\n{value}")
            if outline.sections:
                lines.append("### 总纲结构（补充参考）\n" + json.dumps(outline.sections, ensure_ascii=False))
        setting = session.query(WorldSetting).filter_by(project_id=project_id).first()
        if setting:
            values = {key: getattr(setting, key) for key in ("world_name", "world_description", "hard_rules", "power_system", "factions", "locations")}
            lines.append("### 世界设定（必须遵守）\n" + json.dumps(values, ensure_ascii=False))
    return "\n\n".join(lines)


def read_chapter_outline(value: Any) -> dict | None:
    """兼容结构化章纲及编辑器保存的 Markdown，保留编辑原文。"""
    for _ in range(2):
        if not isinstance(value, str):
            break
        try:
            value = json.loads(value)
        except (ValueError, TypeError):
            break
    if isinstance(value, dict):
        data = dict(value)
    elif isinstance(value, str) and value.strip():
        sections = re.split(r"(?m)^##\s+([^\r\n]+)\r?\n", value)
        headings = dict(zip(sections[1::2], sections[2::2]))
        scenes = headings.get("关键场景", "")
        data = {
            "goal": headings.get("本章目标", "").strip(),
            "conflict": headings.get("核心冲突", "").strip(),
            "key_scenes": re.findall(r"(?m)^\s*\d+[.、]\s+(.+)$", scenes),
            "source_markdown": value,
        }
        # 读取编辑器固定格式的元数据，供简报中的时间、角色和伏笔约束使用。
        metadata = dict(re.findall(r"(?m)^\*\*([^*]+)\*\*\s*[：:]\s*(.+)$", value))
        for label, key in (("主视角", "pov_character"), ("伏笔种植", "foreshadowing_plant"), ("伏笔回收", "foreshadowing_resolve"), ("时间锚点", "time_anchor"), ("章内时间跨度", "time_span"), ("与上章时间间隔", "gap_with_prev"), ("倒计时状态", "countdown_status"), ("反派层级", "antagonist_level")):
            if label in metadata:
                data[key] = metadata[label].strip()
        if metadata.get("场景地点"):
            data["locations"] = metadata["场景地点"].split("、")
        if metadata.get("字数预算"):
            data["word_budget"] = metadata["字数预算"].removesuffix("字").strip()
        pacing = metadata.get("节奏类型", "").lower()
        for label in ("quest", "fire", "constellation"):
            if pacing.startswith(label):
                data["pacing_label"] = label
                break
    else:
        return None
    if not isinstance(data.get("goal"), str) or not data["goal"].strip():
        return None
    if not isinstance(data.get("conflict"), str) or not data["conflict"].strip():
        return None
    if not isinstance(data.get("key_scenes"), list) or not data["key_scenes"] or any(not isinstance(s, str) or not s.strip() for s in data["key_scenes"]):
        return None
    if find_placeholder_fields(data):
        return None
    return data


def format_chapter_outline(outline: dict) -> str:
    """原样保留 Markdown，结构化章纲完整序列化，不丢弃时间和伏笔字段。"""
    return outline.get("source_markdown") or json.dumps(outline, ensure_ascii=False, indent=2)
