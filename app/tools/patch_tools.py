"""补丁式正文改写（Level 2）。

为什么需要这个工具
------------------
原来的改写流程是"让模型把整章正文重新输出一遍，再整体覆盖"：
- 输出被 `max_tokens` 截断时，后半段直接消失
  （线上真实事故：5562 字的第 1 章被改成 3658 字，结尾断在半句话中间）
- 模型还会顺手"润色"没要求改的地方，改动不可审计
- 每次都要重发/重收几千字，token 成本高

补丁方式下模型只输出**被改动的那几百字**，服务端负责落地：
- 不需要重新输出未改动的部分；补丁本身截断时整份拒绝
- 每处编辑必须**唯一命中**原文，命中 0 次或多次一律拒绝，绝不猜位置
- 改了什么一目了然，可以 dry_run 预览
这套做法在编码 Agent 领域已成主流（unified diff / SEARCH-REPLACE 块），
对长文本编辑同样适用。
"""
from __future__ import annotations

from typing import List, Optional, Tuple

from langchain_core.tools import tool
from loguru import logger
from pydantic import BaseModel, Field

from app.core.read_budget import SHRINK_GUARD_RATIO
from app.core.text_diff import diff_report, diff_summary as describe_diff
from .query_tools import _svc
from .registry import register_tool
from .results import tool_receipt

BLOCK_START = "<<<<<<<"
BLOCK_SEP = "======="
BLOCK_END = ">>>>>>>"


def _strip_fence(lines: List[str]) -> List[str]:
    """容忍模型把补丁包在 ``` 代码块里。"""
    cleaned = list(lines)
    while cleaned and cleaned[0].strip().startswith("```"):
        cleaned.pop(0)
    while cleaned and cleaned[-1].strip().startswith("```"):
        cleaned.pop()
    return cleaned


def _trim_edge_blank(lines: List[str]) -> List[str]:
    """去掉首尾空行（块内容通常被换行包着），保留内部空行。"""
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    return lines


def parse_edit_blocks(edits: str) -> List[Tuple[str, str]]:
    """解析 SEARCH/REPLACE 块，返回 [(search, replace), ...]。"""
    blocks: List[Tuple[str, str]] = []
    search: Optional[List[str]] = None
    replace: Optional[List[str]] = None
    for raw_line in (edits or "").replace("\r\n", "\n").split("\n"):
        line = raw_line.rstrip("\n")
        stripped = line.strip()
        if stripped.startswith(BLOCK_START):
            if search is not None:
                raise ValueError("编辑块嵌套或上一块未闭合")
            search, replace = [], None
        elif stripped == BLOCK_SEP:
            if search is None or replace is not None:
                raise ValueError("编辑块分隔符位置错误")
            replace = []
        elif stripped.startswith(BLOCK_END):
            if search is None or replace is None:
                raise ValueError("编辑块结束标记缺少 SEARCH 或分隔符")
            if search is not None and replace is not None:
                blocks.append(
                    (
                        "\n".join(_trim_edge_blank(_strip_fence(search))),
                        "\n".join(_trim_edge_blank(_strip_fence(replace))),
                    )
                )
            search, replace = None, None
        elif search is not None:
            if replace is None:
                search.append(line)
            else:
                replace.append(line)
    if search is not None:
        raise ValueError("编辑块未闭合，可能因模型输出截断；整份补丁已拒绝")
    return blocks


def apply_edit_blocks(content: str, blocks: List[Tuple[str, str]]) -> Tuple[Optional[str], List[str]]:
    """按顺序应用编辑块。

    Returns:
        (新正文, 说明列表)。失败时新正文为 None，说明列表即拒绝原因——
        调用方必须**原样丢弃**这一次改写，不能部分应用。
    """
    text = (content or "").replace("\r\n", "\n")
    notes: List[str] = []
    for index, (search, replace) in enumerate(blocks, start=1):
        if not search.strip():
            return None, [f"第 {index} 块：SEARCH 片段为空，无法定位"]
        first = text.find(search)
        hits = 0 if first < 0 else (2 if text.find(search, first + 1) >= 0 else 1)
        if hits == 0:
            return None, [
                f"第 {index} 块：SEARCH 片段在正文里找不到（可能被前面的块改动过，"
                f"或与原文不完全一致）。片段开头：{search[:60]!r}"
            ]
        if hits > 1:
            return None, [
                f"第 {index} 块：SEARCH 片段在正文里出现 {hits} 次，无法确定改哪一处；"
                f"请带上前后文让片段唯一。片段开头：{search[:60]!r}"
            ]
        text = text.replace(search, replace, 1)
        notes.append(f"第 {index} 块：{len(search)} 字 -> {len(replace)} 字")
    return text, notes


