# StoryCraft 架构设计文档

## 1. 系统架构概览

```
┌─────────────────────────────────────────────────────────────┐
│                        FastAPI Layer                         │
│                    (API Routes & Endpoints)                  │
└────────────────────────┬────────────────────────────────────┘
                         │
                         ▼
┌─────────────────────────────────────────────────────────────┐
│          Orchestration Layer (LangGraph Plan-and-Execute)     │
│        (intent -> plan -> validate -> approve -> execute)     │
└──────┬──────────────┬──────────────┬──────────────┬─────────┘
       │              │              │              │
       ▼              ▼              ▼              ▼
┌──────────┐  ┌──────────┐  ┌──────────┐  ┌──────────┐
│  Memory  │  │   RAG    │  │  Prompt  │  │  Tools   │
│ Manager  │  │  Engine  │  │ Manager  │  │ Registry │
└────┬─────┘  └────┬─────┘  └──────────┘  └──────────┘
     │             │
     ▼             ▼
┌──────────┐  ┌──────────┐
│  SQLite  │  │ ChromaDB │
└──────────┘  └──────────┘
                   │
                   ▼
            ┌──────────────┐
            │ DeepSeek API │
            │  (Embedding) │
            └──────────────┘
```

## 2. 核心模块详解

### 2.1 编排层（Conversation Agent + LangGraph Plan-and-Execute）

**职责**：
- 对话 Agent 做意图识别与中央调度（`app/agents/conversation.py`）
- Plan-and-Execute 图负责计划、校验、人工审批、执行与汇总（`app/core/plan_execute.py`）
- ReAct 执行器按 Level 1/2/3 分级调用 34 个工具（`app/core/react_executor.py`）

**关键节点**：
- `classify_intent()`: 判断是闲聊/问答，还是需要执行操作
- `make_plan_node()` / `validate_plan_node()`: 生成计划并按工具注册表校验
- 人工审批: Level 2+ 的写操作步骤先等用户确认
- `execute_step_node()`: 调工具；未拿到成功回执即判为失败，不谎报完成
- `chat_reply_node()` / `aggregate_response_node()`: 汇总回复，并暴露计划降级信息

**编排护栏**（与图并列的能力，均有回归测试）：
- 预算：`app/core/read_budget.py` 是读取/输出/轮次上限的唯一来源；超限停在节点边界并如实汇报
- 引用：`app/core/user_references.py` 把 `@第3章`、`@角色名` 解析成硬约束并校验存在性
- 打断：`app/core/turn_control.py` 的停止标记在节点边界生效（`POST /conversations/{id}/stop`）
- 计划留档：入口节点 `reset_turn` 把上一轮计划存入 `previous_plan`，`app/core/plan_view.py`
  把它变成跨轮可见的步骤清单（`GET /conversations/{id}/plan`）并回灌给规划器
- 轨迹：ReAct 执行器返回的 `tool_trace` 带入参与结果摘要，随 `step_done` 事件下发，前端可展开
- 审查闸门：`app/core/conflict_resolver.py` 的 `review_gate` 读审查回执的结构化 `data`
  决定 keep / rewrite / stop（OOC 明显是短板时硬阻断自动重写），替代原先从展示文字正则抠分数
- 目标消歧：用户消息里没有"第N章"时，`validate_plan_node` 的检查 7 会把写章节的计划换成一步反问
  （"当前查看的章节"只是线索，不是授权）
- 改动审阅：写入类工具回执带 `data.diff`（`app/core/text_diff.py`），随轨迹下发到前端对比卡片；
  `GET /projects/{id}/chapters/{n}/versions[/diff]` 提供任意两版对比

**工作流程**：
```
1. 接收用户消息（可选带项目上下文）
2. 意图分类：问答直接回复；需要操作则进入计划流程
3. 生成计划 → 校验（工具存在性、权限等级、Level 3 是否在最后）
4. Level 2+ 步骤等待用户确认
5. ReAct 执行工具（查询 → 生成 → 保存），失败不谎报完成
6. 汇总回复并写入会话记忆
```

### 2.2 MemoryManager (三层记忆管理)

**职责**：
- 短期：当前会话消息与滚动摘要（超阈值自动压缩）
- 长期：跨会话的语义记忆（ChromaDB 向量检索）
- 结构化：大纲 / 设定 / 角色 / 章节等真源数据（SQLite）

**存储**：
```
ChromaDB : 语义记忆片段（store_semantic / search_semantic）
SQLite   : 项目、大纲、实体、章节等结构化真源
摘要缓冲 : SessionSummaryBuffer（超过阈值时把旧消息压成摘要）
```

**关键方法**：
- `build_context(project_id, chapter_number)`: 按预算组装上下文（大纲 + 设定 + 角色卡 + 前 N 章摘要）
- `summarize_if_needed()`: 按需压缩历史
- `restore_from_checkpoint()` / `finalize_session()`: 会话恢复与落盘

### 2.3 RAGEngine (检索增强生成引擎)

**职责**：
- 管理世界观设定 (Lore) 和历史剧情 (History)
- 将文本转换为向量并存储到 ChromaDB
- 根据查询检索最相关的内容

**数据组织**：
```
ChromaDB Collections:
- lore_{novel_id}: 存储世界观和角色设定
- history_{novel_id}: 存储历史剧情片段
```

**关键方法**：
- `add_lore()`: 添加世界观设定
- `add_history()`: 添加历史剧情
- `retrieve_knowledge()`: 检索相关知识
- `_get_embedding()`: 获取文本向量

## 3. 数据流图

### 3.1 生成流程

```
User Request → GenerateRequest → MemoryManager + RAGEngine
    → PromptManager → DeepSeek API → StreamingResponse → User
```

### 3.2 知识管理流程

```
添加设定/剧情 → 文本内容 → Embedding API + Metadata
    → ChromaDB → 检索时使用
```

## 4. 配置管理

所有配置通过 `.env` 文件管理，使用 `pydantic-settings` 自动加载和验证。

## 5. 错误处理策略

- HTTP 层统一 `raise_for_status()`，由调用方按 401/402/422 等分类处理
- 计划级重试：`validate_plan_node` 最多重试 `MAX_PLAN_RETRIES` 次，超限则降级为可执行的最小计划
- 工具执行：ReAct 记录每个工具的成功/失败回执，未拿到成功回执的步骤不报告完成
- RAG / 记忆检索失败不阻断主流程，返回空结果继续
- 异常统一写入 loguru 日志；"宣称完成但确有失败步骤"的静默失败计数见 `app/core/agent_metrics.py`

## 6. 扩展性设计

- 支持任何 OpenAI 兼容的 API
- 可轻松切换向量数据库
- 支持自定义 Prompt 模板和工具

## 7. 部署建议

开发环境：
```bash
pip install -r requirements.txt
python -m uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

生产环境：
```bash
gunicorn main:app -w 4 -k uvicorn.workers.UvicornWorker
```
