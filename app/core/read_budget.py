"""读取预算与模型上限的**唯一来源**。

为什么单独一个模块
------------------
之前这些数字散落在各处且互相矛盾：`conversation.py` 写 `CONTEXT_WINDOW = 32768`，
`memory.py` 却按 `budget_tokens=205000` 做预算；而章节读取工具又各自硬编码
`content[:300]` / `[:1500]` / `[:3000]`，把长章节的**后半段整段丢掉**——
改写正文时模型只看得见前半段，于是 5562 字的章节被改写成 3658 字、结尾断在半句话中间。

实测值（2026-09，api.deepseek.com，模型 deepseek-flash / deepseek-v4-pro）
------------------------------------------------------------------------
- `max_tokens` 合法范围 **[1, 393216]**（服务端错误信息原话），即单次输出上限 39 万 token。
  注意：**不传 `max_tokens` 时服务端默认值很小**，且默认开启思考模式（响应里带
  `reasoning_content`），思维链会先耗尽预算 —— 这正是"半句话截断"的成因。
  因此调用方必须显式传 `max_tokens`，本项目由 LLMAdapter / LLMClient 统一给默认值。
- 上下文窗口 1048576（1M token）。
- 所以"读十章的全文"完全放得下：10 章 × 约 3500 字 ≈ 3.5 万字符 ≈ 2.5 万 token。

成本提醒：输入 token 是按量计费的，1M token 的一次调用要几块钱。因此这里把
"窗口上限"与"单次读取预算"分开：窗口用于判断**能不能**，读取预算用于控制**花多少**。
两个都可以用环境变量覆盖。
"""
from __future__ import annotations

import os
import hashlib
from typing import Any, Iterable, List, Sequence, Tuple

# 实测上限（服务端错误信息给出）；env 可覆盖，换模型时无需改代码
DEFAULT_CONTEXT_WINDOW = 1_048_576
DEFAULT_MAX_OUTPUT_TOKENS = 393_216
# 单次读取章节全文的字符预算：默认 20 万字符 ≈ 14 万 token，
# 足够一次读完十几章（每章 3500 字），同时避免误把整个 1M 窗口塞满产生高额账单。
DEFAULT_CHAPTER_READ_BUDGET_CHARS = 200_000
# 每轮对话/计划装配上下文的 token 预算：默认 64K。
# 与"窗口"分开的原因：窗口决定**能不能**，装配预算决定**这轮花多少钱**。
DEFAULT_PROMPT_BUDGET_TOKENS = 64_000
# 单轮（一次用户消息触发的整段执行）的总护栏：超限就停下诚实汇报，而不是无限跑。
# 与"计划重试 2 次 / 自动重写 2 次"互补——那两条限的是特定环节，这里限的是全局。
DEFAULT_TURN_MAX_TOOL_CALLS = 24
DEFAULT_TURN_MAX_SECONDS = 900
# agent/改写类调用显式设置的输出上限：一章 3-6 千字 ≈ 4 千 token，留足余量
DEFAULT_AGENT_MAX_OUTPUT_TOKENS = 32_768

# 新稿比旧稿短到这个比例以下，视为"疑似被截断"，默认拒绝保存
SHRINK_GUARD_RATIO = 0.7


def chapter_revision(content: str) -> str:
    """正文版本指纹，与文件读取时的换行归一规则一致。"""
    return hashlib.sha256((content or "").replace("\r\n", "\n").encode("utf-8")).hexdigest()


def outline_revision(outline) -> str:
    """章纲版本指纹（`chapter_outline` 是一个 JSON 结构，不是文件）。

    为什么章纲需要**独立**的指纹：正文的 `chapter_revision` 只看正文文件，
    AI 改了章纲而正文没动时它完全不变——于是"编辑器拿着旧章纲保存"仍会静默覆盖
    AI 刚生成的章纲（2026-09 评审遗留项）。这里对序列化后的结构取哈希，
    `sort_keys=True` 保证键序不同不影响结果。
    """
    import json

    if outline is None:
        return ""
    try:
        payload = json.dumps(outline, ensure_ascii=False, sort_keys=True)
    except (TypeError, ValueError):
        payload = str(outline)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _int_env(name: str, default: int) -> int:
    """读取正整数环境变量。

    注意语义：**非正值或非法值一律回落到默认值**（不是"0 = 关闭"）。想调小就设 1，
    想关掉某个预算请显式把对应预算调得足够大（例如 TURN_MAX_TOOL_CALLS=100000）。
    """
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ValueError(f"{name} 必须是整数，当前为 {raw!r}")
    return value if value > 0 else default


def context_window() -> int:
    """模型上下文窗口（token）。"""
    return _int_env("LLM_CONTEXT_WINDOW", DEFAULT_CONTEXT_WINDOW)


def max_output_tokens() -> int:
    """单次输出上限（token），已按服务端合法范围收敛。"""
    return min(_int_env("LLM_MAX_OUTPUT_TOKENS", DEFAULT_MAX_OUTPUT_TOKENS), DEFAULT_MAX_OUTPUT_TOKENS)


def agent_max_output_tokens() -> int:
    """agent / 工具参数生成（如整章改写）用的输出上限。"""
    return min(_int_env("AGENT_MAX_OUTPUT_TOKENS", DEFAULT_AGENT_MAX_OUTPUT_TOKENS), max_output_tokens())


def chapter_read_budget_chars() -> int:
    """单次读取多章全文的字符预算。"""
    return _int_env("CHAPTER_READ_BUDGET_CHARS", DEFAULT_CHAPTER_READ_BUDGET_CHARS)


def prompt_budget_tokens() -> int:
    """每轮装配上下文的 token 预算（对话/计划用）。"""
    return _int_env("LLM_PROMPT_BUDGET_TOKENS", DEFAULT_PROMPT_BUDGET_TOKENS)


def turn_max_tool_calls() -> int:
    """单轮最多工具调用次数。"""
    return _int_env("TURN_MAX_TOOL_CALLS", DEFAULT_TURN_MAX_TOOL_CALLS)


def turn_max_seconds() -> int:
    """单轮墙钟上限（秒）。"""
    return _int_env("TURN_MAX_SECONDS", DEFAULT_TURN_MAX_SECONDS)


def pack_full_chapters(
    chapters: Sequence[Tuple[int, str, str]],
    budget_chars: int | None = None,
) -> Tuple[str, List[int], int]:
    """把 (章节号, 标题, 正文) 按预算**整章**装箱，绝不在章内截断。

    返回 (文本, 被省略的章节号列表, 实际字符数)。

    设计取舍：宁可少给几章，也不给半章。章节的结尾承载剧情转折，
    按字符切一刀恰好丢掉的正是最关键的部分——项目此前就是这么丢稿的。
    """
    budget = budget_chars if budget_chars is not None else chapter_read_budget_chars()
    blocks: List[str] = []
    omitted: List[int] = []
    used = 0
    for number, title, content in chapters:
        block = f"第 {number} 章「{title}」:\n{content}"
        separator_size = len("\n\n---\n\n") if blocks else 0
        if used + separator_size + len(block) > budget:
            omitted.append(number)
            continue
        blocks.append(block)
        used += separator_size + len(block)
    return "\n\n---\n\n".join(blocks), omitted, used
