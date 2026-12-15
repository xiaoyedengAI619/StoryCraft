"""
StoryCraft FastAPI 应用

整合所有 API 路由
"""

import sentry_sdk
from fastapi import FastAPI, Request, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
from pathlib import Path
from loguru import logger
from dotenv import load_dotenv

# 必须用**显式绝对路径**加载。
# python-dotenv 的 find_dotenv() 以"调用方文件的目录"为起点向上查找，而不是 cwd，
# 所以裸 load_dotenv() 会走到用户主目录去（本机同时存在 C:\Users\<user>\.env），
# 结果为 True 却一个变量都没加载。此前程序能跑，仅仅是因为
# app/llm/llm_client.py 里恰好也有一处裸 load_dotenv() 侥幸命中了项目 .env——
# 那处一旦被当作冗余代码删掉，DEEPSEEK_API_KEY 就会变成空串。
# override=True 保证项目 .env 优先于外部环境变量，行为可预测。
load_dotenv(Path(__file__).resolve().parent / ".env", override=True)

# Sentry 错误监控（后端项目，DSN 不同于前端）
import os
sentry_dsn = os.getenv("SENTRY_DSN", "")
if sentry_dsn:
    sentry_sdk.init(
        dsn=sentry_dsn,
        send_default_pii=True,
        traces_sample_rate=0.2,
    )
    logger.info("Sentry 后端监控已启用")

