"""
对话 API 路由（Phase 4）
多轮创作对话 + 任务委派
"""

import json
import os
from datetime import datetime
from pathlib import Path
from fastapi import APIRouter, HTTPException, Request, Depends, Body
from fastapi.responses import StreamingResponse
from loguru import logger

from app.pydantic_models.conversation_models import (
    ConversationSession,
    CreateConversationRequest,
    ChatRequest,
    ChatResponse,
    ExecuteTaskRequest,
    Message,
)
from app.tools.results import display_text
from app.core.turn_control import (
    begin_turn, build_stop_notice, clear_stop, end_turn, is_stop_requested, request_stop,
)
from app.core.plan_view import plan_view, trace_view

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


# DB 引用（启动时注入，由 main.py lifespan 调用 set_db_manager）
_db_mgr = None

# ── 对话历史的窗口与摘要 ──
# 以前每次只把 session.messages[-10:] 送进模型，更早的内容无声消失；
# 40 轮以后的话题等于永久失忆，模型还会以为"我们才聊了几句"。
HISTORY_WINDOW = 10       # 最近这么多条消息保留原文
HISTORY_SUMMARY_TRIGGER = 24   # 超过这么多条才开始压缩（避免短会话也花一次 LLM）
HISTORY_SUMMARY_MAX_CHARS = 1200   # 摘要本身的长度上限


def _proposal_key(proposal) -> str:
    """提案的"计划指纹"：按工具+参数序列算，用于识别同一份计划的重复入队。

    仅按 title 去重是不够的：同一份 4 步计划先后入队两次（title 可能略有差别）时，
    列表里会出现两个 pending 提案，用户各点一次"确认"就会把写操作执行两遍。
    """
    import hashlib

    plan = (getattr(proposal, "params", None) or {}).get("plan") or []
    payload = json.dumps(
        [{"tool": s.get("tool"), "args": s.get("args")} for s in plan if isinstance(s, dict)],
        ensure_ascii=False,
        sort_keys=True,
        default=str,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]


def _merge_proposals(existing: list, incoming: list) -> list:
    """把新提案并入会话提案列表：同一计划指纹只保留一份（保留最新的）。"""
    merged = [p for p in (existing or []) if getattr(p, "status", "") not in ("executed", "cancelled", "failed")]
    seen = {_proposal_key(p) for p in merged}
    for proposal in incoming or []:
        key = _proposal_key(proposal)
        if key in seen:
            continue
        seen.add(key)
        merged.append(proposal)
    return merged


def _role_of(msg) -> str:
    role = getattr(msg, "role", "user")
    return "assistant" if role == "agent" else role


async def _summarize_history(agent, older_messages: list) -> str:
    """把较早的对话压成摘要（保留关键决策、专有名词、用户偏好）。"""
    if not older_messages:
        return ""
    lines = []
    for msg in older_messages:
        role = "用户" if _role_of(msg) == "user" else "助手"
        lines.append(f"{role}: {getattr(msg, 'content', '')}")
    text = "\n".join(lines)[:8000]

    prompt = (
        "把下面的小说创作对话压缩成要点摘要，供后续对话继续使用。\n"
        "必须保留：用户明确提出的设定/偏好/修改指令、已确认的剧情决定、"
        "出现过的角色名与地名（逐字保留，不要改写）、未完成的待办。\n"
        "不要编造原文没有的信息；用中文，条目式，控制在 300 字内。\n\n"
        f"对话：\n{text}"
    )
    llm = getattr(agent, "llm_client", None)
    if llm is None:
        return ""
    try:
        summary = await llm.chat(messages=[{"role": "user", "content": prompt}], temperature=0.3, max_tokens=600)
        return (summary or "").strip()[:HISTORY_SUMMARY_MAX_CHARS]
    except Exception as e:
        logger.warning(f"[对话] 历史摘要生成失败，本次用占位说明: {e}")
        return ""


