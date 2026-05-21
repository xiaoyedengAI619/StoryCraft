"""
对话 API 路由（Phase 4）
多轮创作对话 + 任务委派
"""

import json
import os
from pathlib import Path
from fastapi import APIRouter, HTTPException, Request, Depends, Body
from loguru import logger

from app.models.conversation_models import (
    ConversationSession,
    CreateConversationRequest,
    ChatRequest,
    ChatResponse,
    ExecuteTaskRequest,
    Message,
)

router = APIRouter(prefix="/api/v1/conversations", tags=["conversations"])

# 持久化存储路径
_SESSIONS_DIR = Path("./data/conversations")

# 内存缓存
_sessions: dict[str, ConversationSession] = {}


def _sessions_file() -> Path:
    """获取会话索引文件路径"""
    return _SESSIONS_DIR / "_index.json"


def _session_path(session_id: str) -> Path:
    return _SESSIONS_DIR / f"{session_id}.json"


def _load_sessions():
    """启动时从磁盘加载所有会话"""
    global _sessions
    _SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
    index_file = _sessions_file()
    if not index_file.exists():
        return
    try:
        with open(index_file, "r", encoding="utf-8") as f:
            session_ids = json.load(f)
        for sid in session_ids:
            sp = _session_path(sid)
            if sp.exists():
                with open(sp, "r", encoding="utf-8") as f:
                    data = json.load(f)
                _sessions[sid] = ConversationSession(**data)
        logger.info(f"已加载 {len(_sessions)} 个持久化会话")
    except Exception as e:
        logger.warning(f"加载持久化会话失败: {e}")


def _save_session(session: ConversationSession):
    """保存单个会话到磁盘"""
    _SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
    try:
        with open(_session_path(session.session_id), "w", encoding="utf-8") as f:
            json.dump(session.model_dump(mode="json"), f, ensure_ascii=False, default=str)
        # 更新索引
        index_file = _sessions_file()
        session_ids = []
        if index_file.exists():
            with open(index_file, "r", encoding="utf-8") as f:
                session_ids = json.load(f)
        if session.session_id not in session_ids:
            session_ids.append(session.session_id)
        with open(index_file, "w", encoding="utf-8") as f:
            json.dump(session_ids, f)
    except Exception as e:
        logger.warning(f"持久化会话失败: {e}")


def _delete_session_file(session_id: str):
    """删除磁盘上的会话"""
    try:
        sp = _session_path(session_id)
        if sp.exists():
            sp.unlink()
        index_file = _sessions_file()
        if index_file.exists():
            with open(index_file, "r", encoding="utf-8") as f:
                session_ids = json.load(f)
            session_ids = [s for s in session_ids if s != session_id]
            with open(index_file, "w", encoding="utf-8") as f:
                json.dump(session_ids, f)
    except Exception as e:
        logger.warning(f"删除持久化会话失败: {e}")


# 启动时加载
_load_sessions()


# ── 依赖注入 ──

def get_conversation_agent(request: Request):
    agent = getattr(request.app.state, "conversation_agent", None)
    if not agent:
        raise HTTPException(status_code=503, detail="对话 Agent 未初始化")
    return agent


# ── 路由 ──

@router.post("")
async def create_conversation(
    req: CreateConversationRequest,
    agent=Depends(get_conversation_agent),
):
    """创建新对话"""
    try:
        # 预装配小说上下文
        novel_context = await agent.assemble_context(req.project_id)

        session = ConversationSession(
            project_id=req.project_id,
            title=req.title or f"创作讨论 - {novel_context.get('title', '新对话')}",
            novel_context=novel_context,
        )

        _sessions[session.session_id] = session
        _save_session(session)
        logger.info(f"对话已创建: {session.session_id}")

        return {
            "success": True,
            "data": {
                "session_id": session.session_id,
                "title": session.title,
                "project_id": session.project_id,
                "novel_context": {
                    "title": novel_context.get("title", ""),
                    "genre": novel_context.get("genre", ""),
                    "character_count": len(novel_context.get("characters", [])),
                    "chapter_count": len(novel_context.get("recent_chapters", [])),
                },
            },
        }
    except Exception as e:
        logger.error(f"创建对话失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/{session_id}/chat")
