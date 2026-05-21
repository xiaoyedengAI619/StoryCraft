"""
StoryCraft FastAPI 应用

整合所有 API 路由
"""

from fastapi import FastAPI, Request, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
from loguru import logger

from app.db.database import DatabaseManager
from app.services.project_manager import ProjectManager
from app.services.entity_manager import EntityManager
from app.services.state_manager import StateManager
from app.services.context_agent import ContextAgent
from app.services.data_agent import DataAgent
from app.services.outline_generator import OutlineGenerator
from app.services.status_tracker import StatusTracker
from app.services.word_count_controller import WordCountController
from app.services.chapter_generator import ChapterGenerator
from app.services.chapter_review_service import ChapterReviewService
from app.services.volume_manager import VolumeManager
from app.services.setting_manager import SettingManager
from app.services.agents.quality_agent import QualityAgent
from app.services.agents.genre_agent import GenreAgent
from app.services.agents.relationship_agent import RelationshipAgent
from app.services.agents.conversation_agent import ConversationAgent
from app.services.agents.story_diagnostics_agent import StoryDiagnosticsAgent
from app.core.chapter_linter import ChapterLinter  # noqa: E402
from app.ai_core.rag_engine import RAGEngine
from app.ai_core.llm_client import LLMClient
from app.ai_core.prompt_indexer import PromptIndexer
from app.ai_core.prompt_retriever import PromptRetriever
from app.core.orchestrator import DAGOrchestrator
from app.ai_core.tools import ToolRegistry
from app.ai_core.community_detection import LouvainCommunityDetector


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期管理"""
    # 启动时初始化
    logger.info("正在初始化 StoryCraft 应用...")

    # 初始化数据库
    app.state.db = DatabaseManager("./data/storycraft.db")

    # 初始化 RAG 引擎
    app.state.rag_engine = RAGEngine(
        chroma_path="./data/chroma",
        enable_hybrid_search=True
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

    # §10: 初始化字数控制器（必须在 OutlineGenerator 之前）
    app.state.word_count_controller = WordCountController(llm_client=app.state.llm_client)

    # §11: 初始化角色状态追踪器（必须在 DataAgent 之前）
    app.state.status_tracker = StatusTracker(llm_client=app.state.llm_client)

    app.state.outline_generator = OutlineGenerator(
        db_manager=app.state.db,
        llm_client=app.state.llm_client,
        word_count_controller=app.state.word_count_controller,
    )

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

    # Phase 3: 初始化 DAG 编排引擎
    app.state.orchestrator = DAGOrchestrator()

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

    # 初始化章节生成器（Phase 3: DAG 编排模式，注入所有 Agent + P1 Lint/诊断）
    app.state.chapter_generator = ChapterGenerator(
        db_manager=app.state.db,
        context_agent=app.state.context_agent,
        data_agent=app.state.data_agent,
        outline_generator=app.state.outline_generator,
        llm_client=app.state.llm_client,
        relationship_agent=app.state.relationship_agent,
        orchestrator=app.state.orchestrator,
        quality_agent=app.state.quality_agent,
        genre_agent=app.state.genre_agent,
        entity_manager=app.state.entity_manager,
        state_manager=app.state.state_manager,
        chapter_linter=app.state.chapter_linter,
        diagnostics_agent=app.state.diagnostics_agent,
        word_count_controller=app.state.word_count_controller,
        volume_manager=app.state.volume_manager,
    )

    # 初始化章节审查服务（Phase 3: DAG 编排模式）
    app.state.chapter_review_service = ChapterReviewService(
        llm_client=app.state.llm_client,
        entity_manager=app.state.entity_manager,
        state_manager=app.state.state_manager,
        quality_agent=app.state.quality_agent,
        genre_agent=app.state.genre_agent,
        orchestrator=app.state.orchestrator,
    )

    # Phase 3: 注册大纲生成 DAG 管道
    from app.core.pipeline_definitions import build_outline_pipeline
    outline_pipeline = build_outline_pipeline(
        outline_generator=app.state.outline_generator,
        project_manager=app.state.project_manager,
    )
    app.state.orchestrator.register("outline_generation", outline_pipeline)

    # Phase 4: 初始化对话 Agent（多轮创作讨论 + 意图翻译 + 任务委派）
    app.state.conversation_agent = ConversationAgent(
        llm_client=app.state.llm_client,
        db_manager=app.state.db,
        entity_manager=app.state.entity_manager,
        state_manager=app.state.state_manager,
        project_manager=app.state.project_manager,
        orchestrator=app.state.orchestrator,
        context_agent=app.state.context_agent,
    )

    # 初始化 Prompt 检索引擎（共享 ChromaDB 客户端，避免重复创建 PersistentClient）
    app.state.prompt_indexer = PromptIndexer(
        chroma_path="./data/chroma",
        chroma_client=app.state.rag_engine.chroma_client,
    )
    app.state.prompt_retriever = PromptRetriever(indexer=app.state.prompt_indexer)

    # 初始化 Function Calling 工具注册表（接入数据库 + RAG 引擎）
    app.state.tool_registry = ToolRegistry(
        db_manager=app.state.db,
        rag_engine=app.state.rag_engine,
        entity_manager=app.state.entity_manager,
    )
    logger.info(f"ToolRegistry 初始化完成: {len(app.state.tool_registry.tool_schemas)} 个工具")

    # 首次启动时构建 prompt 索引（或强制重建）
    try:
        doc_count = app.state.prompt_indexer.build_index(force=False)
        logger.info(f"Prompt 索引就绪: {doc_count} 个文档片段")
    except Exception as e:
        logger.warning(f"Prompt 索引构建失败（非致命）: {e}")

    logger.success("✅ StoryCraft 应用初始化完成")

    yield

    # 关闭时清理
    logger.info("正在关闭 StoryCraft 应用...")
    await app.state.llm_client.close()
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

# 对话路由（前缀已内置 /api/v1/conversations，直接使用）
app.include_router(conversation_routes.router)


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
        "orchestrator": "ready",
        "pipelines": 3,  # chapter_generation + chapter_review + outline_generation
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