async def build_model_history(agent, session) -> list[tuple[str, str]]:
    """构造送进模型的历史：滚动摘要 + 最近窗口（+ 显式省略声明）。

    要点（对齐业界做法）：
      - 长会话"先摘要后截断"，而不是直接砍掉；
      - 摘要只对新增的旧消息增量生成，不每次重摘（避免摘要漂移）；
      - 无论能否生成摘要，都要显式告诉模型"更早的消息被省略了"，
        否则模型会把"看不到上下文"误判成"用户的内容有问题"。
    """
    messages = list(session.messages)
    if messages and _role_of(messages[-1]) == "user":
        messages = messages[:-1]   # 本轮用户消息由 graph_input 单独带上

    if len(messages) <= HISTORY_WINDOW:
        return [(_role_of(m), getattr(m, "content", "")) for m in messages]

    recent = messages[-HISTORY_WINDOW:]
    older = messages[:-HISTORY_WINDOW]

    ctx = dict(session.novel_context or {})
    summary = str(ctx.get("history_summary") or "")
    summarized_count = int(ctx.get("history_summarized_count") or 0)

    if len(older) > summarized_count and len(messages) >= HISTORY_SUMMARY_TRIGGER:
        new_part = await _summarize_history(agent, older[summarized_count:])
        if new_part:
            summary = f"{summary}\n{new_part}".strip() if summary else new_part
            ctx["history_summary"] = summary
        ctx["history_summarized_count"] = len(older)
        ctx["history_summary_updated_at"] = datetime.now().isoformat()
        session.novel_context = ctx

    prefix: list[tuple[str, str]] = []
    if summary:
        prefix.append((
            "system",
            f"[会话历史摘要] 更早的 {len(older)} 条消息已压缩，以下是其要点：\n{summary}",
        ))
    else:
        prefix.append((
            "system",
            f"（更早的 {len(older)} 条消息已省略，未生成摘要；如需旧内容请让用户重述要点）",
        ))

    return prefix + [(_role_of(m), getattr(m, "content", "")) for m in recent]


async def attach_long_term_memory(session, query: str) -> None:
    """把长期语义记忆检索结果挂到会话上下文（带来源标记）。

    以前 Tier2 记忆只在章节生成时读、在对话里既不读也不写，等于没有。
    """
    if not query.strip():
        return
    try:
        from app.core.memory import get_memory_manager

        manager = get_memory_manager()
        if manager is None:
            return
        hits = await manager.search_semantic(query=query, project_id=session.project_id, top_k=3)
    except Exception as e:
        logger.warning(f"[对话] 长期记忆检索失败（非致命）: {e}")
        return
    if not hits:
        return

    lines = []
    for hit in hits[:3]:
        content = str(hit.get("content") or "").strip().replace("\n", " ")
        if not content:
            continue
        lines.append(
            f"- {content[:300]}（来源: {hit.get('memory_type') or '长期记忆'}"
            f"{f'，相关度 {hit.get('score'):.2f}' if isinstance(hit.get('score'), (int, float)) else ''}）"
        )
    if lines:
        ctx = dict(session.novel_context or {})
        ctx["long_term_memory"] = "\n".join(lines)
        session.novel_context = ctx


def set_db_manager(db_mgr):
    """注入数据库管理器，并立即从库里加载会话。

    历史 bug：`_load_sessions()` 是在模块导入时调用的（那时 lifespan 还没跑、
    `_db_mgr is None`），于是永远只走 JSON 分支，库里已存的会话加载不出来 ——
    列表里看得到、点进去 404。改成注入后立刻加载一次。
    """
    global _db_mgr
    _db_mgr = db_mgr
    try:
        _load_sessions()
    except Exception as e:
        logger.warning(f"注入 DB 后加载会话失败: {e}")


def _load_sessions():
    """启动时从 SQLite（优先）或 JSON 加载所有会话"""
    global _sessions
    count = 0

    # 优先从 SQLite 加载
    if _db_mgr:
        try:
            from app.db.models import ConversationSessionDB, ConversationMessageDB
            with _db_mgr.get_session() as session:
                rows = session.query(ConversationSessionDB).filter_by(is_active=True).all()
                for row in rows:
                    try:
                        cs = ConversationSession(
                            session_id=row.session_id,
                            project_id=row.project_id,
                            title=row.title,
                            novel_context=row.novel_context or {},
                            created_at=row.created_at,
                            updated_at=row.updated_at,
                            messages=[Message(
                                role=m.role, content=m.content,
                                timestamp=str(m.timestamp), metadata=m.metadata_ or {},
                            ) for m in (row.messages or [])],
                        )
                        _sessions[row.session_id] = cs
                        count += 1
                    except Exception as e:
                        logger.warning(f"加载会话 {row.session_id} 失败: {e}")
                session.expunge_all()
            if count > 0:
                logger.info(f"已从 SQLite 加载 {count} 个持久化会话")
                return
        except Exception as e:
            logger.warning(f"从 SQLite 加载会话失败，回退 JSON: {e}")

    # JSON 回退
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
                count += 1
        logger.info(f"已从 JSON 加载 {count} 个持久化会话")
    except Exception as e:
        logger.warning(f"加载持久化会话失败: {e}")