async def send_message(
    session_id: str,
    req: ChatRequest,
    agent=Depends(get_conversation_agent),
):
    """发送消息"""
    session = _sessions.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="对话不存在")

    try:
        # 记录用户消息
        user_msg = Message(role="user", content=req.message)
        session.messages.append(user_msg)

        # Agent 生成回复
        response: ChatResponse = await agent.chat(
            project_id=session.project_id,
            user_message=req.message,
            history=session.messages[:-1],  # 不含刚添加的这条
            novel_context=session.novel_context,
        )

        # 记录 Agent 回复
        response.session_id = session_id
        session.messages.append(response.message)
        session.novel_context = response.novel_context or session.novel_context

        # 如果有任务提案，记录
        for proposal in response.task_proposals:
            session.task_proposals.append(proposal)

        # 控制消息数量
        if len(session.messages) > session.max_messages:
            session.messages = session.messages[-session.max_messages:]

        _save_session(session)

        return {
            "success": True,
            "data": {
                "session_id": session_id,
                "message": {
                    "role": response.message.role,
                    "content": response.message.content,
                    "timestamp": str(response.message.timestamp),
                },
                "task_proposals": [
                    {
                        "task_id": p.task_id,
                        "intent": p.intent,
                        "title": p.title,
                        "description": p.description,
                        "params": p.params,
                        "status": p.status,
                        "permission": agent.get_permission(p.intent),
                    }
                    for p in response.task_proposals
                ],
            },
        }
    except Exception as e:
        logger.error(f"对话失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/{session_id}/tasks/{task_id}/execute")
async def execute_task(
    session_id: str,
    task_id: str,
    req: ExecuteTaskRequest = None,
    agent=Depends(get_conversation_agent),
):
    """执行已确认的任务"""
    session = _sessions.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="对话不存在")

    # 查找任务提案
    proposal = None
    for p in session.task_proposals:
        if p.task_id == task_id:
            proposal = p
            break

    if not proposal:
        raise HTTPException(status_code=404, detail="任务提案不存在")

    if proposal.status not in ("pending", "approved"):
        raise HTTPException(status_code=400, detail=f"任务状态为 {proposal.status}，无法执行")

    try:
        # 合并用户提供的参数
        if req and req.params:
            proposal.params.update(req.params)

        # 更新状态
        proposal.status = "approved"

        # 执行任务
        result = await agent.execute_task(
            project_id=session.project_id,
            task=proposal,
        )

        proposal.status = "executed" if result.get("status") == "executed" else "failed"
        proposal.result = result
        _save_session(session)

        return {
            "success": True,
            "data": {
                "task_id": task_id,
                "status": proposal.status,
                "result": result,
            },
        }
    except Exception as e:
        proposal.status = "failed"
        logger.error(f"任务执行失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/{session_id}/history")
async def get_history(session_id: str):
    """获取对话历史"""
    session = _sessions.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="对话不存在")

    return {
        "success": True,
        "data": {
            "session_id": session.session_id,
            "title": session.title,
            "project_id": session.project_id,
            "messages": [
                {
                    "role": m.role,
                    "content": m.content,
                    "timestamp": str(m.timestamp),
                }
                for m in session.messages
            ],
            "task_proposals": [
                {
                    "task_id": p.task_id,
                    "intent": p.intent,
                    "title": p.title,
                    "description": p.description,
                    "status": p.status,
                    "result": p.result,
                }
                for p in session.task_proposals
            ],
        },
    }


@router.get("/projects/{project_id}")
async def list_conversations(project_id: str):
    """列出项目下的所有对话"""
    project_sessions = [
        {
            "session_id": s.session_id,
            "title": s.title,
            "message_count": len(s.messages),
            "created_at": str(s.created_at),
            "updated_at": str(s.updated_at),
        }
        for s in _sessions.values()
        if s.project_id == project_id
    ]

    return {
        "success": True,
        "data": project_sessions,
    }


@router.delete("/{session_id}")
async def delete_conversation(session_id: str):
    """删除对话"""
    if session_id not in _sessions:
        raise HTTPException(status_code=404, detail="对话不存在")

    del _sessions[session_id]
    _delete_session_file(session_id)
    return {"success": True, "message": "对话已删除"}
