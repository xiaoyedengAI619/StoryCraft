"""用户消息里的 @ 引用解析（像 dsh 的 @file，但作用于小说资产）。

为什么要它：用户说"把 @第3章 的开头改得更有画面感"时，"哪一章"是明确信息，
不该让规划器去猜（线上工单里它猜中了空的第 11 章）。同理 @角色名 可以直接定位实体。

设计：
- `parse_references()` 纯函数，只做文本解析（好测）
- `resolve_references()` 打数据库（章节/实体），返回**已解析**与**没找到**两类，
  没找到的必须能被显式告知，而不是静默丢弃
"""
from __future__ import annotations

import re
from typing import Any

#: @第3章 / @第 3 章 / @3章
CHAPTER_REF = re.compile(r"@(?:第)?\s*(\d+)\s*章")
#: 不带 @ 也要认得出来："第3章"、"第 三 章"、"第三十一章"（用户平时就这么说话）
CHAPTER_IN_TEXT = re.compile(r"第\s*(?:\d+|[一二三四五六七八九十百零两]+)\s*章")
#: 说的是"整篇/所有章"，属于已明确指定范围，不该再反问。
#: 注意别写裸"各"：`各个人物的语气不一致` 会被误判成"改全部章节"，
#: 从而绕过"先确认改哪一章"的拦截（只保留"各个/每一章"这类明确表达）。
#: 范围表达必须带"章/正文"这类名词才作数。裸"所有/全部"会把
#: `所有人物的语气不一致，帮我改正文` 判成"改全部章节"，从而绕过"先确认改哪一章"。
ALL_CHAPTERS_IN_TEXT = re.compile(
    r"(?:(?:全部|所有)\s*(?:章节|章|正文|内容|文本|篇章))|(?:各个?章节)|(?:每一?章)|(?:整篇|通篇|全文|全篇)"
)
#: 其余 @ 引用按"实体名"处理（截到空白或标点）
ENTITY_REF = re.compile(r"@([^\s@，。！？、；：,\.!\?;:]{1,24})")

#: 章节正文注入提示词时最多给多少字（全文另由 get_chapter_detail 工具取）
CHAPTER_EXCERPT_CHARS = 1500


def names_a_chapter(message: str) -> bool:
    """用户消息里是否**指名道姓**说了章节（"第3章"、"@3章"、"第三章"）。"""
    text = message or ""
    return bool(CHAPTER_REF.search(text) or CHAPTER_IN_TEXT.search(text))


def says_all_chapters(message: str) -> bool:
    """用户说的是"全部/所有章节"——范围已经明确，不需要再问改哪一章。"""
    return bool(ALL_CHAPTERS_IN_TEXT.search(message or ""))


def parse_references(message: str) -> tuple[list[int], list[str]]:
    """从消息里解析出 (章节号列表, 实体名列表)，去重且保持出现顺序。"""
    text = message or ""
    chapters: list[int] = []
    for match in CHAPTER_REF.finditer(text):
        number = int(match.group(1))
        if number > 0 and number not in chapters:
            chapters.append(number)

    entities: list[str] = []
    # 去掉章节引用后再找实体名，避免把"第3章"当成实体名
    rest = CHAPTER_REF.sub(" ", text)
    for match in ENTITY_REF.finditer(rest):
        name = match.group(1).strip()
        if name and name not in entities:
            entities.append(name)
    return chapters, entities


