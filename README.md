# StoryCraft - AI 小说生成系统

## 📚 项目简介

StoryCraft 是一个企业级 AI 小说生成系统，采用双 Agent 架构和实体图谱系统，生成高质量、逻辑连贯的长篇小说。

### 核心特性

- **双 Agent 架构**：Context Agent（上下文读取）+ Data Agent（数据提取更新）
- **实体图谱系统**：防止 AI 幻觉，确保角色、地点、物品的一致性
- **防幻觉三定律**：大纲即法律、设定即物理、新实体必须注册
- **双数据库架构**：SQLite（结构化数据）+ ChromaDB（向量存储）
- **9 节写作简报**：完整的上下文包，确保生成质量
- **Strand Weave 系统**：Quest（60%）+ Fire（20%）+ Constellation（20%）节奏控制

## 🏗️ 技术栈

### 后端
- **语言与框架**：Python 3.14, FastAPI
- **AI 模型**：DeepSeek API (deepseek-chat)
- **数据库**：SQLite（结构化数据）+ ChromaDB（向量存储）
- **ORM**：SQLAlchemy 2.0
- **生命周期管理**：FastAPI Lifespan
- **依赖注入**：Depends()

### 前端
- **框架**：Vue 3 (Composition API)
- **构建工具**：Vite
- **UI 库**：Element Plus
- **状态管理**：Pinia

## 📁 项目结构

```
StoryCraft/
├── app/
│   ├── ai_core/              # AI 核心模块
│   │   ├── llm_client.py     # LLM 客户端（DeepSeek）
│   │   ├── rag_engine.py     # RAG 检索引擎
│   │   └── prompt_manager.py # Prompt 管理
│   ├── db/                   # 数据库层
│   │   ├── database.py       # 数据库管理器
│   │   └── models.py         # SQLAlchemy 模型（23 个表）
│   ├── models/               # Pydantic 模型
│   │   ├── project.py        # 项目模型
│   │   ├── outline.py        # 大纲模型
│   │   └── character.py      # 角色模型
│   ├── services/             # 业务逻辑层
│   │   ├── context_agent.py  # 上下文代理
│   │   ├── data_agent.py     # 数据代理
│   │   ├── outline_generator.py # 大纲生成器
│   │   ├── chapter_generator.py # 章节生成器
│   │   ├── project_manager.py   # 项目管理器
│   │   ├── entity_manager.py    # 实体管理器
│   │   └── state_manager.py     # 状态管理器
│   └── api/                  # API 接口层
│       ├── main.py           # 主应用（使用 lifespan）
│       ├── project_routes.py # 项目 API
│       ├── outline_routes.py # 大纲 API
│       ├── chapter_routes.py # 章节 API
│       ├── entity_routes.py  # 实体 API
│       └── state_routes.py   # 状态 API
├── frontend/                 # Vue 3 前端
├── data/
│   ├── storycraft.db         # SQLite 数据库
│   └── chroma/               # ChromaDB 向量库
├── .env                      # 环境变量配置
├── requirements.txt          # Python 依赖
├── CLAUDE.md                 # Claude Code 配置
└── README.md                 # 本文件
```

## 🚀 快速开始

> 全新 clone 的用户按下面 4 步走即可。`start_all` 会在启动前自动检查
> `.env` / 模型缓存 / 前端依赖，缺什么会直接告诉你补什么。

### 步骤 1：准备环境

**Python 3.14**（项目在 3.14 上开发验证；仓库外的模型与依赖均按此版本准备）

```bash
python -m venv .venv

# Windows
.venv\Scripts\activate
# Linux / macOS
source .venv/bin/activate

# 后端依赖
python -m pip install -r requirements.txt

# 前端依赖
cd frontend && npm install && cd ..
```

### 步骤 2：配置 API Key

复制模板并填入你的 DeepSeek API Key（**必填**，否则 LLM 功能不可用）：

```bash
# Windows
copy .env.example .env
# Linux / macOS
cp .env.example .env
```

```env
DEEPSEEK_API_KEY=sk-你的密钥
DEEPSEEK_BASE_URL=https://api.deepseek.com
DEEPSEEK_MODEL=deepseek-chat
```

> `DEEPSEEK_MODEL` 会被实际使用：客户端在未显式传参时读取该值，缺省回退到
> `deepseek-chat`。改这里即可切换模型。

### 步骤 3：下载 AI 模型（**首次运行必做**）

本项目使用两个本地模型做语义检索与重排，约 **600MB+**：

