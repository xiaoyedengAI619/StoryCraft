"""
三层记忆管理器 — Tier 1 (State) + Tier 1.5 (SessionSummary) + Tier 2 (ChromaDB) + Tier 3 (SQLite)

记忆隔离模型:
  scope=project:  项目级隔离（project_id 必填）
  scope=user:     用户级（user_id 必填）
  scope=global:   公共知识库（无限制）

Tier 1:   LangGraph State — 短期会话记忆（单次会话）
Tier 1.5: SessionSummaryBuffer — 渐进式压缩缓冲（对话 > 80 轮触发）
Tier 2:   ChromaDB — 长期语义记忆（5 个 Collection）
Tier 3:   SQLite — 长期结构化记忆（16 张表）
"""

from typing import Any, Optional
from datetime import datetime
from loguru import logger


# ══════════════════════════════════════════════
# 统一标签 Schema
# ══════════════════════════════════════════════

class MemoryTagSchema:
    """所有长期记忆 chunk 的统一标签结构——禁止无标签裸存"""

    def __init__(
        self,
        memory_type: str,
        scope: str = "project",
        *,
        project_id: str = "",
        user_id: str = "default",
        entity_names: list[str] | None = None,
        chapter_range: str = "",
        event_type: str = "",
        importance: str = "minor",
        source: str = "",
        custom_tags: list[str] | None = None,
    ):
        self.memory_type = memory_type
        self.scope = scope
        self.timestamp = datetime.now().isoformat()
        self.project_id = project_id
        self.user_id = user_id
        self.entity_names = entity_names or []
        self.chapter_range = chapter_range
        self.event_type = event_type
        self.importance = importance
        self.source = source
        self.custom_tags = custom_tags or []

        if not memory_type or not scope:
            raise ValueError("memory_type 和 scope 为必填标签")

    def to_dict(self) -> dict:
        return {
            "memory_type": self.memory_type,
            "scope": self.scope,
            "timestamp": self.timestamp,
            "project_id": self.project_id,
            "user_id": self.user_id,
            "entity_names": self.entity_names,
            "chapter_range": self.chapter_range,
            "event_type": self.event_type,
            "importance": self.importance,
            "source": self.source,
            "custom_tags": self.custom_tags,
        }

    def to_filter(self) -> dict:
        """转换为 ChromaDB where 过滤条件"""
        f = {
            "memory_type": self.memory_type,
            "scope": self.scope,
        }
        if self.project_id:
            f["project_id"] = self.project_id
        if self.user_id:
            f["user_id"] = self.user_id
        return f


# ── 记忆类型枚举 ──

MEMORY_TYPES = {
    "chapter_content": "章节正文",
    "entity_history": "实体变更历史",
    "session_summary": "会话摘要",
    "writing_pattern": "写作模式片段",
    "prompt_fragment": "Prompt 片段",
    "reference_material": "参考资料",
    "user_preference": "用户偏好",
    "quality_review": "质量审查记录",
}

# ── 事件类型枚举 ──

EVENT_TYPES = {
    "character_introduced": "角色登场",
    "character_developed": "角色发展",
    "relationship_changed": "关系变化",
    "foreshadowing_planted": "伏笔种植",
    "foreshadowing_resolved": "伏笔回收",
    "location_added": "地点新增",
    "item_added": "物品新增",
    "setting_modified": "设定修改",
}


# ══════════════════════════════════════════════
# Tier 1.5: 会话摘要缓冲
# ══════════════════════════════════════════════

def count_user_turns(messages: list) -> int:
    """统计对话轮数（每轮 = user + assistant）"""
    count = 0
    for msg in messages:
        if isinstance(msg, tuple) and msg[0] == "user":
            count += 1
        elif hasattr(msg, "type") and msg.type == "human":
            count += 1
    return count


def format_messages_for_summary(messages: list, max_chars: int = 3000) -> str:
    """将消息列表格式化为摘要输入"""
    lines = []
    total = 0
    for msg in messages:
        if isinstance(msg, tuple):
            role, content = msg[0], str(msg[1])
        elif hasattr(msg, "content"):
            role = getattr(msg, "type", "unknown")
            content = str(msg.content)
        else:
            continue
        line = f"[{role}] {content[:200]}"
        total += len(line)
        if total > max_chars:
            lines.append("…(截断)")
            break
        lines.append(line)
    return "\n".join(lines)


