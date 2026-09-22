# StoryCraft 快速参考指南

## 一、快速开始

### 1. 安装依赖
```bash
pip install -r requirements.txt
```

### 2. 配置环境变量
```bash
cp .env.example .env
# 编辑 .env 文件，填入你的 DEEPSEEK_API_KEY
```

### 3. 运行示例
```bash
python examples/usage_example.py
```

### 4. 启动 API 服务
```bash
# 一键启动前后端（推荐）
python scripts/start_all.py

# 或只起后端
python -m uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

---

## 二、核心 API 使用

### 流式生成接口

**端点**: `POST /api/v1/generate/stream`

**请求示例**:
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

### 非流式生成接口

**端点**: `POST /api/v1/generate`

**响应示例**:
```json
{
  "content": "生成的小说内容...",
  "novel_id": "novel_001",
  "chapter_id": "chapter_001",
  "tokens_used": 1234
}
```

---

## 三、代码集成示例

### 基础使用

```python
from app.llm.llm_client import LLMClient

# 配置从 .env 读取：DEEPSEEK_API_KEY / DEEPSEEK_BASE_URL / DEEPSEEK_MODEL
client = LLMClient()

text = await client.generate(
    prompt="描写一场雪夜中的追逐战",
    system_prompt="你是网文作者，画面感强、节奏克制",
    temperature=0.8,
    max_tokens=2000,
)
await client.close()
```

> 章节正文建议走 `ChapterGenerator`（自动带上章纲、设定与写作简报），
> 或直接调用 HTTP 接口 `POST /api/v1/chapters/generate/stream`。

### 添加世界观设定

```python
from app.rag.engine import RAGEngine

rag = RAGEngine(chroma_path="./data/chroma", enable_hybrid_search=True, db_manager=db)

# 添加角色设定
await rag.add_lore(
    novel_id="novel_001",
    lore_id="character_001",
    content="主角林枫，16岁，天赋平平但心性坚韧...",
    metadata={"type": "character", "name": "林枫"}
)

# 添加世界观设定
await rag.add_lore(
    novel_id="novel_001",
    lore_id="world_001",
    content="青云宗是修仙界三大宗门之一...",
    metadata={"type": "world", "category": "sect"}
)
```

### 添加历史剧情

```python
await rag.add_history(
    novel_id="novel_001",
    chapter_id="chapter_001",
    paragraph_id="para_001",
    content="林枫通过了入门测试，被分配到外门第七峰...",
    metadata={"event": "入门", "importance": "high"}
)
```

### 管理短期记忆

```python
from app.core.memory import MemoryManager

memory = MemoryManager(chroma_client=chroma_client, db_manager=db_manager)

# 按预算组装上下文（大纲 + 设定 + 角色卡 + 前 N 章摘要）
context = await memory.build_context(project_id="proj_001", chapter_number=3)

# 超过阈值时压缩历史，生成滚动摘要
state = await memory.summarize_if_needed(state)

# 会话结束：把本轮要点写入长期记忆
await memory.finalize_session("proj_001", state)
```

---

## 四、配置参数说明

### 环境变量

| 变量名 | 说明 | 默认值 |
|--------|------|--------|
| `DEEPSEEK_API_KEY` | DeepSeek API Key | 必填 |
| `DEEPSEEK_BASE_URL` | API Base URL | `https://api.deepseek.com/v1` |
| `DEEPSEEK_MODEL` | 模型名称 | `deepseek-flash` |
| `CHROMA_PATH` | ChromaDB 数据路径 | `./data/chroma` |
| `DEFAULT_MAX_TOKENS` | 默认最大 Token 数 | `2000` |
| `DEFAULT_TEMPERATURE` | 默认温度参数 | `0.7` |
| `RAG_TOP_K` | RAG 检索数量 | `3` |

