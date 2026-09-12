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
from app.core.text_budget import fit_text

router = APIRouter(tags=["writing-assist"])

# 续写上下文只用末尾这么多字符（足够延续语气与场景，又不会让每次补全都变贵）
CONTINUE_PREFIX_LIMIT = 2000


class ContinueWritingRequest(BaseModel):
    """续写请求：prefix 是光标之前的文本，suffix 可选（用于中间填充）"""

    prefix: str = Field(min_length=1, description="光标之前的正文")
    suffix: str = Field(default="", description="光标之后的正文（可选，给空则纯续写）")
    max_tokens: int = Field(default=400, ge=32, le=2000, description="续写长度上限")
    project_id: Optional[str] = Field(default=None, description="带设定续写时必填")
    use_context: bool = Field(
        default=False,
        description="True=带着总纲/设定/角色续写（更贴合本书，走 chat）；False=纯 FIM 补全（更快更便宜，但不知道设定）",
    )


def _build_context_prompt(prefix: str, constraints: str, target: int) -> str:
    return f"""你是小说续写助手。作者写到一半卡住了，请沿着下面这段文字继续往下写。

## 设定与大纲（必须遵守，不得违背）
{constraints or '（暂无设定，按上文自行延续）'}

## 已有正文（请从这里接着往下写，不要重复已有内容）
{prefix}

## 要求
- 只输出接下来的正文，不要解释、不要复述上文、不要写标题或小标题
- 保持同一人称、时态与文风，延续当前场景、人物与冲突
- 不得引入设定里没有的新角色或新规则（需要新角色时沿用已有的或用在场的角色）
- 长度约 {target} 字，结尾留一个能继续写的钩子"""


async def _continue_with_context(client: LLMClient, body: ContinueWritingRequest, db) -> str:
    """带设定续写：把总纲/世界设定当作硬约束交给模型（与 FIM 的区别就在这里）。"""
    from app.services.writing_context import load_project_constraints

    try:
        constraints = fit_text(load_project_constraints(db, body.project_id), 4000, "设定")
    except Exception as e:
        logger.error(f"[续写] 读取项目设定失败，拒绝冒充带设定续写: {e}")
        raise HTTPException(status_code=503, detail=f"项目设定读取失败，未执行续写：{e}")

    prompt = _build_context_prompt(body.prefix[-CONTINUE_PREFIX_LIMIT:], constraints, body.max_tokens)
    text = await client.chat(
        messages=[{"role": "user", "content": prompt}],
        temperature=0.8,
        max_tokens=max(256, min(body.max_tokens * 2, 4000)),
    )
    return text.strip()


@router.post("/continue")
async def continue_writing(body: ContinueWritingRequest, request: Request):
    """POST /api/v1/ai/continue —— 按前缀续写一段正文

    两种模式：
      - use_context=False：FIM 补全，只吃前缀文本，快且便宜，但不知道本书设定
      - use_context=True：带总纲/世界设定/角色续写，更贴合本书（默认由前端勾选）
    """
    client: Optional[LLMClient] = getattr(request.app.state, "llm_client", None)
    if client is None or not hasattr(client, "fim_completion"):
        raise HTTPException(status_code=503, detail="LLM 客户端未初始化，无法续写")

    prefix = body.prefix[-CONTINUE_PREFIX_LIMIT:]
    try:
        if body.use_context:
            if not body.project_id:
                raise HTTPException(status_code=422, detail="带设定续写需要 project_id")
            db = getattr(request.app.state, "db", None)
            continuation = await _continue_with_context(client, body, db)
        else:
            continuation = await client.fim_completion(
                prompt=prefix,
                suffix=body.suffix,
                max_tokens=body.max_tokens,
            )
    except HTTPException:
        raise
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

    if not continuation:
        raise HTTPException(status_code=502, detail="模型未返回续写内容，请重试")

    logger.info(f"[续写] project={body.project_id} mode={'context' if body.use_context else 'fim'} 生成 {len(continuation)} 字")
    return {"success": True, "data": {"continuation": continuation, "mode": "context" if body.use_context else "fim"}}
