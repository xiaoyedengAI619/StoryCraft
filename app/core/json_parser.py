"""
JSON 解析器 —— 统一处理 LLM 输出的残缺 JSON

层级：
  1. json.loads()          标准解析
  2. 正则提取 {…} 或 […]   LLM 可能在 JSON 外包裹文字
  3. json_repair            修复截断/缺括号/多引号
"""

import json
import re
from typing import Any, Dict, List
from loguru import logger


def parse_json(text: str) -> dict:
    """解析 JSON 文本，三层兜底"""
    if not text or not text.strip():
        raise ValueError("空响应")

    # 1. 标准解析
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # 2. 正则提取
    for pattern in [r'\{[\s\S]*\}', r'\[[\s\S]*\]']:
        match = re.search(pattern, text)
        if match:
            try:
                return json.loads(match.group())
            except json.JSONDecodeError:
                pass

    # 3. json_repair 修复残缺
    try:
        from json_repair import repair_json
        repaired = repair_json(text)
        return json.loads(repaired)
    except Exception:
        pass

    raise ValueError(f"无法解析 JSON（前200字: {text[:200]}）")


async def generate_with_retry(
    llm_client,
    prompt: str,
    required_fields: List[str],
    max_retries: int = 3,
    temperature: float = 0.8,
    max_tokens: int = 4096,
) -> Dict[str, Any]:
    """
    调用 LLM 生成并解析 JSON，失败时自动重试。

    Args:
        llm_client: LLM 客户端
        prompt: 用户 prompt
        required_fields: 必填字段列表
        max_retries: 最大重试次数
        temperature: LLM 温度
        max_tokens: 最大输出 token

    Returns:
        解析后的 JSON dict

    Raises:
        ValueError: 全部重试失败
    """
    last_error = ""

    for attempt in range(max_retries):
        retry_hint = "" if attempt == 0 else f"\n上次错误：{last_error}。请重新输出完整JSON。"
        try:
            raw = await llm_client.chat(
                messages=[
                    {"role": "system", "content": "你必须只返回JSON，不要添加任何解释性文字，不要用markdown包裹。"},
                    {"role": "user", "content": prompt + retry_hint},
                ],
                temperature=temperature,
                max_tokens=max_tokens,
                response_format={"type": "json_object"},
            )

            data = parse_json(raw)
            # 去除 LLM 的常见包装键
            for wrapper in ("novel_outline", "outline", "data", "result"):
                if wrapper in data and isinstance(data[wrapper], dict):
                    data = data[wrapper]
                    break
            missing = [f for f in required_fields if not data.get(f)]
            if missing:
                last_error = f"缺少字段: {missing}（原文前300字: {raw[:300]}）"
                raise ValueError(last_error)

            logger.info(f"JSON 生成成功 (attempt {attempt+1})")
            return data

        except Exception as e:
            last_error = str(e)[:200]
            logger.warning(f"attempt {attempt+1}/{max_retries} 失败: {last_error[:120]}")

    raise ValueError(f"全部 {max_retries} 次重试失败: {last_error}")
