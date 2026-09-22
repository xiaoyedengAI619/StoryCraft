"""工具机器回执：状态独立于展示文字，JSON 可穿过 LangChain ToolMessage。"""
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict


class ToolReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid")

    receipt_version: Literal["storycraft.tool.v1"] = "storycraft.tool.v1"
    status: Literal["success", "error", "unverified"]
    message: str
    write_may_have_occurred: bool = False
    #: 结构化结果（可选）：给下游代码用的数值/字段，不展示给用户。
    #: 有了它，审查分数这类数据不用再从展示文字里正则抠（见 conflict_resolver 的闸门）。
    data: dict[str, Any] | None = None


def _json_safe(value: Any, depth: int = 0) -> Any:
    """把任意值转成可 JSON 序列化的形态。

    回执是**协议**：data 里混进不可序列化的对象时，`model_dump_json()` 会抛异常，
    整个工具会变成"执行失败"——那是把一个展示字段的问题升级成功能故障。
    这里统一兜底：数字/字符串/布尔/None 原样保留，其它转字符串，容器递归处理。
    """
    if value is None or isinstance(value, (int, float, bool, str)):
        return value
    if depth >= 8:
        # 深度上限只用于兜住自引用等病态结构；原来的 4 层太浅——正文对比的形状是
        # data → diff → pairs → pair → segments → segment，第 5 层就被字符串化，
        # 前端"逐句对照"因此拿到的是字符串而不是片段数组。
        return str(value)
    if isinstance(value, dict):
        return {str(k): _json_safe(v, depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(v, depth + 1) for v in value]
    return str(value)


def tool_receipt(status: Literal["success", "error", "unverified"], message: str,
                 *, write_may_have_occurred: bool = False,
                 data: dict[str, Any] | None = None) -> str:
    """对外仍返回字符串，但执行器以固定字段判断结果。"""
    return ToolReceipt(status=status, message=message,
                       data=_json_safe(data) if data is not None else None,
                       write_may_have_occurred=write_may_have_occurred).model_dump_json()


def parse_receipt(value: str) -> ToolReceipt | None:
    """只识别完整机器回执，不从小说或自由文本内部提取 JSON。"""
    if not isinstance(value, str) or not value.lstrip().startswith("{"):
        return None
    try:
        # 必须携带协议标记，不能把普通的 status/message JSON 当成回执。
        import json
        data = json.loads(value)
        if not isinstance(data, dict) or data.get("receipt_version") != "storycraft.tool.v1":
            return None
        return ToolReceipt.model_validate(data)
    except (ValueError, TypeError):
        return None


def display_text(value: object) -> str:
    """给用户/前端看的纯文本：机器回执还原成 message，其它原样返回。

    机器回执是给执行器判定状态用的（JSON + 转义换行），不该直接出现在
    工具调用轨迹里；执行器虽然已经 unwrap 过，这里再做一次边界兜底。
    """
    text = "" if value is None else str(value)
    receipt = parse_receipt(text)
    return receipt.message if receipt else text


#: 这些是给机器用的标记行，不该出现在用户可见的文字里
_MACHINE_MARKERS = ("expected_revision", "receipt_version")


def human_excerpt(value: object, limit: int = 400) -> str:
    """兜底文案用的人话摘要：解出 message，并去掉 expected_revision 这类机器标记行。"""
    text = display_text(value)
    kept = [line for line in text.splitlines() if not any(m in line for m in _MACHINE_MARKERS)]
    return "\n".join(kept).strip()[:limit]