class ApplyPatchArgs(BaseModel):
    project_id: str = Field(description="项目ID")
    chapter_number: int = Field(description="章节编号")
    edits: str = Field(
        description=(
            "一个或多个编辑块，格式为 <<<<<<< SEARCH / ======= / >>>>>>> REPLACE；"
            "SEARCH 必须与正文逐字一致且唯一，替换全部内容请留空 REPLACE"
        )
    )
    dry_run: bool = Field(default=False, description="只预览结果不保存")
    expected_revision: str | None = Field(default=None, description="读取章节时返回的版本指纹，保存时必须提供")


@tool(args_schema=ApplyPatchArgs)
async def apply_chapter_patch(
    project_id: str,
    chapter_number: int,
    edits: str,
    dry_run: bool = False,
    expected_revision: str | None = None,
) -> str:
    """局部改写章节正文（**修改正文优先用这个工具，不要整章重写**）。

    为什么：整章重写要模型把几千字逐字重新输出，一旦输出被 max_tokens 截断就会
    丢掉后半段（真实事故：5562 字被改成 3658 字、结尾断在半句话中间）。
    补丁只需输出被改动的部分；补丁本身截断时会整份拒绝，且改动可审计。

    使用步骤：
    1. 先用 get_chapter_detail 读到**完整正文**（默认就是全文）
    2. 从正文里**逐字复制**要改的片段作为 SEARCH，写上新内容作为 REPLACE
    3. 可先用 dry_run=true 预览，确认后再正式应用

    格式（一次可给多个块，按顺序应用）：
        <<<<<<< SEARCH
        原文片段（必须唯一命中）
        =======
        新内容（留空 = 删除该片段）
        >>>>>>> REPLACE
    """
    services = _svc()
    chapter_gen = services.get("chapter_generator")
    if not chapter_gen:
        return "错误：chapter_generator 未注入"

    try:
        chapter = await chapter_gen.get_chapter_by_number(project_id, chapter_number)
    except Exception as e:
        return tool_receipt("error", f"读取章节失败: {e}")
    if not chapter:
        return f"未找到第 {chapter_number} 章"

    try:
        blocks = parse_edit_blocks(edits)
    except ValueError as e:
        return tool_receipt("error", f"已拒绝应用补丁：{e}")
    if not blocks:
        return (
            "未解析到任何编辑块：请使用 <<<<<<< SEARCH / ======= / >>>>>>> REPLACE 格式，"
            "且 SEARCH 片段要与正文逐字一致。"
        )

    old_content = chapter.get("content", "") or ""
    # 空占位章：没有任何片段可命中，直接给可读结论，别让模型在"找不到 SEARCH"里打转。
    if not old_content.strip():
        return tool_receipt(
            "error",
            f"第 {chapter_number} 章还没有正文（0 字），无法应用补丁。"
            f"请先生成这一章正文，再回来做局部修改。",
        )
    new_content, notes = apply_edit_blocks(old_content, blocks)
    if new_content is None:
        logger.warning(f"[apply_chapter_patch] 拒绝应用: {notes}")
        return "已拒绝应用补丁（正文未做任何改动）：\n" + "\n".join(f"- {n}" for n in notes)

    summary = (
        f"第 {chapter_number} 章补丁应用结果（{len(blocks)} 处编辑）\n"
        f"字数: {len(old_content)} -> {len(new_content)}（{len(new_content) - len(old_content):+d}）\n"
        + "\n".join(f"- {n}" for n in notes)
    )

    if dry_run:
        return summary + "\n（dry_run：未保存。确认无误后去掉 dry_run 重新调用即可落地。）"

    if old_content and len(new_content) < len(old_content) * SHRINK_GUARD_RATIO:
        return "已拒绝保存：补丁删减超过原文 30%，请在正文编辑器确认并保存此类大幅删减。"

    if not expected_revision:
        return "已拒绝保存：请先读取 get_chapter_detail，再携带 expected_revision 保存。"

    # 前后对比：用户要能像审代码一样看清"改了哪几句"，而不是只看字数变化
    report = diff_report(old_content, new_content)

    try:
        result = await chapter_gen.update_chapter(
            chapter_id=chapter["chapter_id"],
            content=new_content,
            expected_revision=expected_revision,
        )
    except Exception as e:
        # 异常文本可能跨行，将状态放在首行，避免末行只剩底层错误详情。
        return tool_receipt("error", f"保存失败: {e}\n{summary}")
    text = (
        summary
        + f"\n{describe_diff(report)}"
        + f"\n已保存，当前字数: {result.get('word_count', len(new_content))}"
        + f"\n（用户可在对话里展开查看前后对比）"
    )
    return tool_receipt("success", text, data={
        "chapter_number": chapter_number,
        "expected_revision": expected_revision,
        "diff": report,
    })


# ── 注册补丁工具（Level 2：改正文需用户确认）──

register_tool("apply_chapter_patch", apply_chapter_patch, level=2)
logger.debug("[ToolRegistry] 注册 Level 2: apply_chapter_patch")