| 模型 | 用途 |
|---|---|
| `paraphrase-multilingual-MiniLM-L12-v2` | 正文 / 记忆 / 参考资料的 Embedding |
| `cross-encoder/ms-marco-MiniLM-L-6-v2` | 混合检索的 Reranker |

```bash
python scripts/download_models.py
```

模型会下载到项目内的 `models/` 目录（该目录已在 `.gitignore` 中，不会进仓库）。

> **为什么必须单独下**：模型目录约 1.4GB，且单个权重文件达 448MB，
> 超过 GitHub 单文件 100MB 上限，因此不随仓库分发。
>
> 也可以让程序在首次启动时自动下载（默认允许联网），但显式执行本步骤
> 能提前暴露网络问题。若需指定其它缓存目录：设环境变量 `MODEL_CACHE_DIR`。
> 若需强制离线：设 `HF_HUB_OFFLINE=1`。

### 步骤 4：一键启动

```bash
# Windows
scripts\start_all.bat

# 跨平台
python scripts/start_all.py
```

启动后会打开浏览器；停止服务用 `scripts\stop_all.bat` 或 `python scripts/stop_all.py`。

| 服务 | 地址 |
|---|---|
| 前端界面 | http://localhost:5173 |
| 后端 API | http://localhost:8000 |
| API 文档（Swagger） | http://localhost:8000/docs |

> 本项目为**本地单用户自托管**，未内置鉴权；请勿直接暴露到公网。

### 手动启动（可选）

```bash
# 后端
.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000 --reload

# 前端（另开一个终端）
cd frontend && npm run dev
```

> 注意：后端入口是仓库根目录的 `main:app`，不是 `app.api.main:app`。
> 前端 dev server 通过 `vite.config.ts` 里配置的代理把 `/api` 转发到 8000 端口。

### 不需要 Redis

当前实现使用 **SQLite（结构化）+ ChromaDB（向量）** 双存储，
不依赖 Redis，无需额外启动任何中间件。

### 验证安装

```bash
# 健康检查（应返回 status: healthy）
curl http://localhost:8000/health

# 运行后端单元测试（应为 25 passed）
.venv\Scripts\python.exe -m pytest -q

# 前端类型检查（应为 0 error）
cd frontend && npx vue-tsc --noEmit
```


## 📊 数据库结构

### SQLite 表（23 个）

- **projects** - 项目基本信息
- **outlines** - 大纲
- **chapters** - 章节
- **scenes** - 场景
- **entities** - 实体（角色、地点、物品）
- **entity_aliases** - 实体别名
- **relationships** - 实体关系
- **state_changes** - 状态变化记录
- **foreshadowing** - 伏笔
- **plot_threads** - 情节线
- **writing_briefs** - 写作简报
- **generation_logs** - 生成日志
- **rag_documents** - RAG 文档索引
- **rag_chunks** - RAG 文档分块

### ChromaDB 集合

- 项目级向量存储
- 支持语义搜索
- 自动同步更新

## 🎯 核心架构

### 双 Agent 系统

**Context Agent（上下文代理）**
- 读取项目状态和历史
- 生成 9 节写作简报
- 提供完整上下文包

**Data Agent（数据代理）**
- 提取生成内容中的结构化信息
- 更新实体图谱
- 维护 RAG 索引

### 防幻觉机制

1. **大纲即法律** - 严格遵循大纲，不偏离主线
2. **设定即物理** - 世界观设定不可违背
3. **新实体必须注册** - 所有新角色/地点/物品必须先注册到实体图谱

### 9 节写作简报

1. 基本信息（项目、章节、目标）
2. 大纲上下文（当前章节在整体中的位置）
3. 实体信息（相关角色、地点、物品）
4. 关系网络（角色关系图）
5. 状态快照（当前世界状态）
6. 伏笔提醒（需要埋下或回收的伏笔）
7. 情节线索（Quest/Fire/Constellation）
8. 前文摘要（最近章节内容）
9. 写作约束（风格、禁忌、注意事项）

## 🔧 开发状态

### 已完成 ✅
- 双数据库架构（SQLite + ChromaDB）
- 14 个数据库表设计
- 双 Agent 架构实现
- DeepSeek API 集成
- FastAPI Lifespan 生命周期管理
- 依赖注入系统
- Python 3.14 兼容性

### 进行中 🔄
- 大纲生成功能测试
- 章节生成流程
- 前端界面开发

