"""
Layer 1: 总纲生成器 (OverallOutlineGenerator)

输入: ProjectConfig（题材、世界观、情节标签）
输出: title, theme, core_conflict, characters, story_arc, world_setting

三层大纲的起点，generate_overall_outline 工具调用此服务。
"""

import json
from typing import Dict, Any, List, Optional
from loguru import logger
from pydantic import BaseModel, Field

from app.pydantic_models.project import ProjectConfig
from app.knowledge.genre_templates import GenreTemplates


# ── LangChain 结构化输出的 Pydantic 模型 ──

class CharacterOutline(BaseModel):
    name: str = Field(description="角色名")
    role: str = Field(description="角色定位（主角/反派/配角）")
    brief: str = Field(description="一句话简介")
    personality: str = Field(description="性格特征")
    goal: str = Field(description="角色目标")
    arc: str = Field(description="角色弧线")


class StoryArc(BaseModel):
    opening: str = Field(description="开篇")
    development: str = Field(description="发展")
    twist: str = Field(description="转折")
    climax: str = Field(description="高潮")
    resolution: str = Field(description="结局")


class WorldSetting(BaseModel):
    power_system: str = Field(description="力量体系")
    factions: List[str] = Field(description="主要势力")
    locations: List[str] = Field(description="重要地点")
    hard_rules: List[str] = Field(description="核心规则")
    era_background: Optional[str] = Field(default="", description="时代背景")


class OutlineOutput(BaseModel):
    """总纲结构化输出"""
    title: str = Field(description="书名（吸引人，贴合题材和世界观）")
    theme: str = Field(description="核心主题（一句话）")
    core_conflict: str = Field(description="核心冲突（必须与世界观设定一致）")
    ending_direction: str = Field(description="结局方向")
    story_arc: StoryArc = Field(description="故事弧线（五段式）")
    main_characters: List[CharacterOutline] = Field(
        default_factory=list, description="主角+反派+2~4配角"
    )
    world_setting: WorldSetting = Field(description="世界观设定")


