# 头脑风暴文档

## 1. Prompt 文件夹集成 ✅ 已完成

**问题**：`prompt/` 目录 112 个精心设计的 markdown 提示词文件，代码完全不使用，硬编码了简化版。

**已完成**：
- 新建 `app/ai_core/prompt_loader.py` —— 加载 `.md` 文件，剥离 agent 操作指令，保留领域知识
- 重构 `SixDimensionalChecker` —— 6 个 checker 从 `prompt/agents/*-checker.md` 加载 200-300 行详细检测知识
- 修复 Pacing KeyError（缺失 quest_ratio 等字段）
- 统一 checker 输出格式为 `checker-output-schema.md`
- 修复 `context_agent.py` hardcoded 0 的 bug

---

## 2. 题材选择性加载 ✅ 已完成

**问题**：写什么小说都加载同样的 checker 提示词，没有题材差异。

**已完成**：
- `_load_genre_guidance()` 根据项目题材动态加载
- 已知题材 → 加载 `templates/genres/{题材}.md` + `genres/{目录}/` 专项文件
- 未知题材 → 跳过，优雅降级
- 37 个题材模板 + 6 个题材目录，懒加载 + 缓存

---

## 3. RAG 提示词检索 ✅ 已完成

**已完成**：
- 新建 `app/ai_core/prompt_indexer.py` —— 索引 prompt/ 下 112 个 .md 文件到 ChromaDB（1415 个文档片段）
- 新建 `app/ai_core/prompt_retriever.py` —— 语义检索 prompt 片段，7 个维度全部覆盖
- 替代手写 `GENRE_DIR_MAP` 映射，未知题材自动覆盖

---

## 4. 多 Agent 架构 ✅ 已完成

**已完成**：
- 新建 `app/services/agents/quality_agent.py` —— 合并 6 维检查为 1 次 LLM 调用
- 新建 `app/services/agents/genre_agent.py` —— 题材专项审查
- `ChapterReviewService` 从 ~430 行简化到 ~180 行，编排两个 Agent 并行执行
- `SixDimensionalChecker` 已废弃
- `main.py` 依赖注入已更新

**成本：6 次 LLM → 2 次 LLM / 章（并行，延迟降 60%+）**

---
## 5. GraphRAG 讨论

**结论**：当前阶段不需要 GraphRAG。

**原因**：
- DataAgent 已经做了结构化实体/关系提取
- 关系数据已存 SQLite，不需要 LLM 再提取一遍
- GraphRAG 的社区检测+层级摘要适合对大量非结构化文本做 QA，不是我们的场景

---

## 6. 人物关系图升级 ✅ 已完成

**已完成**：
- `relationships` 表新增 4 个字段：`mutual_emotion`、`interaction_summary`、`evolution_stage`、`last_interaction_chapter`
- 新建 `app/services/agents/relationship_agent.py` —— 单次 LLM 分析全角色互动
- `entity_manager.py` 新增 `find_relationship()`、`update_relationship_fields()`、`get_all_relationships_graph()`
- `ChapterGenerator` 管道新增 Step 5：RelationshipAgent
- 新增 API：`GET /api/v1/entities/projects/{id}/relationships/graph`
- 前端：D3 力导向关系图 + 人物管理页视图切换

---

## 6. 人物关系图升级（历史）

**旧状态（已修复）**：`relationships` 表只有 `type`（friend/enemy）+ `strength`（0-1），缺少互动细节。

**目标**：
```
萧炎 → 药老 : "亦师亦友"
  ├─ 互动摘要：第45章一起探索秘境，第50章药老赠丹指导修炼
  ├─ 相互情绪：萧炎→药老 = "感激/敬重(0.9)"，药老→萧炎 = "欣赏/保护欲(0.85)"
  ├─ 关系阶段：初识 → 师徒 → 亦师亦友
  └─ 上次互动：第50章
```

