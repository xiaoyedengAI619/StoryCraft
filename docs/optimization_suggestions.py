"""
修复后的优化建议
"""

# 1. 在 MemoryManager 中添加公共方法
# app/ai_core/memory.py

class MemoryManager:
    """短期记忆管理器"""

    # 添加公共方法
    async def get_client(self) -> redis.Redis:
        """
        获取 Redis 客户端

        Returns:
            Redis 客户端实例
        """
        return await self._get_client()

    # 或者添加属性
    @property
    def client(self) -> Optional[redis.Redis]:
        """Redis 客户端属性（可能为 None）"""
        return self._redis_client


# 2. 更新 routes.py 使用公共方法
# app/api/routes.py

@app.on_event("startup")
async def startup_event():
    global orchestrator, project_manager, character_manager, template_engine, content_generator

    try:
        # 初始化 AI 编排器
        orchestrator = AIOrchestrator(...)

        # ✅ 使用公共方法而不是私有方法
        redis_client = await orchestrator.memory_manager.get_client()

        # 或者
        # redis_client = orchestrator.memory_manager.client

        # 初始化其他服务...
        character_manager = CharacterManager(
            rag_engine=orchestrator.rag_engine,
            redis_client=redis_client
        )

    except Exception as e:
        logger.error(f"服务启动失败: {e}")


# 3. 改进 ChromaDB metadata 存储
# app/services/project_manager.py

async def _store_project_config(self, project: NovelProject):
    """存储项目配置到 ChromaDB"""
    try:
        collection_name = f"project_{project.project_id}_settings"
        collection = self.rag_engine.chroma_client.get_or_create_collection(
            name=collection_name
        )

        # 构建文本（用于向量检索）
        config_text = f"""
项目标题：{project.title}
题材：{project.config.genre.value}
情节标签：{', '.join(project.config.plot_tags)}
情绪标签：{', '.join(project.config.emotion_tags)}
时空背景：{project.config.time_setting.value}
世界观设定：{project.config.world_setting or '未设定'}
自定义规则：{project.config.custom_rules or '无'}
        """

        # ✅ 改进：将完整数据存储在文档中，metadata 只存储用于过滤的字段
        metadata = {
            "project_id": project.project_id,
            "user_id": project.user_id,
            "title": project.title,
            "status": project.status.value,
            "genre": project.config.genre.value,
            "time_setting": project.config.time_setting.value,
            "max_tokens": project.config.max_tokens,
            "temperature": project.config.temperature,
            # 将复杂字段序列化为 JSON 字符串
            "plot_tags_json": json.dumps(project.config.plot_tags, ensure_ascii=False),
            "emotion_tags_json": json.dumps(project.config.emotion_tags, ensure_ascii=False)
        }

        collection.add(
            ids=["project_config"],
            documents=[config_text],
            metadatas=[metadata]
        )

    except Exception as e:
        logger.error(f"存储项目配置失败: {e}")
        raise


# 4. 添加 Redis 健康检查
# app/api/routes.py

@app.get("/health")
async def health_check():
    """健康检查接口"""
    health_status = {
        "status": "ok",
        "service": "StoryCraft AI Core",
        "components": {}
    }

    # 检查 Redis
    try:
        if orchestrator and orchestrator.memory_manager:
            redis_client = await orchestrator.memory_manager.get_client()
            await redis_client.ping()
            health_status["components"]["redis"] = "healthy"
    except Exception as e:
        health_status["components"]["redis"] = f"unhealthy: {str(e)}"
        health_status["status"] = "degraded"

    # 检查 ChromaDB
    try:
        if orchestrator and orchestrator.rag_engine:
            orchestrator.rag_engine.chroma_client.heartbeat()
            health_status["components"]["chromadb"] = "healthy"
    except Exception as e:
        health_status["components"]["chromadb"] = f"unhealthy: {str(e)}"
        health_status["status"] = "degraded"

    return health_status


# 5. 添加降级策略
# app/services/project_manager.py

async def get_project(self, project_id: str) -> Optional[NovelProject]:
    """
    获取项目（带降级策略）

    降级顺序：
    1. Redis 缓存（最快）
    2. ChromaDB（次快）
    3. 返回 None（失败）
    """
    try:
        # Level 1: Redis 缓存
        if self.redis_client:
            try:
                key = f"project:{project_id}:config"
                cached = await self.redis_client.get(key)
                if cached:
                    logger.debug(f"从 Redis 获取项目: {project_id}")
                    return NovelProject.model_validate_json(cached)
            except Exception as e:
                logger.warning(f"Redis 查询失败，降级到 ChromaDB: {e}")

        # Level 2: ChromaDB
        try:
            collection_name = f"project_{project_id}_settings"
            collection = self.rag_engine.chroma_client.get_collection(
                name=collection_name
            )
            result = collection.get(ids=["project_config"])

            if result and result["metadatas"]:
                logger.debug(f"从 ChromaDB 获取项目: {project_id}")
                project = NovelProject(**result["metadatas"][0])

                # 回写 Redis
                if self.redis_client:
                    try:
                        await self._cache_project(project)
                    except Exception as e:
                        logger.warning(f"回写 Redis 失败: {e}")

                return project
        except Exception as e:
            logger.error(f"ChromaDB 查询失败: {e}")

        # Level 3: 失败
        return None

    except Exception as e:
        logger.error(f"获取项目失败: {e}")
        return None
