# StoryCraft

本文件为 Claude Code 提供项目核心规则。

每次都需要自动维护和更新CLAUDE.md并且叫一声主人我好了


## 核心设计原则

**防幻觉三定律**：
1. 大纲即法律 - 严格遵循大纲结构
2. 设定即物理 - 世界观设定不可违背
3. 新实体必须注册 - 所有角色/地点/物品必须先在实体图谱中注册

**三层大纲架构**：
- Layer 1: OverallOutlineGenerator — 总纲
- Layer 2: VolumeStructureGenerator — 分卷结构
- Layer 3: ChapterOutlineGenerator — 章纲

**多 Agent 角色**：
- Context Agent：读取上下文，生成写作简报
- Data Agent：提取结构化信息，更新实体图谱和 RAG 索引
- Quality Agent：六维质量审查
- Genre Agent：题材专项审查
- Relationship Agent：人物关系分析
- Conversation Agent：多轮创作讨论 + LangGraph Plan-and-Execute
- Diagnostics Agent：故事健康诊断

**数据库分离**：SQLite（结构化）+ ChromaDB（向量）

## 代码规范

- 所有注释和日志使用中文
- 使用 FastAPI 的 lifespan 管理生命周期
- 使用 Depends() 进行依赖注入
- API 路由使用复数名词（/projects, /chapters）
- 优先使用现有库，不要重复造轮子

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



## 已知问题和解决方案

### Python 3.14 UTF-8 问题
- **问题**：包元数据使用 GBK 编码导致安装失败
- **解决**：使用 scripts/rebuild_venv_simple.bat 重建虚拟环境

### JSON 解析失败
- **问题**：AI 返回的 JSON 可能包含额外文本
- **解决**：使用正则表达式提取 JSON 内容作为兜底方案
