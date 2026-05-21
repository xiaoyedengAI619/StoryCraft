"""
Function Calling 工具模块
定义可供 AI 模型调用的工具函数，接入数据库和 RAG 引擎
"""

from typing import List, Dict, Any, Callable
from loguru import logger


class ToolRegistry:
    """工具注册表，管理所有可供 AI 模型调用的工具函数"""

    def __init__(self, db_manager=None, rag_engine=None, entity_manager=None):
        self.tools: Dict[str, Callable] = {}
        self.tool_schemas: List[Dict[str, Any]] = []
        self.db = db_manager
        self.rag = rag_engine
        self.entity_manager = entity_manager
        self._register_default_tools()

    def _register_default_tools(self) -> None:
        self.register_tool(
            name="query_character_info",
            func=self.query_character_info,
            schema={
                "type": "function",
                "function": {
                    "name": "query_character_info",
                    "description": "查询指定角色的详细信息，包括性格、背景、能力等",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "character_name": {"type": "string", "description": "角色名称"},
                            "project_id": {"type": "string", "description": "项目ID"}
                        },
                        "required": ["character_name", "project_id"]
                    }
                }
            }
        )

        self.register_tool(
            name="query_world_setting",
            func=self.query_world_setting,
            schema={
                "type": "function",
                "function": {
                    "name": "query_world_setting",
                    "description": "查询世界观相关设定（地理、历史、魔法体系等）",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "setting_type": {"type": "string", "description": "设定类型"},
                            "project_id": {"type": "string", "description": "项目ID"}
                        },
                        "required": ["setting_type", "project_id"]
                    }
                }
            }
        )

        self.register_tool(
            name="query_plot_summary",
            func=self.query_plot_summary,
            schema={
                "type": "function",
                "function": {
                    "name": "query_plot_summary",
                    "description": "查询之前章节的剧情摘要",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "chapter_range": {"type": "string", "description": "章节范围，如 '1-5'"},
                            "project_id": {"type": "string", "description": "项目ID"}
                        },
                        "required": ["chapter_range", "project_id"]
                    }
                }
            }
        )

    def register_tool(self, name: str, func: Callable, schema: Dict[str, Any]) -> None:
        self.tools[name] = func
        self.tool_schemas.append(schema)
        logger.info(f"工具已注册: {name}")

    def get_tool_schemas(self) -> List[Dict[str, Any]]:
        return self.tool_schemas

    async def execute_tool(self, tool_name: str, arguments: Dict[str, Any]) -> str:
        if tool_name not in self.tools:
            return f"工具不存在: {tool_name}"
        try:
            func = self.tools[tool_name]
            result = await func(**arguments)
            return str(result)
        except Exception as e:
            logger.error(f"工具执行失败 ({tool_name}): {e}")
            return f"工具执行失败: {e}"

    # ── 工具实现 ──

    async def query_character_info(self, character_name: str, project_id: str) -> str:
        """从数据库查询角色详细信息"""
        if self.entity_manager:
            char = await self.entity_manager.find_entity_by_name(
                project_id=project_id, name=character_name, entity_type="character"
            )
            if char:
                aliases = char.get("aliases", [])
                alias_str = f"（别名：{', '.join(aliases)}）" if aliases else ""
                desc = char.get("description", "暂无描述")
                attrs = char.get("attributes", {})
                attr_str = ", ".join(f"{k}: {v}" for k, v in attrs.items()) if attrs else "无"
                return (
                    f"角色「{character_name}」{alias_str}\n"
                    f"描述：{desc}\n"
                    f"属性：{attr_str}\n"
                    f"首次出场：第{char.get('first_appearance_chapter', '?')}章"
                )

        # 回退：尝试从 DB 直接查询
        if self.db:
            from app.db.models import Entity
            with self.db.get_session() as session:
                entity = session.query(Entity).filter_by(
                    project_id=project_id, name=character_name
                ).first()
                if entity:
                    return (
                        f"角色「{entity.name}」\n"
                        f"描述：{entity.description or '暂无'}\n"
                        f"属性：{entity.attributes or {}}"
                    )
        return f"未找到角色「{character_name}」的信息"

    async def query_world_setting(self, setting_type: str, project_id: str) -> str:
        """从 RAG 引擎检索世界观设定"""
        if self.rag:
            try:
                ctx = await self.rag.retrieve_knowledge(
                    query=setting_type, novel_id=project_id, top_k=3
                )
                if ctx.lore_chunks:
                    chunks_text = "\n---\n".join(
                        c["content"][:500] for c in ctx.lore_chunks
                    )
                    return f"「{setting_type}」相关设定：\n{chunks_text}"
            except Exception as e:
                logger.warning(f"RAG 检索世界观失败: {e}")

        # 回退：从实体表查 location/faction 类型
        if self.db:
            from app.db.models import Entity
            with self.db.get_session() as session:
                entities = (
                    session.query(Entity)
                    .filter_by(project_id=project_id)
                    .filter(Entity.entity_type.in_(["location", "faction"]))
                    .all()
                )
                if entities:
                    lines = [f"- {e.name}：{e.description or '暂无描述'}"[:200] for e in entities[:10]]
                    return f"项目中的地点/势力：\n" + "\n".join(lines)
        return f"未找到「{setting_type}」相关的世界观设定"

    async def query_plot_summary(self, chapter_range: str, project_id: str) -> str:
        """从数据库查询章节摘要"""
        try:
            parts = chapter_range.split("-")
            start = int(parts[0])
            end = int(parts[1]) if len(parts) > 1 else start
        except ValueError:
            return f"章节范围格式错误：「{chapter_range}」，应为如 '1-5' 的格式"

        if self.db:
            from app.db.models import Chapter
            with self.db.get_session() as session:
                chapters = (
                    session.query(Chapter)
                    .filter_by(project_id=project_id)
                    .filter(Chapter.chapter_number >= start, Chapter.chapter_number <= end)
                    .order_by(Chapter.chapter_number)
                    .all()
                )
                if chapters:
                    lines = [
                        f"第{ch.chapter_number}章「{ch.title or '未命名'}」"
                        f"（{ch.word_count or 0}字）"
                        f"{chr(10) + '  摘要：' + ch.summary if ch.summary else ''}"
                        for ch in chapters
                    ]
                    return "\n".join(lines)

        # 回退：从 RAG 检索
        if self.rag:
            try:
                ctx = await self.rag.retrieve_knowledge(
                    query=f"第{chapter_range}章 剧情", novel_id=project_id, top_k=5
                )
                if ctx.history_chunks:
                    return "\n---\n".join(c["content"][:400] for c in ctx.history_chunks)
            except Exception as e:
                logger.warning(f"RAG 检索剧情失败: {e}")

        return f"未找到章节 {chapter_range} 的剧情摘要"


# 全局实例（无依赖时可用，查询返回占位提示）
tool_registry = ToolRegistry()