**需求**：
1. 升级 `Relationship` 数据模型（新增 mutual_emotion, interaction_summary, evolution_stage 等字段）
2. 新建 `RelationshipAgent`（每章后自动分析互动、更新关系）
3. 接入审查系统（OOC/连续性检查引用关系数据）
4. 前端关系图可视化

---

## 7. 自我更新数据闭环 🔜

**核心思想**：每写一章，系统自动消化新内容、更新所有数据，为下一章提供更准确的上下文。

```
章节生成流水线：
ContextAgent → ChapterGenerator → ChapterReviewService
                                    ↓
                              RelationshipAgent (新增)
                              - 分析角色互动
                              - 更新关系/情绪/阶段
                                    ↓
                              DataAgent
                              - 提取新实体/状态变化
                              - 更新 RAG 索引
                                    ↓
                              下一章可获得完整的更新后上下文
```

---

## 8. 双顶层 Agent 架构 🔜

**核心思想**：将系统分为两个顶层 Agent——「对话 Agent」和「写作 Agent」，分离"策划讨论"和"执行写作"的职责。

### 架构概览

```
用户
 │
 ├── 快捷模式 ──→ 写作 Agent (WritingAgent)
 │                  │  可以直接调用，像现在的 API 一样
 │                  │
 │                  ├── ContextAgent（写作简报）
 │                  ├── ChapterGenerator（生成正文）
 │                  ├── OutlineGenerator（大纲生成）
 │                  ├── QualityAgent（六维审查）★ 待合并
 │                  ├── GenreAgent（题材专项）★ 待新增
 │                  ├── RelationshipAgent（关系追踪）★ 待新增
 │                  └── DataAgent（实体提取）
 │
 └── 顾问模式 ──→ 对话 Agent (ConversationAgent)
                    │  小说版 Claude，多轮对话
                    │
                    ├── 能力：
                    │   ├── 与用户多轮讨论创作思路
                    │   ├── 提供灵感、梳理故事脉络
                    │   ├── 理解模糊意图 → 翻译为精确指令
                    │   ├── 主动预警（"这样写可能导致角色 OOC"）
                    │   └── 指挥写作 Agent 执行任务
                    │
                    ├── 权限边界：
                    │   ├── 可自主：查询、分析、建议
                    │   ├── 需确认：修改大纲、重写内容、改设定
                    │   └── 不可为：删除用户已确认的内容
                    │
                    └── 维护的上下文：
                        ├── 小说设定、大纲、已写章节
                        ├── 角色关系图（实时更新）
                        ├── 用户偏好和写作风格
                        └── 当前会话历史
```

### 对话 Agent 的价值：意图翻译

```
用户模糊表达：
  "我想让主角在这章被打脸但又不丢面子"

对话 Agent 翻译为精确指令：
  ① 爽点模式：身份掉马（长期伪装 → 关键时刻揭露 → 周围震惊）
  ② 人设约束：隐忍型主角，情绪爆发要有铺垫，不能突然冲动
  ③ 节奏建议：本章适合 Quest 主导 + Fire 底色
  ④ 章末钩子：选择钩（两难抉择）或悬念钩（暴露后果）

  → 组装为 ContextAgent 可执行的简报参数
  → 指挥写作 Agent 生成
```

### 与现有系统的关系

- 写作 Agent **保持现有 API 不变**
- 对话 Agent 通过同一套 API 调用写作 Agent
- 用户可以直接用写作 Agent（现有前端），也可以走对话 Agent（新前端 / 聊天界面）
- 两条路径共享同一套底层能力

### 关键设计问题

- [ ] 对话 Agent 的上下文窗口管理（长对话 + 大量小说数据怎么塞？）
- [ ] 对话 Agent 如何展示"指挥过程"给用户（透明化子 Agent 调用）？
- [ ] 前端：聊天界面 vs 现有控制台，是合一还是分开？

---

## 9. LLM Wiki 架构分析

