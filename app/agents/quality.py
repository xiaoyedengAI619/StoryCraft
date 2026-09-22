"""
QualityAgent —— 合并六维审查为单次 LLM 调用
基于 prompt/agents/*-checker.md 的领域知识，一个 prompt 覆盖全部 6 个检查维度
"""

import json
import re
from typing import Dict, Any, Optional
from loguru import logger

from app.llm.llm_client import (
    LLMClient,
    StructuredOutputUnavailable,
    disable_structured_output,
    structured_output_available,
)
from app.knowledge.prompt_loader import PromptLoader

#: 六维名称的唯一来源（_parse_response 与 review_chapter_quality 都用它，
#: 免得两处各写一份列表后悄悄漂移）。
SCORE_DIMENSIONS = ("high_point", "consistency", "pacing", "ooc", "continuity", "reader_pull")

# 六维审查的结构化输出 schema。
# 六个维度都设为必需，避免"只审了两维"的半截结果被当成审查完成；
# metrics 故意不入 schema（取值形态不固定），由 _parse_response 兜底成 {}。
_DIMENSION_SCHEMA = {    "type": "object",
    "additionalProperties": False,
    "required": ["overall_score", "pass", "issues", "summary"],
    "properties": {
        "overall_score": {"type": "number"},
        "pass": {"type": "boolean"},
        "issues": {"type": "array", "items": {"type": "string"}},
        "summary": {"type": "string"},
    },
}

QUALITY_JSON_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["overall_score", "dimensions", "key_issues", "suggestions"],
    "properties": {
        "overall_score": {"type": "number", "description": "0-100 总分"},
        "dimensions": {
            "type": "object",
            "additionalProperties": False,
            "required": [
                "high_point", "consistency", "pacing",
                "ooc", "continuity", "reader_pull",
            ],
            "properties": {
                "high_point": _DIMENSION_SCHEMA,
                "consistency": _DIMENSION_SCHEMA,
                "pacing": _DIMENSION_SCHEMA,
                "ooc": _DIMENSION_SCHEMA,
                "continuity": _DIMENSION_SCHEMA,
                "reader_pull": _DIMENSION_SCHEMA,
            },
        },
        "key_issues": {"type": "array", "items": {"type": "string"}},
        "suggestions": {"type": "array", "items": {"type": "string"}},
    },
}


