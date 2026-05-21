# 前端 SSE 对接文档

## API 端点

```
POST http://localhost:8000/api/v1/chapters/generate/stream
Content-Type: application/json
Accept: text/event-stream
```

## 请求格式

```json
{
  "project_id": "proj_123",
  "chapter_number": 1,
  "genre": "玄幻",
  "user_instruction": "第一章要有爽点",
  "current_context": "这是一个废材逆袭的故事..."
}
```

## 响应格式（SSE）

### 1. 写作简报（brief）

```
data: {"type": "brief", "data": {...}}
```

**data 字段**：
```json
{
  "core_mission": {
    "goal": "推进主线剧情",
    "obstacle": "遇到困难",
    "cost": "付出代价"
  },
  "characters": [...],
  "pacing_control": {...}
}
```

### 2. 章节内容（content）

```
data: {"type": "content", "data": "第一章 废材少年\n\n天元城..."}
```

**说明**：
- 流式返回，每次返回一小段文本
- 前端需要累积所有 content 块

### 3. 生成中（generating）

```
data: {"type": "generating", "data": "正在分析章节..."}
```

### 4. 完成（done）

```
data: {"type": "done", "data": {"word_count": 3500}}
```

### 5. 错误（error）

```
data: {"type": "error", "message": "生成失败", "error_type": "ValueError"}
```

## 前端示例代码

### JavaScript (Web)

```javascript
async function generateChapter(projectId, chapterNumber) {
  const response = await fetch('http://localhost:8000/api/v1/chapters/generate/stream', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'Accept': 'text/event-stream'
    },
    body: JSON.stringify({
      project_id: projectId,
      chapter_number: chapterNumber,
      genre: '玄幻'
    })
  });

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;

    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split('\n');
    buffer = lines.pop(); // 保留不完整的行

    for (const line of lines) {
      if (line.startsWith('data: ')) {
        const data = JSON.parse(line.slice(6));

        switch (data.type) {
          case 'brief':
            console.log('收到写作简报:', data.data);
            break;

          case 'content':
            // 实时显示内容
            document.getElementById('content').textContent += data.data;
            break;

          case 'done':
            console.log('生成完成，字数:', data.data.word_count);
            break;

          case 'error':
            console.error('生成失败:', data.message);
            break;
        }
      }
    }
  }
}
```

### ArkTS (HarmonyOS)

```typescript
import http from '@ohos.net.http';

async function generateChapter(projectId: string, chapterNumber: number) {
  const httpRequest = http.createHttp();

  httpRequest.on('dataReceive', (data) => {
    const text = new TextDecoder().decode(data);
    const lines = text.split('\n');

    for (const line of lines) {
      if (line.startsWith('data: ')) {
        const eventData = JSON.parse(line.slice(6));

        switch (eventData.type) {
          case 'brief':
            console.log('收到写作简报');
            break;

          case 'content':
            // 实时显示内容
            this.chapterContent += eventData.data;
            break;

          case 'done':
            console.log('生成完成');
            break;

          case 'error':
            console.error('生成失败:', eventData.message);
            break;
        }
      }
    }
  });

  await httpRequest.request(
    'http://localhost:8000/api/v1/chapters/generate/stream',
    {
      method: http.RequestMethod.POST,
      header: {
        'Content-Type': 'application/json',
        'Accept': 'text/event-stream'
      },
      extraData: JSON.stringify({
        project_id: projectId,
        chapter_number: chapterNumber,
        genre: '玄幻'
      })
    }
  );
}
```

### Vue 3 示例

```vue
<template>
  <div class="chapter-generator">
    <el-button @click="generate" :loading="generating">生成章节</el-button>

    <div v-if="brief" class="brief">
      <h3>写作简报</h3>
      <p>目标：{{ brief.core_mission.goal }}</p>
    </div>

    <div class="content">
      <pre>{{ content }}</pre>
    </div>

    <div v-if="done" class="stats">
      <p>生成完成！字数：{{ wordCount }}</p>
    </div>
  </div>
</template>

<script setup>
import { ref } from 'vue';

const generating = ref(false);
const brief = ref(null);
const content = ref('');
const done = ref(false);
const wordCount = ref(0);

async function generate() {
  generating.value = true;
  content.value = '';
  done.value = false;

  try {
    const response = await fetch('http://localhost:8000/api/v1/chapters/generate/stream', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'Accept': 'text/event-stream'
      },
      body: JSON.stringify({
        project_id: 'proj_123',
        chapter_number: 1,
        genre: '玄幻'
      })
    });

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';

    while (true) {
      const { done: streamDone, value } = await reader.read();
      if (streamDone) break;

      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split('\n');
      buffer = lines.pop();

      for (const line of lines) {
        if (line.startsWith('data: ')) {
          const data = JSON.parse(line.slice(6));

          switch (data.type) {
            case 'brief':
              brief.value = data.data;
              break;

            case 'content':
              content.value += data.data;
              break;

            case 'done':
              done.value = true;
              wordCount.value = data.data.word_count;
              break;

            case 'error':
              ElMessage.error(data.message);
              break;
          }
        }
      }
    }
  } catch (error) {
    ElMessage.error('生成失败：' + error.message);
  } finally {
    generating.value = false;
  }
}
</script>
```

## 注意事项

1. **Content-Type**: 必须设置为 `application/json`
2. **Accept**: 必须设置为 `text/event-stream`
3. **超时设置**: 建议设置 120 秒以上的超时时间
4. **错误处理**: 必须处理 `error` 类型的事件
5. **缓冲处理**: SSE 数据可能分多次到达，需要正确处理缓冲区

## 测试工具

### cURL

```bash
curl -X POST http://localhost:8000/api/v1/chapters/generate/stream \
  -H "Content-Type: application/json" \
  -H "Accept: text/event-stream" \
  -d '{
    "project_id": "test_001",
    "chapter_number": 1,
    "genre": "玄幻"
  }'
```

### Python

```python
import httpx
import json

async with httpx.AsyncClient() as client:
    async with client.stream(
        "POST",
        "http://localhost:8000/api/v1/chapters/generate/stream",
        json={
            "project_id": "test_001",
            "chapter_number": 1,
            "genre": "玄幻"
        },
        headers={"Accept": "text/event-stream"}
    ) as response:
        async for line in response.aiter_lines():
            if line.startswith("data: "):
                data = json.loads(line[6:])
                print(data)
```

## 性能指标

- **首字时间**: < 2 秒（写作简报生成）
- **流式延迟**: < 100ms（每个内容块）
- **总生成时间**: 10-30 秒（3000-5000 字）
- **后台分析**: 异步执行，不阻塞响应