def _save_session(session: ConversationSession):
    """保存会话到 SQLite（优先），失败回退 JSON"""
    if _db_mgr:
        try:
            from app.db.models import ConversationSessionDB, ConversationMessageDB
            from datetime import datetime as dt
            with _db_mgr.get_session() as s:
                row = s.query(ConversationSessionDB).filter_by(session_id=session.session_id).first()
                if not row:
                    row = ConversationSessionDB(
                        session_id=session.session_id,
                        project_id=session.project_id,
                        created_at=session.created_at if hasattr(session, 'created_at') else dt.now(),
                    )
                    s.add(row)
                row.title = session.title
                row.novel_context = session.novel_context
                row.updated_at = dt.now()
                # 增量写入：以前每次保存都"删掉全部消息 + 只写最后 max_messages 条"，
                # 于是第 51 轮起更早的对话在磁盘上被逐次永久删除（摘要也无从生成）。
                # 现在按 (session_id, timestamp, role) 去重后追加，历史不再被抹掉；
                # 送进模型的窗口另由 build_graph_history 控制。
                existing_keys = {
                    (m.timestamp, m.role, (m.content or "")[:64])
                    for m in s.query(ConversationMessageDB).filter_by(session_id=session.session_id).all()
                }
                for msg in session.messages:
                    key = (
                        msg.timestamp if hasattr(msg, 'timestamp') else dt.now(),
                        msg.role,
                        (msg.content or "")[:64],
                    )
                    if key in existing_keys:
                        continue
                    existing_keys.add(key)
                    row.messages.append(ConversationMessageDB(
                        session_id=session.session_id,
                        role=msg.role, content=msg.content,
                        timestamp=msg.timestamp if hasattr(msg, 'timestamp') else dt.now(),
                        metadata_=getattr(msg, 'metadata', {}) or {},
                    ))
                s.commit()
            return
        except Exception as e:
            logger.warning(f"SQLite 持久化失败，回退 JSON: {e}")

    # JSON 回退
    _SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
    try:
        with open(_session_path(session.session_id), "w", encoding="utf-8") as f:
            json.dump(session.model_dump(mode="json"), f, ensure_ascii=False, default=str)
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
        logger.warning(f"JSON 持久化会话失败: {e}")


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

#: 互斥闸的拒绝文案：所有会**执行**（可能写库/写正文）的入口共用同一句
_TURN_BUSY_DETAIL = "这一轮还在执行中：等它结束，或先用「停止」中断当前这轮再发下一条。"


class _TurnStream(StreamingResponse):
    """断开可能早于首次迭代，也可能发生在发送事件时。两处清理只释放一次。"""

    def __init__(self, session_id, events):
        self._session_id = session_id
        super().__init__(self._iterate(events), media_type="text/event-stream")

    def _release(self):
        if self._session_id:
            session_id, self._session_id = self._session_id, None
            end_turn(session_id)

    async def _iterate(self, events):
        try:
            async for event in events:
                yield event
        finally:
            try:
                await events.aclose()
            finally:
                self._release()

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            try:
                await self.body_iterator.aclose()
            finally:
                self._release()