class QualityAgent:
    """合并六维审查 Agent —— 1 次 LLM 调用完成全部质量检查"""

    CHECKER_NAMES = [
        "high-point-checker",
        "consistency-checker",
        "pacing-checker",
        "ooc-checker",
        "continuity-checker",
        "reader-pull-checker",
    ]

    def __init__(self, llm_client: LLMClient):
        self.llm_client = llm_client
        self._system_prompt = None
        logger.info("QualityAgent 初始化完成")

    def _build_system_prompt(self) -> str:
        """构建合并后的系统提示词，加载全部 6 个 checker 的领域知识"""
        if self._system_prompt:
            return self._system_prompt

        parts = []
        for name in self.CHECKER_NAMES:
            knowledge = PromptLoader.load_agent_spec(name)
            if knowledge:
                # 截取核心知识（去重、控制总长度在 ~10000 字符）
                parts.append(knowledge[:1600])
                logger.debug(f"加载 {name}: {len(knowledge)} 字符 → 截取 1600 字符")
            else:
                logger.warning(f"无法加载 {name}，QualityAgent 将跳过该维度")

        schema = PromptLoader.get_checker_output_schema()
        if not schema:
            schema = self._fallback_schema()

        combined = "\n\n---\n\n".join(parts)

        self._system_prompt = f"""你是小说质量审查专家，负责对章节进行六维质量检查。以下是你需要掌握的 6 个维度的检查知识：

{combined}

## 输出格式要求
请严格按照以下 JSON 格式输出（不要包含 markdown 代码块标记）：

{schema}

## 输出结构
请在单个 JSON 中输出全部 6 个维度的审查结果：
```json
{{
  "agent": "quality-agent",
  "chapter": <章节号>,
  "overall_score": <0-100>,
  "pass": <true/false>,
  "dimensions": {{
    "high_point": {{"overall_score": <0-100>, "pass": <bool>, "issues": [...], "metrics": {{...}}, "summary": "..."}},
    "consistency": {{"overall_score": <0-100>, "pass": <bool>, "issues": [...], "metrics": {{...}}, "summary": "..."}},
    "pacing": {{"overall_score": <0-100>, "pass": <bool>, "issues": [...], "metrics": {{...}}, "summary": "..."}},
    "ooc": {{"overall_score": <0-100>, "pass": <bool>, "issues": [...], "metrics": {{...}}, "summary": "..."}},
    "continuity": {{"overall_score": <0-100>, "pass": <bool>, "issues": [...], "metrics": {{...}}, "summary": "..."}},
    "reader_pull": {{"overall_score": <0-100>, "pass": <bool>, "issues": [...], "metrics": {{...}}, "summary": "..."}}
  }},
  "cross_cutting_issues": [],
  "summary": "整体评价（1-2 句话）"
}}
```

注意：
- 每个维度都必须输出，不可跳过
- 交叉推理：检查某个维度时可以参考其他维度的发现（如 pacing 问题可能与 consistency 冲突相关）
- issues 数组中的每个问题必须包含：id, type, severity, location, description, suggestion
"""
        return self._system_prompt

    @staticmethod
    def _fallback_schema() -> str:
        return """## 标准 JSON Schema
```json
{
  "agent": "checker-name",
  "chapter": 100,
  "overall_score": 85,
  "pass": true,
  "issues": [
    {
      "id": "ISSUE_001",
      "type": "问题类型",
      "severity": "critical|high|medium|low",
      "location": "位置描述",
      "description": "问题描述",
      "suggestion": "修复建议"
    }
  ],
  "metrics": {},
  "summary": "简短总结"
}
```"""

    async def analyze(
        self,
        chapter_content: str,
        chapter_number: int = 0,
        context: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        执行六维合并审查

        Args:
            chapter_content: 章节正文
            chapter_number: 章节号
            context: 上下文信息（character_profiles, known_settings, pacing_data, previous_ending, genre）

        Returns:
            结构化审查结果
        """
        ctx = context or {}
        system = self._build_system_prompt()

        # 组装用户提示词 —— 包含全部 6 个维度所需上下文
        sections = [f"## 任务：对第 {chapter_number} 章进行六维质量审查\n"]

        # 章节内容（high_point, consistency, ooc, reader_pull 都需要）
        sections.append(f"### 章节正文\n{chapter_content}")

        # 已知设定（consistency）
        known_settings = ctx.get("known_settings", "")
        if known_settings:
            sections.append(f"### 已知世界观设定\n{known_settings}")

        chapter_outline = ctx.get("chapter_outline", "")
        if chapter_outline:
            sections.append(f"### 本章章纲（逐项核对）\n{chapter_outline}\n请核对必须发生的场景、时间、伏笔与禁止事项；区分遗漏、直接矛盾和允许的细节扩写，在一致性问题中列出具体原文证据、违反的规则及修复建议。")

        # 角色人设（ooc）
        character_profiles = ctx.get("character_profiles", "")
        if character_profiles:
            sections.append(f"### 角色人设\n{character_profiles}")

        # 节奏数据（pacing）
        pacing_data = ctx.get("pacing_data", {})
        if pacing_data:
            pacing_text = self._format_pacing_context(pacing_data)
            sections.append(f"### 节奏状态\n{pacing_text}")

        # 上章结尾（continuity）
        previous_ending = ctx.get("previous_ending", "")
        if previous_ending:
            sections.append(f"### 上章结尾（连贯性检查用）\n{previous_ending}")

        # 题材（可选，用于题材特定标准）
        genre = ctx.get("genre", "")
        if genre:
            sections.append(f"### 题材\n{genre}")

        user_prompt = "\n\n".join(sections)

        if structured_output_available() and hasattr(self.llm_client, "structured_json"):
            try:
                data = await self.llm_client.structured_json(
                    instructions=system,
                    user_input=user_prompt,
                    schema=QUALITY_JSON_SCHEMA,
                    schema_name="chapter_quality_review",
                    max_output_tokens=4096,
                )
                parsed = self._parse_response(json.dumps(data, ensure_ascii=False), chapter_number)
                if parsed.get("error"):
                    raise ValueError(parsed["error"])
                logger.info("质量审查完成（结构化输出）")
                return parsed
            except StructuredOutputUnavailable as e:
                disable_structured_output(str(e))
            except Exception as e:
                logger.warning(f"结构化审查失败，回退 json_object 路径: {type(e).__name__}: {e}")

        try:
            response = await self.llm_client.generate(
                prompt=user_prompt,
                system_prompt=system,
                temperature=0.3,
                response_format={"type": "json_object"}
            )
            return self._parse_response(response, chapter_number)
        except Exception as e:
            logger.error(f"QualityAgent 审查失败: {e}")
            return self._error_result(str(e))

    @staticmethod
    def _format_pacing_context(pacing_data: Dict[str, Any]) -> str:
        lines = []
        recent = pacing_data.get("recent_strands", "")
        if recent:
            lines.append(f"最近章节 Strand 分布:\n{recent}")
        lines.append(
            f"统计: Quest连续={pacing_data.get('quest_streak', 0)}章, "
            f"Fire断档={pacing_data.get('fire_gap', 0)}章, "
            f"Constellation断档={pacing_data.get('constellation_gap', 0)}章, "
            f"Quest比例={pacing_data.get('quest_ratio', 'N/A')}%, "
            f"Fire比例={pacing_data.get('fire_ratio', 'N/A')}%, "
            f"Constellation比例={pacing_data.get('constellation_ratio', 'N/A')}%"
        )
        warnings = pacing_data.get("pacing_warnings", [])
        if warnings:
            lines.append(f"预警: {', '.join(warnings)}")
        return "\n".join(lines)

    @staticmethod
    def _coerce_score(value: Any, default: float = 0.0) -> float:
        """把模型可能写歪的分数统一成数值。

        模型偶尔把分数写成 {"overall_score": 81} 或 "81分"；这类值直接参与
        round() / >= 比较会抛 TypeError，被 analyze() 吞成"审查失败"，
        于是成功的审查被误报为失败。
        """
        if isinstance(value, dict):
            value = value.get("overall_score", default)
        try:
            return float(value)
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _parse_response(response: str, chapter_number: int) -> Dict[str, Any]:
        """解析 LLM 返回的 JSON，提取结构化结果"""
        try:
            result = json.loads(response)
        except json.JSONDecodeError:
            match = re.search(r'\{.*\}', response, re.DOTALL)
            if match:
                try:
                    result = json.loads(match.group())
                except json.JSONDecodeError:
                    return QualityAgent._error_result("JSON 解析失败")
            else:
                return QualityAgent._error_result("JSON 解析失败")

        # 提取各维度分数和问题
        dimensions = result.get("dimensions", {})
        dim_scores = {}
        all_issues = []
        all_suggestions = []

        for dim_name in SCORE_DIMENSIONS:
            dim = dimensions.get(dim_name, {})
            score = QualityAgent._coerce_score(dim.get("overall_score", 0))
            dim_scores[dim_name] = {
                "overall_score": score,
                "pass": dim.get("pass", score >= 70),
                "issues": dim.get("issues", []),
                "metrics": dim.get("metrics", {}),
                "summary": dim.get("summary", ""),
            }
            for issue in dim.get("issues", []):
                if isinstance(issue, dict):
                    all_issues.append(issue.get("description", str(issue)))
                    if issue.get("suggestion"):
                        all_suggestions.append(issue["suggestion"])

        # 交叉问题
        for issue in result.get("cross_cutting_issues", []):
            if isinstance(issue, dict):
                all_issues.append(issue.get("description", str(issue)))

        total_score = QualityAgent._coerce_score(result.get("overall_score", 0))
        if not total_score and dim_scores:
            scores = [d["overall_score"] for d in dim_scores.values()]
            total_score = sum(scores) / len(scores)

        return {
            "total_score": round(total_score, 1),
            "dimension_scores": dim_scores,
            "overall_assessment": QualityAgent._get_assessment(total_score),
            "key_issues": all_issues[:5],
            "suggestions": all_suggestions[:5],
        }

    @staticmethod
    def _get_assessment(total_score: float) -> str:
        if total_score >= 90:
            return "优秀"
        elif total_score >= 80:
            return "良好"
        elif total_score >= 70:
            return "及格"
        elif total_score >= 60:
            return "需改进"
        return "不及格"

    @staticmethod
    def _error_result(error_msg: str) -> Dict[str, Any]:
        return {
            "error": error_msg,
            "total_score": 0,
            "dimension_scores": {},
            "overall_assessment": "审查失败",
            "key_issues": [error_msg],
            "suggestions": [],
        }
