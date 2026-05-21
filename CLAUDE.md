# StoryCraft - AI 小说生成系统

本文件为 Claude Code 提供项目上下文和开发指导。

## 项目概述

**StoryCraft** - 企业级 AI 小说生成系统
**当前版本**：v0.1.0
**项目状态**：核心架构开发中，API 已测试通过

**业务目标**：通过双 Agent 架构和实体图谱系统，生成高质量、逻辑连贯的长篇小说
**核心价值**：防幻觉、结构化生成、上下文一致性

## 技术栈

**后端** (FastAPI + Python 3.14):
- Web 框架：FastAPI + Uvicorn
- ORM：SQLAlchemy 2.0
- 向量数据库：ChromaDB
- 结构化数据库：SQLite
- AI 模型：DeepSeek API (deepseek-chat)

**前端** (Vue 3):
- 框架：Vue 3 + Vite
- UI 库：Element Plus
- 状态管理：Pinia

## 开发指令

```bash
# 环境准备
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

# 启动服务
start_backend.bat    # 启动后端 (8000)
start_frontend.bat   # 启动前端 (5173)

# 测试
python test_deepseek_api.py  # 测试 DeepSeek API
```

## 架构和约束

### 目录结构
```
StoryCraft/
├── app/
│   ├── api/              # API 路由
│   ├── db/               # 数据库模型
│   ├── services/         # 业务逻辑
│   │   ├── context_agent.py    # 上下文代理
│   │   ├── data_agent.py       # 数据代理
│   │   └── outline_generator.py # 大纲生成
│   ├── ai_core/          # AI 核心
│   │   └── llm_client.py # LLM 客户端
│   └── rag/              # RAG 引擎
├── frontend/             # Vue 前端
└── data/                 # 数据存储
    ├── storycraft.db     # SQLite 数据库
    └── chroma/           # ChromaDB 向量库
```

### 核心设计原则

**防幻觉三定律**：
1. 大纲即法律 - 严格遵循大纲结构
2. 设定即物理 - 世界观设定不可违背
3. 新实体必须注册 - 所有角色/地点/物品必须先在实体图谱中注册

**双 Agent 架构**：
- Context Agent：读取上下文，生成 9 节写作简报
- Data Agent：提取结构化信息，更新实体图谱和 RAG 索引

**数据库分离**：
- SQLite：存储结构化数据（项目、章节、实体、关系等）
- ChromaDB：存储向量数据（RAG 检索、语义搜索）

### 代码规范
- 所有注释和日志使用中文
- 使用 FastAPI 的 lifespan 管理生命周期
- 使用 Depends() 进行依赖注入
- API 路由使用复数名词（/projects, /chapters）
- 优先使用现有库，不要重复造轮子

## 当前任务

### 已完成 ✅
- Python 3.14 UTF-8 兼容性问题解决
- DeepSeek API 集成和测试
- 数据库模型设计（14 个表）
- 双 Agent 架构实现
- 后端服务启动和基础 API
- **Pydantic 状态模型完善**（追读力、节奏、时间线、伏笔）
- **ChapterAnalyzer 实现**（单次 LLM 调用，结构化输出）
- **StateManager 异步优化**（使用 asyncio.to_thread）
- **Strand 追踪和预警系统**
- **DataAgent 重构**（整合 ChapterAnalyzer）
- **RAG 混合检索系统**（BM25 + Vector + Reranker）
- **LLM 流式调用**（chat_stream 方法）
- **流式生成 API**（SSE，实时返回内容）
- **FastAPI 应用集成**（main.py）
- **企业级代码优化**（2024-03-24）：
  - ✅ HTTP 客户端全局复用（性能优化）
  - ✅ 适配器方法（generate/generate_stream）
  - ✅ POST 参数 Body 化（避免 HTTP 414）
  - ✅ 循环内 import 优化
  - ✅ 流式数据安全取值（防止 IndexError）
  - ✅ SSE 异常标准化
  - ✅ 依赖注入修复（app.state）

- **LLM 流式调用**（chat_stream 方法）
- **流式生成 API**（SSE，实时返回内容）
- **FastAPI 应用集成**（main.py）

### 进行中 🔄
- 前端界面开发

### 待开发 📋
- 实体图谱可视化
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

## 环境配置

### 开发环境
- Python：3.14
- 数据库：SQLite（本地文件）
- 向量库：ChromaDB（本地文件）
- API Key：已在 .env 中配置

### 重要文件
- `.env`：环境变量（包含 DEEPSEEK_API_KEY）
- `requirements.txt`：Python 依赖
- `start_backend.bat`：后端启动脚本（已设置 UTF-8 环境变量）

## 已知问题和解决方案

### Python 3.14 UTF-8 问题
- **问题**：包元数据使用 GBK 编码导致安装失败
- **解决**：使用 rebuild_venv_simple.bat 重建虚拟环境

### DeepSeek API 配置
- **问题**：API Key 未加载
- **解决**：在 llm_client.py 中添加 load_dotenv()

### JSON 解析失败
- **问题**：AI 返回的 JSON 可能包含额外文本
- **解决**：使用正则表达式提取 JSON 内容作为兜底方案

### 企业级代码优化（2024-03-24）
- **问题 1**：POST 参数被当作 Query 参数，导致 HTTP 414
- **解决**：使用 Pydantic BaseModel 强制从 Request Body 读取

- **问题 2**：循环内重复 import json，性能损耗
- **解决**：将 import 移到文件顶部

- **问题 3**：流式数据解析脆弱，遇到异常结构抛出 IndexError
- **解决**：使用链式安全取值（.get()）

- **问题 4**：流式异常直接 yield 字符串，破坏前端 JSON 解析
- **解决**：将错误包装成标准 SSE 格式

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
python test_chapter_analyzer.py

# 测试流式生成
python test_stream_generation.py

# 测试流式 API
python test_stream_api.py
```
