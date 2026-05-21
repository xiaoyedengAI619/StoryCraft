"""
大纲生成器（Outline Generator）
负责根据项目配置生成小说大纲
"""

import uuid
import json
from typing import Optional, List, Dict, Any
from datetime import datetime
from loguru import logger

from app.db import DatabaseManager, Outline
from app.ai_core.llm_client import LLMClient
from app.ai_core.genre_templates import GenreTemplates
from app.models.project import ProjectConfig


class OutlineGenerator:
    """大纲生成器"""

    def __init__(
        self,
        db_manager: DatabaseManager,
        llm_client: LLMClient,
        word_count_controller=None,  # §10: 字数控制器
    ):
        self.db = db_manager
        self.llm_client = llm_client
        self.word_count_controller = word_count_controller
        logger.info("大纲生成器初始化完成")

    async def generate_outline(
        self,
        project_id: str,
        config: ProjectConfig,
        num_chapters: int = 10
    ) -> Dict[str, Any]:
        """
        生成小说大纲

        Args:
            project_id: 项目 ID
            config: 项目配置
            num_chapters: 章节数量

        Returns:
            大纲数据
        """
        try:
            logger.info(f"开始生成大纲，目标章节数: {num_chapters}")

            # Step 1: 构建提示词
            prompt = self._build_outline_prompt(config, num_chapters)

            # Step 2: 调用 AI 生成大纲
            outline_data = await self._call_ai_generate(prompt)

            # 验证大纲必要字段
            for field in ["title", "theme", "core_conflict", "sections"]:
                if field not in outline_data:
                    raise ValueError(f"大纲缺少必要字段: {field}")

            # Step 3: 保存到数据库
            outline_id = await self._save_outline(project_id, outline_data)

            logger.info(f"大纲生成完成: {outline_id}")

            return {
                "outline_id": outline_id,
                **outline_data
            }

        except Exception as e:
            logger.error(f"生成大纲失败: {e}")
            raise

    def _build_outline_prompt(
        self,
        config: ProjectConfig,
        num_chapters: int
    ) -> str:
        """构建大纲生成提示词"""

        # 获取题材模板指导
        genre_guidance = GenreTemplates.get_outline_guidance(
            genre=config.genre,
            num_chapters=num_chapters
        )

        return f"""
你是一个专业的网络小说大纲策划师。请根据以下配置生成一个完整的小说大纲。

## 项目配置
- 题材: {config.genre}
- 情节标签: {', '.join(config.plot_tags) if config.plot_tags else '无'}
- 情感标签: {', '.join(config.emotion_tags) if config.emotion_tags else '无'}
- 时代设定: {config.time_setting}
- 世界观: {config.world_setting or '未指定'}
- 目标章节数: {num_chapters}

{genre_guidance}

## 大纲要求

请生成一个 JSON 格式的大纲，包含以下字段：

1. **title**: 小说标题（吸引人，符合题材）

2. **theme**: 核心主题（一句话概括小说的核心思想）

3. **core_conflict**: 核心冲突（主角面临的最大挑战）

4. **main_characters**: 主要人物列表
   格式：[
     {{
       "name": "人物名字",
       "role": "protagonist/antagonist/supporting",
       "brief": "简短介绍（50字以内）",
       "personality": "性格特点",
       "goal": "人物目标"
     }}
   ]
   至少包含：1个主角，1个反派，2-3个配角

5. **sections**: 章节规划
   格式：[
     {{
       "section_number": 1,
       "title": "第一卷：标题",
       "theme": "本卷主题",
       "chapters": [
         {{
           "chapter_number": 1,
           "title": "第一章：标题",
           "goal": "本章目标（主角要完成什么）",
           "conflict": "本章冲突（遇到什么困难）",
           "outcome": "本章结果（最终如何）",
           "hook": "章末钩子（留下什么悬念）",
           "strand_type": "quest/fire/constellation"
         }}
       ]
     }}
   ]

## 创作原则

1. **节奏控制**：
   - Quest（主线）章节占 60%
   - Fire（感情线）章节占 20%
   - Constellation（世界观）章节占 20%

2. **追读力设计**：
   - 每章必须有明确的钩子
   - 每 3-5 章有一个小高潮
   - 避免连续多章平淡

3. **人物塑造**：
   - 主角要有成长弧线
   - 反派要有合理动机
   - 配角要有独特性格

4. **冲突设计**：
   - 冲突要层层递进
   - 避免重复套路
   - 每个冲突要有代价

请输出 JSON 格式的大纲。
"""

    async def _call_ai_generate(self, prompt: str, system_role: str = "你是一个专业的网络小说大纲策划师，擅长设计引人入胜的故事结构。") -> Dict[str, Any]:
        """调用 AI 生成，返回 JSON dict"""
        logger.info("调用 AI 生成...")

        try:
            response = await self.llm_client.chat(
                messages=[
                    {
                        "role": "system",
                        "content": system_role
                    },
                    {
                        "role": "user",
                        "content": prompt
                    }
                ],
                temperature=0.8,
                response_format={"type": "json_object"}
            )

            # 解析 JSON
            # 尝试直接解析
            try:
                outline_data = json.loads(response)
            except json.JSONDecodeError:
                # 如果失败，尝试提取 JSON 部分
                logger.warning("直接解析失败，尝试提取 JSON...")
                import re
                json_match = re.search(r'\{.*\}', response, re.DOTALL)
                if json_match:
                    outline_data = json.loads(json_match.group())
                else:
                    raise ValueError("无法从响应中提取 JSON")

            return outline_data

        except json.JSONDecodeError as e:
            logger.error(f"解析 JSON 失败: {e}")
            logger.error(f"原始响应: {response}")
            raise ValueError("AI 返回的不是有效的 JSON 格式")

        except Exception as e:
            logger.error(f"AI 生成失败: {e}")
            raise

    async def _save_outline(
        self,
        project_id: str,
        outline_data: Dict[str, Any]
    ) -> str:
        """保存大纲到数据库"""
        logger.info("保存大纲到数据库...")

        outline_id = f"outline_{uuid.uuid4().hex[:8]}"

        with self.db.get_session() as session:
            outline = Outline(
                outline_id=outline_id,
                project_id=project_id,
                title=outline_data["title"],
                theme=outline_data.get("theme", ""),
                core_conflict=outline_data.get("core_conflict", ""),
                sections=outline_data.get("sections", []),
                created_at=datetime.now()
            )
            session.add(outline)

        logger.info(f"大纲已保存: {outline_id}")

        return outline_id

    async def get_outline(self, outline_id: str) -> Optional[Dict[str, Any]]:
        """获取大纲"""
        with self.db.get_session() as session:
            outline = session.query(Outline).filter_by(outline_id=outline_id).first()

            if not outline:
                return None

            return {
                "outline_id": outline.outline_id,
                "project_id": outline.project_id,
                "title": outline.title,
                "theme": outline.theme,
                "core_conflict": outline.core_conflict,
                "sections": outline.sections,
                "created_at": outline.created_at.isoformat()
            }

    async def predict_chapter_word_budgets(
        self,
        total_chapters: int,
        min_words: int = 2500,
        max_words: int = 5000,
    ) -> list:
        """§10.2 大纲级节奏预测：为所有章节分配字数预算"""
        if self.word_count_controller:
            return self.word_count_controller.predict_rhythm(total_chapters, min_words, max_words)
        return []

    async def get_chapter_outline(
        self,
        outline_id: str,
        chapter_number: int
    ) -> Optional[Dict[str, Any]]:
        """获取指定章节的大纲"""
        outline = await self.get_outline(outline_id)

        if not outline:
            return None

        # 查找章节
        for section in outline["sections"]:
            for chapter in section.get("chapters", []):
                if chapter["chapter_number"] == chapter_number:
                    return chapter

        return None

    async def generate_detailed_outline(
        self,
        project_id: str,
        outline_id: str
    ) -> Dict[str, Any]:
        """
        生成细纲（基于大纲生成更详细的章节规划）

        Args:
            project_id: 项目 ID
            outline_id: 大纲 ID

        Returns:
            细纲数据
        """
        try:
            logger.info(f"开始生成细纲: outline_id={outline_id}")

            # 获取大纲
            outline = await self.get_outline(outline_id)
            if not outline:
                raise ValueError(f"大纲不存在: {outline_id}")

            # 构建细纲提示词
            prompt = self._build_detailed_outline_prompt(outline)

            # 调用 AI 生成细纲
            detailed_data = await self._call_ai_generate(
                prompt,
                system_role="你是一个专业的网络小说细纲策划师，擅长将大纲细化为详细的章节场景规划。"
            )

            # 序列化为文本
            content = json.dumps(detailed_data, ensure_ascii=False, indent=2)

            # 保存到数据库
            await self.save_detailed_outline(project_id, content)

            logger.info(f"细纲生成完成: outline_id={outline_id}")

            return {
                "detailed_outline_id": f"detailed_{outline_id}",
                "project_id": project_id,
                "outline_id": outline_id,
                "content": content,
                **detailed_data
            }

        except Exception as e:
            logger.error(f"生成细纲失败: {e}")
            raise

    def _build_detailed_outline_prompt(self, outline: Dict[str, Any]) -> str:
        """构建细纲生成提示词"""
        return f"""
你是一个专业的网络小说细纲策划师。请根据以下大纲生成更详细的章节规划。

## 大纲信息
- 标题: {outline['title']}
- 主题: {outline['theme']}
- 核心冲突: {outline['core_conflict']}

## 章节概要
{json.dumps(outline['sections'], ensure_ascii=False, indent=2)}

## 细纲要求

请为每个章节生成详细的场景规划，输出 JSON 格式：

{{
  "sections": [
    {{
      "section_number": 1,
      "chapters": [
        {{
          "chapter_number": 1,
          "scenes": [
            {{
              "scene_number": 1,
              "location": "场景地点",
              "time": "时间（如：清晨、午后）",
              "characters": ["出场人物"],
              "goal": "场景目标（要完成什么）",
              "conflict": "场景冲突（遇到什么阻碍）",
              "emotion": "情感基调（如：紧张、温馨）",
              "key_events": ["关键事件1", "关键事件2"],
              "dialogue_points": ["对话要点1", "对话要点2"],
              "description_focus": ["描写重点1", "描写重点2"],
              "word_count": 预计字数
            }}
          ]
        }}
      ]
    }}
  ]
}}

## 创作原则

1. **场景设计**：
   - 每章 3-5 个场景
   - 每个场景有明确的目标和冲突
   - 场景之间要有逻辑连接

2. **节奏控制**：
   - 开场要快速吸引读者
   - 中间要有起伏变化
   - 结尾要有钩子

3. **细节规划**：
   - 明确每个场景的出场人物
   - 规划关键对话和描写重点
   - 控制每个场景的字数

请输出 JSON 格式的细纲。
"""

    async def get_detailed_outline(self, project_id: str) -> Optional[Dict[str, Any]]:
        """获取项目的最新细纲"""
        try:
            with self.db.get_session() as session:
                from app.db import DetailedOutline as DBDetailedOutline
                d = (
                    session.query(DBDetailedOutline)
                    .filter_by(project_id=project_id)
                    .order_by(DBDetailedOutline.created_at.desc())
                    .first()
                )
                if not d:
                    return None
                sections_text = json.dumps(d.sections, ensure_ascii=False, indent=2) if d.sections else ""
                return {
                    "detailed_id": d.detailed_outline_id,
                    "project_id": d.project_id,
                    "outline_id": d.outline_id,
                    "sections": d.sections,
                    "content": sections_text,
                    "created_at": d.created_at.isoformat() if d.created_at else None,
                }
        except Exception as e:
            logger.error(f"获取细纲失败: {e}")
            return None

    async def save_detailed_outline(
        self, project_id: str, content: str
    ) -> Dict[str, Any]:
        """保存细纲

        content 可以是纯文本或 JSON 字符串。
        DB 的 DetailedOutline 用 sections(JSON) 存结构化数据。
        """
        try:
            import uuid
            from datetime import datetime
            from app.db import DetailedOutline as DBDetailedOutline

            # 尝试解析为 JSON，否则存为原始文本
            try:
                sections_data = json.loads(content)
            except (json.JSONDecodeError, TypeError):
                sections_data = {"raw_text": content}

            # 需要找到对应的 outline_id
            outline = self._get_latest_outline_id(project_id)

            with self.db.get_session() as session:
                existing = (
                    session.query(DBDetailedOutline)
                    .filter_by(project_id=project_id)
                    .first()
                )
                if existing:
                    existing.sections = sections_data
                    existing.outline_id = outline or existing.outline_id
                    session.commit()
                    return {"detailed_id": existing.detailed_outline_id, "project_id": project_id}
                else:
                    d = DBDetailedOutline(
                        detailed_outline_id=f"det_{uuid.uuid4().hex[:8]}",
                        project_id=project_id,
                        outline_id=outline or "",
                        sections=sections_data,
                        created_at=datetime.now(),
                    )
                    session.add(d)
                    session.commit()
                    return {"detailed_id": d.detailed_outline_id, "project_id": project_id}
        except Exception as e:
            logger.error(f"保存细纲失败: {e}")
            raise

    def _get_latest_outline_id(self, project_id: str) -> Optional[str]:
        """获取项目最新大纲的 outline_id"""
        try:
            with self.db.get_session() as session:
                from app.db import Outline as DBOutline
                o = (
                    session.query(DBOutline)
                    .filter_by(project_id=project_id)
                    .order_by(DBOutline.created_at.desc())
                    .first()
                )
                return o.outline_id if o else None
        except Exception:
            return None
