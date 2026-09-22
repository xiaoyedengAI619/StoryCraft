# StoryCraft - AI 小说生成系统

## 📚 项目简介

StoryCraft 是一个**本地自托管**的 AI 长篇小说生成系统：用「实体图谱 + 三层大纲 + 检索增强」约束 LLM，
让长篇创作保持设定一致、剧情连贯。

### 核心特性

- **多 Agent 协作**：上下文代理、数据代理、质量审查、题材审查、关系分析、对话调度、故事诊断七个领域 Agent
  （`app/agents/` + `app/services/`），由 LangGraph Plan-and-Execute 编排
- **三层大纲架构**：Layer 1 总纲 → Layer 2 分卷结构 → Layer 3 章纲，逐层细化
- **实体图谱**：角色/地点/物品/势力统一注册，含别名、关系、状态变更历史与状态锁定
- **防幻觉三定律**：大纲即法律、设定即物理、新实体必须注册
- **双存储架构**：SQLite（23 张表，结构化）+ ChromaDB（向量检索）
- **RAG 检索**：本地多语言 embedding + BM25 + CrossEncoder 重排，参考资料库、Prompt 语义索引
- **三层记忆**：LangGraph State / 会话摘要缓冲 / 语义记忆（ChromaDB）/ 结构化记忆（SQLite）
- **33 个 Agent 工具**，按 Level 1/2/3 权限分级（L1 查询 = 11、L2 执行 = 20、L3 破坏性 = 2）
- **流式生成**：章节与大纲均通过 SSE 实时推送
- **Strand Weave 节奏控制**：Quest / Fire / Constellation 三线配比与断档预警


## 🏗️ 技术栈

### 后端
- **语言与框架**：Python 3.14（已实测版本；依赖层面最低要求 3.10）、FastAPI
- **AI 模型**：DeepSeek API（`DEEPSEEK_MODEL` 可配，默认 `deepseek-flash`，思考模式默认关闭）
- **本地模型**：`paraphrase-multilingual-MiniLM-L12-v2`（Embedding）、
  `cross-encoder/ms-marco-MiniLM-L-6-v2`（Rerank）
- **数据库**：SQLite（结构化，23 张表）+ ChromaDB（向量检索）
- **ORM / 迁移**：SQLAlchemy 2.0 + Alembic
- **编排**：LangGraph（Plan-and-Execute）+ ReAct 工具调用
- **生命周期与注入**：FastAPI Lifespan + `Depends()`
- **检索**：BM25（jieba 分词）+ 向量 + RRF 融合 + CrossEncoder 重排

### 前端
- **框架**：Vue 3（Composition API）+ TypeScript
- **构建**：Vite 5（含 PWA / 代码分包 / 自动导入）
- **UI / 状态**：Element Plus、Pinia、Vue Router
- **校验**：`vue-tsc` 类型检查 + Vitest

> 不依赖 Redis 或任何外部中间件；数据全部落在本地文件（SQLite + ChromaDB）。

## 📁 项目结构

