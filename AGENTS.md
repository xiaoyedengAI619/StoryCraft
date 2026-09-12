# StoryCraft - AI 小说生成系统

本文件为 Codex 提供项目上下文和开发指导。

## 项目概述

**StoryCraft** - 企业级 AI 小说生成系统
**当前版本**：v0.1.0
**项目状态**：Phase D + P1/P2 补完，架构完全对齐文档

**业务目标**：通过多 Agent 架构和实体图谱系统，生成高质量、逻辑连贯的长篇小说
**核心价值**：防幻觉、结构化生成、上下文一致性

## 技术栈

**后端** (FastAPI + Python 3.14):
- Web 框架：FastAPI + Uvicorn
- ORM：SQLAlchemy 2.0
- 向量数据库：ChromaDB（集合按用途命名，如 project_{id}_content / _characters / _config、writing_patterns 等；仓库内不存在名为 A–E 的集合）
- 结构化数据库：SQLite（23 张表）
- AI 模型：DeepSeek API（模型名取自 .env 的 DEEPSEEK_MODEL，未配置时回退 deepseek-flash；
  思考模式默认关闭，见 app/llm/llm_client.py 的 deepseek_request_options）
- Agent 编排：LangGraph (Plan-and-Execute)
- 工具系统：33-tool ReAct（TOOL_REGISTRY 实测：Level 1 = 11 / Level 2 = 20 / Level 3 = 2）

**前端** (Vue 3 + TypeScript):
- 框架：Vue 3 + Vite
- UI 库：Element Plus
- 状态管理：Pinia
- Markdown：marked v12 + highlight.js

## 开发指令

```bash
# 环境准备
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

# 启动服务
scripts\start_all.bat      # 一键启动全部服务
scripts\start_server.bat   # 启动后端 (8000)
scripts\stop_all.bat       # 停止全部服务

# 前端开发
cd frontend && npm run dev  # 启动前端 (5173)

# 测试
python tests/manual/test_deepseek_api.py
```

## 架构和约束

