"""正文改动的前后对比（给用户审阅"AI 到底改了什么"）。

为什么需要：改写正文的工具只回报"已更新，字数 3658→5571"，用户无法审阅改动是否可接受，
只能整章重读；出问题时也说不清"哪一段被动了"。这里生成一段结构化 diff，
像代码审查一样能逐行看增删。

设计要点：
- **行级 diff + 行内字符级对照**：中文小说是长段落，纯行级 diff 会把整段标成"全删全加"，
  看不出段内改了哪几个字；因此 replace 的配对行额外给出行内片段。
- **有上限地输出**：整章 diff 可能有几万字，回执要进 checkpoint 和 SSE，必须裁剪并明确标注被裁剪。
- 纯函数、无副作用、不发 LLM 调用。
"""
from __future__ import annotations

import difflib
from typing import Any

#: 回执里 unified diff 的字符上限（超出即截断并标注）
MAX_UNIFIED_CHARS = 6000
#: 单行展示上限（超长段落按字符截断，避免一屏一行）
MAX_LINE_CHARS = 400
#: 行内对照最多给多少对（够看清改动即可）
MAX_INTRALINE_PAIRS = 40
#: 统一 diff 最多保留多少行（超出只计数，避免几百行替换把回执/checkpoint 撑爆）
MAX_DIFF_LINES = 400


def _clip(text: str, limit: int = MAX_LINE_CHARS) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"…（本行共 {len(text)} 字）"


def _intraline(old_line: str, new_line: str) -> list[dict[str, Any]]:
    """行内字符级对照：把替换行拆成 [保留/删除/新增] 片段。"""
    matcher = difflib.SequenceMatcher(None, old_line, new_line, autojunk=False)
    segments: list[dict[str, Any]] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            if i2 - i1 >= 8:  # 太短的"相同片段"只是噪声
                segments.append({"op": "=", "text": _clip(old_line[i1:i2], 120)})
        elif tag == "delete":
            segments.append({"op": "-", "text": _clip(old_line[i1:i2], 120)})
        elif tag == "insert":
            segments.append({"op": "+", "text": _clip(new_line[j1:j2], 120)})
        else:  # replace
            segments.append({"op": "-", "text": _clip(old_line[i1:i2], 120)})
            segments.append({"op": "+", "text": _clip(new_line[j1:j2], 120)})
    return segments


def diff_report(old: str, new: str, *, max_unified_chars: int = MAX_UNIFIED_CHARS) -> dict[str, Any]:
    """生成前后对比报告。

    Returns:
        {
          "before_chars", "after_chars", "added_chars", "removed_chars",
          "added_lines", "removed_lines", "unchanged": bool,
          "lines": [{"op": " "|"-"|"+", "text": ...}, ...],   # 统一 diff 的行
          "pairs": [{"old": ..., "new": ..., "segments": [...]}, ...],  # 替换行的行内对照
          "truncated": bool, "unified": str,
        }
    """
    old = old or ""
    new = new or ""
    old_lines = old.splitlines()
    new_lines = new.splitlines()

    lines: list[dict[str, Any]] = []
    pairs: list[dict[str, Any]] = []
    added_chars = removed_chars = added_lines = removed_lines = 0

    matcher = difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False)
    dropped_lines = 0
    dropped_pairs = 0
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for line in old_lines[i1:i2]:
                if len(lines) < MAX_DIFF_LINES:
                    lines.append({"op": " ", "text": _clip(line)})
                else:
                    dropped_lines += 1
            continue
        if tag in ("delete", "replace"):
            for line in old_lines[i1:i2]:
                if len(lines) < MAX_DIFF_LINES:
                    lines.append({"op": "-", "text": _clip(line)})
                else:
                    dropped_lines += 1
                removed_lines += 1
                removed_chars += len(line)
        if tag in ("insert", "replace"):
            for line in new_lines[j1:j2]:
                if len(lines) < MAX_DIFF_LINES:
                    lines.append({"op": "+", "text": _clip(line)})
                else:
                    dropped_lines += 1
                added_lines += 1
                added_chars += len(line)
        if tag == "replace":
            # 逐行配对，给出段内改了哪几个字。上限必须**在循环里**判断：
            # 原来写在外层，一次 replace 覆盖几百行时会把上限整片绕过（实测 200 行 → 200 对、
            # 约 3.4 万字符进了 checkpoint），展示层裁剪救不了存储膨胀。
            for offset in range(min(i2 - i1, j2 - j1)):
                if len(pairs) >= MAX_INTRALINE_PAIRS:
                    dropped_pairs += 1
                    continue
                pairs.append({
                    "old": _clip(old_lines[i1 + offset]),
                    "new": _clip(new_lines[j1 + offset]),
                    "segments": _intraline(old_lines[i1 + offset], new_lines[j1 + offset]),
                })

    unified = "\n".join(
        difflib.unified_diff(old_lines, new_lines, fromfile="修改前", tofile="修改后", lineterm="")
    )
    truncated = len(unified) > max_unified_chars or dropped_lines > 0 or dropped_pairs > 0
    if len(unified) > max_unified_chars:
        unified = unified[:max_unified_chars] + f"\n…（diff 更长，已截断，完整对比请用版本对比查看）"
    elif dropped_lines:
        unified += f"\n…（另有 {dropped_lines} 行未展开，完整对比请用版本对比查看）"
    elif dropped_pairs:
        unified += f"\n…（另有 {dropped_pairs} 处逐句对照未展开，完整对比请用版本对比查看）"

    return {
        "before_chars": len(old),
        "after_chars": len(new),
        "added_chars": added_chars,
        "removed_chars": removed_chars,
        "added_lines": added_lines,
        "removed_lines": removed_lines,
        "unchanged": added_lines == 0 and removed_lines == 0,
        "lines": lines,
        "pairs": pairs,
        "truncated": truncated,
        "unified": unified,
    }


def diff_summary(report: dict[str, Any]) -> str:
    """给用户看的一行摘要（也进回执文字）。"""
    if not report or report.get("unchanged"):
        return "正文没有变化"
    return (
        f"改动：+{report.get('added_chars', 0)} 字 / -{report.get('removed_chars', 0)} 字，"
        f"涉及 {report.get('added_lines', 0)} 行新增、{report.get('removed_lines', 0)} 行删除"
        f"（{report.get('before_chars', 0)} → {report.get('after_chars', 0)} 字）"
    )