def _require_turn(session_id: str) -> None:
    """占住这个会话的一轮执行；已被占用就 409（不排队、不静默并行）。

    所有执行入口（`/chat`、`/chat/stream`、`/resume`、`/resume/stream`、
    `/tasks/{id}/execute`）都必须走这里。以前只有 `/chat/stream` 上锁，
    用户点"确认执行"（走 resume）或双击"执行任务"就能和正在跑的那一轮并发，
    同一批写操作各跑一遍（Codex 2026-09 遗留项）。
    """
    if not begin_turn(session_id, getattr(_db_mgr, "db_path", None)):
        raise HTTPException(status_code=409, detail=_TURN_BUSY_DETAIL)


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
    """发送消息（LangGraph Plan-and-Execute + ReAct）"""
    session = _sessions.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="对话不存在")

    # 与 /chat/stream 同一道互斥闸：同一会话同一时刻只跑一轮。以前只有流式入口上锁，
    # 非流式 /chat 能和工作中的那一轮并发——同一批步骤各跑一遍（Codex 2026-09 遗留项）。
    _require_turn(session_id)

    try:
        # 记录用户消息
        user_msg = Message(role="user", content=req.message)
        session.messages.append(user_msg)

        # 首次对话自动用第一句用户消息做标题
        if session.title == "新对话" and len(session.messages) == 1:
            session.title = req.message.strip()[:30]

        # 三层记忆：长期语义记忆检索 + 长会话滚动摘要（替代"只取最近 10 条"）
        await attach_long_term_memory(session, req.message)
        model_history = await build_model_history(agent, session)

        # Agent 使用 LangGraph 图处理
        # 传递 pending task_proposals 作为 checkpoint 丢失时的后备
        response: ChatResponse = await agent.chat_via_graph(
            project_id=session.project_id,
            user_message=req.message,
            history=model_history,
            novel_context=session.novel_context,
            pending_proposals=session.task_proposals,
            session_id=session_id,
            current_chapter=req.chapter_number,
        )

        response.session_id = session_id
        session.messages.append(response.message)
        session.novel_context = response.novel_context or session.novel_context

        # 如果有任务提案（计划等待确认），记录
        # 按"计划指纹"去重（不是按 title）：同一份计划被两次入队会让用户确认两遍＝执行两遍
        session.task_proposals = _merge_proposals(session.task_proposals, response.task_proposals)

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
    finally:
        # 无论正常结束还是报错都要放锁，否则这个会话再也发不出下一条
        end_turn(session_id)