> 分析日期：2026-05-15
> 来源：llm_wiki-main（Tauri + React + TypeScript 桌面应用）

### 核心架构

```
原始文档 → 两阶段摄入 → Wiki (markdown文件) → 知识图谱 → 查询 + Lint
              │                    │                  │
          SHA256 缓存           schema.md          Louvain 社区检测
          analyze→generate       index.md+log.md    4 信号相关性模型
```

### 对 StoryCraft 有启发的设计

#### 9.1 两阶段摄入 + SHA256 缓存 ✅ 可借鉴

LLM Wiki 的摄入流程：
1. **Stage 1 (analyze)**：LLM 读源文件 → 提取关键信息 → 输出结构化摘要
2. **Stage 2 (generate)**：LLM 根据摘要 → 生成/更新 wiki 页面（一次可输出 10-15 个文件）
3. **SHA256 缓存**：源文件内容哈希 → 跳过未修改的文件，避免重复处理

**对 StoryCraft 的启示**：
- 我们的 ContextAgent（分析）→ ChapterGenerator（生成）已经是两阶段，但缺少缓存层
- 可以在 DataAgent 处理环节加 SHA256 缓存，避免重复提取实体
- 长篇连载中，前 N 章不变则 DataAgent 跳过，大幅降低 LLM 成本

#### 9.2 4 信号相关性模型 ✅ 直接可用

```typescript
// LLM Wiki 的 relevance 计算
directLink      = 3.0   // A ↔ B 直接有 wikilink
sourceOverlap   = 4.0   // 共享同一源文档
adamicAdar      = 1.5   // 共同邻居 / log(degree)
typeAffinity    = 1.0   // 节点类型亲和度矩阵
```

**对 StoryCraft 的启示**：
- 当前我们的关系图只有 `type` + `strength`（0-1），太简陋
- 可以引入**多信号相关性**：
  - **直接互动**（同章出现，对话/行动交集）→ 权重 3.0
  - **共享事件**（参与同一事件/场景）→ 权重 4.0
  - **共同关联人物**（通过第三者的间接关系，Adamic-Adar）→ 权重 1.5
  - **角色类型亲和**（主角-导师、反派-主角 等类型偏置）→ 权重 1.0
- 直接替换 `RelationshipAgent` 中的简单强度计算

#### 9.3 Louvain 社区检测 ✅ 可用于子剧情发现

```typescript
// 检测结果
communities: [
  { id: 0, nodeCount: 12, cohesion: 0.45, topNodes: ["主角团", "宗门长老"] },
  { id: 1, nodeCount: 5,  cohesion: 0.85, topNodes: ["反派势力", "神秘组织"] },
]
```

**对 StoryCraft 的启示**：
- 人物关系图的**社区 = 子剧情线**
- 高内聚社区 → 独立的子剧情（如"宗门线"、"感情线"）
- 低内聚社区 → 发展不充分的剧情线，需要加强
- 跨社区桥接节点 → 连接多条剧情线的关键人物

#### 9.4 Graph Insights（意外连接 + 知识缺口） ✅ 故事诊断

LLM Wiki 实现了三类检测：

| 检测类型 | Wiki 含义 | StoryCraft 映射 |
|----------|-----------|-----------------|
| **Surprising Connection** | 跨社区/跨类型的意外边 | 两个不该有交集却产生了联系的角色（剧情漏洞或巧妙设计） |
| **Isolated Node** | 入度 ≤ 1 的孤立页面 | 只出现一次就消失的角色（人物 fade-out） |
| **Sparse Community** | 内聚度 < 0.15 的话题群 | 发展不充分的子剧情 |
| **Bridge Node** | 连接 ≥ 3 个社区的关键节点 | 贯穿多条剧情线的枢纽角色 |
| **Broken Link** | wikilink 指向不存在的页面 | 提到但未创建的人物/地点/物品 |