### 目录结构
```
StoryCraft/
├── app/
│   ├── api/                    # API 路由 (11 个模块)
│   │   ├── project_routes.py
│   │   ├── chapter_routes.py / chapter_stream_routes.py
│   │   ├── outline_routes.py / review_routes.py
│   │   ├── entity_routes.py / state_routes.py / setting_routes.py
│   │   ├── volume_routes.py / conversation_routes.py
│   │   └── reference_routes.py  # 参考资料上传/管理
│   ├── db/                     # 数据库模型 (20 个表)
│   ├── services/               # 业务逻辑
│   │   ├── chapter_generator.py     # 章节生成器
│   │   ├── context_agent.py         # 上下文代理
│   │   ├── data_agent.py            # 数据代理
│   │   ├── project_manager.py       # 项目管理
│   │   ├── entity_manager.py        # 实体管理
│   │   ├── state_manager.py         # 状态管理
│   │   ├── volume_manager.py        # 卷管理
│   │   ├── setting_manager.py       # 设定集管理
│   │   ├── word_count_controller.py # 字数控制
│   │   ├── status_tracker.py        # 状态追踪
│   │   ├── overall_outline_generator.py     # Layer 1: 总纲
│   │   ├── volume_structure_generator.py    # Layer 2: 分卷
│   │   └── chapter_outline_generator.py     # Layer 3: 章纲
│   ├── agents/                  # AI Agent（从 services/agents 迁移）
│   │   ├── base.py              # Agent 基类
│   │   ├── conversation.py      # 对话 Agent（中央调度器）
│   │   ├── quality.py           # 质量审查 (6 维)
│   │   ├── genre.py             # 题材审查
│   │   ├── relationship.py      # 关系分析
│   │   ├── context.py           # 上下文 Agent
│   │   ├── data.py              # 数据 Agent
│   │   └── diagnostics.py       # 故事诊断
│   ├── pydantic_models/         # Pydantic 数据模型（非 SQLAlchemy）
│   │   ├── project.py
│   │   ├── character.py
│   │   ├── outline.py
│   │   ├── state_models.py
│   │   └── conversation_models.py
│   ├── llm/                     # LLM 客户端
│   ├── core/                   # 核心组件
│   │   ├── plan_execute.py     # LangGraph Plan-and-Execute
│   │   ├── react_executor.py   # ReAct 执行器
│   │   ├── memory.py           # 三层记忆管理
│   │   ├── conflict_resolver.py # 多 Agent 冲突裁决（⚠️ 当前零调用，尚未接线，见下方"已知问题"）
│   │   ├── permission_manager.py
│   │   └── chapter_linter.py   # 章节 Lint
│   ├── rag/                    # RAG 引擎
│   │   ├── engine.py           # RAG 核心 (ChromaDB + Hybrid)
│   │   ├── hybrid_retriever.py # BM25 + Vector + Reranker
│   │   ├── prompt_indexer.py   # Prompt 向量索引
│   │   ├── prompt_retriever.py # Prompt 检索
│   │   ├── reference_indexer.py   # 参考资料索引
│   │   └── reference_retriever.py # 参考资料检索
│   ├── tools/                  # 33 个 LangChain Tool（TOOL_REGISTRY 实测）
│   │   ├── registry.py         # 工具注册表
│   │   ├── query_tools.py      # Level 1: 查询 (11 个)
│   │   ├── execute_tools.py    # Level 2: 执行 (14 个，delete_chapter 为 L3)
│   │   └── manage_tools.py     # Level 2: 管理 (8 个，rollback_chapter 为 L3)
│   └── knowledge/              # 知识库
│       ├── genre_templates.py  # 题材模板
│       └── community_detection.py # Louvain 社区检测
├── frontend/                   # Vue 前端
│   └── src/
│       ├── views/              # 页面
│       │   ├── OutlineWorkspace.vue     # 大纲工作区
│       │   ├── ChapterOutlineView.vue   # 章纲视图
│       │   └── WritingWorkspace.vue     # 写作工作区
│       ├── components/
│       │   ├── chat/           # AI 对话组件
│       │   │   ├── FloatingAIChat.vue          # 悬浮 AI 面板
│       │   │   ├── AgentThinkingIndicator.vue  # AI 思考指示器
│       │   │   ├── PlanCard.vue                # 执行计划卡片
│       │   │   └── ToolCallTrace.vue           # 工具调用追踪
│       │   ├── writing/        # 写作组件
│       │   │   ├── MarkdownRenderer.vue  # Markdown 渲染
│       │   │   └── ChapterList.vue       # 章节列表
│       │   ├── outline/        # 大纲组件
│       │   │   └── OutlineTree.vue       # 大纲树 (拖拽+右键)
│       │   └── reference/      # 参考资料
│       │       └── ReferenceUploader.vue # 文件上传
│       └── stores/             # Pinia 状态
└── data/                       # 数据存储
    ├── storycraft.db           # SQLite
    └── chroma/                 # ChromaDB 向量库
```

### 核心设计原则

**防幻觉三定律**：
1. 大纲即法律 - 严格遵循大纲结构
2. 设定即物理 - 世界观设定不可违背
3. 新实体必须注册 - 所有角色/地点/物品必须先在实体图谱中注册

**三层大纲架构** (Phase C):
- Layer 1: OverallOutlineGenerator — 总纲 (title, theme, core_conflict, story_arc)
- Layer 2: VolumeStructureGenerator — 分卷结构
- Layer 3: ChapterOutlineGenerator — 章纲 (goal, conflict, key_scenes)

**多 Agent 架构**:
- Context Agent：读取上下文，生成写作简报
- Data Agent：提取结构化信息，更新实体图谱和 RAG 索引
- Quality Agent：六维质量审查 (单次 LLM)
- Genre Agent：题材专项审查
- Relationship Agent：人物关系分析 (情感/互动/阶段)
- Conversation Agent：多轮创作讨论 + LangGraph Plan-and-Execute
- Diagnostics Agent：故事健康诊断 (人物消失/伏笔悬空/子剧情不均)