@router.post("/{session_id}/chat/stream")
async def send_message_stream(
    session_id: str,
    req: ChatRequest,
    agent=Depends(get_conversation_agent),
):
    """SSE 流式发送消息（LangGraph Plan-and-Execute 实时流）

    事件类型:
    - intent: 意图分类完成
    - plan: AI 制定了执行计划
    - step_start: 开始执行步骤
    - step_done: 步骤执行完成
    - approval: 等待用户确认（Human-in-the-Loop）
    - result: 最终汇总结果
    - error: 错误
    - done: 流结束
    """
    session = _sessions.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="对话不存在")

    # 会话互斥：同一会话同一时刻只跑一轮。两轮并发会让同一批步骤各跑一遍
    # （重复写正文、重复注册实体），也会让 checkpoint 互相覆盖。
    _require_turn(session_id)

    async def event_stream():
        try:
            # 记录用户消息
            user_msg = Message(role="user", content=req.message)
            session.messages.append(user_msg)

            # 1. 发送意图分类事件
            intent = await agent.classify_intent(req.message, session.messages[:-1])
            yield f"data: {json.dumps({'type': 'intent', 'data': {'intent': intent.intent, 'confidence': intent.confidence}}, ensure_ascii=False)}\n\n"
            # 2. 如果图可用，流式执行
            if agent._graph is not None:
                # 三层记忆：先检索长期语义记忆，再组装上下文，最后压历史
                await attach_long_term_memory(session, req.message)
                novel_context = await agent.assemble_context(session.project_id)
                long_term = (session.novel_context or {}).get("long_term_memory")
                if long_term:
                    novel_context["long_term_memory"] = long_term
                # @ 引用解析：流式路径以前漏了这一步，GUI 用户 @第3章 既不注入内容、
                # 引用了不存在的章节也没有提示（只有非流式路径做了）
                from app.core.user_references import attach_to_context

                novel_context = await attach_to_context(novel_context, req.message, session.project_id)
                session.novel_context = novel_context

                config = {"configurable": {"thread_id": session_id}}
                graph_input = {
                    "project_id": session.project_id,
                    "user_message": req.message,
                    "messages": [],
                    "novel_context": novel_context,
                    # 节点内据此读"用户点了停止"的进程内信号（图运行中不会自动刷新 state）
                    "session_id": session_id,
                    # 用户当前在看的章节：前端随消息带上，规划器据此消歧（"改正文"没指明章节时）
                    "current_chapter": req.chapter_number,
                    # 复用上面这一次分类结果：前端展示的意图 = 实际执行的意图，且省一次 LLM 调用
                    "intent": intent.intent,
                }

                # 注入历史消息：滚动摘要 + 最近窗口（不再只取最后 10 条、更早的无声消失）
                for role, content in await build_model_history(agent, session):
                    graph_input["messages"].append((role, content))

                # 与普通聊天使用同一会话检查点，待确认时不得启动新计划覆盖旧计划。
                snapshot = await agent._graph.aget_state(config)
                if any(getattr(task, "interrupts", ()) for task in (snapshot.tasks or [])):
                    from langgraph.types import Command
                    # 与 agent 层共用同一套判定：短句里的拒绝词才算拒绝，
                    # 否则"不要取消，继续"会被当成取消执行
                    decision = agent.classify_decision(req.message)
                    if decision == agent.DECISION_CONFIRM:
                        graph_input = Command(resume={"approved": True})
                    elif decision == agent.DECISION_REJECT:
                        graph_input = Command(resume={"approved": False})
                    else:
                        graph_input = None

                final_response = ""
                task_proposals = []
                execution_failed = False

                # 使用 astream 获取每个节点的输出
                stopped_by_user = False
                async for event in agent._graph.astream(graph_input, config, stream_mode="updates"):
                    node_name = list(event.keys())[0] if event else ""
                    node_data = event.get(node_name, {})

                    if node_name == "classify_intent":
                        yield f"data: {json.dumps({'type': 'intent', 'data': node_data}, ensure_ascii=False)}\n\n"

                    elif node_name == "make_plan":
                        plan = node_data.get("plan", [])
                        yield f"data: {json.dumps({'type': 'plan', 'data': {'steps': [{'step': s.get('step'), 'tool': s.get('tool'), 'description': s.get('description'), 'permission_level': s.get('permission_level')} for s in plan], 'needs_approval': any(s.get('permission_level', 1) > 1 for s in plan)}}, ensure_ascii=False)}\n\n"

                    elif node_name == "execute_step":
                        current = node_data.get("current_step", 0)
                        plan = node_data.get("plan", [])
                        execution_failed = execution_failed or any(step.get("status") == "error" for step in plan)
                        if current > 0 and plan:
                            step = plan[current - 1]
                            yield f"data: {json.dumps({'type': 'step_done', 'data': {'step': step.get('step'), 'tool': step.get('tool'), 'description': step.get('description'), 'status': step.get('status'), 'result': display_text(step.get('result'))[:500], 'tool_trace': trace_view(step.get('tool_trace'))}}, ensure_ascii=False)}\n\n"
                        if current < len(plan):
                            next_step = plan[current]
                            yield f"data: {json.dumps({'type': 'step_start', 'data': {'step': next_step.get('step'), 'tool': next_step.get('tool'), 'description': next_step.get('description')}}, ensure_ascii=False)}\n\n"

                    elif node_name == "aggregate_response":
                        final_response = node_data.get("final_response", "")
                        yield f"data: {json.dumps({'type': 'result', 'data': {'content': final_response}}, ensure_ascii=False)}\n\n"

                    elif node_name == "chat_reply":
                        final_response = node_data.get("final_response", "")
                        yield f"data: {json.dumps({'type': 'result', 'data': {'content': final_response}}, ensure_ascii=False)}\n\n"

                    # 用户在运行中点"停止"：在**节点边界**收尾，不再继续后续步骤。
                    # 跳出 async for 会取消图的执行（剩余节点不再跑），已完成步骤已在 checkpoint 里。
                    # 文案由服务端确定性生成（说清停在哪一步），不交给模型转述。
                    if is_stop_requested(session_id):
                        stopped_by_user = True
                        stop_notice = build_stop_notice(node_data.get("plan") or [])
                        final_response = stop_notice
                        break

                # 一轮结束：清掉停止标记（不影响下一轮），并让汇报走"停止"文案
                if stopped_by_user:
                    clear_stop(session_id)
                    logger.info(f"[Conversation] 会话 {session_id} 被用户中途停止")

                # 流结束后检查是否有 pending interrupt（interrupt() 导致流提前结束）
                if not final_response:
                    try:
                        state = await agent._graph.aget_state(config)
                        pending_plan = state.values.get("plan", [])
                        has_interrupt = any(
                            hasattr(t, 'interrupts') and t.interrupts
                            for t in (state.tasks or [])
                        )
                        if has_interrupt and pending_plan:
                            task_proposals = [{
                                "intent": state.values.get("intent", ""),
                                "title": f"执行 {len(pending_plan)} 步计划",
                                "description": "\n".join(s.get("description", "") for s in pending_plan),
                                "params": {"plan": pending_plan, "project_id": session.project_id},
                                "status": "pending",
                                "permission": "confirm",
                            }]
                            approval_msg = "以下操作需要确认后执行：\n" + "\n".join(
                                f"{i+1}. {s.get('description', '')}" for i, s in enumerate(pending_plan)
                            )
                            # 保存 task_proposals 到 session（按计划指纹去重，避免同一计划被确认两次）
                            from app.pydantic_models.conversation_models import TaskProposal as TP

                            session.task_proposals = _merge_proposals(
                                session.task_proposals,
                                [TP(
                                    intent=tp["intent"],
                                    title=tp["title"],
                                    description=tp["description"],
                                    params=tp["params"],
                                ) for tp in task_proposals],
                            )
                            ai_msg = Message(role="agent", content=approval_msg)
                            session.messages.append(ai_msg)
                            _save_session(session)
                            yield f"data: {json.dumps({'type': 'approval', 'data': {'message': approval_msg, 'plan': [{'description': s.get('description'), 'tool': s.get('tool')} for s in pending_plan], 'task_proposals': task_proposals}}, ensure_ascii=False)}\n\n"
                    except Exception as e:
                        logger.warning(f"SSE interrupt 检测失败: {e}")

                # 记录 AI 回复
                if final_response:
                    from langgraph.types import Command
                    if isinstance(graph_input, Command):
                        for proposal in session.task_proposals:
                            if proposal.status == "pending":
                                proposal.status = "failed" if execution_failed else ("executed" if graph_input.resume["approved"] else "cancelled")
                    ai_msg = Message(role="agent", content=final_response)
                    session.messages.append(ai_msg)
                    _save_session(session)
                    if stopped_by_user:
                        yield f"data: {json.dumps({'type': 'stopped', 'data': {'message': final_response}}, ensure_ascii=False)}\n\n"
                    yield f"data: {json.dumps({'type': 'result', 'data': {'content': final_response}}, ensure_ascii=False)}\n\n"

            else:
                # 回退：无图时用普通 chat
                novel_context = session.novel_context
                if not novel_context or not novel_context.get("title"):
                    novel_context = await agent.assemble_context(session.project_id)

                response = await agent.chat(
                    project_id=session.project_id,
                    user_message=req.message,
                    history=await build_model_history(agent, session),
                    novel_context=novel_context,
                )
                session.messages.append(response.message)
                _save_session(session)
                yield f"data: {json.dumps({'type': 'result', 'data': {'content': response.message.content}}, ensure_ascii=False)}\n\n"

            yield f"data: {json.dumps({'type': 'done', 'data': {}}, ensure_ascii=False)}\n\n"

        except Exception as e:
            logger.error(f"SSE 流式对话失败: {e}")
            yield f"data: {json.dumps({'type': 'error', 'data': {'message': str(e)}}, ensure_ascii=False)}\n\n"

    return _TurnStream(session_id, event_stream())