**对 StoryCraft 的启示**：
- 可新建 `StoryDiagnosticsAgent`，每 N 章运行一次
- 自动检测：
  - 🔴 人物消失风险（连续 N 章未出现）
  - 🟡 伏笔未回收（Promise Strand 悬空）
  - 🟢 关键枢纽角色（需要加强塑造）
  - 🔵 子剧情发展不均（某些线过于薄弱）

#### 9.5 上下文预算管理 ✅ Phase 4 直接复用

```typescript
// LLM Wiki 的预算分配
maxCtx (100%)
├── indexBudget   5%   // 知识库索引（所有页面标题）
├── pageBudget   50%   // 检索到的 wiki 页面内容
├── history+sys  ~30%   // 对话历史 + system prompt
└── responseRes  15%   // 为 LLM 回复预留
```



**对 StoryCraft 的启示**：
- Phase 4 对话 Agent 必然面临上下文窗口管理问题
- 长篇连载：大纲 + 角色表 + 实体图谱 + 对话历史 = 轻易超过 128K
- 可以这样分配：
  - **5%**：小说索引摘要（角色名+章节标题+关键事件）
  - **50%**：相关上下文（最近 N 章 + 相关实体 + 题材设定）
  - **30%**：对话历史 + system prompt
  - **15%**：LLM 回复预留
- `maxPageSize`（单页上限）概念 → 单章内容不会超出上限，超出则截断+标注

#### 9.6 Lint 系统 ✅ 故事健康检查

LLM Wiki 有两层 lint：
1. **Structural lint**（规则引擎）：孤立页、断链、无出链页
2. **Semantic lint**（LLM 驱动）：矛盾、过时声明、缺失概念

**对 StoryCraft 的启示**：
- 结构性检查（不需要 LLM）：人物出现次数、章节字数异常、大纲覆盖率
- 语义检查（需要 LLM）：OOC 检测、连续性断裂、伏笔遗漏
- 这其实和我们 Phase 1 的 QualityAgent 检查维度一致，但 LLM Wiki 的"发现问题 → 建议修复"流程更成熟

#### 9.7 Schema + Purpose 驱动 ✅ 已有雏形

LLM Wiki 用 `schema.md` 定义 wiki 结构，`purpose.md` 定义项目目标。LLM 每次操作前读取这两个文件。

**对 StoryCraft 的启示**：
- 我们的 `prompt/` 112 个文件已经是个庞大的 schema 系统
- 但缺少一个**顶层项目定义文件**（类似 CLAUDE.md 之于 Claude Code）
- 可以新增 `project.toml` 或 `storycraft.md`，包含：
  - 小说类型、目标读者、总字数
  - 风格指南（叙事视角、时态、描写密度）
  - 角色清单（不可违背的人设约束）
  - 世界设定（物理法则、魔法体系）

#### 9.8 不适合借鉴的部分

| 设计 | 原因 |
|------|------|
| 纯文件系统（markdown wiki） | StoryCraft 需要结构化 DB（SQLite）做查询和关联 |
| Obsidian 作为 UI | 我们是 Web 应用，非桌面应用 |
| Chrome Extension 剪藏 | 小说创作不涉及网页采集 |
| 多模态图片标注管道 | 当前阶段不需要图片处理 |
| 定时导入 + 文件监控 | 小说是生成式流程，非文档摄入 |
| Deep Research（网页搜索） | 除非用户需要资料调研，否则与核心创作无关 |

### 优先级建议

| 优先级 | 借鉴项 | 对应 Phase | 实施难度 |
|--------|--------|-----------|---------|
| P0 | 多信号相关性模型 | Phase 2 增强 | 低（算法替换） |
| P0 | 上下文预算管理 | Phase 4 对话 Agent | 中 |
| P1 | Graph Insights（故事诊断） | Phase 3 新增 Agent | 中 |
| P1 | Lint 系统（结构+语义） | Phase 3 融入编排 | 中 |
| P2 | Louvain 社区检测 | Phase 2 增强 | 低（引入 graphology-communities-louvain） |
| P2 | 顶层项目定义文件 | Phase 4 配套 | 低 |
| P3 | SHA256 缓存 | Optional | 低 |

