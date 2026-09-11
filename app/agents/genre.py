"""
GenreAgent —— 题材专项审查
基于 prompt/templates/genres/ 和 prompt/genres/ 的题材知识，检查章节是否符合题材约定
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
from app.knowledge.genre_templates import GenreTemplates

# 题材审查的结构化输出 schema（metrics 取值形态不固定，交由 _parse_response 兜底成 {}）
GENRE_REVIEW_JSON_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["overall_score", "genre_fit", "pass", "issues", "summary"],
    "properties": {
        "overall_score": {"type": "number", "description": "0-100 题材符合度总分"},
        "genre_fit": {"type": "number", "description": "0-1 题材贴合度"},
        "pass": {"type": "boolean", "description": "是否通过题材审查"},
        "issues": {"type": "array", "items": {"type": "string"}},
        "summary": {"type": "string"},
    },
}


class GenreAgent:
    """题材专项审查 Agent —— 检查章节是否符合当前题材的标准和读者期待"""

    def __init__(self, llm_client: LLMClient):
        self.llm_client = llm_client
        logger.info("GenreAgent 初始化完成")

    def _build_genre_prompt(self, genre: str) -> str:
        """根据题材构建审查系统提示词"""
        template = GenreTemplates.get_template(genre)
        if not template:
            return ""

        # 获取题材目录下的参考文件列表
        genre_dir = GenreTemplates.GENRE_TEMPLATE_MAP.get(genre, genre)
        ref_files = GenreTemplates.list_genre_files(genre_dir) or []

        # 加载参考文件摘要
        ref_texts = []
        for fname in ref_files[:3]:  # 最多加载 3 个参考文件
            ref = GenreTemplates.get_genre_reference(genre_dir, fname)
            if ref:
                ref_texts.append(ref[:1000])

        ref_section = ""
        if ref_texts:
            ref_section = "\n\n## 题材参考标准\n\n" + "\n\n---\n\n".join(ref_texts)

        return f"""你是 {genre} 题材的小说审查专家。请根据以下题材创作标准，检查章节是否满足该题材的关键要求。

## 题材创作指导
{template[:2500]}

{ref_section}

## 输出格式
请严格按照以下 JSON 格式输出（不要包含 markdown 代码块标记）：
```json
{{
  "agent": "genre-agent",
  "genre": "{genre}",
  "overall_score": <0-100>,
  "pass": <true/false>,
  "genre_fit": <0-100, 题材契合度>,
  "issues": [
    {{
      "id": "GENRE_001",
      "type": "题材偏离|爽点不足|节奏不符|人设不符|套路缺失",
      "severity": "critical|high|medium|low",
      "location": "位置描述",
      "description": "问题描述（从题材角度）",
      "suggestion": "修复建议（应符合题材惯例）"
    }}
  ],
  "metrics": {{
    "genre_trope_usage": <0-100>,
    "reader_expectation_match": <0-100>
  }},
  "summary": "题材维度评价（1-2 句话）"
}}
```

审查要点：
- 题材套路是否正确使用（如玄幻的废柴逆袭、狗血的反转追妻）
- 爽点/虐点密度是否匹配题材惯例
- 角色设计是否符合题材画像
- 节奏是否符合该题材读者的阅读期待
"""

    async def analyze(
        self,
        chapter_content: str,
        genre: str = "",
        chapter_number: int = 0
    ) -> Optional[Dict[str, Any]]:
        """
        执行题材专项审查

        Args:
            chapter_content: 章节正文
            genre: 题材名称
            chapter_number: 章节号

        Returns:
            题材审查结果，题材未知时返回 None
        """
        if not genre:
            logger.info("未指定题材，跳过 GenreAgent")
            return None

        system = self._build_genre_prompt(genre)
        if not system:
            logger.info(f"题材 '{genre}' 无对应模板，跳过 GenreAgent")
            return None

        user_prompt = f"""## 任务：对第 {chapter_number} 章进行 {genre} 题材专项审查

### 章节正文
{chapter_content}

请根据题材创作标准，检查本章是否满足 {genre} 的关键要求，按 JSON 格式输出。"""

        try:
            # 首选：服务端按 JSON Schema 强约束输出（pass/summary 等结构必须齐全）
            if structured_output_available() and hasattr(self.llm_client, "structured_json"):
                try:
                    data = await self.llm_client.structured_json(
                        instructions=system,
                        user_input=user_prompt,
                        schema=GENRE_REVIEW_JSON_SCHEMA,
                        schema_name="chapter_genre_review",
                        max_output_tokens=2048,
                    )
                    parsed = self._parse_response(json.dumps(data, ensure_ascii=False), genre)
                    if parsed.get("error"):
                        raise ValueError(parsed["error"])
                    logger.info("题材审查完成（结构化输出）")
                    return parsed
                except StructuredOutputUnavailable as e:
                    disable_structured_output(str(e))
                except Exception as e:
                    logger.warning(f"结构化题材审查失败，回退 json_object 路径: {type(e).__name__}: {e}")

            response = await self.llm_client.generate(
                prompt=user_prompt,
                system_prompt=system,
                temperature=0.3,
                response_format={"type": "json_object"}
            )
            return self._parse_response(response, genre)
        except Exception as e:
            logger.error(f"GenreAgent 审查失败: {e}")
            return self._empty_result(genre)

    @staticmethod
    def _parse_response(response: str, genre: str) -> Dict[str, Any]:
        try:
            result = json.loads(response)
        except json.JSONDecodeError:
            match = re.search(r'\{.*\}', response, re.DOTALL)
            if match:
                try:
                    result = json.loads(match.group())
                except json.JSONDecodeError:
                    return GenreAgent._empty_result(genre)
            else:
                return GenreAgent._empty_result(genre)

        return {
            "genre_score": result.get("overall_score", 0),
            "genre_fit": result.get("genre_fit", 0),
            "pass": result.get("pass", False),
            "issues": result.get("issues", []),
            "metrics": result.get("metrics", {}),
            "summary": result.get("summary", ""),
        }

    @staticmethod
    def _empty_result(genre: str) -> Dict[str, Any]:
        return {
            "error": f"{genre} 题材审查未获取到有效结果",
            "genre_score": 0,
            "genre_fit": 0,
            "pass": False,
            "issues": [],
            "metrics": {},
            "summary": f"{genre} 题材审查未获取到有效结果",
        }
