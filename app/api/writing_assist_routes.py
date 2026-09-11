"""
写作辅助接口：编辑器内的 AI 续写（FIM 补全）

与章节生成的区别：这里不依赖大纲/实体图谱，直接把用户已写下的文字当作前缀，
让模型沿着既有文风与情节往下写，用于"卡住了先让 AI 接一段"的场景。

设计取舍：
  - 只收前缀/后缀文本，返回续写文本，不落库、不触发后处理——纯编辑器辅助功能
  - 前缀取末尾 N 字符：FIM 的 prompt 越长越贵，而续写只需要最近的语境
"""
from typing import Optional

import httpx
from fastapi import APIRouter, HTTPException, Request
from loguru import logger
from pydantic import BaseModel, Field

from app.llm.llm_client import LLMClient

router = APIRouter(tags=["writing-assist"])

# 续写上下文只用末尾这么多字符（足够延续语气与场景，又不会让每次补全都变贵）
CONTINUE_PREFIX_LIMIT = 2000


class ContinueWritingRequest(BaseModel):
    """续写请求：prefix 是光标之前的文本，suffix 可选（用于中间填充）"""

    prefix: str = Field(min_length=1, description="光标之前的正文")
    suffix: str = Field(default="", description="光标之后的正文（可选，给空则纯续写）")
    max_tokens: int = Field(default=400, ge=32, le=2000, description="续写长度上限")
    project_id: Optional[str] = Field(default=None, description="仅用于日志定位")


@router.post("/continue")
async def continue_writing(body: ContinueWritingRequest, request: Request):
    """POST /api/v1/ai/continue —— 按前缀续写一段正文"""
    client: Optional[LLMClient] = getattr(request.app.state, "llm_client", None)
    if client is None or not hasattr(client, "fim_completion"):
        raise HTTPException(status_code=503, detail="LLM 客户端未初始化，无法续写")

    prefix = body.prefix[-CONTINUE_PREFIX_LIMIT:]
    try:
        continuation = await client.fim_completion(
            prompt=prefix,
            suffix=body.suffix,
            max_tokens=body.max_tokens,
        )
    except httpx.HTTPStatusError as e:
        # 401/402/400 等由调用方看到具体状态码，便于判断是 Key、余额还是模型不支持
        logger.error(f"[续写] 接口返回 HTTP {e.response.status_code}")
        raise HTTPException(
            status_code=502,
            detail=f"续写接口返回 HTTP {e.response.status_code}：{e.response.text[:200]}",
        )
    except Exception as e:
        logger.error(f"[续写] 失败: {type(e).__name__}: {e}")
        raise HTTPException(status_code=502, detail=f"续写失败：{e}")

    logger.info(f"[续写] project={body.project_id} 生成 {len(continuation)} 字")
    return {"success": True, "data": {"continuation": continuation}}
