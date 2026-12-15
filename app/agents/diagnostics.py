"""
故事诊断 Agent（LLM Wiki P1）
自动检测：孤立角色、未回收伏笔、子剧情线不均
"""

from typing import Dict, Any, List, Optional
from dataclasses import dataclass, field
from loguru import logger


@dataclass
class DiagnosticIssue:
    """诊断发现的问题"""
    severity: str  # critical / warning / info
    category: str  # orphan_character / unresolved_foreshadowing / subplot_imbalance / pacing
    title: str
    description: str
    suggestion: str
    affected_items: List[str] = field(default_factory=list)


class StoryDiagnosticsAgent:
    """故事诊断 Agent —— 非 LLM 调用，纯结构化分析"""

    # 诊断阈值
    ORPHAN_CHAPTER_GAP = 5      # 多少章未出场视为孤立角色
    FORESHADOW_EXPIRY = 30      # 超过预期章数多少视为未回收
    SUBPLOT_IMBALANCE_RATIO = 3.0  # 子剧情线最大/最小比
    SUBPLOT_MIN_COHESION = 0.15    # 社区凝聚力最小值

    def __init__(self, db_manager=None, entity_manager=None, state_manager=None, community_detector=None):
        self.db = db_manager
        self.entity_manager = entity_manager
        self.state_manager = state_manager
        self.community_detector = community_detector
        logger.info("StoryDiagnosticsAgent 初始化完成")

    async def diagnose(self, project_id: str) -> List[DiagnosticIssue]:
        """执行全面诊断，返回发现的问题列表"""
        issues: List[DiagnosticIssue] = []

        issues.extend(await self._check_orphan_characters(project_id))
        issues.extend(await self._check_unresolved_foreshadowing(project_id))
        issues.extend(await self._check_subplot_imbalance(project_id))
        issues.extend(await self._check_pacing(project_id))
        issues.extend(await self._check_community_structure(project_id))

        logger.info(
            f"故事诊断完成: {len(issues)} 个问题 "
            f"(critical={sum(1 for i in issues if i.severity == 'critical')}, "
            f"warning={sum(1 for i in issues if i.severity == 'warning')})"
        )
        return issues

    async def _check_orphan_characters(self, project_id: str) -> List[DiagnosticIssue]:
        """检测孤立角色（长时间未出场或出场章节为0）"""
        issues = []
        try:
            if not self.entity_manager:
                return issues
            characters = await self.entity_manager.list_entities(project_id, "character")
            if not characters:
                return issues

            # 获取已生成的章节总数
            total_chapters = 1
            if self.db:
                from app.db.models import Chapter
                with self.db.get_session() as session:
                    ch = (
                        session.query(Chapter)
                        .filter_by(project_id=project_id)
                        .order_by(Chapter.chapter_number.desc())
                        .first()
                    )
                    if ch:
                        total_chapters = ch.chapter_number

            for char in characters:
                name = char.get("name", "?")
                first_ch = char.get("first_appearance_chapter") or 0

                if first_ch == 0:
                    issues.append(DiagnosticIssue(
                        severity="warning",
                        category="orphan_character",
                        title=f"角色「{name}」从未出场",
                        description=f"角色 {name} 已注册但未在任何章节中出场",
                        suggestion="删除该角色、安排出场，或修改首次出场章节号",
                        affected_items=[name],
                    ))
                elif total_chapters - first_ch > self.ORPHAN_CHAPTER_GAP:
                    last_appearance = self._find_last_appearance(
                        project_id, name, first_ch, total_chapters
                    )

                    if total_chapters - last_appearance > self.ORPHAN_CHAPTER_GAP:
                        issues.append(DiagnosticIssue(
                            severity="info",
                            category="orphan_character",
                            title=f"角色「{name}」已 {total_chapters - last_appearance} 章未出场",
                            description=f"首次出场第{first_ch}章，当前第{total_chapters}章",
                            suggestion="考虑安排该角色重新出场或激活相关子剧情线",
                            affected_items=[name],
                        ))
        except Exception as e:
            logger.warning(f"孤立角色检测失败: {e}")
        return issues

    async def _check_unresolved_foreshadowing(self, project_id: str) -> List[DiagnosticIssue]:
        """检测未回收的伏笔"""
        issues = []
        try:
            if not self.state_manager:
                return issues
            state = await self.state_manager.load_state(project_id)

            for fh in state.foreshadowing:
                if fh.resolved_chapter is None and state.total_chapters - fh.planted_chapter > self.FORESHADOW_EXPIRY:
                    issues.append(DiagnosticIssue(
                        severity="critical",
                        category="unresolved_foreshadowing",
                        title=f"伏笔超期未回收: {fh.content[:40]}…",
                        description=(
                            f"第{fh.planted_chapter}章埋下，"
                            f"计划第{fh.target_chapter}章回收，"
                            f"已超期{state.total_chapters - fh.target_chapter}章"
                        ),
                        suggestion="检查是否已回收但未标记，或安排回收剧情",
                        affected_items=[fh.id],
                    ))
                elif fh.resolved_chapter is None and state.total_chapters - fh.planted_chapter > self.FORESHADOW_EXPIRY // 2:
                    issues.append(DiagnosticIssue(
                        severity="warning",
                        category="unresolved_foreshadowing",
                        title=f"伏笔即将过期: {fh.content[:40]}…",
                        description=f"第{fh.planted_chapter}章埋下，目标第{fh.target_chapter}章",
                        suggestion=f"留意在第{fh.target_chapter}章附近回收此伏笔",
                        affected_items=[fh.id],
                    ))
        except Exception as e:
            logger.warning(f"伏笔检测失败: {e}")
        return issues

    async def _check_subplot_imbalance(self, project_id: str) -> List[DiagnosticIssue]:
        """检测子剧情线分布不均"""
        issues = []
        try:
            if not self.state_manager:
                return issues
            state = await self.state_manager.load_state(project_id)
            tracker = state.strand_tracker

            if not tracker.recent_chapters:
                return issues

            # 统计各类型 Strand 的章节数
            from collections import Counter
            strand_counts = Counter(r.strand.value if hasattr(r.strand, 'value') else str(r.strand)
                                    for r in tracker.recent_chapters)

            if len(strand_counts) < 2:
                return issues

            most = strand_counts.most_common(1)[0]
            least = strand_counts.most_common()[-1]
            if most[1] > least[1] * self.SUBPLOT_IMBALANCE_RATIO:
                issues.append(DiagnosticIssue(
                    severity="warning",
                    category="subplot_imbalance",
                    title="子剧情线分布不均",
                    description=f"'{most[0]}' ({most[1]}章) 远超 '{least[0]}' ({least[1]}章)",
                    suggestion="考虑增加弱势子剧情线的章节或平衡 Quest/Fire/Constellation 节奏",
                    affected_items=[str(most[0]), str(least[0])],
                ))
        except Exception as e:
            logger.warning(f"子剧情检测失败: {e}")
        return issues

    async def _check_pacing(self, project_id: str) -> List[DiagnosticIssue]:
        """检测节奏问题"""
        issues = []
        try:
            if not self.db:
                return issues
            from app.db.models import Chapter
            with self.db.get_session() as session:
                chapters = (
                    session.query(Chapter)
                    .filter_by(project_id=project_id)
                    .order_by(Chapter.chapter_number)
                    .all()
                )
                if len(chapters) < 3:
                    return issues

                word_counts = [ch.word_count or 0 for ch in chapters if ch.word_count]
                if not word_counts:
                    return issues

                avg = sum(word_counts) / len(word_counts)
                # 检测字数剧烈波动
                for ch in chapters:
                    if ch.word_count and ch.word_count > avg * 2.5:
                        issues.append(DiagnosticIssue(
                            severity="info",
                            category="pacing",
                            title=f"第{ch.chapter_number}章字数过多",
                            description=f"{ch.word_count}字，为平均{int(avg)}字的{ch.word_count / avg:.1f}倍",
                            suggestion="考虑拆分为两章或精简内容",
                            affected_items=[f"chapter_{ch.chapter_number}"],
                        ))
                    elif ch.word_count and ch.word_count < avg * 0.3 and ch.word_count > 0:
                        issues.append(DiagnosticIssue(
                            severity="info",
                            category="pacing",
                            title=f"第{ch.chapter_number}章字数过少",
                            description=f"{ch.word_count}字，仅为平均{int(avg)}字的{ch.word_count / avg:.1f}",
                            suggestion="考虑扩充内容或与相邻章节合并",
                            affected_items=[f"chapter_{ch.chapter_number}"],
                        ))
        except Exception as e:
            logger.warning(f"节奏检测失败: {e}")
        return issues

    def _find_last_appearance(self, project_id: str, name: str, first_ch: int, total_chapters: int) -> int:
        """扫描章节正文，找到角色最后一次出场的章节号。

        正文路径**不能按章号猜**（`chapter_{n:04d}.md`）：新存储布局的文件名与章号无关
        （`versions/<chapter_id>/vNNNNNN.md`），猜出来的要么不存在、要么是旧布局的陈旧副本。
        唯一可靠的来源是数据库里的章节指针 `Chapter.file_path`。

        **必须在会话内取出普通数据再读文件**：`get_session()` 出口会提交并关闭会话，
        提交时 ORM 属性全部过期，出了 with 再读 `row.file_path` 会抛
        `DetachedInstanceError`（被上层 except 吞掉 → 这段诊断整块漏报）。
        """
        from app.db.models import Chapter
        from app.services.chapter_store import ChapterStore

        last = first_ch
        if not self.db:
            return last
        with self.db.get_session() as session:
            rows = (
                session.query(Chapter.chapter_number, Chapter.file_path)
                .filter(
                    Chapter.project_id == project_id,
                    Chapter.chapter_number >= first_ch,
                )
                .order_by(Chapter.chapter_number.desc())
                .all()
            )
        for chapter_number, file_path in rows:
            if chapter_number > total_chapters:
                continue
            content = ChapterStore.read_text(file_path)
            if content and name in content:
                last = chapter_number
                break
        return last

    async def _check_community_structure(self, project_id: str) -> List[DiagnosticIssue]:
        """P2: Louvain 社区检测 → 子剧情线结构分析"""
        issues = []
        try:
            if not self.community_detector or not self.entity_manager:
                return issues

            # 获取关系图数据
            graph = await self.entity_manager.get_all_relationships_graph(project_id)
            nodes_raw = graph.get("nodes", [])
            edges_raw = graph.get("edges", [])

            if len(nodes_raw) < 3:
                return issues

            node_names = [n["name"] for n in nodes_raw]
            edges = [
                {
                    "entity_a": next((n["name"] for n in nodes_raw if n["id"] == e["source"]), e["source"]),
                    "entity_b": next((n["name"] for n in nodes_raw if n["id"] == e["target"]), e["target"]),
                    "weight": e.get("strength", 0.5),
                    "_signals": e.get("emotion", {}).get("_signals", {}),
                }
                for e in edges_raw
            ]

            result = self.community_detector.detect(node_names, edges)

            # 检测稀疏社区（内聚度低 → 发展不充分）
            for comm in result.get("communities", []):
                if comm["cohesion"] < self.SUBPLOT_MIN_COHESION and comm.get("is_subplot"):
                    issues.append(DiagnosticIssue(
                        severity="warning",
                        category="subplot_cohesion",
                        title=f"子剧情线「{comm['topNodes'][0]}等人」凝聚力低 ({comm['cohesion']:.2f})",
                        description=(
                            f"该社区 {comm['nodeCount']} 个角色，{comm.get('internal_edges', 0)} 条内部边，"
                            f"凝聚力仅 {comm['cohesion']:.2f}"
                        ),
                        suggestion="增加角色间的互动场景，强化子剧情内部关联",
                        affected_items=comm["topNodes"][:3],
                    ))

            # 报告桥接节点
            for bridge in result.get("bridge_nodes", [])[:5]:
                issues.append(DiagnosticIssue(
                    severity="info",
                    category="bridge_character",
                    title=f"枢纽角色「{bridge['name']}」连接 {bridge['community_count']} 个社区",
                    description=f"该角色是多个子剧情线的关键连接点",
                    suggestion="确保该角色的行为动机在每条线中保持一致（防 OOC）",
                    affected_items=[bridge["name"]],
                ))

            # 模块度整体评估
            modularity = result.get("modularity", 0)
            if modularity < 0.1:
                issues.append(DiagnosticIssue(
                    severity="info",
                    category="subplot_structure",
                    title=f"角色社区结构模糊（Q={modularity:.3f}）",
                    description="角色关系图缺乏清晰的社区划分，可能剧情线交织不足",
                    suggestion="当前结构可能是单一主线，无需强行拆分；若有意图的子剧情线，需增强角色间互动",
                    affected_items=[],
                ))

            logger.info(
                f"社区检测完成: {result['community_count']} 个社区, "
                f"{len(result.get('bridge_nodes', []))} 个桥接节点, Q={modularity:.3f}"
            )
        except Exception as e:
            logger.warning(f"社区检测失败: {e}")
        return issues
