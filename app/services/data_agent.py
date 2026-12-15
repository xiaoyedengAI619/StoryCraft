"""
数据代理（Data Agent）- 优化版

负责从章节正文中提取结构化信息，并更新数据库：
- 使用 ChapterAnalyzer 单次分析章节
- 更新实体图谱
- 更新 Strand 追踪
- 管理伏笔
- 更新 RAG 索引

优化点：
1. 解决 I/O 读写放大问题（统一读写 State）
2. RAG 正文分块存储（保留细节）
3. 伏笔模糊回收逻辑
"""

import uuid
import json
import hashlib
from typing import Optional, List, Dict, Any
from datetime import datetime
from loguru import logger

from app.db import DatabaseManager
from app.services.entity_manager import EntityManager
from app.services.state_manager import StateManager
from app.rag.engine import RAGEngine
from app.llm.llm_client import LLMClient
from app.core.chapter_analyzer import ChapterAnalyzer
from app.pydantic_models.state_models import (
    StrandType,
    StrandRecord,
    StrandTracker,
    Foreshadowing,
    ForeshadowingPriority,
    ChapterMeta,
    Hook,
    CoolPoint
)


class DataAgent:
    """数据代理（整合 ChapterAnalyzer）"""

    def __init__(
        self,
        db_manager: DatabaseManager,
        entity_manager: EntityManager,
        state_manager: StateManager,
        rag_engine: RAGEngine,
        llm_client: LLMClient,
        status_tracker=None,  # §11: 角色状态追踪器
    ):
        self.db = db_manager
        self.entity_manager = entity_manager
        self.state_manager = state_manager
        self.rag_engine = rag_engine
        self.llm_client = llm_client
        self.status_tracker = status_tracker

        # 初始化章节分析器
        self.analyzer = ChapterAnalyzer(llm_client)

        logger.info("数据代理初始化完成（已整合 ChapterAnalyzer）")

    async def process_chapter(
        self,
        project_id: str,
        chapter_number: int,
        chapter_content: str,
        genre: str = "玄幻"
    ) -> Dict[str, Any]:
        """
        处理章节，提取信息并更新数据库

        Args:
            project_id: 项目 ID
            chapter_number: 章节号
            chapter_content: 章节正文
            genre: 题材类型

        Returns:
            提取结果统计
        """
        try:
            logger.info(f"开始处理第 {chapter_number} 章...")

            # P3: SHA256 缓存 — 内容未变则跳过 LLM 分析
            content_hash = hashlib.sha256(chapter_content.encode("utf-8")).hexdigest()
            cached = await self._get_chapter_hash(project_id, chapter_number)
            if cached and cached == content_hash:
                logger.info(f"P3 缓存命中: 第 {chapter_number} 章内容未变化，跳过 DataAgent 处理")
                return {
                    "status": "cached",
                    "chapter_number": chapter_number,
                    "reason": "内容未变化，跳过处理",
                }

            # Step 1: 单次 LLM 调用获取所有分析
            analysis = await self.analyzer.analyze(
                content=chapter_content,
                genre=genre
            )

            # Step 2: 独立处理实体和 RAG（它们有自己的数据库流）
            entities_count = await self._update_entities(
                project_id,
                chapter_number,
                analysis.get("entities", [])
            )

            # 先清理再写入；失败向上传递，不能保存成功缓存掩盖缺失索引。
            await self._cleanup_rag_for_chapter(project_id, chapter_number)
            await self._update_rag(
                project_id,
                chapter_number,
                chapter_content,
                analysis
            )

            # ==========================================
            # 💡 核心优化：内存批处理 State，拒绝读写放大
            # ==========================================

            # 统一读取一次 State
            state = await self.state_manager.load_state(project_id)
            previous_meta = state.chapter_meta.get(chapter_number)
            previous_word_count = previous_meta.word_count if previous_meta else 0

            # 🛡️ 幂等性防御：如果该章节已经处理过，先清理旧数据
            if chapter_number in state.chapter_meta:
                logger.warning(f"第 {chapter_number} 章已存在，执行覆盖操作...")
                # 清理旧的 Strand 记录
                state.strand_tracker.recent_chapters = [
                    r for r in state.strand_tracker.recent_chapters
                    if r.chapter != chapter_number
                ]

            # A. 更新 Strand
            new_strand = StrandType(analysis["strand"])
            state.strand_tracker.recent_chapters.append(
                StrandRecord(chapter=chapter_number, strand=new_strand)
            )
            if len(state.strand_tracker.recent_chapters) > StrandTracker.MAX_TRACK_HISTORY:
                state.strand_tracker.recent_chapters = state.strand_tracker.recent_chapters[-StrandTracker.MAX_TRACK_HISTORY:]

            # 复用 StateManager 里的纯逻辑方法来更新统计数据（不触发保存）
            self.state_manager._update_strand_stats(state.strand_tracker)
            warnings = self.state_manager._check_strand_warnings(state.strand_tracker)
            state.strand_tracker.warnings = warnings

            # B. 更新伏笔（内存操作）
            foreshadowing_stats = self._process_foreshadowing_in_memory(
                state,
                chapter_number,
                analysis.get("foreshadowing", [])
            )

            # C. 更新章节元数据
            # 🔧 修复：处理钩子类型可能是组合类型的情况
            hook_data = analysis["hook"].copy()
            if "|" in hook_data.get("type", ""):
                # 如果是组合类型（如"危机钩|悬念钩"），取第一个
                hook_data["type"] = hook_data["type"].split("|")[0].strip()

            state.chapter_meta[chapter_number] = ChapterMeta(
                chapter_number=chapter_number,
                hook=Hook(**hook_data),
                cool_points=[CoolPoint(**cp) for cp in analysis["cool_points"]],
                strand=new_strand,
                ending_emotion=analysis["ending_emotion"],
                word_count=len(chapter_content),
                generated_at=datetime.now().isoformat()
            )
            state.total_chapters = max(state.total_chapters, chapter_number)
            state.total_words = max(0, state.total_words - previous_word_count) + len(chapter_content)

            # 统一保存一次 State
            await self.state_manager.save_state(project_id, state)

            # §11: 角色状态检测（DataAgent 分析正文→检测状态变化→自动更新）
            # 状态变更要按**真实** chapter_id 关联（`chapter_{n}` 这种拼出来的 ID
            # 永远关联不到真实章节，记录会变成孤儿：Codex 2026-09 P2 #16）
            from app.services.chapter_generator import resolve_chapter_id

            chapter_id = resolve_chapter_id(self.db, project_id, chapter_number)
            if not chapter_id:
                logger.warning(
                    f"未找到第 {chapter_number} 章的记录，状态变更不会写入"
                    f"（请先保存这一章）: project={project_id}"
                )
            status_changes = 0
            if self.status_tracker:
                try:
                    characters = await self.entity_manager.list_entities(project_id, "character")
                    changes = await self.status_tracker.detect_status_changes(
                        chapter_content=chapter_content,
                        chapter_number=chapter_number,
                        characters=characters or [],
                    )
                    for change in changes:
                        # 找到对应实体 ID
                        entity = await self.entity_manager.find_entity_by_name(
                            project_id, change["character_name"]
                        )
                        if entity and chapter_id:
                            await self.entity_manager.update_character_status(
                                entity_id=entity["entity_id"],
                                new_status=change["to_status"],
                                chapter_id=chapter_id,
                                reason=change.get("reason", ""),
                            )
                            status_changes += 1
                except Exception as e:
                    logger.warning(f"角色状态检测失败（非致命）: {e}")

            # P3: 保存 SHA256 哈希（缓存键）
            await self._save_chapter_hash(project_id, chapter_number, content_hash)

            # P3: 更新实体出场记录（热点跟踪）
            try:
                appeared_entities = analysis.get("entities", [])
                for e in appeared_entities:
                    if isinstance(e, dict) and e.get("name"):
                        entity = await self.entity_manager.find_entity_by_name(project_id, e["name"])
                        if entity:
                            await self.entity_manager.mark_appearance(entity["entity_id"], chapter_number)
            except Exception as e:
                logger.debug(f"更新出场记录失败（非致命）: {e}")

            logger.info(f"第 {chapter_number} 章状态聚合保存完成（状态变更: {status_changes} 个角色）")

            return {
                "hook": analysis["hook"],
                "cool_points": len(analysis["cool_points"]),
                "strand": analysis["strand"],
                "entities": entities_count,
                "foreshadowing_planted": foreshadowing_stats["planted"],
                "foreshadowing_resolved": foreshadowing_stats["resolved"],
                "warnings": warnings
            }

        except Exception as e:
            logger.error(f"处理章节失败: {e}")
            raise


    async def _update_entities(
        self,
        project_id: str,
        chapter_number: int,
        entities: List[Dict[str, Any]]
    ) -> int:
        """更新实体"""
        count = 0
        for entity_data in entities:
            try:
                # 检查是否已存在
                existing = await self.entity_manager.find_entity_by_name(
                    project_id,
                    entity_data["name"]
                )

                if not existing:
                    # 创建新实体
                    await self.entity_manager.create_entity(
                        project_id=project_id,
                        entity_type=entity_data.get("type", "character"),
                        name=entity_data["name"],
                        description=entity_data.get("description", ""),
                        first_appearance_chapter=chapter_number
                    )
                    count += 1
                    logger.info(f"创建实体: {entity_data['name']}")

            except Exception as e:
                logger.error(f"创建实体失败: {e}")
                continue

        return count

    def _process_foreshadowing_in_memory(
        self,
        state,
        chapter_number: int,
        foreshadowing_list: List[Dict[str, Any]]
    ) -> Dict[str, int]:
        """内存中处理伏笔，包含模糊回收逻辑"""
        planted_count = 0
        resolved_count = 0

        for item in foreshadowing_list:
            if item.get("type") == "planted":
                # 新埋下的伏笔
                new_fh = Foreshadowing(
                    id=f"fh_{uuid.uuid4().hex[:8]}",
                    content=item["content"],
                    planted_chapter=chapter_number,
                    target_chapter=chapter_number + 20,
                    priority=ForeshadowingPriority.LOW,
                    remaining=20,
                    tags=item.get("tags", [])
                )
                state.foreshadowing.append(new_fh)
                planted_count += 1
                logger.info(f"埋下伏笔: {item['content'][:30]}...")

            elif item.get("type") == "resolved":
                # 模糊匹配：寻找未回收的伏笔中，内容最相似的
                resolved_content = item.get("content", "")
                for fh in state.foreshadowing:
                    if fh.resolved_chapter is None:
                        # 简单的关键字/包含关系匹配
                        if fh.content in resolved_content or resolved_content in fh.content:
                            fh.resolved_chapter = chapter_number
                            resolved_count += 1
                            logger.info(f"成功回收伏笔: {fh.content[:30]}...")
                            break

        return {"planted": planted_count, "resolved": resolved_count}

    async def _get_chapter_hash(self, project_id: str, chapter_number: int) -> Optional[str]:
        """P3: 获取章节的 SHA256 缓存哈希"""
        try:
            with self.db.get_session() as session:
                from app.db.models import Chapter
                ch = session.query(Chapter).filter_by(
                    project_id=project_id, chapter_number=chapter_number
                ).first()
                if ch and ch.content_hash:
                    return ch.content_hash
        except Exception as e:
            logger.warning(f"读取章节哈希失败（非致命）: {e}")
        return None

    async def _save_chapter_hash(self, project_id: str, chapter_number: int, hash_value: str) -> None:
        """P3: 保存章节 SHA256 哈希"""
        try:
            with self.db.get_session() as session:
                from app.db.models import Chapter
                ch = session.query(Chapter).filter_by(
                    project_id=project_id, chapter_number=chapter_number
                ).first()
                if ch:
                    ch.content_hash = hash_value
        except Exception as e:
            logger.warning(f"保存章节哈希失败（非致命）: {e}")

    async def _cleanup_rag_for_chapter(self, project_id: str, chapter_number: int) -> None:
        """重新生成前清理旧 RAG 切片"""
        try:
            if self.db is not None and hasattr(self.db, "get_session"):
                from app.db.models import PendingChapterIndex
                with self.db.get_session() as session:
                    if session.get(PendingChapterIndex, project_id) is not None:
                        # 重排后索引还没重映射完成：此刻向量库里的 chapter 仍是旧章号，
                        # 按新章号删除会删到别的章节的切片；先跳过，等重映射后再清理。
                        logger.warning(
                            f"项目 {project_id} 检索索引待同步，跳过第 {chapter_number} 章旧切片的清理"
                        )
                        return
            count = self.rag_engine.delete_by_chapter(project_id, chapter_number)
            if count > 0:
                logger.info(f"已清理第 {chapter_number} 章的 {count} 个旧 RAG 切片")
        except Exception as e:
            logger.error(f"清理 RAG 旧切片失败: {e}")
            raise

    async def _update_rag(
        self,
        project_id: str,
        chapter_number: int,
        chapter_content: str,
        analysis: Dict[str, Any]
    ) -> None:
        """更新 RAG（同时存储元数据和正文切片）"""
        try:
            import asyncio

            from app.services.chapter_generator import resolve_chapter_id
            stable_id = resolve_chapter_id(self.db, project_id, chapter_number)
            identity = {"chapter_id": stable_id} if stable_id else {}
            key = f"chapter_id_{stable_id}" if stable_id else f"chapter_{chapter_number}"
            # 1. 存入宏观 Summary（用于快速检索本章重点）
            summary = f"第{chapter_number}章核心：{analysis['ending_emotion']}。钩子：{analysis['hook']['content']}"
            await self.rag_engine.add_document(
                collection_name=f"project_{project_id}_content",
                document_id=f"{key}_summary",
                content=summary,
                metadata={
                    "chapter": chapter_number,
                    **identity,
                    "type": "summary",
                    "strand": analysis["strand"]
                }
            )

            # 2. 存入正文分块（并发优化版）
            # 按 **token** 窗口切分，而非 1000 字符：embedding 模型
            # max_seq_length=128，而中文 1000 字符约合 650~750 token，
            # 原先每个片段只有前约 1/6 进入向量，其余部分检索不到（实测距离
            # 0.6965 → 按 120 token 切分后 0.3347，约 52% 改善）。
            from app.rag.embeddings import chunk_by_tokens
            chunks = chunk_by_tokens(chapter_content)
            if not chunks:
                chunks = [chapter_content[:400]] if chapter_content else []

            # 🚀 构建并发任务列表
            tasks = []
            for idx, chunk in enumerate(chunks):
                tasks.append(
                    self.rag_engine.add_document(
                        collection_name=f"project_{project_id}_content",
                        document_id=f"{key}_chunk_{idx}",
                        content=chunk,
                        metadata={
                            "chapter": chapter_number,
                            **identity,
                            "type": "content_chunk",
                            "chunk_index": idx
                        }
                    )
                )

            # 🚀 一键并发执行所有插入任务
            await asyncio.gather(*tasks)

            logger.info(f"RAG 更新完成: 第 {chapter_number} 章已切片 ({len(chunks)} 块) 并发入库")

        except Exception as e:
            logger.error(f"更新 RAG 失败: {e}")
            raise
