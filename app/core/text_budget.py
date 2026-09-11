"""
给模型看的文本裁剪：按语义边界切，并显式标注"这是系统省略"，而不是硬切一半。

为什么单独一个模块
------------------
把上下文或工具结果硬切（例如 `outline_summary[:300]`）会产生"一旦失败世……"这种半句话。
模型看不出这是被裁剪了，只会判断成"用户给的内容坏了/不完整"，于是反过来找用户要原文——
真实故障：对话 Agent 回复用户「你大纲里的核心冲突那段结尾被截断了，可以再发我一份吗」。

统一规则：
  1. 优先在句末（。！？；换行）处切开，避免半句话；
  2. 找不到合适切点时宁可少切一点，按长度切；
  3. 结尾必须写明"系统省略了多少字、原文是完整的"，让模型知道该去查询而不是找用户要。
"""
from __future__ import annotations

from typing import Any

_SENTENCE_ENDS = "。！？；\n!?;"

# 切点至少要落在窗口的这个比例之后，否则说明整段几乎没有句末，直接按长度切
_MIN_CUT_RATIO = 0.6


def fit_text(text: Any, limit: int, label: str = "") -> str:
    """把 text 裁到 limit 字符以内，保持句子完整并标注省略量。

    Args:
        text: 原始文本（None/非字符串会被安全转换）
        limit: 允许的最大字符数（<=0 视为不裁剪）
        label: 省略提示里用的名称，例如"大纲概要"

    Returns:
        裁剪后的文本；未超长时原样返回。
    """
    if text is None:
        return ""
    text = str(text)
    if limit <= 0 or len(text) <= limit:
        return text

    window = text[:limit]
    cut = max(window.rfind(ch) for ch in _SENTENCE_ENDS)
    if cut < limit * _MIN_CUT_RATIO:
        cut = limit

    kept = window[:cut].rstrip()
    omitted = len(text) - len(kept)
    if omitted <= 0:
        return text
    name = f"{label}" if label else "该段内容"
    return f"{kept}…【系统为控制长度省略了{name}后续 {omitted} 字，原文完整，需要时可查询】"