**数据库分离**：
- SQLite：存储结构化数据（项目、章节、实体、关系等）
- ChromaDB：存储向量数据（RAG 检索、语义搜索、Prompt 索引、参考资料）

### 代码规范
- 所有注释和日志使用中文
- 使用 FastAPI 的 lifespan 管理生命周期
- 使用 Depends() 进行依赖注入
- API 路由使用复数名词（/projects, /chapters）
- 优先使用现有库，不要重复造轮子

## 当前任务

### 已完成 ✅
- Phase D: 前端适配 + 后端清理 + P1/P2 补完 (2026-05-23)
  - 新建 6 个 Vue 组件 + conflict_resolver.py（⚠️ 该模块至今零调用，未接线）
  - ChromaDB 5-Collection 对齐 (A-E)
  - SessionSummaryBuffer COMPRESS_THRESHOLD → 80 (512K 窗口)
  - VolumeStructureGenerator 接入 REST API
  - Detailed-outline SSE 改用 ChapterOutlineGenerator
  - 新增 4 张 DB 表 (beat_sheets, chapter_versions, user_preferences, user_feedback_logs)
  - 两阶段检索强化 (标签过滤 → 语义搜索 + 强制隔离校验)
- Phase A: Prompt 集成 (112 个 .md → 代码)
- Phase B: LangGraph Plan-and-Execute + 25-tool ReAct
- Phase C: 三层大纲生成器 + 参考资料库
- Phase 1: Agent 合并 (6→2) + Prompt 检索
- Phase 2: 人物关系图升级 + RelationshipAgent

### 待开发 📋
- 实体图谱可视化 (RelationshipGraph.vue)
- 批量生成和导出功能

## 工作规范

### 必须遵守
- ✅ 所有回复使用中文
- ✅ 回复简短，不要冗长总结
- ✅ 不要重复创建已存在的文件
- ✅ 不要重复启动后端服务（已在后台运行）
- ✅ 优先使用 Edit 工具而不是 Write 工具
- ✅ 使用现有库，不要自己写算法

### 禁止行为
- ❌ 不要每一步都生成文档
- ❌ 不要每修改一次就增加文档和指南
- ❌ 不要在每次操作前都解释要做什么
- ❌ 不要添加用户未要求的功能
- ❌ 不要过度优化代码
- ❌ **未经用户审核擅自 `git commit` / `git push`**（见下方"提交规范"）

### 提交规范（AI 协作者必读）
- **提交前必须经用户审核**：改完先把「改动文件清单 + 关键 diff 摘要 + 建议的提交信息」交给用户，
  得到明确许可后才执行 `git commit`；`git push` 属于另一件事，要再次确认。
  唯一例外：用户在当次消息里明确说了"提交并推送"。
- **不要擅自 `git add`**：暂存会改变用户的工作区状态；需要展示改动时用只读方式（`git diff` / `git status`）。
- **破坏性操作必须先说明并取得许可**：历史重写（filter-repo / rebase）、强制推送、
  删除文件或目录、修改 `.gitignore` 导致文件脱离版本控制等。
- **提交信息用中文**，说明"改了什么、为什么、怎么验证"，不要写 `update` / `fix bug` 这类空话。
- **提交前至少跑一次相关测试**；若因环境原因（沙箱、网络）跑不了，要在交付说明里写清楚"未验证"而不是含混过去。
- 提醒：`projects/` 已被 .gitignore 忽略且已从历史中清除，用户的创作正文不再进仓库。

## 环境配置

### 开发环境
- Python：3.14
- 数据库：SQLite（本地文件）
- 向量库：ChromaDB（本地文件）
- API Key：已在 .env 中配置
- 前端：Vue 3 + Vite + TypeScript