@router.post("/{session_id}/stop")
async def stop_turn(session_id: str, agent=Depends(get_conversation_agent)):
    """请求停止本轮执行（dsh 式"打断"）。

    为什么要它：以前只能在**计划确认阶段**拒绝整份计划，一旦开始执行就只能等它跑完。
    现在流式执行会在**节点边界**检查这个标记并收尾，并给出"停在哪一步"的确定性文案。
    """
    db_path = getattr(_db_mgr, "db_path", None)
    if db_path and db_path != ":memory:":
        # 工作进程各自缓存会话。按共享的本轮标识投递，不改写可能已进入下一轮的图。
        try:
            delivered = request_stop(session_id, db_path)
        except OSError as exc:
            logger.exception("停止请求投递失败")
            raise HTTPException(status_code=503, detail="停止请求未送达，请重试") from exc
        if not delivered and not _sessions.get(session_id):
            raise HTTPException(status_code=404, detail="未找到正在执行的会话")
        return {"success": True, "stopping": delivered}

    if not _sessions.get(session_id):
        raise HTTPException(status_code=404, detail="对话不存在")

    request_stop(session_id)
    # 图内也会检查 state.stop_requested：置位后即使不是流式消费路径（例如已确认计划
    # 之后的续跑）也能在下一个节点边界停下。写 checkpoint 失败不影响进程内标记。
    try:
        if getattr(agent, "_graph", None) is not None:
            await agent._graph.aupdate_state(
                {"configurable": {"thread_id": session_id}}, {"stop_requested": True}
            )
    except Exception as e:  # noqa: BLE001
        logger.warning(f"[Conversation] 写入 stop_requested 失败（进程内标记仍生效）: {e}")
    return {"success": True, "stopping": True}


