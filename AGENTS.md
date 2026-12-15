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
- 工具系统：34-tool ReAct（TOOL_REGISTRY 实测：Level 1 = 11 / Level 2 = 21 / Level 3 = 2）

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
│   │   ├── plan_view.py        # 计划/工具轨迹的只读视图（跨轮展示 + 规划器提示）
│   │   ├── read_budget.py      # 读取/输出/轮次预算的唯一来源
│   │   ├── user_references.py  # @第N章 / @角色名 引用解析与校验
│   │   ├── turn_control.py     # 运行中打断（停止）标记
│   │   ├── text_diff.py        # 正文改动的前后对比（行级 + 行内字符级）
│   │   ├── memory.py           # 三层记忆管理
│   │   ├── conflict_resolver.py # 多 Agent 冲突裁决 + 审查闸门（已接线，见下方"审查闸门"）
│   │   ├── permission_manager.py
│   │   └── chapter_linter.py   # 章节 Lint
│   ├── rag/                    # RAG 引擎
│   │   ├── engine.py           # RAG 核心 (ChromaDB + Hybrid)
│   │   ├── hybrid_retriever.py # BM25 + Vector + Reranker
│   │   ├── prompt_indexer.py   # Prompt 向量索引
│   │   ├── prompt_retriever.py # Prompt 检索
│   │   ├── reference_indexer.py   # 参考资料索引
│   │   └── reference_retriever.py # 参考资料检索
│   ├── tools/                  # 34 个 LangChain Tool（TOOL_REGISTRY 实测：L1=11/L2=21/L3=2）
│   │   ├── registry.py         # 工具注册表
│   │   ├── query_tools.py      # Level 1: 查询 (11 个)
│   │   ├── execute_tools.py    # Level 2: 执行 (14 个，delete_chapter 为 L3)
│   │   ├── manage_tools.py     # Level 2: 管理 (8 个，rollback_chapter 为 L3)
│   │   └── patch_tools.py      # Level 2: 补丁式正文改写 (1 个，apply_chapter_patch)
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
  - 新建 6 个 Vue 组件 + conflict_resolver.py（该模块当时零调用，2026-09 已接线，见下方"审查闸门"）
  - ChromaDB 5-Collection 对齐 (A-E)
  - SessionSummaryBuffer COMPRESS_THRESHOLD → 80 (512K 窗口)
  - VolumeStructureGenerator 接入 REST API
  - Detailed-outline SSE 改用 ChapterOutlineGenerator
  - 新增 4 张 DB 表 (beat_sheets, chapter_versions, user_preferences, user_feedback_logs)
  - 两阶段检索强化 (标签过滤 → 语义搜索 + 强制隔离校验)
- Phase A: Prompt 集成 (当时 112 个 .md → 代码；现为 169 个)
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
未完成项：`conflict_resolver.py` 曾长期零调用，2026-09 已接线为**审查闸门**（见下节）。

### 审查闸门（conflict_resolver 已接线）
自动重写闸门不再用正则从展示文字里抠分数（`re.search(r"总分[:\\s]*(\\d+)")`：
文案一换措辞就抠不到，**静默**变成"不重写"）。现在的链路是：

1. `review_chapter_quality` / `review_genre_compliance` 在成功回执里带
   `data`（`ToolReceipt.data`，数值已归一）；
2. `plan_execute._review_gate(plan)` 读回执 → `conflict_resolver.review_gate()` 裁决；
   历史 checkpoint（没有 `data`）退回正则兜底；
3. `route_next_step` 按 `action` 分流：`keep` 收尾 / `rewrite` 注入重写步骤（上限 2 轮）/
   **`stop` 硬阻断**（OOC 明显是短板时不交给同一个模型自动重写）；
4. `aggregate_response` 用确定性文案覆盖汇报（`⚠️ …已停止自动重写`、`…低于自动重写线`），
   不靠模型转述。

判定 OOC 有**两条线**：绝对值 < 60，且比整体分低 ≥ 20（`OOC_STANDOUT_GAP`）。
只用绝对线会出事：整章 52 分时 OOC 也低于 60，低质量章节就永远不重写了（功能变死）。

坑：`dimension_scores` 的形状是 `{"pacing": {"overall_score": 75}}`（**字典**），
不是数字。裁决器里比较大小前必须过 `coerce_score()`，否则抛
`TypeError: '<' not supported between instances of 'dict' and 'int'`——
这正是它当初接不进来的原因。