class SessionSummaryBuffer:
    """Tier 1.5: 渐进式压缩对话历史

    512K 窗口下阈值大幅放宽：> 80 轮才触发首次压缩。
    压缩只在 LangGraph 节点间执行，禁止在 ReAct 循环内压缩。
    """

    MAX_RECENT_ROUNDS = 5        # 最近保留完整原文
    COMPRESS_THRESHOLD = 80      # 超过此轮数触发首次压缩（512K 窗口）
    SUMMARY_MAX_TOKENS = 500     # 单次摘要上限（tokens）

    def __init__(self, llm=None):
        self.llm = llm

    def needs_compression(self, messages: list) -> bool:
        """检查是否需要压缩"""
        return count_user_turns(messages) > self.COMPRESS_THRESHOLD

    async def compress(self, state: dict) -> dict:
        """
        三区渐进式压缩对话历史（对齐三层记忆压缩设计）

        三区模型:
          Zone 1: 最近 5 轮 — 保留完整原文
          Zone 2: 第 6-15 轮 — 压缩为单次摘要 (≤500 tokens)
          Zone 3: 第 16+ 轮 — 递归压缩旧摘要

        返回 dict 用于更新 LangGraph State:
          {summary_stack: [...], messages: [...]}
        """
        messages = state.get("messages", [])
        total_rounds = count_user_turns(messages)

        if total_rounds <= self.COMPRESS_THRESHOLD:
            return {}

        # Zone 1: 最近 5 轮完整保留
        recent_count = self.MAX_RECENT_ROUNDS * 2  # user+assistant 交替
        recent = messages[-recent_count:] if len(messages) > recent_count else messages

        # Zone 2 + Zone 3: 旧消息
        old = messages[:-recent_count] if len(messages) > recent_count else []
        if not old:
            return {}

        old_text = format_messages_for_summary(old)

        # Zone 2: 压缩旧消息为摘要
        summary = f"[摘要 {datetime.now().strftime('%H:%M')}] 前 {total_rounds - self.MAX_RECENT_ROUNDS} 轮:\n{old_text[:self.SUMMARY_MAX_TOKENS * 4]}"
        if self.llm:
            try:
                summary = await self.llm.generate(
                    prompt=f"将以下对话历史压缩为 ≤{self.SUMMARY_MAX_TOKENS} tokens 的摘要，保留关键决策、修改指令、用户偏好:\n{old_text}",
                )
            except Exception as e:
                logger.warning(f"[Memory] 摘要生成失败，使用原始截断: {e}")

        # Zone 3: 递归合并旧摘要栈
        existing = state.get("summary_stack", [])
        if len(existing) >= 2:
            merged = f"[合并] {existing[0][:200]}... | {existing[1][:200]}..."
            if self.llm:
                try:
                    merged = await self.llm.generate(
                        prompt=f"合并以下两份摘要为 ≤300 tokens:\n[A] {existing[0]}\n[B] {existing[1]}"
                    )
                except Exception:
                    pass
            existing = [merged] + existing[2:]

        logger.info(
            f"[Memory] 三区压缩: {total_rounds} 轮 → "
            f"Zone1({self.MAX_RECENT_ROUNDS}轮原文) + "
            f"Zone2/3({len(existing) + 1}层摘要)"
        )

        return {
            "summary_stack": existing + [summary],
            "messages": recent,
        }

    async def finalize(self, state: dict) -> str:
        """会话结束：将摘要栈合并为最终摘要，供 ChromaDB 存储"""
        stack = state.get("summary_stack", [])
        if not stack:
            return ""
        if len(stack) == 1:
            return stack[0]

        full = "\n---\n".join(stack)
        if self.llm and len(full) > 1000:
            try:
                return await self.llm.generate(
                    prompt=f"将以下会话摘要栈合并为一份 ≤800 tokens 的最终摘要:\n{full}"
                )
            except Exception:
                pass
        return full


# ══════════════════════════════════════════════
# Tier 2+3: MemoryManager（统一入口）
# ══════════════════════════════════════════════