@router.post("/{session_id}/resume")
async def resume_graph(
    session_id: str,
    agent=Depends(get_conversation_agent),
    approved: bool = Body(True, embed=True),
):
    """恢复 LangGraph 图执行（Human-in-the-Loop 确认后）

    当 chat 返回 task_proposals 时，用户确认后调用此端点继续执行。
    """
    session = _sessions.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="对话不存在")

    # 恢复执行同样会写库（执行已确认的计划），必须和 chat 共用同一道互斥闸
    _require_turn(session_id)

    try:
        response: ChatResponse = await agent.resume_with_approval(
            project_id=session.project_id,
            approved=approved,
            novel_context=session.novel_context,
            session_id=session_id,
        )

        response.session_id = session_id
        session.messages.append(response.message)
        session.novel_context = response.novel_context or session.novel_context

        # 确认/拒绝后，更新 session 中提案状态
        for p in session.task_proposals:
            if getattr(p, 'status', '') == 'pending':
                p.status = response.message.metadata.get("execution_status", "failed")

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
            },
        }
    except Exception as e:
        logger.error(f"恢复执行失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        end_turn(session_id)


@router.post("/{session_id}/resume/stream")
async def resume_graph_stream(
    session_id: str,
    agent=Depends(get_conversation_agent),
    approved: bool = Body(True, embed=True),
):
    """SSE 流式恢复图执行，前端实时看到步骤进度"""
    session = _sessions.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="对话不存在")

    # 与 /chat/stream 同一道锁：流式恢复期间不允许再来一轮
    _require_turn(session_id)

    async def event_stream():
        try:
            async for event in agent.resume_with_approval_stream(
                project_id=session.project_id,
                approved=approved,
                session_id=session_id,
            ):
                if event["type"] == "result":
                    ai_msg = Message(role="agent", content=event["data"]["content"])
                    session.messages.append(ai_msg)
                    # 更新提案状态
                    for p in session.task_proposals:
                        if getattr(p, 'status', '') == 'pending':
                            p.status = event["data"].get("execution_status", "failed")
                    _save_session(session)
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
        except Exception:
            logger.exception("恢复对话流失败")
            yield 'data: {"type":"error","data":{"message":"执行结果未确认，请核对计划记录"}}\n\n'

    return _TurnStream(session_id, event_stream())


def _claim_task(session_id, task_id, project_id, params, proposal):
    """先提交唯一领取记录。已完成返回原回执，未知结果保留供核对。"""
    from hashlib import sha256
    from sqlalchemy.dialects.sqlite import insert
    from app.db.models import TaskExecutionDB
    if not hasattr(_db_mgr, "get_session"):
        return None
    digest = sha256(json.dumps(params or {}, sort_keys=True).encode()).hexdigest()
    with _db_mgr.get_session() as db:
        key = (session_id, task_id)
        if proposal and proposal.status in ("pending", "approved"):
            claimed = db.execute(insert(TaskExecutionDB).values(
                session_id=session_id, task_id=task_id, project_id=project_id, request_hash=digest
            ).on_conflict_do_nothing())
            if claimed.rowcount == 1:
                return None
        record = db.get(TaskExecutionDB, key)
        if record is None:
            return None
        if record.project_id != project_id or record.request_hash != digest:
            raise HTTPException(status_code=409, detail="任务目标或参数已改变，请重新生成提案")
        if record.response is None:
            raise HTTPException(status_code=409, detail="上次任务执行结果未确认，请先核对已保存内容，禁止重复执行")
        return record.response