### 目标不明确时必须反问（不能替他挑）
用户没在消息里说出章节（"帮我改一下正文"）时，**即使前端带了"当前查看的章节"也要先问**——
那只是线索，不是授权。两层保障：

1. 提示词：`_project_progress_hint` 里的措辞是"仅作参考，必须先反问"（旧措辞写的是
   "没指明章节时优先按这一章理解"，等于**授权模型替他挑**，线上就这么出事的：
   用户说"帮我修改一些正文"，模型直接去动空的第 7-11 章）；
2. 代码兜底（`validate_plan_node` 检查 7）：计划里出现写章节的工具、而用户消息里没有
   "第N章/@N章/第三章"（也不含"全部/所有章节"、上一轮也没定过章节）→ 计划被换成**一步反问**
   （`get_project_status`，description 写明"请你确认要修改哪一章"），并置 `clarification_needed`，
   由 `aggregate_response` 用确定性文案说明"这一轮没有修改任何内容"。

### 改动前后对比（diff）
写正文的工具（`apply_chapter_patch` / `update_chapter_content`）在回执 `data.diff` 里带上
前后对比（`app/core/text_diff.py`：行级统一 diff + 行内字符级对照 + 增删字数统计），
链路是 回执 data → 工具轨迹 → SSE `step_done.tool_trace[].diff` / `GET /conversations/{id}/plan`，
前端用 `DiffCard.vue` 渲染绿增红删。事后审阅用版本对比接口：

- `GET /projects/{id}/chapters/{n}/versions` —— 历史版本列表
- `GET /projects/{id}/chapters/{n}/versions/diff?from_version=4[&to_version=2]` —— 两版对比（`to_version` 省略=与当前正文比）

对比内容有上限（回执 6000 字符 / 接口 8000 字符），截断时保留 `truncated` 标记；
完整对比走版本对比接口，不要把整章 diff 塞进 checkpoint。

### 正文存储：唯一写入口 ChapterStore（批次 2）
`Chapter` 表没有 content 列，正文只在文件里。以前有 6 处写入（3 处是
`open(path,"w")` / `write_text()` 截断写），同一个"保存正文"在不同入口有不同后果。
现在**所有正文写入都必须经过 `app/services/chapter_store.py`**：

```
projects/<project_id>/chapters/
    chapter_0001.md                      # 旧布局：仍能读，首次写入时被复制成版本当备份
    versions/<chapter_id>/v000001.md     # 每次写入落一份，写完**永不修改**
```

- **写入顺序 = 安全边界**：先独占创建（`"x"`）新的版本文件，再在**同一个事务**里插入
  `chapter_versions` 记录并把 `Chapter.file_path`（"当前正文"的指针）指过去。
  提交失败 → 指针不变、当前正文一字不变，只留一个无害的孤立文件。
- **指针切换是比较并交换（CAS）**：`_switch_pointer()` 用
  `UPDATE ... WHERE chapter_id=? AND file_path=<读到的基准>` 落库，行数为 0 就抛
  `ConcurrentWriteConflict`。`file_path` 天然是版本令牌（每次写入都换新文件名），
  所以"基于旧基准的写入"必然失败——**不能**直接 `chapter.file_path = ...`：
  写前的 `expected_revision` 检查与落库之间有窗口，两个会话能同时通过检查，
  后提交的旧结果会静默覆盖先提交的新结果（Codex 2026-09 P1 的复现）。
  CAS 之后必须 `session.expire(chapter, [...])`，否则提交时那条不带守卫的 UPDATE
  会把并发写入的结果盖回去。回归：`tests/test_chapter_store_conflict.py`。
- **章纲也走 CAS（`ChapterStore.write_outline`）**：只做写前 `expected_outline_revision` 比对挡不住
  "检查与写入之间"的窗口（两个会话都能通过检查，后提交的旧章纲覆盖先提交的新章纲）。
  `write_outline` 在事务里按**读取时的 `chapter_outline` 值**比较并交换，行数不为 1 就抛
  `ConcurrentWriteConflict`；之后 `session.expire(chapter, ["chapter_outline"])`，避免提交时
  用旧属性发出无守卫的更新。回归：`tests/test_chapter_store_conflict.py` 的参数化用例
  （`None` / 字符串 / 字典三种形态都验，并夹一次并发修改证明这道 CAS 是承重的）。
  注意章纲列是 JSON 类型，比较用的是"读到的值"重新绑定后的序列化结果——同一份内容连续保存
  （含 AI 生成的 dict → 用户手改的字符串转换）都必须成功，不能出现假冲突。