class OverallOutlineGenerator:
    """Layer 1: 总纲生成器"""

    def __init__(self, llm_client, db_manager=None):
        self.llm_client = llm_client
        self.db = db_manager
        logger.info("[Layer1] 总纲生成器初始化完成")

    async def generate(
        self,
        project_id: str,
        config: ProjectConfig,
        num_chapters: int = 100,
        project_title: str = "",
        project_desc: str = "",
    ) -> Dict[str, Any]:
        """生成小说总纲"""
        genre_str = config.genre.value if hasattr(config.genre, 'value') else str(config.genre)
        time_str = config.time_setting.value if hasattr(config.time_setting, 'value') else str(config.time_setting) if config.time_setting else '现代'
        user_world = config.world_setting or ""
        user_tags = ", ".join(config.plot_tags) if config.plot_tags else ""
        user_emotions = ", ".join(config.emotion_tags) if config.emotion_tags else ""
        user_rules = config.custom_rules or ""
        temperature = getattr(config, 'temperature', 0.8) or 0.8

        genre_guidance = GenreTemplates.get_outline_guidance(
            genre=genre_str, num_chapters=num_chapters,
        )

        total_wan = getattr(config, 'target_word_count', 0) or 0
        total_wan_str = f"约 {total_wan // 10000} 万" if total_wan > 0 else "未设定"

        prompt = f"""你是专业小说大纲策划师。你必须严格基于以下用户设定生成总纲，不可偏离。

## 项目基本信息
- 项目名称：{project_title or '未命名'}
- 项目描述：{project_desc or '无'}
- 题材类型：{genre_str}
- 时代背景：{time_str}
- 目标总字数：{total_wan_str} 字
- 预估总章数：{num_chapters} 章

## 世界观设定（必须遵循）
{user_world or '无特殊限制'}

## 情节标签（必须包含）
{user_tags or '无'}

## 情感基调（必须体现）
{user_emotions or '无'}

## 用户自定义规则（强制遵守）
{user_rules or '无'}

## 题材写作指导
{genre_guidance if genre_guidance else '无特殊约束'}

## 输出要求
返回完整 JSON，每个字段都要详尽（不要只写一句话）。

1. title: 书名
2. theme: 核心主题（30字以上）
3. core_conflict: 全书核心冲突（50字以上）
4. ending_direction: 结局方向（50字以上）
5. story_arc: 五段弧线，每段 100 字以上详细描述
6. main_characters: 6~8 个角色（主角+反派+核心配角），每个含 name/role/brief/personality/goal/arc
7. world_setting: 力量体系、主要势力(含对立关系)、重要地点(含出场时机)、核心规则(含违反后果)
8. volume_plan: 分卷草稿，每卷含 volume_title/story_phase/approx_chapters(根据规划剧情来动态合理分配章节数，服务于剧情)/summary(80字+)/key_events/character_focus/ending_hook

## JSON 输出样例
参考结构，内容必须基于项目设定生成：

{{
  "title": "...",
  "theme": "...",
  "core_conflict": "...",
  "ending_direction": "...",
  "story_arc": {{"opening": "...", "development": "...", "twist": "...", "climax": "...", "resolution": "..."}},
  "main_characters": [
    {{"name": "...", "role": "主角/反派/配角", "brief": "...", "personality": "...", "goal": "...", "arc": "..."}}
  ],
  "world_setting": {{"power_system": "...", "factions": ["..."], "locations": ["..."], "hard_rules": ["..."], "era_background": "..."}},
  "volume_plan": [
    {{"volume_title": "...", "story_phase": "opening", "approx_chapters": "...", "summary": "...", "key_events": ["..."], "character_focus": ["..."], "ending_hook": "..."}}
  ]
}}"""

        logger.info(f"[Layer1] prompt长度={len(prompt)}, 世界观前100字={user_world[:100]}")

        # 防止 prompt 过长
        if len(prompt) > 6000:
            prompt = prompt[:3000] + "\n\n（题材指导已截断，重点放在用户设定上）\n\n" + prompt[-1000:]

        from app.core.json_parser import generate_with_retry
        try:
            data = await generate_with_retry(
                self.llm_client, prompt,
                required_fields=["title", "theme", "core_conflict"],
                max_tokens=8192,
                temperature=temperature,
            )
            # 规范化 world_setting：确保 lists 内元素为纯字符串，防止 AI 返回对象数组
            ws = data.get("world_setting", {})
            if isinstance(ws, dict):
                for key in ("locations", "factions", "hard_rules"):
                    val = ws.get(key, [])
                    if isinstance(val, list):
                        ws[key] = [OverallOutlineGenerator._normalize_list_item(v) for v in val]
                data["world_setting"] = ws
            logger.info(f"[Layer1] 总纲生成完成: {data.get('title', 'N/A')}")
            return data
        except ValueError as e:
            logger.error(f"[Layer1] 总纲生成失败: {e}")
            return OverallOutlineGenerator._fallback_outline(num_chapters)

    @staticmethod
    def _parse_json(text: str) -> dict:
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            import re
            match = re.search(r'\{[\s\S]*\}', text)
            if match:
                return json.loads(match.group())
            raise ValueError("无法从AI响应中提取JSON")

    @staticmethod
    def _normalize_list_item(v) -> str:
        """将数组元素规范化为字符串，防止 [object Object] 渲染问题"""
        if isinstance(v, str):
            return v
        if isinstance(v, dict):
            return v.get("name", v.get("title", str(v)[:50]))
        return str(v) if v else ""

    @staticmethod
    def _fallback_outline(num_chapters: int = 100) -> Dict[str, Any]:
        return {
            "title": "未命名作品",
            "theme": "成长与蜕变",
            "core_conflict": "主角与命运的对抗",
            "ending_direction": "主角突破自我，达成目标",
            "story_arc": {
                "opening": "主角初入江湖，天赋觉醒",
                "development": "历经磨难，结识伙伴",
                "twist": "发现真相，信念动摇",
                "climax": "最终决战",
                "resolution": "尘埃落定，新的开始"
            },
            "main_characters": [],
            "world_setting": {"power_system": "", "factions": [], "locations": [], "hard_rules": [], "era_background": ""},
        }
