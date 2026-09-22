"""字数的唯一口径（后端）。

同一章曾经有三个"字数"：章节列表读 `chapters.word_count`（正文字符数）、
编辑器按"汉字 + 英文单词"现算、回退函数又把整个文件长度（含 `# 标题` 行）存进去。
用户在同一屏看到不同数字，无法判断哪个是真的。

统一口径：**正文字符数** —— 去掉开头的 markdown 标题行与紧随的一个空行，
其余字符（含标点、段内换行）都算。与前端 `frontend/src/utils/wordCount.ts` 保持一致。
"""

from __future__ import annotations

import re

#: 首个标题行（`# 标题`）及其后的一个空行
_HEADING = re.compile(r"^#\s[^\n]*\n(\n)?")


def count_words(text: str | None) -> int:
    """正文字符数（不含文件里的 `# 标题` 行）。"""
    if not text:
        return 0
    return len(_HEADING.sub("", text, count=1))