- **已存在的版本文件永不被覆盖**：编号只从 `max(version_number)+1` 起找第一个空号，
  孤立文件只会让编号往后跳。
- **旧布局是复制不是搬走**：搬走的话，提交失败会让指针指向不存在的文件。
  旧 `chapter_NNNN.md` 原地保留为备份，代码里不要再按 `chapter_{n:04d}.md` 猜路径。
- **重排章节号 = 先把正文迁进稳定 ID 目录，再改号**：`ChapterStore.ensure_managed()`
  把旧布局正文复制成版本并切指针，于是重排**一个文件都不用改名**。
  不要退回"按新章号重命名文件"：迁移备份会挡住另一章落到那个名字（Codex 2026-09 P2 复现：
  A 已迁移保留 `chapter_0001.md`、B 仍旧布局时互换直接失败）。
  空占位章（无文件、`word_count=0`）在重排时把指针**清空**，不再留一个指向不存在文件的旧路径
  （否则那个名字上以后出现陌生文件就会被当成它的正文）。
- **删除章节只删记录，不删任何正文文件**：新布局下 `file_path` 就是一份版本文件，
  删掉它等于删掉最新版本，与"版本历史保留、删错可找回"矛盾。彻底清理留给后续批次；
  删整个项目由 `ProjectManager.delete_project` rmtree 项目目录。
- **回收站（正式恢复入口）**：因为删除只删记录，"已删"的判定就是**有版本记录但没有章节记录**。
  `GET /chapters/deleted` 列出它们，`POST /chapters/restore` 用**最新版本的内容**重建章节：
  复用原 `chapter_id`（版本链不断）、章号优先放回原来的（被占用则顺延或按传入值，占用时 400）、
  内容仍走统一写入层落地成新版本——恢复出来的章节与正常保存的完全一样，能回退能对比。
  不需要数据库迁移（没有 `deleted_at` 列，"已删"是推导出来的状态）。
- 相同内容不重复落版本；`word_count` 一律 `count_words()`（正文字符数）。
- 版本查询（`list_versions` / `get_version_content` / `rollback_chapter`）**按 chapter_id 过滤**，
  不按章号：删除章节时刻意保留版本历史（删错可找回），按章号过滤会让同号新章节读到上一章的版本。
- 回退语义：`version_number=None` = 回到**内容不同的上一版**（真正的"撤销上一次保存"；
  最新版本就是当前正文，照它回退等于白写）；没有任何历史版本时**拒绝**回退，不再清空正文。
- 读正文一律走数据库指针 `Chapter.file_path`，且**必须在会话内取出普通数据**
  （`query(Chapter.chapter_number, Chapter.file_path)`）再读文件：`get_session()` 出口
  提交后 ORM 属性全部过期，出了 `with` 再读 `row.file_path` 会抛 `DetachedInstanceError`，
  被上层 except 吞掉就是整块功能静默漏报（诊断的出场扫描踩过这个坑）。

### 读-改-写基准（编辑器旧稿不能覆盖 AI 新稿）
存储层的事务内 CAS 只管"保存请求开始之后"的竞争；**整段编辑过程**要靠版本指纹：

- **读接口返回 `revision`**：`GET .../chapters/{n}`（按章号 / 按 id / `chapter/{id}/content`）
  都带 `chapter_revision(content)`（SHA-256，`app/core/read_budget.py`）。
- **写接口接收并透传 `expected_revision`**：`UpdateChapterRequest` 必须有这个字段——
  它曾经没有，客户端传了也被 pydantic 静默丢掉，于是"编辑器旧稿覆盖 AI 新稿"照样发生
  （Codex 2026-09 P1 的接口级复现：PUT 返回 200、正文被打回旧稿）。
- **基准过期 = 409 且一个字节都不写**：`StaleRevisionError`（继承 ValueError，兼容旧调用方）
  与 `ConcurrentWriteConflict` 在路由里统一映射 409；用户未保存的内容留在客户端，由用户决定。
