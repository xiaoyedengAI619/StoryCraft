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
│                    AI Orchestrator                           │
│              (核心编排器 - 主控制流程)                        │
└──────┬──────────────┬──────────────┬──────────────┬─────────┘
       │              │              │              │
       ▼              ▼              ▼              ▼
┌──────────┐  ┌──────────┐  ┌──────────┐  ┌──────────┐
│  Memory  │  │   RAG    │  │  Prompt  │  │  Tools   │
│ Manager  │  │  Engine  │  │ Manager  │  │ Registry │
└────┬─────┘  └────┬─────┘  └──────────┘  └──────────┘
     │             │
     ▼             ▼
┌─────────┐  ┌──────────┐
│  Redis  │  │ ChromaDB │
└─────────┘  └──────────┘
                   │
                   ▼
            ┌──────────────┐
            │ DeepSeek API │
            │  (Embedding) │
            └──────────────┘
```

## 2. 核心模块详解

### 2.1 AIOrchestrator (核心编排器)

**职责**：
- 协调整个 AI 生成流程
- 管理各个子模块的调用顺序
- 处理异常和重试逻辑
- 提供流式和非流式两种生成模式

**关键方法**：
- `generate_novel_content()`: 流式生成
- `generate_novel_content_non_stream()`: 非流式生成
- `_call_llm_with_retry()`: 带重试的 LLM 调用

**工作流程**：
```
1. 接收 GenerateRequest
2. 从 MemoryManager 获取短期记忆
3. 从 RAGEngine 检索相关知识
4. 通过 PromptManager 组装最终 Prompt
5. 调用 DeepSeek API 生成内容
6. 将结果保存到 MemoryManager
7. 返回生成内容
```

### 2.2 MemoryManager (短期记忆管理)

**职责**：
- 管理最近 N 轮的对话历史
- 使用 Redis 作为存储后端
- 自动过期和清理机制

**数据结构**：
```
Redis Key: storycraft:memory:{novel_id}:{chapter_id}
Redis Type: List
Data Format: JSON 字符串
Example: {"role": "user", "content": "描写战斗场景"}
```

**关键方法**：
- `get_recent_context()`: 获取最近的对话
- `add_message()`: 添加新消息
- `clear_context()`: 清除记忆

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

- 使用 `tenacity` 库实现自动重试
- RAG/Memory 失败不阻断流程，返回空数据继续
- 完整的异常日志记录

## 6. 扩展性设计

- 支持任何 OpenAI 兼容的 API
- 可轻松切换向量数据库
- 支持自定义 Prompt 模板和工具

## 7. 部署建议

开发环境：
```bash
pip install -r requirements.txt
docker run -d -p 6379:6379 redis:latest
python app/api/routes.py
```

生产环境：
```bash
gunicorn app.api.routes:app -w 4 -k uvicorn.workers.UvicornWorker
```