---

## 待决问题

- [x] 关系图用图数据库（Neo4j/DuckDB）还是继续 SQLite？→ **继续 SQLite**，多信号相关性算法在应用层实现
- [x] QualityAgent + GenreAgent 的 prompt 结构如何设计？→ **Phase 1 已完成**
- [x] Agent 之间是并行还是串行？→ **DAG 编排（Phase 3），并行+拓扑排序**
- [x] 前端关系图需要什么交互？→ **D3 力导向图 + 边详情面板（Phase 2 已完成）**
- [ ] 对话 Agent 的上下文窗口如何管理？→ **参考 LLM Wiki 的 context-budget 模型（5%/50%/30%/15%）**
- [ ] 对话 Agent 前端形态：独立聊天界面 or 嵌入现有控制台？

---

## 10. 章节字数控制与节奏预测 🔜

**问题**：
- 每章生成的字数波动大，经常超过预期长度
- 用户无法控制章节字数
- 无法从大纲层面把控整体节奏

**目标**：

### 10.1 AI 字数预评估

在生成章节正文前，先让 AI 评估本章预计字数：

```
ContextAgent → 创作任务书
    ↓
字数预评估（轻量 LLM 调用）
  ├─ 输入：大纲、场景数、冲突密度、出场角色数
  ├─ 输出：预计字数范围（如 2500-3200 字）
  └─ 显示给用户确认
    ↓
用户可选择：接受 / 调整目标字数 / 调整大纲
    ↓
ChapterGenerator → 按目标字数生成
```

### 10.2 大纲级节奏预测

在大纲生成阶段，为每个章节段落预分配字数：

```
大纲结构：
第1-3章  （开篇）    → 目标 8000-10000 字（密集，快速建立世界观）
第4-10章 （发展）    → 目标 25000-30000 字（展开，每章 3000 字）
第11-15章（高潮1）   → 目标 20000-25000 字（紧凑，每章 3500 字）
...
```

- AI 自动评估每个部分的节奏密度
- 用户可手动调整各章节字数目标
- 生成时严格参考字数约束

### 10.3 生成时字数控制

在 ChapterGenerator 的 prompt 中加入精确的字数约束：
- `min_words` / `max_words` 参数
- LLM 在生成时自觉控制字数
- 后处理：超出则自动截断到合理断点

**实施优先级**：P1（直接影响用户体验）

---

## 11. 角色状态管理系统 🔜

**问题**：
- 当前角色只有 `name` + `description`，缺少结构化字段
- 角色状态（健康/受伤/死亡）无追踪，可能导致已死亡角色再次登场
- AI 不知道角色的当前状态，容易写出逻辑冲突

**目标**：

### 11.1 角色字段设计

```python
# app/models/character.py
class CharacterStatus(str, Enum):
    HEALTHY = "healthy"       # 健康
    INJURED = "injured"       # 受伤
    CRITICAL = "critical"     # 重伤
    DEAD = "dead"             # 死亡
    MISSING = "missing"       # 失踪
    SECLUDED = "secluded"     # 闭关/修炼中
    SEALED = "sealed"         # 封印
    CAPTURED = "captured"     # 被俘

class CharacterRole(str, Enum):
    PROTAGONIST = "protagonist"     # 主角
    MAIN_SUPPORT = "main_support"   # 主要配角
    SUPPORT = "support"             # 配角
    VILLAIN = "villain"             # 反派
    EXTRA = "extra"                 # 龙套/路人
    MENTOR = "mentor"               # 导师
    LOVE_INTEREST = "love_interest" # 感情线

class CharacterImportance(int, Enum):
    S = 5   # 核心主角
    A = 4   # 主要角色
    B = 3   # 重要配角
    C = 2   # 功能性角色
    D = 1   # 一次性龙套

class Character(BaseModel):
    name: str
    gender: str                    # 男/女/其他
    role: CharacterRole            # 角色定位
    importance: CharacterImportance  # 重要性
    status: CharacterStatus        # 当前状态
    status_history: List[StatusChange]  # 状态变更历史
    # ... 其他字段
```