- **校验必须落在"落库那一刻"，而且身份和版本都要比**：流式生成（`POST chapters/generate/stream`）从校验到保存隔着
  整段生成时间（几分钟），只在流开始前比一次，窗口里别人写进来的新稿会被整章盖掉。
  所以 `upsert_chapter` 自己也收 `expected_chapter_id` / `expected_revision` / `expect_new`，在**同一个事务里、
  正文落盘之前**再比一次（`StaleRevisionError` → SSE error 事件，生成稿不落库、草稿留在页面上）：
  - `expected_chapter_id`：读取时拿到的**稳定章节 ID**。指纹是内容哈希，
    "删掉旧章 + 同章号、**同内容**重建"的一章指纹相同，只比指纹会放行并把结果写进另一个
    chapter_id（版本链、实体归属、审查全跟着错）——身份校验必须放在指纹校验**前面**；
  - `expected_revision`：读的时候拿到的指纹；对不上、或章节在期间被删掉 → 拒绝；
  - `expect_new=True`：调用方读到的是"这一章还不存在"，落库时已被创建 → 拒绝（不覆盖别人新建的正文）。
  流式路由、`save_chapter`、`generate_chapter_content`（AI 对话路径）都同时传身份与版本；
  回归 `tests/test_upsert_chapter_base.py::test_identity_change_with_same_content_is_refused`
  （去掉身份校验即 `DID NOT RAISE`，生成结果会写进重建出来的新章节）。
- 流式路由还要核对 `body.project_id` 与路径里的 `project_id`：读取/保存都用路径值，
  旧实现不核对，请求体写 A、路径写 B 时会"校验 A、写进 B"。
- 成功响应回带**新的** `revision`，客户端拿它继续保存，不必每次重新读取。
- 前端：`stores/chapter.ts` 的 `baseRevision` / `saveConflict`；`api/index.ts` 的响应拦截器
  保留 `status`（否则前端分不清 409 与普通失败）；`WritingWorkspace.vue` 的自动保存
  **不能静默吞掉 409**（原来 `catch {}`），提示一次并要求重新加载，绝不自动重试覆盖。
- 回归：`tests/test_chapter_revision_api.py`（真路由 + 真 SQLite + 真文件，
  "编辑器读旧稿 → AI 保存 → 编辑器提交" 必须 409）、`frontend/src/stores/chapter.test.ts`。
- 不带 `expected_revision` 的旧客户端仍能保存（向后兼容），只是没有过期保护。

### 延迟保存的目标绑定（切章不丢稿、不串章）
正文/章纲的自动保存是"延迟 2~3 秒执行"，**目标必须在排队时钉死**，执行时不再读
"当前项目/章节号/标题"：否则编辑 A 后立刻切到 B，只要 B 还没加载完，定时器就会把
A 的正文提交给 B（版本指纹是内容哈希、不绑定章节身份，两章基准相同也挡不住）。

- `composables/useChapterAutosave.ts` 是唯一实现：
  - `schedule({ target, content, meta })` 把 projectId + **稳定 chapter_id** + 章号 +
    标题 + 正文一起固定（`schedule` 内部还会**深拷贝** target/content，排队后调用方再改对象
    也改不了保存目的地）；目标与章号必须来自**同一个章节快照**（`stores/chapter.ts` 的
    `currentChapter`），不能 ID 取自 store、章号取自路由——加载新章期间两者不属于同一章；