def _finish_task(session_id, task_id, response):
    from app.db.models import TaskExecutionDB
    from fastapi.encoders import jsonable_encoder
    if hasattr(_db_mgr, "get_session"):
        with _db_mgr.get_session() as db:
            record = db.get(TaskExecutionDB, (session_id, task_id))
            record.response = jsonable_encoder(response)
    return response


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

    _require_turn(session_id)
    try:
        params = req.params if req else None
        # 生效参数 = 提案自带参数 + 本次覆盖参数；只哈希请求里的 params 会让
        # "先带参执行、再不带参重试"把同一提案误判成"参数已改变"。
        effective_params = dict(proposal.params or {}) if proposal else {}
        if params:
            effective_params.update(params)
        cached = _claim_task(session_id, task_id, session.project_id, effective_params, proposal)
        if cached is not None:
            if proposal:
                data = cached["data"]
                proposal.status = data["status"]
                proposal.result = data.get("result", {"message": data.get("message", "")})
            return cached
        if not proposal:
            raise HTTPException(status_code=404, detail="任务提案不存在")
        if proposal.status not in ("pending", "approved"):
            raise HTTPException(status_code=400, detail=f"任务状态为 {proposal.status}，无法执行")

        if params:
            proposal.params.update(params)
        proposal.status = "approved"
        try:
            pending = False
            if agent._graph is not None:
                state = await agent._graph.aget_state({"configurable": {"thread_id": session_id}})
                pending = any(getattr(task, "interrupts", None) for task in (state.tasks or []))
            if pending:
                response = await agent.resume_with_approval(
                    project_id=session.project_id, approved=True,
                    novel_context=session.novel_context, session_id=session_id,
                )
                proposal.status = response.message.metadata.get("execution_status", "failed")
                proposal.result = {"message": response.message.content}
                payload = proposal.result
            else:
                # 无 pending interrupt 时才走最终回退，恢复失败不得再次派发。
                result = await agent.execute_task(project_id=session.project_id, task=proposal)
                proposal.status = "executed" if result.get("status") == "executed" else "failed"
                proposal.result = result
                payload = {"result": result}
            receipt = _finish_task(session_id, task_id, {
                "success": proposal.status == "executed",
                "data": {"task_id": task_id, "status": proposal.status, **payload},
            })
            _save_session(session)
            return receipt
        except Exception as e:
            proposal.status = "failed"
            logger.exception("任务执行结果未确认，禁止自动重放")
            raise HTTPException(status_code=500, detail="任务结果未确认，请先核对已保存内容") from e
    finally:
        end_turn(session_id)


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


@router.get("/{session_id}/plan")
async def get_plan(session_id: str, request: Request = None):
    """获取会话当前持久化的计划（跨轮可见，刷新页面后仍在）。

    为什么需要：计划一直存在 LangGraph checkpoint 里，但过去只在本轮的 SSE 事件里
    出现过。刷新页面或切走再回来，界面上没有任何"上一轮做到哪一步"的痕迹。
    这里只读 checkpoint，不修改状态；结果字段一律截断（步骤结果里可能是整章正文）。
    """
    session = _sessions.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="对话不存在")

    graph = getattr(request.app.state, "conversation_graph", None) if request else None
    if graph is None:
        raise HTTPException(status_code=503, detail="LangGraph 图未初始化")

    try:
        snapshot = await graph.aget_state({"configurable": {"thread_id": session_id}})
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"计划查询失败: {e}")

    # 待确认状态不在 state 通道里，只能从任务的中断信息判断
    has_interrupt = any(
        getattr(task, "interrupts", ()) for task in ((snapshot.tasks if snapshot else None) or [])
    )
    return {
        "success": True,
        "data": plan_view(snapshot.values if snapshot else None, has_interrupt=has_interrupt),
    }


@router.get("/projects/{project_id}")
async def list_conversations(project_id: str):
    """列出项目下的所有对话（最新在前）"""
    project_sessions = sorted(
        [
            {
                "session_id": s.session_id,
                "title": s.title,
                "message_count": len(s.messages),
                "created_at": str(s.created_at),
                "updated_at": str(s.updated_at),
            }
            for s in _sessions.values()
            if s.project_id == project_id
        ],
        key=lambda x: str(x["updated_at"]) or str(x["created_at"]),
        reverse=True,
    )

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