### 待开发 📋
- 实体图谱可视化
- 批量生成功能
- 导出功能（Markdown/EPUB）
- 用户认证系统

## 📝 配置说明

环境变量配置（`.env`）：

| 配置项 | 说明 | 默认值 |
|--------|------|--------|
| `DEEPSEEK_API_KEY` | DeepSeek API Key | 必填 |
| `DEEPSEEK_BASE_URL` | API Base URL | `https://api.deepseek.com/v1` |
| `DEEPSEEK_MODEL` | 模型名称 | `deepseek-chat` |
| `EMBEDDING_MODEL` | Embedding 模型 | `paraphrase-multilingual-MiniLM-L12-v2` |
| `CHROMA_PATH` | ChromaDB 路径 | `./data/chroma` |
| `DEFAULT_MAX_TOKENS` | 最大 Token 数 | `2000` |
| `DEFAULT_TEMPERATURE` | 温度参数 | `0.7` |

## 🐛 常见问题

### Python 3.14 UTF-8 问题

如果遇到 `UnicodeDecodeError`，运行：

```bash
rebuild_venv_simple.bat
```

### 端口占用

如果 8000 端口被占用：

```bash
# 查找进程
netstat -ano | findstr :8000

# 停止进程
taskkill /F /PID <进程ID>
```

## 📖 相关文档