`meta` 可以**引用调用方的编辑会话对象**（`ChapterOutlineView` 的 `editSession`）：
它随该会话自己的成功回执推进基准，不去读"另一个页面的当前指纹"；
  - **按目标排队**（不是一个槽位）：队列里同章的任务合并成最后一笔，**不同章各自保留**。
    退回"单个槽位"会丢稿：`flush()` 第一步要 await 正在执行的那一笔，醒来时槽位已被
    新章任务覆盖 → A 的待发送任务静默消失，而 `hasUnsaved()` 还报"没有未保存内容"，
    守卫于是放行切章（Codex 2026-09 P1 复现：`A0 执行中 → A1 待发 → B1 入队`，
    实际只保存了 `A0`、`B1`）；
  - **同队列串行 + 排空**：`flush()` 循环"等 `inFlight` → 取下一笔"，直到**真的**没有
    在执行、也没有待发送为止。返回 `ok` 的含义是"该写的都写完了"——只看一眼 `inFlight`
    就返回成功，会让另一次 flush 取走的任务无人等待；
  - **取消与在途请求**：`cancel(target)` 只丢**该目标**的待发送任务（不传 target 才清空队列）；
    `isSaving(target)` 说明该目标是否有正在执行、取消不掉的请求。所以"改回原文就取消排队"
    必须先问 `isSaving`：有在途请求时**不能**取消（否则那一笔会把 Y 写进磁盘，
    界面却是 X），要照常把恢复后的正文排队写一遍（回归：两个视图各一条"保存进行中改回原文"）；
  - 目标判定统一走 `sameAutosaveTarget(a, b)`（只比 **projectId + chapterId**，不比章号）：
    章号会被重排改变，拿章号做键会把同一章的两笔任务同时留在队列里；
  - `retryFailed()` 会优先取**队列里同目标的新草稿**来重试，绝不在新草稿之后再写回旧稿；
  - **失败保留草稿、并且拦住后续排空**：失败时任务进 `failed`，`flush()` 返回
    `{ok:false, job, error, conflict}`，而且在**用户明确处理之前不再往后写**（`flush()` 的
    循环头一看到未处理的失败就如实返回）。没有这条拦阻会这样收场：A 在飞、B 排队、
    两个 flush 同时等 A；A 失败后其中一轮接着写 B，B 成功就把 A 的失败记录顶掉，
    `failed()` 变 null、`hasUnsaved()` 变 false，守卫于是放行切章，A 的草稿失去保护
    （Codex 2026-09 P1 的运行复现）。**成功不清任何失败记录**；
    清除只由用户侧动作完成：`retryFailed()`（重新排队）、`discardFailed()`（明确放弃），
    以及**同一章再次编辑**（`schedule()` 对同一目标视为"再存一次"，取代那一笔失败记录——
    否则一次网络抖动会让自动保存从此静默失效）；
  - `onSaved(job, result)` 会拿到写入返回值：保存响应里的新基准要**同步**写回调用方的基线，
    否则"再发一个读取请求拿基准"的窗口里入队的任务还带旧基准，白挨一次 409。
- **切章/离开前必须过守卫**（`onBeforeRouteUpdate` + `onBeforeRouteLeave`）：先 flush，
  失败或还有未落盘内容就 `ElMessageBox` 让用户选"留在本页（保留草稿）"或"放弃改动并离开"，
  返回 false 拦住导航——**没有成功写入就不放行**，不能只提示还照样切。
- 视图的切章入口只有路由：`handleChapterSelect` 只 `router.push`，
  `watch(routeChapterNum)` 在守卫放行后加载章节。**不要**在 push 之前先改
  `currentChapterNum` 或直接 `loadChapter`：守卫一旦拦下就会变成
  "路由还在第 1 章、编辑器已经在第 2 章"的分裂状态。
- 后端也必须校验目标身份：`PUT /chapters/{n}` 请求体带 `chapter_id`，
  与"按章号解析出的章节"不一致就 409（章号会被重排改动，只在前端记账挡不住）。
- 版本基准与冲突标记**按 `${projectId}:${chapterId}` 记账**：A 的迟到响应只能更新 A 的基准，
  绝不能改写 B 的；需要"目标不是当前章节"的写入（生成完成回写）用 `resolveTarget()`，
  它**不劫持当前编辑状态**。
- 回归：`frontend/src/composables/useChapterAutosave.test.ts`（19 例：目标快照、debounce、串行、
  失败保留与**失败拦住排空**、重试/放弃/同章再编辑、**跨章不丢稿**、`flush` 排空）、
  `frontend/src/stores/chapter.test.ts`
  （迟到响应隔离、冲突归属、`chapter_id` 随保存发出）、`frontend/src/views/WritingWorkspace.test.ts`
  （**视图级**：保存失败时切章被拦、放弃才放行、进行中的保存未完成不放行、加载期间输入仍写原章）、
  `frontend/src/views/ChapterOutlineView.test.ts`（**视图级**：生成期间用户也在改 → 不覆盖用户的字、
  不刷新指纹；生成结果不回写；手动保存走队列；409 拦下切章）、
  `tests/test_chapter_revision_api.py`（重排后用过期 `chapter_id` 保存 → 409 且不写错对象）、
  `tests/test_upsert_chapter_base.py`（落库那一刻的基准：过期/被删/已存在都拒绝写入）。