class MemoryManager:
    """三层记忆统一管理器

    Tier 1:  LangGraph State（由 graph checkpoint 管理）
    Tier 1.5: SessionSummaryBuffer（摘要缓冲）
    Tier 2:  ChromaDB（语义记忆，待集成 RAGEngine）
    Tier 3:  SQLite（结构化记忆，待集成 DBManager）
    """

    def __init__(self, chroma_client=None, db_manager=None, llm=None):
        # 注意：main.py 注入的是 chromadb.PersistentClient（client，不是 collection）。
        # 此前 store_semantic/search_semantic 直接调用 self.chroma.add(collection_name=...)
        # 与 self.chroma.query(collection_name=...)，而 chromadb 的 Client **没有** add/query 方法
        # （只有 get_or_create_collection 等），因此每次写入/查询都抛 AttributeError 并被
        # except Exception 吞掉 —— Tier 2 语义记忆实际上是静默空操作。
        # 正确做法：保存 client，按名解析出 collection 后再操作。
        self.chroma = chroma_client
        self.db = db_manager
        self.llm = llm
        self.summary_buffer = SessionSummaryBuffer(llm=llm)

    def _resolve_collection(self, collection_name: str):
        """按名解析（必要时创建）ChromaDB collection。

        chromadb 的 get_or_create_collection 幂等，因此可在每次读写时安全调用。
        """
        if self.chroma is None:
            return None
        return self.chroma.get_or_create_collection(name=collection_name)

    # ── Tier 2: ChromaDB 语义存储 ──

    async def store_semantic(
        self,
        content: str,
        tags: MemoryTagSchema,
        embedding: list[float] | None = None,
    ) -> str:
        """存入 ChromaDB 长期语义记忆（标签必填）"""
        if not tags.memory_type or not tags.scope:
            raise ValueError("memory_type 和 scope 为必填标签")

        if self.chroma is None:
            logger.debug(f"[Memory] ChromaDB 未注入，跳过存储: {tags.memory_type}")
            return ""

        try:
            # ChromaDB 不接受空列表作为 metadata 值
            # （报错：Expected metadata list value for key 'entity_names' to be non-empty），
            # 而 MemoryTagSchema 的 entity_names / custom_tags 默认就是 []，
            # 因此不加处理时**任何**未显式传这两个字段的写入都会失败，
            # 且异常被下面的 except 吞掉，表现为 Tier 2 静默失效。
            metadata = {
                k: v
                for k, v in tags.to_dict().items()
                if not (isinstance(v, list) and len(v) == 0)
            }
            collection_name = self._collection_for(tags.memory_type)
            doc_id = f"{tags.project_id}_{tags.memory_type}_{datetime.now().timestamp():.0f}"

            coll = self._resolve_collection(collection_name)
            if coll is None:
                logger.debug(f"[Memory] ChromaDB 未注入，跳过存储: {tags.memory_type}")
                return ""

            # 未显式给向量时，用共享的 multilingual 模型生成。
            # 若省略 embeddings，chromadb 会落到内置的**英文** ONNX 模型，
            # 而 _collection_for() 建集合时也没配 embedding_function，
            # 结果是中文记忆用英文模型编码，检索质量很差。
            if not embedding:
                from app.rag.embeddings import embed_texts
                embedding = embed_texts([content])[0]

            coll.add(
                ids=[doc_id],
                documents=[content],
                embeddings=[embedding],
                metadatas=[metadata],
            )

            logger.debug(f"[Memory] ChromaDB 存储: {tags.memory_type} → {collection_name}")
            return doc_id
        except Exception as e:
            logger.error(f"[Memory] ChromaDB 存储失败: {e}")
            return ""

    async def search_semantic(
        self,
        query: str,
        memory_type: str = "",
        project_id: str = "",
        scope: str = "project",
        top_k: int = 5,
    ) -> list[dict]:
        """从 ChromaDB 语义搜索长期记忆（两阶段：标签过滤 → 语义搜索）

        强制隔离校验：
        - Collection A/B (project_chapters/project_entities): project_id 必传
        - Collection D (user_profile): user_id 必传
        """
        if self.chroma is None:
            return []

        try:
            collection_name = self._collection_for(memory_type) if memory_type else "project_chapters"

            # 强制隔离校验
            if collection_name in ("project_chapters", "project_entities"):
                if not project_id:
                    raise ValueError(f"[Memory] {collection_name} 必须指定 project_id")
            if collection_name == "user_profile":
                # 这里必须校验 **user_id**：原实现误用了 project_id，
                # 结果"有项目没用户"能通过校验、而"有用户没项目"反而被拒，
                # 一旦该集合被启用就会拿错隔离键（返回空或串数据）。
                if not self.user_id:
                    raise ValueError("[Memory] user_profile 必须指定 user_id")

            # Stage 1: 标签过滤
            # ChromaDB 的 where 顶层只允许 **一个** 操作符：
            # 平铺多个 key 会报 "Expected where to have exactly one operator"，
            # 因此多条件必须用 $and 包裹。此前这里平铺了 scope/project_id/memory_type，
            # 只要带 memory_type 就必然查询失败并被 except 吞成 []。
            conditions = [{"scope": scope}]
            if project_id:
                conditions.append({"project_id": project_id})
            if memory_type:
                conditions.append({"memory_type": memory_type})
            where = conditions[0] if len(conditions) == 1 else {"$and": conditions}

            coll = self._resolve_collection(collection_name)
            if coll is None:
                return []

            # Stage 2: 语义搜索（显式传向量，与 store_semantic 同一 multilingual 模型）
            from app.rag.embeddings import embed_texts
            query_embedding = embed_texts([query])[0]

            results = coll.query(
                query_embeddings=[query_embedding],
                n_results=top_k,
                where=where,
            )
            return self._format_chroma_results(results)
        except ValueError as e:
            # 隔离校验失败/参数不合法属于**调用方错误**，必须抛出去。
            # 原实现被下面那个宽泛的 except 吞成"返回空列表"，
            # 于是"隔离校验"在外部完全看不出来 —— 越权查询只是安静地拿不到数据。
            logger.error(f"[Memory] 检索参数不合法（隔离校验）: {e}")
            raise
        except Exception as e:
            logger.error(f"[Memory] ChromaDB 搜索失败: {e}")
            return []

    # ── Tier 3: SQLite 结构化查询 ──

    async def get_entity(self, project_id: str, entity_name: str) -> dict | None:
        """从 SQLite 查询实体"""
        if self.db is None:
            return None
        try:
            from app.db.models import Entity as EntityModel
            with self.db.get_session() as session:
                entity = (
                    session.query(EntityModel)
                    .filter_by(project_id=project_id, name=entity_name)
                    .first()
                )
                if entity:
                    return {
                        "entity_id": entity.entity_id,
                        "name": entity.name,
                        "type": entity.entity_type,
                        "description": entity.description,
                    }
        except Exception as e:
            logger.error(f"[Memory] 实体查询失败: {e}")
        return None

    async def get_outline(self, project_id: str) -> dict | None:
        """从 SQLite 查询大纲"""
        if self.db is None:
            return None
        try:
            from app.db.models import Outline as OutlineModel
            with self.db.get_session() as session:
                outline = (
                    session.query(OutlineModel)
                    .filter_by(project_id=project_id)
                    .order_by(OutlineModel.version.desc())
                    .first()
                )
                if outline:
                    return {
                        "outline_id": outline.outline_id,
                        "content": outline.content,
                        "version": outline.version,
                    }
        except Exception as e:
            logger.error(f"[Memory] 大纲查询失败: {e}")
        return None

    # ── 会话生命周期 ──

    async def build_context(
        self, project_id: str, chapter_number: int, budget_tokens: int | None = None
    ) -> str:
        """按预算组装上下文（默认取模型窗口的 20%，见 app/core/read_budget.py）

        组装内容：大纲 + 设定 + 角色卡 + 前 N 章摘要
        """
        if budget_tokens is None:
            from app.core.read_budget import context_window

            budget_tokens = context_window() // 5
        parts = []

        # 大纲
        outline = await self.get_outline(project_id)
        if outline:
            parts.append(f"## 大纲\n{outline.get('content', '')[:5000]}")

        # 实体列表
        from app.db.models import Entity as EntityModel
        if self.db:
            try:
                with self.db.get_session() as session:
                    entities = (
                        session.query(EntityModel)
                        .filter_by(project_id=project_id)
                        .all()
                    )
                    if entities:
                        char_lines = []
                        for e in entities[:20]:
                            char_lines.append(
                                f"- {e.name} ({e.entity_type}): {e.description or '无描述'}"
                            )
                        parts.append(f"## 实体 ({len(entities)} 个)\n" + "\n".join(char_lines))
            except Exception:
                pass

        # 近期章节
        try:
            recent = await self.search_semantic(
                query=f"第{chapter_number}章上下文",
                memory_type="chapter_content",
                project_id=project_id,
                top_k=5,
            )
            if recent:
                chapters_text = "\n".join(
                    f"[{r.get('metadata', {}).get('chapter_number', '?')}] {r['content'][:300]}"
                    for r in recent
                )
                parts.append(f"## 最近章节\n{chapters_text}")
        except Exception:
            pass

        return "\n\n".join(parts)

    async def summarize_if_needed(
        self, messages: list, max_tokens: int = 154000
    ) -> list:
        """对话历史超预算时压缩旧消息为摘要存入 ChromaDB

        对齐 MemoryManager.summarize_if_needed() 的设计
        """
        if not messages or not self.summary_buffer:
            return messages

        total_chars = sum(len(m.get("content", "") if isinstance(m, dict) else str(m)) for m in messages)
        # 粗估 token: 1 token ≈ 1.5 中文字
        est_tokens = total_chars // 1.5

        if est_tokens <= max_tokens:
            return messages

        state = {"messages": messages, "summary_stack": []}
        result = await self.summary_buffer.compress(state)
        if result:
            return result.get("messages", messages)
        return messages

    async def restore_from_checkpoint(
        self, session_id: str
    ) -> dict | None:
        """从 LangGraph checkpoint 恢复会话状态

        对齐 MemoryManager.restore_from_checkpoint() 的设计
        """
        # LangGraph MemorySaver 自动处理 checkpoint
        # 此方法提供接口供 ConversationAgent 调用
        return None

    async def finalize_session(self, project_id: str, state: dict) -> None:
        """会话结束：将摘要存入 ChromaDB"""
        summary_text = await self.summary_buffer.finalize(state)
        if not summary_text:
            return

        await self.store_semantic(
            content=summary_text,
            tags=MemoryTagSchema(
                memory_type="session_summary",
                scope="project",
                project_id=project_id,
                importance="major",
                source="system_summary",
                custom_tags=["session_archive"],
            ),
        )
        logger.info(f"[Memory] 会话摘要已归档: {project_id}")

    # ── 辅助 ──

    @staticmethod
    def _collection_for(memory_type: str) -> str:
        """根据记忆类型选择 ChromaDB Collection（5 个 Collection: A-E）

        Collection A: project_chapters   — 项目章节内容（scope=project）
        Collection B: project_entities   — 实体变更历史（scope=project）
        Collection C: user_references    — 参考资料（scope=project 或 global）
        Collection D: user_profile       — 用户画像（scope=user）
        Collection E: writing_patterns   — 优质写作模式（scope=global）
        """
        mapping = {
            "chapter_content": "project_chapters",
            "session_summary": "project_chapters",
            "quality_review": "project_chapters",
            "entity_history": "project_entities",
            "writing_pattern": "writing_patterns",
            "prompt_fragment": "writing_patterns",
            "reference_material": "user_references",
            "user_preference": "user_profile",
        }
        return mapping.get(memory_type, "project_chapters")

    @staticmethod
    def _format_chroma_results(results: dict) -> list[dict]:
        """格式化 ChromaDB 查询结果"""
        formatted = []
        if not results:
            return formatted
        documents = results.get("documents", [[]])[0]
        metadatas = results.get("metadatas", [[]])[0]
        distances = results.get("distances", [[]])[0]

        for i, doc in enumerate(documents):
            item = {"content": doc, "score": 1.0}
            if i < len(metadatas):
                item["metadata"] = metadatas[i]
            if i < len(distances):
                item["score"] = max(0, 1.0 - distances[i])
            formatted.append(item)

        return formatted


# ── 全局单例 ──

_memory_manager: MemoryManager | None = None


def get_memory_manager() -> MemoryManager | None:
    return _memory_manager


def set_memory_manager(mgr: MemoryManager) -> None:
    global _memory_manager
    _memory_manager = mgr
    logger.info("[Memory] 全局 MemoryManager 已设置")
