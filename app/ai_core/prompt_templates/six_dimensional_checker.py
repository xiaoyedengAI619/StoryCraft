"""
六维审查系统（Six-Dimensional Review System）—— 已废弃
基于 prompt/agents/ 下的 checker 文档和 prompt/references/checker-output-schema.md
根据题材选择性加载题材特定的审查标准

⚠️ DEPRECATED: Phase 1 已用 QualityAgent + GenreAgent 替代 6 次独立 checker 调用。
此文件保留仅用于参考，所有活跃代码路径已迁移至：
- app/services/agents/quality_agent.py  —— 合并六维审查
- app/services/agents/genre_agent.py     —— 题材专项审查
- app/services/chapter_review_service.py —— 编排两个 Agent
"""

import warnings
from loguru import logger
from app.ai_core.prompt_loader import PromptLoader

warnings.warn(
    "SixDimensionalChecker is deprecated. Use QualityAgent + GenreAgent instead.",
    DeprecationWarning,
    stacklevel=2
)


class SixDimensionalChecker:
    """六维审查系统 —— 从 prompt/agents/ 加载领域知识，可选题材特定标准"""

    # 题材 → genre directory 映射（用于加载 prompt/genres/ 下的参考文件）
    GENRE_DIR_MAP = {
        "xuanhuan": "xuanhuan", "玄幻": "xuanhuan", "修仙": "xuanhuan",
        "dog-blood-romance": "dog-blood-romance", "狗血言情": "dog-blood-romance", "狗血": "dog-blood-romance",
        "period-drama": "period-drama", "古言": "period-drama",
        "realistic": "realistic", "现言": "realistic", "现实题材": "realistic",
        "rules-mystery": "rules-mystery", "规则怪谈": "rules-mystery",
        "zhihu-short": "zhihu-short", "知乎短篇": "zhihu-short",
    }

    # checker 类型 → 题材目录下相关的参考文件
    GENRE_CHECKER_FILES = {
        "high_point": ["xuanhuan-cool-points", "cool-points"],
        "consistency": ["core-elements", "power-systems"],
        "pacing": ["pacing-rhythm", "romance-pacing", "structure-pacing"],
        "ooc": ["character-archetypes", "character-design", "character-quick-build"],
        "continuity": ["plot-patterns", "plot-templates", "plot-logic"],
        "reader_pull": ["emotional-tension", "hook-techniques", "emotional-peaks"],
    }

    # --- 输出格式 ---

    @classmethod
    def _output_format(cls) -> str:
        schema = PromptLoader.get_checker_output_schema()
        return f"""
## 输出格式
请严格按照以下 JSON 格式输出（不要包含 markdown 代码块标记）：
{schema}
"""

    # --- 系统提示词 ---

    @classmethod
    def _checker_system_prompt(cls, agent_name: str) -> str:
        domain_knowledge = PromptLoader.load_agent_spec(agent_name)
        if not domain_knowledge:
            logger.warning(f"无法加载 {agent_name} 提示词，使用内置备用提示词")
            return cls._fallback_prompt(agent_name)
        return domain_knowledge + cls._output_format()

    @classmethod
    def _fallback_prompt(cls, agent_name: str) -> str:
        fallbacks = {
            "high-point-checker": "请检查本章节的爽点密度、类型多样性和执行质量，输出结构化 JSON。",
            "consistency-checker": "请检查本章节的设定一致性（战力、地点、时间线、规则），输出结构化 JSON。",
            "pacing-checker": "请检查本章节的 Strand Weave 节奏平衡，输出结构化 JSON。",
            "ooc-checker": "请检查本章节的角色行为一致性（OOC），输出结构化 JSON。",
            "continuity-checker": "请检查本章节的场景与叙事连贯性，输出结构化 JSON。",
            "reader-pull-checker": "请检查本章节的钩子强度与追读力，输出结构化 JSON。",
        }
        return fallbacks.get(agent_name, "请对章节内容进行质量检查。") + cls._output_format()

    # --- 题材特定标准加载 ---

    @classmethod
    def _load_genre_guidance(cls, genre: str, checker_type: str) -> str:
        """
        根据题材选择性地加载题材特定的审查参考标准。

        Args:
            genre: 题材名（中文或英文）
            checker_type: checker 类型（high_point/consistency/pacing/ooc/continuity/reader_pull）

        Returns:
            题材特定的审查标准文本（无匹配时返回空字符串）
        """
        if not genre:
            return ""

        genre_dir = cls.GENRE_DIR_MAP.get(genre)
        if not genre_dir:
            return ""

        # 加载题材模板作为基础上下文
        from app.ai_core.genre_templates import GenreTemplates
        genre_template = GenreTemplates.get_template(genre)
        if not genre_template:
            return ""

        # 尝试加载该 checker 类型相关的题材参考文件
        extra_parts = []
        candidate_files = cls.GENRE_CHECKER_FILES.get(checker_type, [])
        for fname in candidate_files:
            ref_text = PromptLoader.load_genre_reference(genre_dir, fname)
            if ref_text:
                # 只取前 1500 字符，避免提示词过长
                extra_parts.append(ref_text[:1500])
                break  # 只加载第一个匹配的参考文件

        if extra_parts:
            return f"""
## 题材特定审查标准（{genre}）
{genre_template[:2000]}

### 题材专项参考
{extra_parts[0]}
"""
        # 只返回题材模板摘要
        return f"""
## 题材特定审查标准（{genre}）
{genre_template[:2000]}
"""

    # --- 六维检查方法 ---

    @classmethod
    def check_high_point(cls, chapter_content: str, genre: str = "") -> str:
        """爽点检查 —— 基于 prompt/agents/high-point-checker.md"""
        system = cls._checker_system_prompt("high-point-checker")
        genre_guidance = cls._load_genre_guidance(genre, "high_point")
        return f"""{system}
{genre_guidance}

## 任务：对以下章节进行爽点密度与质量检查

### 章节内容
{chapter_content}

请识别本章中的所有爽点模式（装逼打脸、扮猪吃虎、越级反杀、打脸权威、反派翻车、甜蜜超预期、迪化误解、身份掉马），根据题材标准评估密度、类型多样性和执行质量，按统一 JSON 格式输出。"""

    @classmethod
    def check_consistency(cls, chapter_content: str, known_settings: str, genre: str = "") -> str:
        """一致性检查 —— 基于 prompt/agents/consistency-checker.md"""
        system = cls._checker_system_prompt("consistency-checker")
        genre_guidance = cls._load_genre_guidance(genre, "consistency")
        settings_section = f"### 已知设定\n{known_settings}" if known_settings else ""
        return f"""{system}
{genre_guidance}

## 任务：对以下章节进行设定一致性检查

{settings_section}

### 章节内容
{chapter_content}

请按照三层检查架构（战力一致性 → 地点/角色一致性 → 时间线一致性 → 实体一致性），根据题材设定规则，按统一 JSON 格式输出。"""

    @classmethod
    def check_pacing(cls, genre: str = "", **kwargs) -> str:
        """节奏检查 —— 基于 prompt/agents/pacing-checker.md"""
        system = cls._checker_system_prompt("pacing-checker")
        genre_guidance = cls._load_genre_guidance(genre, "pacing")

        parts = []
        recent = kwargs.get("recent_strands", "")
        if recent:
            parts.append(f"### 最近章节 Strand 分布\n{recent}")
        current = kwargs.get("current_strand", "")
        if current:
            parts.append(f"### 本章 Strand 类型\n{current}")
        parts.append(
            f"### Strand 统计\n"
            f"- Quest 连续: {kwargs.get('quest_streak', 0)} 章\n"
            f"- Fire 断档: {kwargs.get('fire_gap', 0)} 章\n"
            f"- Constellation 断档: {kwargs.get('constellation_gap', 0)} 章\n"
            f"- Quest 比例: {kwargs.get('quest_ratio', 'N/A')}%\n"
            f"- Fire 比例: {kwargs.get('fire_ratio', 'N/A')}%\n"
            f"- Constellation 比例: {kwargs.get('constellation_ratio', 'N/A')}%"
        )
        warnings = kwargs.get("pacing_warnings", [])
        if warnings:
            parts.append(f"### 节奏预警\n{chr(10).join(warnings)}")

        pacing_summary = "\n\n".join(parts)

        return f"""{system}
{genre_guidance}

## 任务：对当前节奏状态进行 Strand Weave 检查

{pacing_summary}

请分析当前章节的主导情节线，对照题材节奏标准检查 Strand 平衡，评估节奏健康度，按统一 JSON 格式输出。"""

    @classmethod
    def check_ooc(cls, chapter_content: str, character_profiles: str, genre: str = "") -> str:
        """人设检查 —— 基于 prompt/agents/ooc-checker.md"""
        system = cls._checker_system_prompt("ooc-checker")
        genre_guidance = cls._load_genre_guidance(genre, "ooc")
        profiles_section = f"### 角色人设\n{character_profiles}" if character_profiles else ""
        return f"""{system}
{genre_guidance}

## 任务：对以下章节进行角色行为一致性检查

{profiles_section}

### 章节内容
{chapter_content}

请按三级 OOC 判定（轻微偏离 → 中度失真 → 严重崩坏）进行分析，结合题材角色特征区分角色成长与 OOC，检查对话风格一致性，按统一 JSON 格式输出。"""

    @classmethod
    def check_continuity(cls, previous_ending: str, current_opening: str, genre: str = "") -> str:
        """连贯性检查 —— 基于 prompt/agents/continuity-checker.md"""
        system = cls._checker_system_prompt("continuity-checker")
        genre_guidance = cls._load_genre_guidance(genre, "continuity")
        prev = f"### 上章结尾\n{previous_ending}" if previous_ending else "（无上章数据）"
        curr = f"### 本章开头\n{current_opening}" if current_opening else ""
        return f"""{system}
{genre_guidance}

## 任务：对以下章节进行场景与叙事连贯性检查

{prev}

{curr}

请按四层检查架构（场景转换 → 情节线 → 伏笔管理 → 逻辑流畅性）进行分析，结合题材叙事模式检查大纲一致性和拖沓情况，按统一 JSON 格式输出。"""

    @classmethod
    def check_reader_pull(cls, chapter_content: str, genre: str = "") -> str:
        """追读力检查 —— 基于 prompt/agents/reader-pull-checker.md"""
        system = cls._checker_system_prompt("reader-pull-checker")
        genre_guidance = cls._load_genre_guidance(genre, "reader_pull")
        return f"""{system}
{genre_guidance}

## 任务：对以下章节进行钩子强度与追读力检查

### 章节内容
{chapter_content}

请按约束分层（硬约束 HARD-001~004 + 软建议）、钩子类型（5 种）、微兑现检测（7 种）、模式重复检测的完整框架进行分析，根据题材追读力标准评估，按统一 JSON 格式输出。"""

    # --- 批量运行 ---

    @classmethod
    def run_all_checks(cls, chapter_content: str, context: dict) -> dict:
        """运行所有六维检查"""
        pacing_data = context.get("pacing_data", {})
        genre = context.get("genre", "")
        return {
            "high_point": cls.check_high_point(chapter_content, genre),
            "consistency": cls.check_consistency(
                chapter_content,
                context.get("known_settings", ""),
                genre
            ),
            "pacing": cls.check_pacing(genre=genre, **pacing_data),
            "ooc": cls.check_ooc(
                chapter_content,
                context.get("character_profiles", ""),
                genre
            ),
            "continuity": cls.check_continuity(
                context.get("previous_ending", ""),
                chapter_content[:500],
                genre
            ),
            "reader_pull": cls.check_reader_pull(chapter_content, genre)
        }