- 挂载视图级测试必须把组件放进 `<router-view />`：直接 mount 路由组件时 vue-router
  拿不到 active route record，`onBeforeRouteUpdate/Leave` 会被**静默跳过**，测试假绿。

### 编辑会话的生命周期（同一批 P1 的其余规矩）
编辑状态（项目、章节、正文、标题、基准、撤销栈、加载请求）必须**整体切换**，
不能逐个补判断——下面每一条都是真出过事的地方：

- **弹窗只有明确"放弃"才放行**：`catch (action)` 里只有 `action === 'cancel'` 才算放弃；
  `'close'`（右上角 X / Esc）必须**留在本页**并保留草稿（旧写法把关闭也当放弃，等于悄悄丢稿）。
- **加载 key 是"项目 + 章号"**：`watch` 的 key 用 `${projectId}:${chapterNum}`，
  切换时一律先过同一个守卫。不能因为"项目变了"就跳过保存检查（同章号切项目也会换一章，
  旧写法还会继续显示旧项目、并往旧项目写）。
- **加载请求有序号**：视图与 store 各有一道 `loadSeq`/`fetchSeq`；迟到的响应不许覆盖新章
  （快速切 B、C 时 B 后返回会把 C 从编辑器里顶掉）。
- **占位章建完要读回来**：`createChapter` 之后必须 `fetchChapter` 让 `currentChapter` 指向新建的那一章，
  否则在"第 B 章"界面输入时，自动保存拿到的还是上一章的章号与 ID（后端身份校验也拦不住——
  章号与 ID 自洽，只是属于别的一章）。
- **撤销栈按章 `reset()`**：不清空的话，切到 B 后一路撤销能把 A 的正文撤进 B 再存成 B。
- **改回原文要 `cancel()` 排队任务**：输入 Y 又在防抖期内改回 X 时，直接 return 会把 Y 留在队列里，
  变成"界面 X、磁盘 Y"。
- **手动保存也走队列**：`schedule(...)` + `flush()`（与进行中的写入串行、失败保留草稿、
  基线用**本次发送的快照**），不要绕开队列直接发请求。
- **AI 续写结果必须校验目标与基准**：请求前记下 `{projectId, chapterId, prefixSnapshot}`，
  返回时不一致就**不套用**（否则 A 的续文会落进 B，或覆盖请求期间新输入的字）。
- **生成完成不再回写**：后端流式生成已经保存了生成稿，前端再 PUT 一次会先读别人的新 revision、
  再拿旧稿覆盖它。前端只刷新列表，本地未保存编辑不动。
- **写入协议覆盖所有入口**：按章号的 `PUT /chapters/{n}` 与按 ID 的 `PUT /chapters/id/{id}`
  必须同一套协议（`expected_revision`、`chapter_outline`、`chapter_id` 校验），
  且两者都要核对路径里的 `project_id`——旧实现能在 A 项目 URL 里读写 B 项目的章节。