- [CLAUDE.md](CLAUDE.md) - Claude Code 项目配置
- [API 文档](http://localhost:8000/docs) - FastAPI 自动生成的 API 文档

## 许可证

MIT License
```

后端 API 将在 `http://localhost:8000` 启动。

访问 API 文档：`http://localhost:8000/docs`

#### 5. 启动前端服务

```bash
cd frontend
npm run dev
```

前端将在 `http://localhost:5173` 启动。

#### 6. 构建生产版本

```bash
cd frontend
npm run build
```

## API 使用

### 流式生成

```bash
curl -X POST "http://localhost:8000/api/v1/generate/stream" \
  -H "Content-Type: application/json" \
  -d '{
    "novel_id": "novel_001",
    "chapter_id": "chapter_001",
    "user_instruction": "描写主角第一次进入修仙宗门",
    "current_context": "林枫站在山门前...",
    "max_tokens": 1500,
    "temperature": 0.8
  }'
```

### 非流式生成

```bash
curl -X POST "http://localhost:8000/api/v1/generate" \
  -H "Content-Type: application/json" \
  -d '{
    "novel_id": "novel_001",
    "chapter_id": "chapter_001",
    "user_instruction": "描写主角第一次进入修仙宗门",
    "current_context": "林枫站在山门前...",
    "max_tokens": 1500,
    "temperature": 0.8
  }'
```

## 核心模块说明

### 1. AIOrchestrator (核心编排器)

负责协调整个生成流程：

```python
from app.ai_core import AIOrchestrator, GenerateRequest

orchestrator = AIOrchestrator(
    deepseek_api_key="your_key",
    deepseek_base_url="https://api.deepseek.com/v1",
    model_name="deepseek-chat"
)

request = GenerateRequest(
    novel_id="novel_001",
    chapter_id="chapter_001",
    user_instruction="描写战斗场景"
)

# 流式生成
async for chunk in orchestrator.generate_novel_content(request):
    print(chunk, end="")
```

### 2. RAGEngine (检索引擎)

管理世界观设定和历史剧情：

```python
# 添加世界观设定
await orchestrator.rag_engine.add_lore(
    novel_id="novel_001",
    lore_id="lore_001",
    content="青云宗是修仙界三大宗门之一..."
)

# 添加历史剧情
await orchestrator.rag_engine.add_history(
    novel_id="novel_001",
    chapter_id="chapter_001",
    paragraph_id="para_001",
    content="林枫通过了入门测试..."
)

# 检索相关知识
rag_context = await orchestrator.rag_engine.retrieve_knowledge(
    query="林枫在青云宗的修炼",
    novel_id="novel_001"
)
```

### 3. MemoryManager (记忆管理)

维护短期对话历史：

```python
# 获取最近的对话上下文
memory = await orchestrator.memory_manager.get_recent_context(
    novel_id="novel_001",
    chapter_id="chapter_001"
)

# 添加消息
await orchestrator.memory_manager.add_message(
    novel_id="novel_001",
    chapter_id="chapter_001",
    role="user",
    content="描写战斗场景"
)
```

### 4. PromptManager (Prompt 管理)

组装最终的 Prompt：

```python
messages = orchestrator.prompt_manager.build_final_prompt(
    instruction="描写战斗场景",
    rag_context=rag_context,
    short_memory=memory,
    current_context="当前正文..."
)
```

## 配置说明

所有配置项都可以通过环境变量设置：

| 配置项 | 说明 | 默认值 |
|--------|------|--------|
| `DEEPSEEK_API_KEY` | DeepSeek API Key | 必填 |
| `DEEPSEEK_BASE_URL` | API Base URL | `https://api.deepseek.com/v1` |
| `DEEPSEEK_MODEL` | 模型名称 | `deepseek-chat` |
| `REDIS_URL` | Redis 连接 URL | `redis://localhost:6379` |
| `CHROMA_PATH` | ChromaDB 数据路径 | `./data/chroma` |
| `DEFAULT_MAX_TOKENS` | 默认最大 Token 数 | `2000` |
| `DEFAULT_TEMPERATURE` | 默认温度参数 | `0.7` |

## 📖 详细文档

- [面试指南](INTERVIEW_GUIDE.md) - 包含所有面试高频考点
- [前端文档](frontend/README.md) - Vue 3 前端详细说明

## 🎯 核心特性

### 1. 分层架构设计

```
API 层 → 服务层 → AI 核心层 → 数据层
```

- **API 层**：FastAPI 路由，处理 HTTP 请求
- **服务层**：业务逻辑封装，可复用的服务
- **AI 核心层**：LLM 调用、RAG 检索、记忆管理
- **数据层**：ChromaDB、Redis、JSON 配置

### 2. RAG 检索策略

- **分层检索**：不同阶段检索不同粒度的内容
- **人物检索**：保证人物性格一致性
- **关系检索**：保证人物互动合理性
- **上下文检索**：保证前后文连贯性

### 3. 提示词模板系统

- 支持多题材模板（玄幻、言情、科幻等）
- 动态变量替换
- 用户自定义模板
- 热更新支持

### 4. 完整的创作流程

```
题材选择 → 人物创建 → 大纲生成 → 细纲生成 → 章纲生成 → 正文生成
```

每个阶段都有对应的 AI 辅助和 RAG 检索支持。

## 🎓 面试准备

### 项目亮点

1. **完整的全栈项目**：前后端分离，技术栈现代化
2. **RAG 技术应用**：实际解决 LLM 的知识局限问题
3. **分层架构设计**：清晰的代码组织，易于维护
4. **提示词工程**：模板化管理，支持多题材
5. **流式响应优化**：提升用户体验

### 技术考点

- **后端**：FastAPI、Pydantic、异步编程、RAG、向量数据库
- **前端**：Vue 3、Composition API、Pinia、Vue Router
- **架构**：分层设计、依赖注入、设计模式
- **AI**：LLM 调用、提示词工程、RAG 检索

详见 [INTERVIEW_GUIDE.md](INTERVIEW_GUIDE.md)

## 开发计划

### 已完成
- ✅ 后端核心架构
- ✅ 数据模型设计
- ✅ 混合检索系统（BM25 + Vector + Rerank）
- ✅ 自适应权重调整
- ✅ 人物管理服务（完整 CRUD + 语义搜索）
- ✅ 项目管理服务
- ✅ 提示词模板系统（支持多题材）
- ✅ RAG 检索引擎
- ✅ Vue 3 前端框架
- ✅ 项目管理页面（ProjectList, CreateProject, ProjectDetail）
- ✅ 人物管理页面（CharacterManage - 完整功能）
- ✅ 大纲生成页面（OutlineGenerate - AI 生成）
- ✅ 内容创作页面（ContentWrite - 流式生成 + RAG）
- ✅ 服务层完整集成
- ✅ Redis 客户端连接和缓存
- ✅ ChromaDB 向量存储集成
- ✅ API 路由完整注册
- ✅ 模型下载脚本和文档
- ✅ 启动脚本（start.sh / start.bat）

### 待完善
- 🔄 大纲生成 AI 实现（当前为占位符）
- 🔄 细纲和章纲生成
- 🔄 章节内容持久化
- 🔄 RAG 上下文实时获取

### 未来计划
- [ ] 人物关系图谱可视化
- [ ] 项目导出功能（Markdown/EPUB）
- [ ] 用户认证和权限
- [ ] 多人协作功能
- [ ] 版本控制和历史记录

## 许可证

MIT License

## 联系方式

如有问题或建议，请提交 Issue。