### 11.2 AI 自动更新 + 人工干预

```
章节生成 → DataAgent 分析正文
    ↓
检测角色状态变化：
  - "被一剑刺穿" → INJURED/CRITICAL
  - "倒地不起，气息全无" → DEAD
  - "闭关修炼三月" → SECLUDED
  - "伤势恢复" → HEALTHY
    ↓
自动更新 character.status
记录到 status_history
    ↓
前端展示：角色状态面板
  - 手动修改状态
  - 查看变更历史
  - 锁定状态（防止 AI 误改）
```

### 11.3 防冲突机制

- 生成前 ContextAgent 检查所有角色的 `status`
- DEAD/SEALED 角色 → 过滤出可用角色列表
- 如果大纲需要已死亡角色 → 预警
- 状态冲突检测：不可能同时出现的状态转换（如 DEAD→HEALTHY 需要复活剧情）

**实施优先级**：P1

---

## 12. 前端重新设计 🔜

**问题**：
- 当前前端是早期原型，布局和交互不符合后端能力
- 缺少角色状态管理、大纲节奏控制等新功能的 UI
- 对话创作界面与项目管理分离

**目标**：重新设计一套匹配后端能力的单页应用

### 12.1 新布局设计

```
┌──────────────────────────────────────────────────────┐
│  StoryCraft                           [对话] [设置]  │ <- 顶栏
├──────────┬───────────────────────────┬────────────────┤
│          │                           │                │
│  项目导航 │      主工作区              │   右侧面板      │
│          │                       │                │
│  📖 大纲  │  大纲树 / 章节编辑器       │  角色状态卡片   │
│  ✏️ 章节  │  或                       │  关系图缩略图   │
│  👤 角色  │  对话创作界面              │  节奏仪表盘     │
│  🔍 诊断  │                           │  诊断摘要       │
│  ⚙️ 设定  │                           │                │
│          │                           │                │
├──────────┴───────────────────────────┴────────────────┤
│  [字数: 0] [章节: 0/100] [状态: 大纲中]  [保存] [导出] │ <- 状态栏
└──────────────────────────────────────────────────────┘
```

### 12.2 核心页面

| 页面 | 功能 |
|------|------|
| **大纲视图** | 树形大纲结构，每节点可展开、编辑、拖拽排序，显示字数预测 |
| **章节编辑器** | Markdown 编辑器 + AI 生成面板（参数调节：字数/风格/题材） |
| **角色管理** | 表格+卡片视图，状态标签，关系图，一键诊断 |
| **对话创作** | 类似 ChatGPT 的聊天界面，Agent 理解意图+指挥写作 |
| **诊断仪表盘** | 孤立角色/伏笔/节奏图表，一键修复建议 |
| **项目设定** | storycraft.toml 可视化编辑器 |

### 12.3 技术方案

- 保持 Vue 3 + Element Plus
- 新增：Markdown 编辑器（`@kangc/v-md-editor` 或 Tiptap）
- 状态管理：Pinia stores 按领域拆分（`useNovelStore`, `useCharacterStore`, `useChatStore`）
- API 层统一封装，SSE 流式处理
- 响应式设计，支持暗色模式

**实施优先级**：P1（与角色状态系统同步进行）

---

> 最后更新：2026-05-17
> 状态：第 1-4 项已完成（Phase 1-4），第 9 项完成（P0/P1/P2/P3），新增第 10-12 项（角色状态/字数控制/前端重设计）