- **章纲有独立基准 `outline_revision`**：正文指纹只看正文文件，AI 改章纲而正文没动时它不变，
  于是"编辑器旧章纲覆盖 AI 新章纲"会静默发生。读接口返回 `outline_revision`（`outline_revision()`，
  对序列化后的结构排序取哈希），写接口的 `expected_outline_revision` **只在确实要改章纲时**校验
  （否则"只改标题"会被过期章纲指纹挡住）。
  `ChapterOutlineView` 的五条规矩（缺一条就会静默丢稿或静默覆盖）：
  1. **指纹只能和内容一起换**：保存响应带的新指纹在 `onSaved` 里**同步**写进基线（不必再发读取请求）；
     生成完成后刷新指纹的前提是"编辑器内容也被换成了生成稿"。
     用户在生成期间也改过 → **保留用户的字、不覆盖编辑器、也不刷新指纹**：刷新会让排队中的
     旧草稿带着"刚学到的新指纹"提交，服务端会**接受**它，AI 刚生成的章纲就被静默盖掉
     （回归：`frontend/src/views/ChapterOutlineView.test.ts`，把这条 early-return 去掉即变红）；
  2. **生成结果不回写**：生成稿已由服务端写入，把它当"已保存"（`lastSavedContent`），不要排队再 PUT 一遍；
  3. **异步回调与加载都要核对"是哪一章"**：生成回调只比章号是不够的——
     A 项目第 1 章生成中切到 B 项目第 1 章，回调会把 A 的章纲设成 B 的编辑器内容与
     "已保存"基线，用户一编辑就存进 B（Codex 2026-09 P1）。回调必须同时比对
     **项目 ID + 稳定 chapter_id + 章号**（生成开始时整份记下来）；
     `loadChapterOutline` 要有 `loadSeq` 序号，迟到的响应直接作废
     （快速切章时旧响应后到会把当前内容顶掉），`refreshOutlineRevision` 也要钉住
     读取时的目标，回来时目标已变就不写基线；
  4. **手动保存也走队列**：`schedule(job)` + `flush()`，不要绕开正在进行的写入直接发请求；
  5. **基准随编辑会话走，且只在"内容对得上"时才采纳外部指纹**：`editSession = { target, savedContent, revision }`
     整体随加载切换，任务把会话对象放进 `meta`，`onSaved` 用**本会话自己的**回执推进 `revision`；
     `refreshOutlineRevision(session)` 只在"服务端返回的章纲 == `session.savedContent` 且身份一致"时
     才更新指纹（外部改过的版本不能给旧内容授权，迟到读取也不能让基准倒退）。
     加载响应缺 `chapter_id` / `outline_revision` 时**直接报错、不进入可编辑状态**（fail closed，
     宁可让用户重新加载，也不要拿"没有基准"的会话去保存）。
  服务端这一侧同样两条：`POST /chapters/{n}/outline/generate` 会校验 `chapter_id` 与
  `expected_outline_revision`，并且**落库写的是生成开始时解析出的 `base["chapter_id"]`**
  （章号被重建/重排也不会写错对象）；`ChapterStore.write_outline` 在事务内对 `chapter_outline`
  做 CAS，把"校验与写入之间"的窗口一起关掉。
  指纹在**提交时**取本会话基线（不是入队时钉死）：章纲指纹是内容哈希，队列里一个章只会有一笔
  待发送任务、内容永远是最新一次编辑，所以"刚写成功的那一版"一定是这笔草稿的祖先；
  入队时钉死会在"保存在飞、用户继续输入"时拿旧指纹比新基准 → 草稿保留但反复 409 卡死。
- **AI 的整章重写也要先读后写**：`save_chapter` 在目标章节**已有正文**时要求
  `expected_revision`（缺失或过期都拒绝写入，并把当前指纹回给模型），与
  `update_chapter_content` / `apply_chapter_patch` 同一套协议；流式生成同样带基准
  （见上方"校验必须落在落库那一刻"）。
- **`content` 的三态语义**：字段缺失（`None`）= 本次不动正文；`""` = 明确清空正文；
  非空 = 写入。旧写法用默认空串表示"不动"，于是清空正文假成功（接口 200、正文还在）。
- 回归：`frontend/src/views/WritingWorkspace.test.ts`（9 例，含关闭弹窗≠放弃、改回原文、
  迟到加载、撤销栈隔离）、`frontend/src/stores/chapter.test.ts`（9 例，含迟到响应隔离）、
  `tests/test_chapter_revision_api.py`（8 例，含 ID 入口协议与跨项目 404、显式清空）。

不变量与回归测试：`tests/test_chapter_store.py`（真 SQLite + 真文件 + 故障注入）、
`tests/test_chapter_save_snapshot.py`（保存/回退）——新增写正文的路径必须走本层，
否则"磁盘与数据库不一致""半截正文"这两个问题会立刻回来。

### 对话编排的护栏（harness 化）
在原有图之上补齐了"像 agent 框架一样可预期"的五件事，都有回归测试：

