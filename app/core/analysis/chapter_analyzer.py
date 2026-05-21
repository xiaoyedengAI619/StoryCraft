"""
章节分析器

单次 LLM 调用，返回完整的章节分析结果：
- 钩子分类
- 爽点检测
- Strand 判定
- 实体提取
- 伏笔识别
"""

import json
from typing import Dict, Any, Optional, List
from loguru import logger
from pydantic import BaseModel, ValidationError
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

from app.ai_core.llm_client import LLMClient
from app.models.state_models import (
    Hook,
    HookType,
    HookStrength,
    CoolPoint,
    CoolPointType,
    StrandType
)


class ChapterAnalysisResult(BaseModel):
    """用于承接大模型输出的总模型"""
    hook: Hook
    cool_points: List[CoolPoint]
    strand: StrandType
    ending_emotion: str
    entities: List[dict] = []      # 实体列表
    foreshadowing: List[dict] = [] # 伏笔列表


class ChapterAnalyzer:
    """章节分析器（单次 LLM 调用）"""

    def __init__(self, llm_client: LLMClient):
        self.llm = llm_client

    # 系统指令（只包含规则和 JSON 模板）
    SYSTEM_PROMPT = """你是小说章节分析专家。请严格按照以下 JSON 格式返回分析结果。

## 分析要求

返回以下 JSON 格式（必须严格遵守）：

```json
{
  "hook": {
    "type": "危机钩|悬念钩|情绪钩|选择钩|渴望钩|反转钩",
    "strength": "strong|medium|weak",
    "content": "章末钩子的具体内容描述",
    "genre_fit": 0.85
  },
  "cool_points": [
    {
      "type": "装逼打脸|扮猪吃虎|越级反杀|打脸权威|反派翻车|甜蜜超预期|迪化误解|身份掉马|实力展示|复仇成功|获得宝物|境界突破",
      "quality": "high|medium|low",
      "description": "爽点的具体描述",
      "chapter_position": "开头|中间|结尾"
    }
  ],
  "strand": "quest|fire|constellation",
  "ending_emotion": "紧张|期待|温馨|悲伤|愤怒|...",
  "entities": [
    {
      "name": "实体名称",
      "type": "character|location|item|organization",
      "description": "简短描述"
    }
  ],
  "foreshadowing": [
    {
      "content": "伏笔内容",
      "type": "planted|resolved",
      "tags": ["标签1", "标签2"]
    }
  ]
}
```

## 分析说明

### 1. 钩子分类（hook）
- **危机钩**：危险逼近，读者必须立刻知道结果
- **悬念钩**：未解之谜，读者想知道答案
- **情绪钩**：情感冲击，期待情绪释放
- **选择钩**：两难抉择，想知道主角选择
- **渴望钩**：期待奖励，想看到主角获得
- **反转钩**：剧情反转，想知道真相

强度判定：
- **strong**：必须立刻知道，否则睡不着
- **medium**：想知道但可以等
- **weak**：维持阅读惯性

### 2. 爽点检测（cool_points）
识别章节中的爽点模式，可以有多个。

### 3. Strand 判定（strand）
- **quest**：主线剧情推进（目标60%）
- **fire**：感情线发展（目标20%）
- **constellation**：世界观/日常（目标20%）

### 4. 实体提取（entities）
提取章节中出现的重要实体。

### 5. 伏笔识别（foreshadowing）
- **planted**：新埋下的伏笔
- **resolved**：回收的伏笔

请严格按照 JSON 格式返回，不要添加任何额外文字。
"""

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type((json.JSONDecodeError, ValidationError, ValueError))
    )
    async def analyze(
        self,
        content: str,
        genre: str = "玄幻",
        chapter_number: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        分析章节内容

        Args:
            content: 章节内容
            genre: 题材类型
            chapter_number: 章节号（可选）

        Returns:
            Dict: 完整的分析结果
        """
        try:
            # 智能截断：保留头部和尾部，确保钩子不丢失
            if len(content) > 5000:
                safe_content = content[:2000] + "\n\n...[中间内容省略]...\n\n" + content[-3000:]
                logger.info(f"章节内容过长({len(content)}字)，已截断为 5000 字（保留头尾）")
            else:
                safe_content = content

            # 用户输入（只包含纯净的业务数据）
            user_prompt = f"请分析以下{genre}小说的章节内容：\n\n{safe_content}"

            logger.info(f"开始分析章节{f' {chapter_number}' if chapter_number else ''}")

            # 调用 LLM（使用 System/User 角色分离）
            response = await self.llm.generate(
                prompt=user_prompt,
                system_prompt=self.SYSTEM_PROMPT,
                response_format={"type": "json_object"}
            )

            # 解析 JSON
            try:
                analysis = json.loads(response)
            except json.JSONDecodeError:
                # 兜底：使用正则提取 JSON
                import re
                json_match = re.search(r'\{.*\}', response, re.DOTALL)
                if json_match:
                    analysis = json.loads(json_match.group())
                else:
                    raise ValueError("无法从响应中提取 JSON")

            # 使用 Pydantic 验证数据
            validated_result = ChapterAnalysisResult.model_validate(analysis)

            logger.info(
                f"章节分析完成: hook={validated_result.hook.type.value}, "
                f"strand={validated_result.strand.value}, "
                f"cool_points={len(validated_result.cool_points)}"
            )

            # 返回验证后的字典
            return validated_result.model_dump()

        except Exception as e:
            logger.error(f"章节分析失败: {e}")
            raise

