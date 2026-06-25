"""
Data Agent 提示词模板
基于 prompt/agents/data-agent.md 的最佳实践
"""


class DataAgentTemplate:
    """Data Agent 提示词模板"""

    # 实体提取提示词
    ENTITY_EXTRACTION_PROMPT = """
你是一个专业的数据提取专家。请从以下章节正文中提取结构化信息。

## 章节正文
{chapter_content}

## 已知实体列表
{known_entities}

## 提取任务

### 1. 实体识别
请识别正文中出现的所有实体，包括：
- **角色**：人物名称及其别名（如"萧炎"、"他"、"少年"）
- **地点**：场景地点（如"萧家"、"云岚宗"）
- **物品**：重要物品（如"玄重尺"、"纳戒"）
- **势力**：组织/宗门（如"云岚宗"、"加玛帝国"）

### 2. 实体消歧
对于模糊的指代（如"他"、"那人"），请根据上下文判断指向哪个已知实体。

### 3. 状态变化
提取实体的状态变化，包括：
- **境界变化**：修为突破（如"斗者 → 斗师"）
- **位置变化**：地点转移
- **关系变化**：人物关系发展
- **物品获得/失去**

### 4. 新实体注册
对于首次出现的实体，请提供：
- **建议 ID**：英文标识符（如 "xiaoyan"）
- **名称**：中文名称
- **类型**：角色/地点/物品/势力
- **层级**：核心/重要/装饰
- **简介**：简短描述

## 输出格式（JSON）

```json
{{
  "entities_appeared": [
    {{
      "id": "xiaoyan",
      "type": "角色",
      "mentions": ["萧炎", "他", "少年"],
      "confidence": 0.95
    }}
  ],
  "entities_new": [
    {{
      "suggested_id": "hongyi_girl",
      "name": "红衣女子",
      "type": "角色",
      "tier": "装饰",
      "brief": "神秘的红衣女子，实力不明"
    }}
  ],
  "state_changes": [
    {{
      "entity_id": "xiaoyan",
      "field": "realm",
      "old": "斗者",
      "new": "斗师",
      "reason": "突破成功",
      "chapter": {chapter_number}
    }}
  ],
  "relationships_new": [
    {{
      "from": "xiaoyan",
      "to": "hongyi_girl",
      "type": "相识",
      "description": "初次见面，印象深刻"
    }}
  ],
  "uncertain": [
    {{
      "mention": "那位前辈",
      "candidates": [
        {{"type": "角色", "id": "yaolao"}},
        {{"type": "角色", "id": "elder_zhang"}}
      ],
      "confidence": 0.6
    }}
  ]
}}
```

## 置信度标准

| 置信度范围 | 处理方式 | 说明 |
|-----------|---------|------|
| > 0.8 | 自动采用 | 无需确认，直接写入数据库 |
| 0.5 - 0.8 | 采用但记录 warning | 采用建议值，写入 warning 日志 |
| < 0.5 | 标记待人工确认 | 不自动写入，记录到 uncertain 列表 |

## 实体管理规范

- 新实体必须在图谱中注册（遵循防幻觉第三定律）
- 实体 ID 使用英文 snake_case 格式
- 同一实体的不同名称（别名/指代）必须消歧后统一
- 状态变化必须标注发生的章节号

请严格按照 JSON 格式输出。
"""

    # 章节摘要生成提示词
    CHAPTER_SUMMARY_PROMPT = """
请为以下章节生成结构化摘要。

## 章节信息
- **章节号**：{chapter_number}
- **章节标题**：{chapter_title}

## 章节正文
{chapter_content}

## 摘要要求

### 1. 剧情摘要（100-150字）
概括本章的主要事件和情节发展。

### 2. 关键信息
- **时间**：本章发生的时间
- **地点**：主要场景
- **出场角色**：本章出现的角色列表
- **状态变化**：重要的状态变化

### 3. 钩子分析
- **钩子类型**：危机钩/悬念钩/情感钩/反转钩
- **钩子强度**：strong/medium/weak
- **钩子内容**：具体的钩子描述

### 4. 伏笔处理
- **埋设的伏笔**：本章新埋下的伏笔
- **推进的伏笔**：本章推进的已有伏笔
- **回收的伏笔**：本章回收的伏笔

### 5. 情绪基调
本章的整体情绪氛围（如：紧张、温馨、激昂、悲伤）

### 6. 章节元数据（chapter_meta）
提取章节的结构化元数据，用于追读力追踪：
- **钩子类型**：危机钩/悬念钩/情绪钩/选择钩/渴望钩
- **钩子强度**：strong/medium/weak
- **钩子内容**：具体的章末钩子描述
- **开头类型**：动作开场/对话开场/描写开场/悬念开场
- **是否为过渡章**：是/否
- **章节节奏**：快速/中等/舒缓

## 输出格式

```markdown
---
chapter: {chapter_number:04d}
time: "具体时间"
location: "主要地点"
characters: ["角色1", "角色2"]
state_changes: ["变化1", "变化2"]
hook_type: "钩子类型"
hook_strength: "strong/medium/weak"
emotion: "情绪基调"
---

## 剧情摘要
{剧情摘要内容}

## 钩子
{钩子具体描述}

## 伏笔
- [埋设] 伏笔内容
- [推进] 伏笔内容
- [回收] 伏笔内容

## 关键对话
- "重要对话1"
- "重要对话2"
```
"""

    @classmethod
    def build_extraction_prompt(
        cls,
        chapter_content: str,
        chapter_number: int,
        known_entities: list
    ) -> str:
        """构建实体提取提示词"""
        entities_text = "\n".join([
            f"- {e['id']}: {e['name']} ({e['type']})"
            for e in known_entities
        ])

        return cls.ENTITY_EXTRACTION_PROMPT.format(
            chapter_content=chapter_content,
            chapter_number=chapter_number,
            known_entities=entities_text
        )

    @classmethod
    def build_summary_prompt(
        cls,
        chapter_number: int,
        chapter_title: str,
        chapter_content: str
    ) -> str:
        """构建章节摘要提示词"""
        return cls.CHAPTER_SUMMARY_PROMPT.format(
            chapter_number=chapter_number,
            chapter_title=chapter_title,
            chapter_content=chapter_content
        )