| 能力 | 模块 / 端点 | 要点 |
| --- | --- | --- |
| 单轮预算护栏 | `read_budget.py` + `plan_execute.py` | 工具调用次数、墙钟超限即停；超限原因进汇报，不假装跑完 |
| `@` 引用上下文 | `user_references.py` | `@第3章`/`@角色名` 是硬约束；引用了不存在的东西要明说 |
| 运行中打断 | `turn_control.py` + `POST /conversations/{id}/stop` | 节点边界生效；"停在哪一步"由服务端确定性生成 |
| 会话互斥（全部执行入口） | `turn_control.py` + `conversation_routes._require_turn` | **每个会执行/写库的入口**都要先过同一道闸：`/chat`、`/chat/stream`、`/resume`、`/resume/stream`、`/tasks/{id}/execute`。以前只有 `/chat/stream` 上锁 → 非流式 `/chat`、点"确认执行"（resume）、双击"执行任务"都能和正在跑的那一轮并发，同一批写操作各跑一遍。被占用一律 409，**正常/报错/断开都要在 `finally` 里 `end_turn`**（否则会话被锁死）。回归：`tests/test_session_mutex.py`（含"双击执行同一提案只跑一次"） |
| 计划持久化展示 | `plan_view.py` + `GET /conversations/{id}/plan` | 计划随 checkpoint 存留；入口节点 `reset_turn` 把上一轮计划留档到 `previous_plan`，并注入规划器提示 |
| 工具调用轨迹 | `react_executor.py` + `plan_view.trace_view` | 轨迹带入参 + 结果摘要，随 `step_done` 事件与计划一起下发；入参与结果都按上限裁剪 |

注意：`GET /conversations/{id}/plan` 只读 checkpoint；`tools/results.py` 的机器回执是给执行器判状态用的，
展示前必须过 `display_text()` / `human_excerpt()`，不要直接把 JSON 回执丢给用户。

### 静默失败指标
`app/core/agent_metrics.py` 记录计划执行次数、失败步骤数，以及最关键的
**silent_failures（宣称完成但确有失败步骤）**。排查"AI 说完成其实没做"时先看这个计数
（`snapshot()`），它一旦不为 0 就说明还有把失败说成成功的路径。

### 跨进程互斥与停止（单进程限制已解除）
- 轮次信号落在 `<db_path>.turns/`：`.lock`（OS 文件锁）+ `.turn.<sha256(session)>.<uuid>`（当前轮次标识）+ `.stop.<...>`（停止请求）。第二个 worker 进程也能拦并发（409）和投递停止；`/stop` 按"当前轮次标识"投递，不会误停下一轮；进程崩溃由 OS 释放锁、`begin_turn` 清理遗留标记。回归：`tests/test_cross_stop.py`、`tests/test_session_mutex.py`。
- `/tasks/{id}/execute` 单飞靠 `TaskExecutionDB`（`session_id+task_id` 唯一，`request_hash` = **提案参数 + 请求覆盖参数**合并后的摘要，`project_id` 校验）：先 claim、执行完写回执；有回执直接返回；上次结果未确认时 409 禁止重放；参数/目标变了 409。回归：`tests/test_session_mutex.py`。
- 章节重排后 RAG 索引重映射写入 `PendingChapterIndex`，`rag.remap_chapters` 只按 `metadata.chapter` 交换并跳过未变项（幂等，保留 embedding 与 chapter_id）；启动时 `recover_pending_indexes()` 续跑，同步失败保留记录并 409（不重排）。索引待同步期间 `data_agent._cleanup_rag_for_chapter` 跳过清理（此刻向量库仍是旧章号，按新章号删会删错章节）。删除章节前先写"删除前快照"版本再删记录。回归：`tests/test_batch2_reorder_sqlite.py`、`tests/test_data_agent_reprocessing.py`。
- 前端对话 SSE 解析在 `frontend/src/utils/conversationStream.ts`：非法 JSON 丢弃原正文并取消未读完的流，避免连接占用；回归 `frontend/src/utils/conversationStream.test.ts`。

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
# 全量后端测试（推荐把 TEMP/TMP 指到可写目录，见下）
python -m pytest tests -q -p no:randomly

# 测试章节分析器
python tests/manual/test_chapter_analyzer.py

# 测试流式生成
python tests/manual/test_stream_generation.py

# 测试流式 API
python tests/manual/test_stream_api.py

# 测试大纲生成 (Layer 1)
python tests/manual/test_outline_generation.py
```

环境坑：`test_ai_core.py` 的 ChromaDB 用例（`chroma_roundtrip` / `get_embedding`）在
**Python 进程写不了 `%TEMP%`** 时会报 `unable to open database file` ——那是 Chroma 的
sqlite 要往系统临时目录落文件，不是业务代码问题。跑全量前先把 TEMP/TMP 指到可写目录
（例如 `data/_tmp_probe`），跑完删掉这个目录即可。