from app.db.database import DatabaseManager
from app.core.read_budget import agent_max_output_tokens
from app.services.project_manager import ProjectManager
from app.services.entity_manager import EntityManager
from app.services.state_manager import StateManager
from app.services.context_agent import ContextAgent
from app.services.data_agent import DataAgent
from app.services.status_tracker import StatusTracker
from app.services.word_count_controller import WordCountController
from app.services.chapter_generator import ChapterGenerator
from app.services.volume_manager import VolumeManager
from app.services.setting_manager import SettingManager
from app.agents.quality import QualityAgent
from app.agents.genre import GenreAgent
from app.agents.relationship import RelationshipAgent
from app.agents.conversation import ConversationAgent
from app.agents.diagnostics import StoryDiagnosticsAgent
from app.services.overall_outline_generator import OverallOutlineGenerator
from app.services.volume_structure_generator import VolumeStructureGenerator
from app.services.chapter_outline_generator import ChapterOutlineGenerator
from app.core.chapter_linter import ChapterLinter  # noqa: E402
from app.rag.engine import RAGEngine
from app.llm.llm_client import LLMClient
from app.rag.prompt_indexer import PromptIndexer
from app.rag.prompt_retriever import PromptRetriever
from app.rag.reference_indexer import ReferenceIndexer
from app.rag.reference_retriever import ReferenceRetriever
from app.knowledge.community_detection import LouvainCommunityDetector


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期管理"""
    # 启动时初始化
    logger.info("正在初始化 StoryCraft 应用...")

    # 初始化数据库
    app.state.db = DatabaseManager("./data/storycraft.db")

    # 注入 DB 到会话路由（SQLite 持久化）
    from app.api.conversation_routes import set_db_manager
    set_db_manager(app.state.db)

    # 初始化 RAG 引擎
    app.state.rag_engine = RAGEngine(
        chroma_path="./data/chroma",
        enable_hybrid_search=True,
        db_manager=app.state.db,
    )

    # 初始化 LLM 客户端
    app.state.llm_client = LLMClient()

    # 初始化服务
    app.state.project_manager = ProjectManager(app.state.db, app.state.rag_engine)
    app.state.entity_manager = EntityManager(app.state.db)
    app.state.state_manager = StateManager(app.state.db)  # ✅ 修复参数名

    # 卷管理器 + 设定集管理器
    app.state.volume_manager = VolumeManager(app.state.db)
    app.state.setting_manager = SettingManager(app.state.db)

    # §10: 初始化字数控制器
    app.state.word_count_controller = WordCountController(llm_client=app.state.llm_client)

    # §11: 初始化角色状态追踪器（必须在 DataAgent 之前）
    app.state.status_tracker = StatusTracker(llm_client=app.state.llm_client)

    app.state.context_agent = ContextAgent(
        db_manager=app.state.db,
        project_manager=app.state.project_manager,
        entity_manager=app.state.entity_manager,
        state_manager=app.state.state_manager,
        rag_engine=app.state.rag_engine,
        setting_manager=app.state.setting_manager,
        volume_manager=app.state.volume_manager,
    )

    app.state.data_agent = DataAgent(
        db_manager=app.state.db,
        entity_manager=app.state.entity_manager,
        state_manager=app.state.state_manager,
        rag_engine=app.state.rag_engine,
        llm_client=app.state.llm_client,
        status_tracker=app.state.status_tracker,
    )

    # Phase 1: 初始化审查 Agent（QualityAgent + GenreAgent 替代 6 次独立 checker）
    app.state.quality_agent = QualityAgent(llm_client=app.state.llm_client)
    app.state.genre_agent = GenreAgent(llm_client=app.state.llm_client)

    # Phase 2: 初始化角色关系分析 Agent
    app.state.relationship_agent = RelationshipAgent(
        llm_client=app.state.llm_client,
        entity_manager=app.state.entity_manager,
    )

    # P2: 初始化 Louvain 社区检测器
    app.state.community_detector = LouvainCommunityDetector()
    logger.info("Louvain 社区检测器初始化完成")

    # P1: 初始化故事诊断 Agent（必须在 ChapterGenerator 之前以便注入管道）
    app.state.diagnostics_agent = StoryDiagnosticsAgent(
        db_manager=app.state.db,
        entity_manager=app.state.entity_manager,
        state_manager=app.state.state_manager,
        community_detector=app.state.community_detector,
    )

    # P1: 初始化章节 Lint 检查器
    app.state.chapter_linter = ChapterLinter(
        entity_manager=app.state.entity_manager,
        rag_engine=app.state.rag_engine,
    )

    # 初始化章节生成器
    app.state.chapter_generator = ChapterGenerator(
        db_manager=app.state.db,
        context_agent=app.state.context_agent,
        data_agent=app.state.data_agent,
        llm_client=app.state.llm_client,
        relationship_agent=app.state.relationship_agent,
        quality_agent=app.state.quality_agent,
        genre_agent=app.state.genre_agent,
        entity_manager=app.state.entity_manager,
        state_manager=app.state.state_manager,
        chapter_linter=app.state.chapter_linter,
        diagnostics_agent=app.state.diagnostics_agent,
        word_count_controller=app.state.word_count_controller,
        volume_manager=app.state.volume_manager,
    )

    app.state.chapter_generator.recover_pending_indexes()

    # Phase 4: 初始化对话 Agent（多轮创作讨论 + 意图翻译 + 任务委派）
    app.state.conversation_agent = ConversationAgent(
        llm_client=app.state.llm_client,
        db_manager=app.state.db,
        entity_manager=app.state.entity_manager,
        state_manager=app.state.state_manager,
        project_manager=app.state.project_manager,
        context_agent=app.state.context_agent,
    )

    # 初始化 Prompt 检索引擎（共享 ChromaDB 客户端，避免重复创建 PersistentClient）
    app.state.prompt_indexer = PromptIndexer(
        chroma_path="./data/chroma",
        chroma_client=app.state.rag_engine.chroma_client,
    )
    app.state.prompt_retriever = PromptRetriever(indexer=app.state.prompt_indexer)

    # Phase C: 初始化参考资料库（索引器 + 检索器）
    app.state.reference_indexer = ReferenceIndexer(rag_engine=app.state.rag_engine)
    app.state.reference_retriever = ReferenceRetriever(rag_engine=app.state.rag_engine, indexer=app.state.reference_indexer)
    logger.info("[Phase C] 参考资料库索引器+检索器已初始化")

    # 首次启动时构建 prompt 索引（或强制重建）
    try:
        doc_count = app.state.prompt_indexer.build_index(force=False)
        logger.info(f"Prompt 索引就绪: {doc_count} 个文档片段")
    except Exception as e:
        logger.warning(f"Prompt 索引构建失败（非致命）: {e}")

    # ── Phase C: 三层大纲生成器（Layer 1/2/3）──
    app.state.overall_outline_generator = OverallOutlineGenerator(
        llm_client=app.state.llm_client,
        db_manager=app.state.db,
    )
    app.state.volume_structure_generator = VolumeStructureGenerator(
        llm_client=app.state.llm_client,
        db_manager=app.state.db,
        volume_manager=app.state.volume_manager,
    )
    app.state.chapter_outline_generator = ChapterOutlineGenerator(
        llm_client=app.state.llm_client,
        db_manager=app.state.db,
        rag_engine=app.state.rag_engine,
        context_agent=app.state.context_agent,
    )
    logger.info("[Phase C] 三层大纲生成器已初始化")

    # ── Phase B: LangGraph Plan-and-Execute 基础设施注入 ──
    from app.llm.client import LLMAdapter
    from app.core.plan_execute import set_plan_llm, get_conversation_graph, get_checkpointer
    from app.core.react_executor import ReActExecutor, set_react_executor
    from app.core.memory import MemoryManager, set_memory_manager
    from app.tools.query_tools import set_services

    # 1. LLM 适配器
    app.state.llm_adapter = LLMAdapter(
        api_key=app.state.llm_client.api_key,
        base_url=app.state.llm_client.base_url,
        # 显式传递，否则 LLMAdapter 会用自身默认值覆盖 .env 里配置的模型
        model=app.state.llm_client.model,
        # 必须显式给输出上限：不传时服务端默认值很小（约 4K token），而 agent 的
        # 整章改写是把正文放在工具参数里一次性生成的，实测会把 5562 字的章节
        # 截断在 3658 字、结尾断在半句话中间（丢稿的真实成因）。
        max_tokens=agent_max_output_tokens(),
    )
    set_plan_llm(app.state.llm_adapter)
    logger.info(
        f"[Phase B] LLMAdapter 已注入 (model={app.state.llm_client.model}, "
        f"max_tokens={agent_max_output_tokens()})"
    )

    # 2. 工具层服务注入
    set_services({
        "entity_manager": app.state.entity_manager,
        "setting_manager": app.state.setting_manager,
        "state_manager": app.state.state_manager,
        "project_manager": app.state.project_manager,
        "chapter_generator": app.state.chapter_generator,
        "context_agent": app.state.context_agent,
        "data_agent": app.state.data_agent,
        "relationship_agent": app.state.relationship_agent,
        "quality_agent": app.state.quality_agent,
        "genre_agent": app.state.genre_agent,
        "diagnostics_agent": app.state.diagnostics_agent,
        "volume_manager": app.state.volume_manager,
        "llm_client": app.state.llm_client,
        "rag_engine": app.state.rag_engine,
        "db_manager": app.state.db,
        "db": app.state.db,
        "overall_outline_generator": app.state.overall_outline_generator,
        "volume_structure_generator": app.state.volume_structure_generator,
        "chapter_outline_generator": app.state.chapter_outline_generator,
        "reference_indexer": app.state.reference_indexer,
        "reference_retriever": app.state.reference_retriever,
    })
    logger.info("[Phase B] 工具层服务已注入")

    # 3. ReAct 执行器
    app.state.react_executor = ReActExecutor(app.state.llm_adapter)
    set_react_executor(app.state.react_executor)
    logger.info("[Phase B] ReActExecutor 已注入")

    # 4. 三层记忆管理器
    app.state.memory_manager = MemoryManager(
        chroma_client=app.state.rag_engine.chroma_client if app.state.rag_engine else None,
        db_manager=app.state.db,
        llm=app.state.llm_adapter,
    )
    set_memory_manager(app.state.memory_manager)
    logger.info("[Phase B] MemoryManager 已注入")

    # 5. ConversationAgent 注入 LangGraph 图
    try:
        async with get_checkpointer() as checkpointer:
            app.state.conversation_graph = get_conversation_graph(checkpointer)
            app.state.conversation_agent.set_graph(app.state.conversation_graph)
            logger.info("[Phase B] ConversationAgent ← LangGraph 图已注入")
            logger.success("StoryCraft 应用初始化完成")
            yield
    finally:
        logger.info("正在关闭 StoryCraft 应用...")
        try:
            await app.state.llm_client.close()
        finally:
            app.state.db.close()
        logger.success("✅ StoryCraft 应用已关闭")


# 创建 FastAPI 应用
app = FastAPI(
    title="StoryCraft API",
    description="AI 小说生成系统",
    version="0.1.0",
    lifespan=lifespan
)

# 配置 CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # 生产环境应该限制具体域名
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# 注册路由
from app.api import (
    chapter_stream_routes, project_routes, chapter_routes,
    outline_routes, state_routes, entity_routes, review_routes,
    conversation_routes, volume_routes, setting_routes,
    reference_routes, writing_assist_routes,
)

# 项目级路由（前缀已内置 /api/v1/projects）
app.include_router(project_routes.router)

# 项目子资源路由（挂载于 /api/v1/projects/{project_id}/...）
app.include_router(chapter_routes.router, prefix="/api/v1/projects/{project_id}/chapters")
app.include_router(chapter_stream_routes.router, prefix="/api/v1/projects/{project_id}/chapters")
app.include_router(entity_routes.router, prefix="/api/v1/projects/{project_id}")
app.include_router(volume_routes.router, prefix="/api/v1/projects/{project_id}/volumes")
app.include_router(outline_routes.router, prefix="/api/v1/projects/{project_id}")
app.include_router(state_routes.router, prefix="/api/v1/projects/{project_id}")
app.include_router(setting_routes.router, prefix="/api/v1/projects/{project_id}")
app.include_router(review_routes.router, prefix="/api/v1/projects/{project_id}")

# 参考资料上传/管理路由
app.include_router(reference_routes.router, prefix="/api/v1/projects/{project_id}")

# 对话路由（前缀已内置 /api/v1/conversations，直接使用）
app.include_router(conversation_routes.router)

# 写作辅助（编辑器内 AI 续写）
app.include_router(writing_assist_routes.router, prefix="/api/v1/ai")


@app.get("/")
async def root():
    """根路径"""
    return {
        "name": "StoryCraft API",
        "version": "0.1.0",
        "status": "running"
    }


@app.get("/health")
async def health():
    """健康检查"""
    return {
        "status": "healthy",
        "database": "connected",
        "rag_engine": "ready",
        "llm_client": "ready",
        "langgraph": "ready",
    }


@app.get("/api/v1/entities/projects/{project_id}/subplots")
async def subplot_analysis(project_id: str, request: Request):
    """P2: Louvain 社区检测 → 子剧情线分析"""
    try:
        detector = getattr(request.app.state, "community_detector", None)
        if not detector:
            return {"success": True, "data": {"message": "社区检测器未初始化"}}

        entity_mgr = getattr(request.app.state, "entity_manager", None)
        if not entity_mgr:
            raise HTTPException(status_code=503, detail="实体管理器未初始化")

        graph = await entity_mgr.get_all_relationships_graph(project_id)
        nodes_raw = graph.get("nodes", [])
        edges_raw = graph.get("edges", [])

        if len(nodes_raw) < 3:
            return {"success": True, "data": {"communities": [], "bridge_nodes": [], "modularity": 0.0, "message": "角色不足"}}

        id_to_name = {n["id"]: n["name"] for n in nodes_raw}
        node_names = [n["name"] for n in nodes_raw]
        edges = [
            {
                "entity_a": id_to_name.get(e["source"], e["source"]),
                "entity_b": id_to_name.get(e["target"], e["target"]),
                "weight": e.get("strength", 0.5),
                "_signals": e.get("emotion", {}).get("_signals", {}),
            }
            for e in edges_raw
            if id_to_name.get(e["source"]) and id_to_name.get(e["target"])
        ]

        result = detector.detect(node_names, edges)
        return {"success": True, "data": result}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"子剧情分析失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=8000,
        reload=True,
        log_level="info"
    )