async def resolve_references(message: str, project_id: str) -> dict[str, Any]:
    """解析并核实 @ 引用。

    Returns:
        {
          "chapters": [{"number", "title", "word_count", "excerpt", "empty"}],
          "entities": [{"name", "type", "description"}],
          "missing": ["第 9 章（不存在）", "角色「张三」"],
          "prompt_block": "给模型看的引用块"（没有引用时为空串）,
        }
    """
    chapters, entity_names = parse_references(message)
    result: dict[str, Any] = {"chapters": [], "entities": [], "missing": [], "prompt_block": ""}
    if not chapters and not entity_names:
        return result
    if not project_id:
        result["missing"].extend(f"@{name}" for name in entity_names)
        return result

    from app.tools.query_tools import _svc

    services = _svc() or {}

    chapter_gen = services.get("chapter_generator")
    if chapters and chapter_gen is None:
        result["missing"].extend(f"第 {n} 章（章节服务不可用）" for n in chapters)
    elif chapter_gen is not None:
        for number in chapters:
            try:
                chapter = await chapter_gen.get_chapter_by_number(project_id, number)
            except Exception as e:  # noqa: BLE001
                result["missing"].append(f"第 {number} 章（读取失败: {e}）")
                continue
            if not chapter:
                existing = await _existing_chapter_hint(chapter_gen, project_id)
                result["missing"].append(f"第 {number} 章（不存在{existing}）")
                continue
            content = str(chapter.get("content") or "")
            result["chapters"].append({
                "number": number,
                "title": chapter.get("title", ""),
                "word_count": chapter.get("word_count", 0),
                "empty": not content.strip(),
                "excerpt": content[:CHAPTER_EXCERPT_CHARS],
            })

    entity_manager = services.get("entity_manager")
    if entity_names and entity_manager is None:
        result["missing"].extend(f"@{name}（实体服务不可用）" for name in entity_names)
    elif entity_manager is not None:
        for name in entity_names:
            try:
                entity = await entity_manager.find_entity_by_name(project_id, name)
            except Exception as e:  # noqa: BLE001
                result["missing"].append(f"@{name}（查询失败: {e}）")
                continue
            if not entity:
                result["missing"].append(f"@{name}（实体不存在）")
                continue
            result["entities"].append({
                "name": getattr(entity, "name", None) or (entity.get("name") if isinstance(entity, dict) else name),
                "type": getattr(entity, "entity_type", None) or (entity.get("entity_type") if isinstance(entity, dict) else ""),
                "description": (getattr(entity, "description", None) or (entity.get("description") if isinstance(entity, dict) else "") or "")[:300],
            })

    result["prompt_block"] = format_reference_block(result)
    return result


async def _existing_chapter_hint(chapter_gen, project_id: str) -> str:
    """没找到目标章时，列出项目里真实存在的章节，方便模型/用户改正引用。"""
    try:
        rows = await chapter_gen.list_chapters(project_id)
    except Exception:  # noqa: BLE001
        return ""
    if not rows:
        return "；该项目还没有任何章节"
    numbers = "、".join(f"第{r['chapter_number']}章" for r in rows[:20])
    return f"；现有章节: {numbers}"


def format_reference_block(resolved: dict[str, Any]) -> str:
    """把解析结果渲染成给模型看的块（明确标注"这是用户显式引用，以此为准"）。"""
    lines: list[str] = []
    for chapter in resolved.get("chapters", []):
        state = "（**正文为空**，不能作为改写目标）" if chapter.get("empty") else f"（{chapter.get('word_count', 0)} 字）"
        lines.append(f"【第 {chapter['number']} 章「{chapter.get('title', '')}」{state}】")
        if chapter.get("excerpt"):
            lines.append(chapter["excerpt"])
    for entity in resolved.get("entities", []):
        lines.append(f"【{entity.get('type') or '实体'}「{entity.get('name')}」】{entity.get('description', '')}")
    missing = resolved.get("missing") or []
    if missing:
        lines.append("⚠️ 以下引用没有找到，请先向用户确认，不要自行替换成别的目标：" + "；".join(missing))
    if not lines:
        return ""
    return (
        "用户本轮**显式引用**了以下内容（以此为准，不要猜其他目标）：\n" + "\n".join(lines)
    )


def missing_notice(novel_context: dict[str, Any] | None) -> str:
    """引用没找到时的**确定性**提示（不靠模型转述，直接放到回复前面）。

    与预算护栏同一教训：提示词里写了，模型仍可能只挑好听的写。
    """
    missing = ((novel_context or {}).get("user_references") or {}).get("missing") or []
    if not missing:
        return ""
    return "⚠️ 你引用的以下内容没有找到，请确认目标后再说一次：" + "；".join(missing)


async def attach_to_context(
    novel_context: dict[str, Any] | None, message: str, project_id: str
) -> dict[str, Any]:
    """解析 @ 引用并挂到对话上下文上（**两条对话路径共用**）。

    为什么要有这个助手：非流式路径（chat_via_graph）里解析过，流式路径
    （前端实际走的 /chat/stream）自己组装上下文却漏了这一步——于是 GUI 用户
    `@第3章` 既不会被注入，引用了不存在的章节也没有任何提示。
    """
    references = await resolve_references(message, project_id)
    if references.get("prompt_block") or references.get("missing"):
        ctx = dict(novel_context or {})
        ctx["user_references"] = references
        return ctx
    return novel_context or {}
