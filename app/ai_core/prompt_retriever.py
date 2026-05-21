"""
Prompt 检索引擎
根据章节内容和题材，语义匹配最相关的 prompt 片段，替代手写 GENRE_DIR_MAP 映射
"""

from typing import Dict, List, Optional
from loguru import logger

from app.ai_core.prompt_indexer import PromptIndexer


class PromptRetriever:
    """语义检索 prompt 片段 —— 按章节内容 + 题材匹配最相关的审查标准"""

    # checker 类型 → 优先搜索的文件类型和关键词
    CHECKER_CONFIG = {
        "high_point": {"file_type": "agent", "keywords": ["爽点", "high-point", "打脸", "cool-point"]},
        "consistency": {"file_type": "agent", "keywords": ["一致性", "consistency", "设定", "战力"]},
        "pacing": {"file_type": "agent", "keywords": ["节奏", "pacing", "strand", "比例"]},
        "ooc": {"file_type": "agent", "keywords": ["OOC", "人设", "角色", "性格"]},
        "continuity": {"file_type": "agent", "keywords": ["连贯", "continuity", "伏笔", "场景转换"]},
        "reader_pull": {"file_type": "agent", "keywords": ["追读", "reader-pull", "钩子", "hook"]},
    }

    def __init__(self, indexer: PromptIndexer):
        self.indexer = indexer
        logger.info("PromptRetriever 初始化完成")

    def retrieve_for_review(
        self,
        chapter_content: str,
        genre: str = "",
        top_k_per_checker: int = 2
    ) -> Dict[str, List[Dict]]:
        """
        为六维审查检索相关 prompt 片段

        Args:
            chapter_content: 章节内容
            genre: 题材名
            top_k_per_checker: 每个 checker 检索的片段数

        Returns:
            {checker_type: [prompt_fragments]}
        """
        if not self.indexer.is_indexed():
            logger.warning("Prompt 索引为空，跳过检索")
            return {}

        results = {}
        for checker_type, config in self.CHECKER_CONFIG.items():
            # 用 checker 关键词 + 章节内容首段组合检索
            query = f"{' '.join(config['keywords'])} {chapter_content[:500]}"
            fragments = self.indexer.query(
                query_text=query,
                top_k=top_k_per_checker,
                file_type=config.get("file_type"),
            )
            if fragments:
                results[checker_type] = fragments
                logger.debug(
                    f"{checker_type}: 检索到 {len(fragments)} 个相关片段 "
                    f"(top distance: {fragments[0].get('distance', 'N/A')})"
                )

        # 如有题材，额外检索题材相关片段
        if genre:
            genre_fragments = self.indexer.query(
                query_text=f"{genre} 题材创作标准 审查要点 {chapter_content[:300]}",
                top_k=3,
                file_type="genre_ref",
            )
            if genre_fragments:
                results["genre"] = genre_fragments

        return results

    def retrieve_genre_guidance(self, genre: str, chapter_content: str = "") -> str:
        """
        检索题材相关的审查指导片段，替代手写 GENRE_DIR_MAP

        Args:
            genre: 题材名
            chapter_content: 可选的章节内容（用于精准匹配）

        Returns:
            拼接后的题材指导文本
        """
        if not self.indexer.is_indexed():
            return ""

        query = f"{genre} 题材 创作标准 审查"
        if chapter_content:
            query += f" {chapter_content[:300]}"

        fragments = self.indexer.query(
            query_text=query,
            top_k=3,
            file_type="genre_ref",
        )

        if not fragments:
            # 回退：搜索 genre_template 类型
            fragments = self.indexer.query(
                query_text=f"{genre} 题材模板",
                top_k=2,
                file_type="genre_template",
            )

        if fragments:
            texts = [f["document"][:1500] for f in fragments if f.get("document")]
            return "\n\n---\n\n".join(texts)

        return ""

    def format_for_agent(self, retrieved: Dict[str, List[Dict]]) -> str:
        """
        将检索结果格式化为 Agent 可用的上下文文本

        Args:
            retrieved: retrieve_for_review() 的返回值

        Returns:
            格式化的上下文文本
        """
        if not retrieved:
            return ""

        parts = ["## 语义匹配的审查参考\n"]
        for checker_type, fragments in retrieved.items():
            if checker_type == "genre":
                label = "题材参考"
            else:
                label_map = {
                    "high_point": "爽点检查",
                    "consistency": "一致性检查",
                    "pacing": "节奏检查",
                    "ooc": "人设检查",
                    "continuity": "连贯性检查",
                    "reader_pull": "追读力检查",
                }
                label = label_map.get(checker_type, checker_type)

            parts.append(f"### {label}")
            for f in fragments[:2]:
                doc = f.get("document", "")
                if doc:
                    parts.append(doc[:800])
                    parts.append("")

        return "\n".join(parts)