### GenerateRequest 参数

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `novel_id` | str | ✅ | 小说 ID |
| `chapter_id` | str | ✅ | 章节 ID |
| `user_instruction` | str | ✅ | 用户指令 |
| `current_context` | str | ❌ | 当前上下文 |
| `max_tokens` | int | ❌ | 最大 Token 数（默认 2000）|
| `temperature` | float | ❌ | 温度参数（默认 0.7）|

---

## 五、常见问题

### Q1: 如何切换到其他 LLM？

修改环境变量：
```env
# 使用 OpenAI
DEEPSEEK_BASE_URL=https://api.openai.com/v1
DEEPSEEK_MODEL=gpt-4

# 使用本地模型（Ollama）
DEEPSEEK_BASE_URL=http://localhost:11434/v1
DEEPSEEK_MODEL=llama2
```

### Q2: 如何自定义系统提示词？

```python
orchestrator.prompt_manager.update_system_prompt(
    "你是一位专业的网络小说作家..."
)
```

### Q3: 如何注册自定义工具？

```python
from langchain_core.tools import tool

from app.tools.registry import register_tool


@tool
async def my_custom_tool(param: str) -> str:
    """我的自定义工具：处理 param。"""
    return f"处理结果: {param}"


# level 1=查询（免审批）/ 2=执行与管理（需审批）/ 3=高危（双重确认）
register_tool(name="my_tool", tool=my_custom_tool, level=2)
```

### Q4: 如何调整 RAG 检索数量？

```python
rag_context = await orchestrator.rag_engine.retrieve_knowledge(
    query="查询内容",
    novel_id="novel_001",
    top_k=5  # 返回 5 个最相关的结果
)
```

### Q5: 如何处理生成失败？

系统已内置重试机制（最多 3 次），如果仍然失败会抛出异常：

```python
try:
    async for chunk in orchestrator.generate_novel_content(request):
        print(chunk, end="")
except Exception as e:
    print(f"生成失败: {e}")
```

---

## 六、性能优化建议

### 1. 使用连接池
HTTP 连接（httpx）与 SQLite / ChromaDB 客户端会自动复用，无需额外配置。

### 2. 调整 RAG 检索数量
根据实际需求调整 `top_k` 参数，减少不必要的检索。

### 3. 控制生成长度
合理设置 `max_tokens`，避免生成过长内容。

### 4. 使用流式输出
流式输出可以减少首字延迟，提升用户体验。

---

## 七、调试技巧

### 查看日志

系统使用 `loguru` 记录日志，默认输出到控制台：

```python
from loguru import logger

# 设置日志级别
logger.remove()
logger.add(sys.stderr, level="DEBUG")
```

### 测试 RAG 检索

```python
# 检索并打印结果
rag_context = await orchestrator.rag_engine.retrieve_knowledge(
    query="测试查询",
    novel_id="novel_001"
)
print(rag_context.to_text())
```

### 查看 Prompt

```python
messages = orchestrator.prompt_manager.build_final_prompt(
    instruction="测试指令",
    rag_context=rag_context,
    short_memory=memory
)
print(messages)
```

---

## 八、生产部署

### 使用 Gunicorn

```bash
gunicorn main:app \
  -w 4 \
  -k uvicorn.workers.UvicornWorker \
  --bind 0.0.0.0:8000 \
  --timeout 120
```

### 使用 Supervisor

```ini
[program:storycraft]
command=/path/to/venv/bin/gunicorn main:app -w 4 -k uvicorn.workers.UvicornWorker
directory=/path/to/StoryCraft
autostart=true
autorestart=true
```

### 使用 Nginx 反向代理

```nginx
server {
    listen 80;
    server_name your-domain.com;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
    }
}
```

---

## 九、相关资源

- **项目文档**: [README.md](../README.md)
- **架构设计**: [ARCHITECTURE.md](ARCHITECTURE.md)
- **使用示例**: [examples/usage_example.py](../examples/usage_example.py)
- **单元测试**: [tests/test_ai_core.py](../tests/test_ai_core.py)