```
StoryCraft/
├── main.py                       # FastAPI 入口（lifespan 初始化所有服务）
├── app/
│   ├── api/                      # 12 个路由模块，共 99 个端点
│   │   ├── project_routes.py     # 项目 / 总纲 / 细纲生成
│   │   ├── chapter_routes.py     # 章节 CRUD
│   │   ├── chapter_stream_routes.py  # 章节流式生成（SSE）
│   │   ├── outline_routes.py     # 大纲 / 细纲读写
│   │   ├── entity_routes.py      # 实体 / 关系 / 状态锁定
│   │   ├── state_routes.py       # 伏笔 / Strand / 趋势
│   │   ├── review_routes.py      # 章节审阅
│   │   ├── volume_routes.py      # 分卷 / 节拍表 / 时间线
│   │   ├── setting_routes.py     # 世界观设定
│   │   ├── reference_routes.py   # 参考资料上传
│   │   └── conversation_routes.py # 对话 / 任务审批
│   ├── agents/                   # 领域 Agent
│   │   ├── conversation.py       # 对话调度（LangGraph 入口）
│   │   ├── quality.py            # 六维质量审查
│   │   ├── genre.py              # 题材专项审查
│   │   ├── relationship.py       # 人物关系分析
│   │   ├── diagnostics.py        # 故事健康诊断
│   │   └── base.py
│   ├── services/                 # 业务逻辑（活跃的 ContextAgent / DataAgent 在这里）
│   │   ├── context_agent.py      # 上下文代理（生成写作任务书）
│   │   ├── data_agent.py         # 数据代理（抽取实体 / 更新图谱 / 写 RAG）
│   │   ├── chapter_generator.py  # 章节生成器
│   │   ├── overall_outline_generator.py    # Layer 1：总纲
│   │   ├── volume_structure_generator.py   # Layer 2：分卷
│   │   ├── chapter_outline_generator.py    # Layer 3：章纲
│   │   ├── project_manager.py / entity_manager.py / state_manager.py
│   │   ├── volume_manager.py / setting_manager.py
│   │   ├── status_tracker.py / word_count_controller.py
│   │   └── character_manager.py
│   ├── core/                     # 编排与核心组件
│   │   ├── plan_execute.py       # LangGraph Plan-and-Execute 图
│   │   ├── react_executor.py     # ReAct 执行器（工具调用）
│   │   ├── plan_view.py          # 计划/工具轨迹的只读视图（跨轮展示 + 规划器提示）
│   │   ├── read_budget.py        # 读取/输出/轮次预算的唯一来源
│   │   ├── user_references.py    # @第N章 / @角色名 引用解析与校验
│   │   ├── turn_control.py       # 运行中打断（停止）标记
│   │   ├── text_diff.py          # 正文改动前后对比（行级 + 行内字符级）
│   │   ├── memory.py             # 三层记忆管理器
│   │   ├── chapter_analyzer.py   # 章节分析（单次 LLM）
│   │   ├── conflict_resolver.py  # 多 Agent 冲突裁决（P0–P3）+ 审查闸门（自动重写/硬阻断）
│   │   ├── chapter_linter.py     # 章节 Lint
│   │   └── json_parser.py / project_definition.py
│   ├── rag/                      # 检索
│   │   ├── engine.py             # RAG 核心（ChromaDB）
│   │   ├── embeddings.py         # 共享 embedding provider（含 token 切分）
│   │   ├── hybrid_retriever.py   # BM25 + 向量 + RRF + CrossEncoder 重排
│   │   ├── prompt_indexer.py / prompt_retriever.py
│   │   └── reference_indexer.py / reference_retriever.py
│   ├── tools/                    # 34 个 Agent 工具（L1=11 / L2=21 / L3=2）
│   │   ├── registry.py           # 注册表 + Level 权限
│   │   ├── results.py            # 机器回执（status 与展示文字分离）
│   │   ├── query_tools.py        # Level 1 查询（11 个）
│   │   ├── execute_tools.py      # Level 2 执行（14 个）
│   │   ├── manage_tools.py       # Level 2 管理（8 个）
│   │   └── patch_tools.py        # Level 2 补丁式正文改写（1 个：apply_chapter_patch）
│   ├── knowledge/                # 知识库与 Prompt 模板
│   │   ├── prompt_manager.py / prompt_loader.py
│   │   ├── genre_templates.py
│   │   └── community_detection.py  # Louvain 社区检测（纯 Python）
│   ├── llm/                      # LLM 客户端
│   │   ├── llm_client.py         # httpx 客户端（给 Agent 用）
│   │   └── client.py             # LangChain 适配器（给 LangGraph 用）
│   ├── pydantic_models/          # 请求/响应与领域模型
│   │   ├── project.py / outline.py / character.py
│   │   ├── state_models.py       # Hook / CoolPoint / Strand / 伏笔 / 时间线
│   │   └── conversation_models.py
│   ├── db/                       # 数据层
│   │   ├── database.py           # 会话管理 + alembic 迁移
│   │   └── models.py             # 23 张表的 SQLAlchemy 模型
│   └── config/                   # 配置与 schemas
├── frontend/                     # Vue 3 + Vite + TypeScript + Element Plus
│   └── src/
│       ├── api/                  # axios 封装
│       ├── views/                # 页面
│       ├── components/           # 组件
│       ├── stores/               # Pinia
│       └── composables/          # SSE / 生成 / 撤销重做 / 主题
├── alembic/                      # 数据库迁移
├── prompt/                       # Prompt 资产（169 个 .md）
├── scripts/                      # 启动 / 停服 / 模型下载
├── tests/                        # pytest（用例数量以实际收集结果为准）
└── data/                         # 运行时数据（SQLite / ChromaDB，已 gitignore）
    ├── storycraft.db
    └── chroma/
```

