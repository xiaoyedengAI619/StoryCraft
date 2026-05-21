"""
人物管理服务

面试考点：
1. 服务层的职责和设计模式
2. 依赖注入
3. 异步编程
4. 缓存策略
"""

import json
import uuid
from typing import List, Optional, Dict
from loguru import logger

from app.models.character import Character, CharacterRole
from app.ai_core.rag_engine import RAGEngine


class CharacterManager:
    """
    人物管理器

    面试可能问：为什么需要服务层？
    答：
    1. 业务逻辑封装：将复杂的业务逻辑从 API 层分离
    2. 可复用性：多个 API 端点可以共享同一个服务
    3. 可测试性：服务层更容易进行单元测试
    4. 关注点分离：API 层负责请求/响应，服务层负责业务逻辑
    """

    def __init__(self, rag_engine: RAGEngine, redis_client=None):
        """
        初始化人物管理器

        面试考点：依赖注入（Dependency Injection）
        - 通过构造函数注入依赖，而不是在内部创建
        - 便于测试（可以注入 mock 对象）
        - 降低耦合度
        """
        self.rag_engine = rag_engine
        self.redis_client = redis_client
        logger.info("人物管理器初始化完成")

    async def create_character(
        self,
        project_id: str,
        character: Character
    ) -> Character:
        """
        创建人物

        面试考点：
        1. 异步编程（async/await）
        2. 数据持久化策略
        3. 向量化存储
        """
        try:
            # 生成 ID（如果没有）
            if not character.character_id:
                character.character_id = f"char_{uuid.uuid4().hex[:8]}"

            # 向量化人物信息
            character_text = self._build_character_embedding_text(character)

            # 存储到 ChromaDB
            collection_name = f"project_{project_id}_characters"
            await self._store_to_chromadb(
                collection_name,
                character.character_id,
                character_text,
                character.model_dump()
            )

            # 缓存到 Redis（可选）
            if self.redis_client:
                await self._cache_character(project_id, character)

            logger.info(
                f"人物创建成功 (character_id={character.character_id}, "
                f"name={character.name})"
            )
            return character

        except Exception as e:
            logger.error(f"创建人物失败: {e}")
            raise

    def _build_character_embedding_text(self, character: Character) -> str:
        """
        构建用于向量化的人物文本

        面试考点：如何设计有效的 embedding 文本
        答：
        1. 包含关键信息：名字、角色、性格、背景
        2. 结构化：便于 LLM 理解
        3. 简洁：避免冗余信息
        """
        text_parts = [
            f"角色名称：{character.name}",
            f"角色定位：{character.role.value}",
        ]

        if character.alias:
            text_parts.append(f"别名：{', '.join(character.alias)}")

        # 性格特征
        if character.personality.traits:
            text_parts.append(
                f"性格特征：{', '.join(character.personality.traits)}"
            )

        # 外貌
        text_parts.append(f"外貌：{character.appearance.appearance_desc}")

        # 背景
        text_parts.append(f"出身：{character.background.origin}")
        text_parts.append(f"家庭：{character.background.family}")

        # 关键经历
        if character.background.key_experiences:
            text_parts.append(
                f"关键经历：{', '.join(character.background.key_experiences)}"
            )

        # 人物弧光
        if character.character_arc:
            text_parts.append(f"人物目标：{character.character_arc.goal}")
            text_parts.append(f"核心冲突：{character.character_arc.conflict}")

        return "\n".join(text_parts)

    async def _store_to_chromadb(
        self,
        collection_name: str,
        doc_id: str,
        text: str,
        metadata: Dict
    ):
        """
        存储到 ChromaDB

        面试考点：向量数据库的使用
        """
        try:
            # 获取或创建 collection
            collection = self.rag_engine.chroma_client.get_or_create_collection(
                name=collection_name
            )

            # 添加文档
            collection.add(
                ids=[doc_id],
                documents=[text],
                metadatas=[metadata]
            )

            logger.debug(f"已存储到 ChromaDB: {collection_name}/{doc_id}")

        except Exception as e:
            logger.error(f"存储到 ChromaDB 失败: {e}")
            raise

    async def _cache_character(self, project_id: str, character: Character):
        """
        缓存人物到 Redis

        面试考点：缓存策略
        - 为什么用 Redis？快速读取，减少数据库压力
        - 缓存过期时间：平衡内存使用和性能
        """
        try:
            key = f"project:{project_id}:character:{character.character_id}"
            value = character.model_dump_json()
            await self.redis_client.setex(
                key,
                3600,  # 1小时过期
                value
            )
            logger.debug(f"已缓存人物: {key}")
        except Exception as e:
            logger.warning(f"缓存人物失败（非致命错误）: {e}")

    async def get_character(
        self,
        project_id: str,
        character_id: str
    ) -> Optional[Character]:
        """
        获取人物

        面试考点：缓存穿透、缓存击穿、缓存雪崩
        - 先查 Redis（快）
        - 再查 ChromaDB（慢）
        - 查到后回写 Redis
        """
        try:
            # 1. 尝试从 Redis 获取
            if self.redis_client:
                cached = await self._get_cached_character(
                    project_id,
                    character_id
                )
                if cached:
                    return cached

            # 2. 从 ChromaDB 获取
            collection_name = f"project_{project_id}_characters"
            collection = self.rag_engine.chroma_client.get_collection(
                name=collection_name
            )

            result = collection.get(ids=[character_id])

            if not result["metadatas"]:
                return None

            character_data = result["metadatas"][0]
            character = Character(**character_data)

            # 3. 回写 Redis
            if self.redis_client:
                await self._cache_character(project_id, character)

            return character

        except Exception as e:
            logger.error(f"获取人物失败: {e}")
            return None

    async def _get_cached_character(
        self,
        project_id: str,
        character_id: str
    ) -> Optional[Character]:
        """从 Redis 获取缓存的人物"""
        try:
            key = f"project:{project_id}:character:{character_id}"
            cached = await self.redis_client.get(key)
            if cached:
                return Character.model_validate_json(cached)
            return None
        except Exception as e:
            logger.warning(f"获取缓存失败: {e}")
            return None

    async def list_characters(
        self,
        project_id: str,
        role: Optional[CharacterRole] = None
    ) -> List[Character]:
        """
        列出项目的所有人物

        面试考点：如何高效查询和过滤
        """
        try:
            collection_name = f"project_{project_id}_characters"
            collection = self.rag_engine.chroma_client.get_collection(
                name=collection_name
            )

            # 获取所有人物
            result = collection.get()

            characters = []
            for metadata in result["metadatas"]:
                character = Character(**metadata)

                # 按角色过滤
                if role and character.role != role:
                    continue

                characters.append(character)

            # 按角色重要性排序
            role_order = {
                CharacterRole.PROTAGONIST: 0,
                CharacterRole.ANTAGONIST: 1,
                CharacterRole.SUPPORTING: 2,
                CharacterRole.MINOR: 3,
            }
            characters.sort(key=lambda c: role_order.get(c.role, 999))

            return characters

        except Exception as e:
            logger.warning(f"列出人物失败: {e}")
            # 如果集合不存在，返回空列表而不是报错
            if "does not exist" in str(e):
                return []
            return []

    async def update_character(
        self,
        project_id: str,
        character_id: str,
        updates: Dict
    ) -> Optional[Character]:
        """
        更新人物

        面试考点：
        1. 部分更新 vs 全量更新
        2. 缓存一致性问题
        """
        try:
            # 1. 获取现有人物
            character = await self.get_character(project_id, character_id)
            if not character:
                return None

            # 2. 应用更新
            character_dict = character.model_dump()
            character_dict.update(updates)
            updated_character = Character(**character_dict)

            # 3. 重新向量化
            character_text = self._build_character_embedding_text(
                updated_character
            )

            # 4. 更新 ChromaDB
            collection_name = f"project_{project_id}_characters"
            collection = self.rag_engine.chroma_client.get_collection(
                name=collection_name
            )
            collection.update(
                ids=[character_id],
                documents=[character_text],
                metadatas=[updated_character.model_dump()]
            )

            # 5. 更新 Redis 缓存
            if self.redis_client:
                await self._cache_character(project_id, updated_character)

            logger.info(f"人物更新成功: {character_id}")
            return updated_character

        except Exception as e:
            logger.error(f"更新人物失败: {e}")
            raise

    async def delete_character(
        self,
        project_id: str,
        character_id: str
    ) -> bool:
        """删除人物"""
        try:
            # 1. 从 ChromaDB 删除
            collection_name = f"project_{project_id}_characters"
            collection = self.rag_engine.chroma_client.get_collection(
                name=collection_name
            )
            collection.delete(ids=[character_id])

            # 2. 从 Redis 删除
            if self.redis_client:
                key = f"project:{project_id}:character:{character_id}"
                await self.redis_client.delete(key)

            logger.info(f"人物删除成功: {character_id}")
            return True

        except Exception as e:
            logger.error(f"删除人物失败: {e}")
            return False

    async def search_characters(
        self,
        project_id: str,
        query: str,
        top_k: int = 5
    ) -> List[Character]:
        """
        语义搜索人物

        面试考点：向量检索的应用
        - 用户输入："找一个冷静果断的角色"
        - 系统通过语义相似度找到匹配的人物
        """
        try:
            collection_name = f"project_{project_id}_characters"
            collection = self.rag_engine.chroma_client.get_collection(
                name=collection_name
            )

            # 语义搜索
            results = collection.query(
                query_texts=[query],
                n_results=top_k
            )

            characters = []
            if results["metadatas"]:
                for metadata in results["metadatas"][0]:
                    characters.append(Character(**metadata))

            return characters

        except Exception as e:
            logger.error(f"搜索人物失败: {e}")
            return []
