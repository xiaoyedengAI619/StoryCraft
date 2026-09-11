"""
章节分析器

负责单次 LLM 调用，返回章节的完整分析：
- 钩子分类（6种类型 + 强度）
- 爽点检测（12种模式 + 质量）
- Strand 判定（quest/fire/constellation）
- 章末情绪
- 实体提取
- 伏笔识别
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
from app.pydantic_models.state_models import (
    HookType,
    HookStrength,
    CoolPointType,
    StrandType
)


class ChapterAnalyzer:
    """章节分析器（单次结构化输出）"""

    # 结构化输出 schema。
    # 只给 strand 加 enum：它是唯一被下游强校验的字段（DataAgent 会做 StrandType(strand)，
    # 非法取值直接抛错）；其余字段只约束类型，不臆造业务枚举，避免与服务端约束过强耦合。
    ANALYSIS_JSON_SCHEMA: Dict[str, Any] = {
        "type": "object",
        "additionalProperties": False,
        "required": ["hook", "strand", "ending_emotion", "cool_points", "entities", "foreshadowing"],
        "properties": {
            "hook": {
                "type": "object",
                "additionalProperties": False,
                "required": ["type", "strength", "content"],
                "properties": {
                    "type": {"type": "string", "description": "钩子类型"},
                    "strength": {"type": "string", "description": "strong / medium / weak"},
                    "content": {"type": "string"},
                    "genre_fit": {"type": "number"},
                },
            },
            "cool_points": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["type", "description", "chapter_position"],
                    "properties": {
                        "type": {"type": "string"},
                        "quality": {"type": "string", "description": "high / medium / low"},
                        "description": {"type": "string"},
                        "chapter_position": {"type": "string", "description": "开头/中间/结尾"},
                    },
                },
            },
            "strand": {"type": "string", "enum": ["quest", "fire", "constellation"]},
            "ending_emotion": {"type": "string"},
            "entities": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["type", "name"],
                    "properties": {
                        "type": {"type": "string", "description": "character/location/item/organization/concept"},
                        "name": {"type": "string"},
                        "description": {"type": "string"},
                    },
                },
            },
            "foreshadowing": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["content", "target_chapter_offset"],
                    "properties": {
                        "content": {"type": "string"},
                        "target_chapter_offset": {"type": "integer"},
                    },
                },
            },
        },
    }

    def __init__(self, llm_client: LLMClient):
        self.llm = llm_client
        logger.info("章节分析器初始化完成")

    ANALYSIS_PROMPT_TEMPLATE = """你是小说章节分析专家。请分析以下章节，返回 JSON 格式的完整分析。

**章节内容：**
{content}

**题材：** {genre}

**分析要求：**

1. **钩子分析（hook）**：
   - type: 危机钩|悬念钩|情绪钩|选择钩|渴望钩|反转钩
   - strength: strong|medium|weak
   - content: 具体的钩子内容（章末留下的悬念）
   - genre_fit: 0-1 之间的浮点数，表示与题材的适配度

2. **爽点检测（cool_points）**：
   - type: 装逼打脸|扮猪吃虎|越级反杀|打脸权威|反派翻车|甜蜜超预期|迪化误解|身份掉马|实力展示|复仇成功|获得宝物|境界突破
   - quality: high|medium|low
   - description: 具体描述
   - chapter_position: 开头|中间|结尾

3. **Strand 判定（strand）**：
   - quest: 主线剧情推进（打怪、升级、完成任务）
   - fire: 感情线（恋爱、友情、师徒情）
   - constellation: 世界观/日常（探索设定、日常互动）

4. **章末情绪（ending_emotion）**：
   - 紧张|期待|温馨|悲伤|愤怒|兴奋|平静等

5. **实体提取（entities）**：
   - 新出现的角色、地点、物品
   - 格式：[{{"type": "character|location|item", "name": "名称", "description": "描述"}}]

6. **伏笔识别（foreshadowing）**：
   - 本章新埋下的伏笔
   - 格式：[{{"content": "伏笔内容", "target_chapter_offset": 预计多少章后回收}}]

**返回格式（严格 JSON）：**
```json
{{
  "hook": {{
    "type": "危机钩",
    "strength": "strong",
    "content": "主角被强敌包围，生死未卜",
    "genre_fit": 0.9
  }},
  "cool_points": [
    {{
      "type": "装逼打脸",
      "quality": "high",
      "description": "主角展示隐藏实力，震惊全场",
      "chapter_position": "中间"
    }}
  ],
  "strand": "quest",
  "ending_emotion": "紧张",
  "entities": [
    {{
      "type": "character",
      "name": "张三",
      "description": "神秘高手"
    }}
  ],
  "foreshadowing": [
    {{
      "content": "神秘玉佩发出微光",
      "target_chapter_offset": 10
    }}
  ]
}}
```