## 🚀 快速开始

> 全新 clone 的用户按下面 4 步走即可。`start_all` 会在启动前自动检查
> `.env` / 模型缓存 / 前端依赖，缺什么会直接告诉你补什么。

### 步骤 1：准备环境

**Python**：推荐 **3.14**（本项目开发与验证的版本）。

所有直接依赖的 `requires-python` 均为 `>=3.10`，因此 3.10–3.13 理论上也能安装运行，
但未经实测；若在旧版本上遇到问题，请先用 3.14 复现再提 Issue。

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
DEEPSEEK_MODEL=deepseek-flash
```

> `DEEPSEEK_MODEL` 会被实际使用：客户端在未显式传参时读取该值，缺省回退到
> `deepseek-flash`。模型名以 `GET /models` 返回的列表为准（当前为 `deepseek-flash` 与
> `deepseek-v4-pro`）；一键启动脚本会校验该值，写错模型名时每次调用都会返回 HTTP 400。
>
> 思考模式由 `DEEPSEEK_THINKING` 控制，**默认关闭**：官方默认 `enabled` +
> `reasoning_effort=high`，思维链会计入输出预算并可能吃光 `max_tokens`，表现为返回空内容。
> 注意 `enabled` 与工具调用不兼容（带 `tools` 的请求必须回传 `reasoning_content`，否则 400），
> 因此启动脚本会拒绝该组合。
>
> **章纲生成与章节信息抽取默认走 Responses API 的 `json_schema`**（服务端强约束：节奏类型、
> Strand 等枚举无法越界，也就不会出现"模型把候选值原样抄回"的问题）。若该能力对你的账号未开放，
> 会自动回退到 `json_object` + 本地校验，不影响使用；也可用 `DEEPSEEK_STRUCTURED_OUTPUT=0`
> 强制走回退路径。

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

### SQLite 表（23 张，定义于 `app/db/models.py`）

| 领域 | 表 |
|---|---|
| 项目 | `projects`、`project_states` |
| 大纲 | `outlines`、`detailed_outlines`、`volumes`、`beat_sheets` |
| 章节 | `chapters`、`chapter_versions`、`scenes` |
| 实体图谱 | `entities`、`aliases`、`relationships`、`relationship_events`、`appearances`、`state_changes` |
| 设定 | `world_settings`、`world_rules` |
| 追踪 | `foreshadowing`、`review_metrics` |
| 对话 | `conversation_sessions`、`conversation_messages` |
| 偏好与反馈 | `user_preferences`、`user_feedback_logs` |

### ChromaDB 集合

集合按用途命名（不是编号），磁盘上实际使用：

| 集合 | 内容 |
|---|---|
| `project_{id}_content` / `project_{id}` | 章节摘要（`chapter_{n}_summary`）+ 正文分块（`chapter_{n}_chunk_{i}`） |
| `project_{id}_characters` | 角色卡向量 |
| `project_{id}_config` | 项目配置文本 |
| `writing_patterns` | Prompt 语义索引（来自 `prompt/**/*.md`） |
| `user_references` | 参考资料分块 |

> 历史文档里写的「5 个 Collection A–E」只存在于 `app/core/memory.py` 的文档字符串中，
> 仓库里并不存在名为 A–E 的集合；现在的集合命名如上表。

## 🎯 核心架构

### 多 Agent 系统

| Agent | 职责 | 位置 |
|---|---|---|
| ContextAgent | 读取上下文，组装写作任务书（含长期记忆板块） | `app/services/context_agent.py` |
| DataAgent | 抽取实体/伏笔/Strand，更新图谱与 RAG 索引 | `app/services/data_agent.py` |
| ConversationAgent | 多轮创作对话 + LangGraph Plan-and-Execute 调度 | `app/agents/conversation.py` |
| QualityAgent | 六维质量审查（单次 LLM 调用） | `app/agents/quality.py` |
| GenreAgent | 题材专项审查 | `app/agents/genre.py` |
| RelationshipAgent | 人物关系与情感分析 | `app/agents/relationship.py` |
| StoryDiagnosticsAgent | 故事健康诊断（人物消失/伏笔悬空/子剧情不均） | `app/agents/diagnostics.py` |

编排层：`app/core/plan_execute.py`（LangGraph 图：意图分类 → 计划 → 校验 → 审批 → 执行 → 汇总）
+ `app/core/react_executor.py`（工具调用），共 **34 个工具**按 Level 1/2/3 分级。

**对话编排的护栏（harness 化）**：

| 能力 | 落地位置 | 说明 |
| --- | --- | --- |
| 单轮预算护栏 | `app/core/read_budget.py` + `plan_execute.py` | 工具调用次数 / 墙钟超限即停在节点边界，并在汇报里说明停在哪一步 |
| `@` 引用解析 | `app/core/user_references.py` | `@第3章`、`@角色名` 解析成硬约束；不存在时明确告知，不让模型猜 |
| 运行中打断 | `app/core/turn_control.py` + `POST /conversations/{id}/stop` | 停止信号在节点边界生效，文案由服务端确定性生成 |
| 计划持久化展示 | `app/core/plan_view.py` + `GET /conversations/{id}/plan` | 计划随 checkpoint 存留：刷新页面仍能看到上一轮每步状态 |
| 工具调用轨迹 | `app/core/react_executor.py` + `plan_view.py` | 轨迹带**入参 + 结果摘要**，前端可展开；参数与正文按上限裁剪 |
| 审查闸门 | `app/core/conflict_resolver.py` | 自动重写不再靠正则抠分数：读审查回执的结构化 `data` 裁决；OOC 明显是短板时硬阻断并交给用户 |
| 目标不明确先反问 | `plan_execute.validate_plan_node` 检查 7 | 没说出"第N章"就写章节时，计划被换成一步反问，并明说"这一轮没有修改任何内容" |
| 改动前后对比 | `app/core/text_diff.py` + `frontend/.../DiffCard.vue` | 写入类工具回执带 diff（绿增红删），轨迹里可展开；事后可用版本对比接口审阅任意两版 |

### 防幻觉机制

1. **大纲即法律** — 严格遵循大纲，不偏离主线
2. **设定即物理** — 世界观设定（`world_rules`，含 immutable/strong/soft 优先级）不可违背
3. **新实体必须注册** — 新角色/地点/物品须先注册进实体图谱

### 写作任务书板块

由 `ContextAgent._assemble_task_brief` 组装，包含：

1. 本章核心任务（goal / obstacle / cost / conflict / 必须完成与禁止项）
2. 接住上章（上一章摘要尾部 + 开场建议）
3. 出场角色（含当前状态）
4. 角色状态冲突预警
5. 场景与力量约束（可用/禁用能力）
6. 世界设定硬约束
7. 时间约束（时间锚点、跨度、倒计时）
8. 风格指导
9. 连续性与伏笔（必须处理 / 可选）
10. 追读力策略（钩子类型与强度、微回报）
11. 节奏控制（Strand 建议与预警）
12. 热点实体、分卷约束（节拍表 + 时间线）、题材指导
13. **长期记忆**（语义检索到的历史片段）


## 🔌 API 使用

后端入口是仓库根目录的 `main:app`，所有业务端点挂在 `/api/v1` 下，共 **99 个端点**。
完整交互式文档见启动后的 http://localhost:8000/docs

### 创作主流程（按顺序调用）

```bash
BASE=http://localhost:8000/api/v1
PID=<project_id>          # 先 POST /projects 创建并取得

