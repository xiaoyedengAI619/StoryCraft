# StoryCraft 启动指南

## 📦 前置要求

在启动 StoryCraft 之前，请确保已安装以下软件：

### 必需软件

1. **Python 3.10+**
   - 下载地址：https://www.python.org/downloads/
   - 验证安装：`python --version`

2. **Node.js 16+**
   - 下载地址：https://nodejs.org/
   - 验证安装：`node --version` 和 `npm --version`

### 可选软件

- **Git**：用于克隆项目和版本控制

## 🚀 快速启动

### 第一次启动

#### 1. 安装 Python 依赖

```bash
# 创建虚拟环境（推荐）
python -m venv .venv

# 激活虚拟环境
# Windows:
.venv\Scripts\activate
# Linux/Mac:
source .venv/bin/activate

# 安装依赖
pip install -r requirements.txt
```

#### 2. 安装前端依赖

```bash
cd frontend
npm install
cd ..
```

#### 3. 配置环境变量

复制 `.env.example` 为 `.env`：

```bash
# Windows
copy .env.example .env

# Linux/Mac
cp .env.example .env
```

编辑 `.env` 文件，填入你的 DeepSeek API Key：

```env
DEEPSEEK_API_KEY=sk-your-api-key-here
DEEPSEEK_BASE_URL=https://api.deepseek.com/v1
DEEPSEEK_MODEL=deepseek-flash
```

#### 4. 下载 AI 模型（可选）

如果网络较慢，可以提前下载 Rerank 模型：

```bash
python scripts/download_models.py
```

### 启动服务

#### 方式一：一键启动（推荐）

**Windows 用户：**

双击 `scripts\start_all.bat` 或在命令行执行：

```bash
scripts\start_all.bat
```

**跨平台（Python 脚本）：**

```bash
python scripts/start_all.py
```

启动脚本会先做预检，再依次拉起服务：
- ✅ 检查 `.env`（缺 DEEPSEEK_API_KEY 会直接提示）
- ✅ 检查模型缓存 `models/`（缺失时提示先跑 `python scripts/download_models.py`）
- ✅ 检查前端依赖 `frontend/node_modules`
- ✅ 启动后端服务（端口 8000）并等待就绪
- ✅ 启动前端服务（端口 5173）
- ✅ 自动打开浏览器

#### 方式二：手动启动

**1. 启动后端**

```bash
# 确保在项目根目录
.venv\Scripts\python.exe -m uvicorn main:app --host 0.0.0.0 --port 8000 --reload
# 或者直接运行 scripts\start_server.bat
```

**2. 启动前端**

```bash
cd frontend
npm run dev
```

### 停止服务

#### 方式一：一键停止

**Windows 用户：**

```bash
scripts\stop_all.bat
```

**跨平台（Python 脚本）：**

```bash
python scripts/stop_all.py
```

#### 方式二：手动停止

- 在各个命令行窗口按 `Ctrl+C`
- 或直接关闭命令行窗口

## 🌐 访问服务

启动成功后，可以访问以下地址：

- **前端界面**：http://localhost:5173
- **后端 API**：http://localhost:8000
- **API 文档**：http://localhost:8000/docs

## ❓ 常见问题

### 1. 后端启动失败：模型或 .env 缺失

**问题**：启动时报模型加载失败，或提示 DEEPSEEK_API_KEY 缺失

**解决方案**：
- 复制 `.env.example` 为 `.env`，填入 `DEEPSEEK_API_KEY`
- 预下载模型：`python scripts/download_models.py`
  （国内网络可先 `set HF_ENDPOINT=https://hf-mirror.com`，详见 docs/MODEL_DOWNLOAD_GUIDE.md）
- 一键启动脚本会在启动前自动检查这两项，缺什么会直接告诉你

### 2. 端口被占用

**问题**：提示端口 8000 或 5173 已被占用

**解决方案**：
- 查看占用端口的进程：
  - Windows：`netstat -ano | findstr :8000`
  - Linux/Mac：`lsof -i :8000`
- 停止占用端口的进程
- 或修改配置使用其他端口

### 3. 模型下载失败

**问题**：后端启动时提示模型下载超时

**解决方案**：
- 使用国内镜像：脚本已配置 `https://hf-mirror.com`
- 提前下载模型：`python scripts/download_models.py`
- 系统会自动降级，不影响核心功能

### 4. 前端无法连接后端

**问题**：前端页面显示 "网络错误"

**解决方案**：
- 确认后端已启动：访问 http://localhost:8000/docs
- 检查 Vite 代理配置：`frontend/vite.config.js`
- 查看浏览器控制台的错误信息

### 5. Python 虚拟环境问题

**问题**：找不到 Python 模块

**解决方案**：
- 确认虚拟环境已激活：命令行前缀应显示 `(.venv)`
- 重新安装依赖：`pip install -r requirements.txt`
- 检查 Python 版本：`python --version`（需要 3.10+）

### 6. npm 安装依赖失败

**问题**：`npm install` 报错

**解决方案**：
- 清除缓存：`npm cache clean --force`
- 删除 `node_modules` 和 `package-lock.json`
- 重新安装：`npm install`
- 使用国内镜像：`npm config set registry https://registry.npmmirror.com`

## 🔧 开发模式

### 后端热重载

后端使用 `--reload` 参数，修改代码后会自动重启：

```bash
uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

### 前端热重载

前端使用 Vite，修改代码后会自动刷新浏览器：

```bash
npm run dev
```

### 查看日志

- **后端日志**：在启动后端的命令行窗口查看
- **前端日志**：在浏览器开发者工具的 Console 查看

## 📊 性能优化

### 首次启动较慢

首次启动时需要：
- 下载 AI 模型（Embedding + Rerank 合计约 550MB，见 docs/MODEL_DOWNLOAD_GUIDE.md）
- 初始化 ChromaDB
- 编译前端资源

后续启动会快很多。

### 模型加载优化

系统已实现本地优先加载策略：
1. 尝试从本地加载模型
2. 本地不存在时才从网络下载
3. 主模型失败时自动降级到备用模型

### 本地存储

不依赖任何外部中间件，数据全部落在本地文件：
- **SQLite**：项目、大纲、实体、章节等结构化数据（`data/storycraft.db`）
- **ChromaDB**：向量索引（`data/chroma/`）
- **模型缓存**：`models/`（已 gitignore，首次运行前用 `scripts/download_models.py` 下载）

因此没有额外的缓存服务需要启动或调优。

## 🎯 下一步

启动成功后，可以：

1. **创建项目**：在前端界面创建你的第一个小说项目
2. **添加人物**：创建小说人物，设置性格和背景
3. **生成大纲**：使用 AI 辅助生成小说大纲
4. **开始创作**：使用流式生成功能创作正文

详细使用教程请参考 [README.md](README.md)

## 📞 获取帮助

如果遇到问题：

1. 查看本文档的"常见问题"部分
2. 查看 [README.md](README.md) 的详细说明
3. 查看后端日志和前端控制台的错误信息
4. 提交 Issue 到项目仓库

祝你使用愉快！🎉