**注意：**
- 只返回 JSON，不要有任何额外文字
- 如果某个维度没有内容，返回空数组 [] 或 null
- cool_points 可以有多个，entities 和 foreshadowing 也可以有多个
"""

    async def analyze(
        self,
        content: str,
        genre: str = "玄幻"
    ) -> Dict[str, Any]:
        """
        分析章节内容（单次 LLM 调用）

        Args:
            content: 章节内容
            genre: 题材类型

        Returns:
            完整的分析结果字典

        Raises:
            ValueError: JSON 解析失败
            RuntimeError: LLM 调用失败
        """
        try:
            # 构建 Prompt
            prompt = self.ANALYSIS_PROMPT_TEMPLATE.format(
                content=content,  # 章末包含钩子和状态变化，不能静默截掉
                genre=genre
            )

            # 首选：服务端按 JSON Schema 强约束输出（strand 由 enum 兜住，
            # 否则非法取值会在 DataAgent 里 StrandType(...) 直接抛错）
            if structured_output_available() and hasattr(self.llm, "structured_json"):
                try:
                    logger.info("开始调用 LLM 分析章节（结构化输出）...")
                    analysis = await self.llm.structured_json(
                        instructions=(
                            "你是小说章节分析师。按给定的 JSON Schema 输出分析结果，只输出该对象。"
                            "hook 必须给出类型与强度；cool_points/entities/foreshadowing 没有内容时给空数组。"
                        ),
                        user_input=prompt,
                        schema=self.ANALYSIS_JSON_SCHEMA,
                        schema_name="chapter_analysis",
                        max_output_tokens=4096,
                    )
                    self._validate_analysis(analysis)
                    logger.info("章节分析完成（结构化输出）")
                    return analysis
                except StructuredOutputUnavailable as e:
                    disable_structured_output(str(e))
                except Exception as e:
                    logger.warning(f"结构化分析失败，回退 json_object 路径: {type(e).__name__}: {e}")

            # 调用 LLM
            logger.info("开始调用 LLM 分析章节...")
            response = await self.llm.chat(
                messages=[{"role": "user", "content": prompt}],
                temperature=0.3,  # 降低温度，提高稳定性
                max_tokens=4096,
                response_format={"type": "json_object"},
            )

            # 提取 JSON
            analysis = self._extract_json(response)

            # 验证必需字段
            self._validate_analysis(analysis)

            logger.info("章节分析完成")
            return analysis

        except json.JSONDecodeError as e:
            logger.error(f"JSON 解析失败: {e}, 原始响应: {response[:200]}")
            raise ValueError(f"LLM 返回的 JSON 格式错误: {e}")

        except Exception as e:
            logger.error(f"章节分析失败: {e}")
            raise RuntimeError(f"章节分析失败: {e}") from e

    def _extract_json(self, text: str) -> Dict[str, Any]:
        """
        从 LLM 响应中提取 JSON

        支持两种格式：
        1. 纯 JSON
        2. Markdown 代码块包裹的 JSON
        """
        # 尝试直接解析
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass

        # 尝试提取 Markdown 代码块中的 JSON
        json_match = re.search(r'```(?:json)?\s*(\{.*?\})\s*```', text, re.DOTALL)
        if json_match:
            try:
                return json.loads(json_match.group(1))
            except json.JSONDecodeError:
                pass

        # 尝试提取第一个完整的 JSON 对象
        json_match = re.search(r'\{.*\}', text, re.DOTALL)
        if json_match:
            return json.loads(json_match.group(0))

        raise json.JSONDecodeError("无法从响应中提取 JSON", text, 0)

    def _validate_analysis(self, analysis: Dict[str, Any]):
        """验证分析结果的必需字段"""
        required_fields = ["hook", "strand", "ending_emotion"]

        for field in required_fields:
            if field not in analysis:
                raise ValueError(f"分析结果缺少必需字段: {field}")

        # 验证 hook 结构
        hook = analysis.get("hook")
        if hook:
            if "type" not in hook or "strength" not in hook:
                raise ValueError("hook 缺少 type 或 strength 字段")

        # 确保数组字段存在
        if "cool_points" not in analysis:
            analysis["cool_points"] = []
        if "entities" not in analysis:
            analysis["entities"] = []
        if "foreshadowing" not in analysis:
            analysis["foreshadowing"] = []

    async def analyze_batch(
        self,
        chapters: list[Dict[str, str]],
        genre: str = "玄幻"
    ) -> list[Dict[str, Any]]:
        """
        批量分析章节

        Args:
            chapters: 章节列表 [{"chapter_number": 1, "content": "..."}]
            genre: 题材类型

        Returns:
            分析结果列表
        """
        results = []
        for chapter in chapters:
            try:
                analysis = await self.analyze(
                    content=chapter["content"],
                    genre=genre
                )
                analysis["chapter_number"] = chapter["chapter_number"]
                results.append(analysis)
            except Exception as e:
                logger.error(f"分析第 {chapter.get('chapter_number')} 章失败: {e}")
                # 继续处理其他章节
                continue

        return results