# 1) 生成总纲（SSE 流式；同时会尝试生成分卷结构）
curl -N -X POST "$BASE/projects/$PID/outline/generate" \
  -H "Content-Type: application/json" \
  -d '{"num_chapters": 50}'

# 2) 生成细纲（需先有总纲；接口要求 outline_id 属于该项目）
curl -N -X POST "$BASE/projects/$PID/detailed-outline/generate" \
  -H "Content-Type: application/json" \
  -d '{"outline_id": "<outline_id>"}'

# 3) 生成章纲
curl -N -X POST "$BASE/projects/$PID/chapters/1/outline/generate" \
  -H "Content-Type: application/json" \
  -d '{}'

# 4) 生成章节正文（SSE 流式：brief → progress → content → post_processing → result → done）
curl -N -X POST "$BASE/projects/$PID/chapters/generate/stream" \
  -H "Content-Type: application/json" \
  -d '{"project_id": "'"$PID"'", "chapter_number": 1, "genre": "玄幻",
       "user_instruction": "第一章要有爽点"}'
```

### 其它常用端点

| 用途 | 端点 |
|---|---|
| 项目 CRUD | `GET/POST /projects`、`GET/PUT/DELETE /projects/{project_id}` |
| 大纲读写 | `GET/PUT /projects/{project_id}/outline` |
| 细纲读写 | `GET/PUT /projects/{project_id}/detailed-outline` |
| 章节 CRUD | `GET/POST /projects/{project_id}/chapters`、`GET/PUT/DELETE /projects/{project_id}/chapters/{chapter_number}` |
| 实体图谱 | `GET/POST /projects/{project_id}/entities`、`GET /projects/{project_id}/entities/status-board` |
| 关系图 | `GET /projects/{project_id}/graph`、`GET /projects/{project_id}/graph/subplots` |
| 状态锁定 | `POST /projects/{project_id}/entities/{entity_id}/status/{status_id}/lock` |
| 伏笔 / Strand | `GET /projects/{project_id}/foreshadowing`、`/strands`、`/trends` |
| 故事诊断 | `GET/POST /projects/{project_id}/diagnostics` |
| 分卷 | `GET/POST /projects/{project_id}/volumes`、`GET/PUT /projects/{project_id}/volumes/{volume_id}/beats` |
| 对话 | `POST /conversations`、`POST /conversations/{session_id}/chat` |
| 参考资料 | `POST /projects/{project_id}/references/upload` |
| 写作辅助 | `POST /ai/continue`（编辑器内 AI 续写，走 FIM 补全，不重建上下文） |

## 🧪 测试与质量

```bash
# 后端单元测试
.venv\Scripts\python.exe -m pytest -q

# 前端单元测试（19 个用例）
cd frontend && npx vitest run

# 前端类型检查
cd frontend && npm run typecheck

# 前端构建（含 PWA 产物）
cd frontend && npm run build
```

## 🎓 面试准备

更完整的说明见 [docs/INTERVIEW_GUIDE.md](docs/INTERVIEW_GUIDE.md)。

### 可讲的技术点

- **多 Agent 编排**：LangGraph Plan-and-Execute（意图分类 → 计划 → 校验 → 人工审批 → 执行 → 汇总）
  + ReAct 工具调用，34 个工具按 Level 1/2/3 分级授权
- **检索链路**：本地多语言 embedding + BM25 + RRF 加权融合 + CrossEncoder 重排
- **向量一致性**：统一 embedding provider 与归一化，避免同一集合内多套向量空间导致检索失效
- **分块策略**：按 token 窗口（而非字符数）切分，避免超出模型窗口导致内容"索引不到"
- **长文本一致性**：实体图谱 + 状态锁定 + 伏笔追踪 + 三层大纲约束
- **工程实践**：alembic 迁移、FastAPI lifespan 依赖注入、SSE 流式、PWA 前端

## 📄 许可证

MIT License

## 📮 反馈

问题或建议请提交 Issue。