### 重要文件
- `.env`：环境变量（包含 DEEPSEEK_API_KEY）
- `requirements.txt`：Python 依赖
- `frontend/package.json`：前端依赖
- `start_server.bat`：后端启动脚本 → `scripts/start_server.bat`

## 已知问题和解决方案

### Python 3.14 UTF-8 问题
- **问题**：包元数据使用 GBK 编码导致安装失败
- **解决**：使用 scripts/rebuild_venv_simple.bat 重建虚拟环境

### DeepSeek API 配置
- **问题**：API Key 未加载
- **解决**：`.env` 现在只由 `main.py` 用**显式绝对路径**加载
  （`load_dotenv(Path(__file__).resolve().parent / ".env", override=True)`）。
  不要在 `app/llm/*.py` 里再添加裸 `load_dotenv()`：python-dotenv 的 `find_dotenv()`
  以调用方文件目录为起点查找，裸调用会定位到用户主目录的 `.env` 而非项目文件，
  返回 True 却什么都没加载。历史上应用能正常运行，只是因为 `llm_client.py` 里
  恰好有一处能命中项目 `.env` 的裸调用——那属于侥幸依赖，已移除。

### JSON 解析失败
- **问题**：AI 返回的 JSON 可能包含额外文本
- **解决**：使用正则表达式提取 JSON 内容作为兜底方案

### 对话 Agent 的目标对齐（2026-09 审计后已修）
以下问题曾经真实存在，已在 `app/agents/conversation.py`、`app/core/plan_execute.py`、
`app/api/conversation_routes.py` 等处修复并补了回归测试（tests/test_conversation_agent_safety.py 等）：
- 确认级别曾读 LLM 自报的 `permission_level`（可被绕开）→ 改为按 `TOOL_REGISTRY` 真实等级；
- 无挂起 interrupt 时调用 `resume` 会从入口重跑整图（重复执行写操作）→ 现在先校验再恢复；
- 对话路径生成正文不校验章纲、写完章节不注册新实体 → 已前置校验并自动补 extract_entities；
- 工具用字符串表达失败被计成"步骤完成" → 统一识别并置 error；
- 上下文硬截断导致模型误判"用户内容损坏" → 改为按句裁剪并显式标注省略；
- 三层记忆对对话断线（只取最近 10 条）→ 接入滚动摘要 + 长期记忆检索；
- 实体类型无校验（"角色"/"Character" 会永远查不到）→ 白名单 + 别名归一；
- 写工具回执只说字段名 → 回执带内容 + 落库回读。
未完成项：`conflict_resolver.py` 仍未接线（见上方目录注释），需要决定"接线"还是"删除"。

### 静默失败指标
`app/core/agent_metrics.py` 记录计划执行次数、失败步骤数，以及最关键的
**silent_failures（宣称完成但确有失败步骤）**。排查"AI 说完成其实没做"时先看这个计数
（`snapshot()`），它一旦不为 0 就说明还有把失败说成成功的路径。

## API 文档

### 流式生成章节

**端点**: `POST /api/v1/chapters/generate/stream`

**请求**:
```json
{
  "project_id": "proj_123",
  "chapter_number": 1,
  "genre": "玄幻",
  "user_instruction": "第一章要有爽点",
  "current_context": "这是一个废材逆袭的故事..."
}
```

**响应**（SSE 格式）:
```
data: {"type": "brief", "data": {...}}
data: {"type": "content", "data": "第一章..."}
data: {"type": "done", "data": {"word_count": 3500}}
```

详见：[docs/FRONTEND_SSE_GUIDE.md](docs/FRONTEND_SSE_GUIDE.md)

## 测试

```bash
# 测试章节分析器
python tests/manual/test_chapter_analyzer.py

# 测试流式生成
python tests/manual/test_stream_generation.py

# 测试流式 API
python tests/manual/test_stream_api.py

# 测试大纲生成 (Layer 1)
python tests/manual/test_outline_generation.py
```
