"""
章节 Lint 系统（LLM Wiki P1）
结构检查 + 语义一致性检查
可独立调用或作为 DAG 管道节点
"""

from typing import Dict, Any, List, Optional
from dataclasses import dataclass, field
from loguru import logger


@dataclass
class LintIssue:
    """Lint 发现的问题"""
    rule: str           # 规则名
    severity: str       # error / warning / info
    category: str       # structure / semantic / consistency
    message: str
    location: str = ""  # 在章节中的位置描述
    fix_suggestion: str = ""


class ChapterLinter:
    """章节 Lint 检查器"""

    # ── 结构规则 ──
    MIN_WORD_COUNT = 1500
    MAX_WORD_COUNT = 12000
    OPTIMAL_WORD_COUNT = 4000
    MIN_SECTIONS = 2

    def __init__(self, entity_manager=None, rag_engine=None):
        self.entity_manager = entity_manager
        self.rag = rag_engine

    def lint(
        self,
        chapter_content: str,
        chapter_number: int,
        title: str = "",
        known_characters: Optional[List[Dict]] = None,
    ) -> List[LintIssue]:
        """执行章节 Lint 检查

        Args:
            chapter_content: 章节正文
            chapter_number: 章节号
            title: 章节标题
            known_characters: 已知角色列表（用于语义检查）
        """
        issues: List[LintIssue] = []

        # 结构检查
        issues.extend(self._check_structure(chapter_content, chapter_number, title))

        # 语义检查
        if known_characters:
            issues.extend(self._check_semantics(chapter_content, known_characters))

        return issues

    # ── 结构检查 ──

    def _check_structure(
        self, content: str, chapter_number: int, title: str
    ) -> List[LintIssue]:
        issues = []
        word_count = len(content)

        # 1. 字数检查
        if word_count < self.MIN_WORD_COUNT:
            issues.append(LintIssue(
                rule="min_word_count",
                severity="error",
                category="structure",
                message=f"第{chapter_number}章仅{word_count}字，低于最低要求{self.MIN_WORD_COUNT}字",
                fix_suggestion="扩充内容或与相邻章节合并",
            ))
        elif word_count > self.MAX_WORD_COUNT:
            issues.append(LintIssue(
                rule="max_word_count",
                severity="warning",
                category="structure",
                message=f"第{chapter_number}章{word_count}字，超过建议上限{self.MAX_WORD_COUNT}字",
                fix_suggestion="拆分章节或精简冗余内容",
            ))
        elif word_count < self.OPTIMAL_WORD_COUNT * 0.6:
            issues.append(LintIssue(
                rule="below_optimal",
                severity="info",
                category="structure",
                message=f"第{chapter_number}章{word_count}字，偏短（建议{self.OPTIMAL_WORD_COUNT}字左右）",
                fix_suggestion="考虑增加场景细节或对话",
            ))

        # 2. 标题检查
        if not title or len(title) < 2:
            issues.append(LintIssue(
                rule="missing_title",
                severity="warning",
                category="structure",
                message=f"第{chapter_number}章缺少标题或标题过短",
                fix_suggestion="添加有吸引力的章节标题",
            ))

        # 3. 段落结构检查
        paragraphs = [p for p in content.split("\n") if p.strip()]
        if len(paragraphs) < 3:
            issues.append(LintIssue(
                rule="few_paragraphs",
                severity="warning",
                category="structure",
                message=f"第{chapter_number}章仅有{len(paragraphs)}个段落，结构过于简单",
                fix_suggestion="增加场景切换或对话段落来丰富结构",
            ))

        # 4. 钩子检测（章末应该有悬念/反转/选择）
        last_200 = content[-200:] if len(content) >= 200 else content
        hook_keywords = ["?", "！", "…", "突然", "竟然", "难道", "不过", "然而", "却"]
        has_hook = any(kw in last_200 for kw in hook_keywords)
        if not has_hook:
            issues.append(LintIssue(
                rule="missing_hook",
                severity="warning",
                category="structure",
                message=f"第{chapter_number}章末端缺少明显的章末钩子",
                fix_suggestion="在章末添加悬念、反转或情感悬念，增强追读力",
            ))

        return issues

    # ── 语义检查 ──

    def _check_semantics(
        self, content: str, known_characters: List[Dict]
    ) -> List[LintIssue]:
        issues = []

        # 1. 检查出场角色是否都已注册
        for char in known_characters:
            name = char.get("name", "")
            if name and name not in content:
                # 已注册但未出场 — 低优先级
                pass

        # 2. 检查文中提到的名字是否可能是未注册角色
        # （启发式：中文名字模式 2-4字出现在动词前后）
        # 这项检查需要 NLP，此处做简化版：提取引号内人名
        import re
        quoted_names = set(re.findall(r'[「「]([一-鿿]{2,4})[」」]', content))
        known_names = {c.get("name", "") for c in known_characters}
        unknown_names = quoted_names - known_names
        # 过滤常见词
        common_words = {"大人", "前辈", "师父", "师兄", "师姐", "师弟", "师妹", "道友", "阁下", "少爷", "小姐"}
        truly_unknown = unknown_names - common_words
        for name in list(truly_unknown)[:3]:
            issues.append(LintIssue(
                rule="unregistered_character",
                severity="info",
                category="semantic",
                message=f"角色「{name}」在文中出现但未注册",
                fix_suggestion="确认是否为错别字/昵称，或注册该角色",
                location=f"文中出现 {name}",
            ))

        return issues
