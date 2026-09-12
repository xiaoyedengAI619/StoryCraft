# 模型下载问题解决方案

## 问题描述

首次启动服务时，需要从 HuggingFace 下载 AI 模型。如果遇到网络问题（如连接超时、被强制关闭），会导致服务启动失败。

## 错误信息示例

```
RuntimeError: Cannot send a request, as the client has been closed.
'[WinError 10054] 远程主机强迫关闭了一个现有的连接。'
```

## 解决方案

### 方案 1：使用模型下载脚本（推荐）

运行预下载脚本，提前下载所有模型：

```bash
# 激活虚拟环境
.venv\Scripts\activate  # Windows
source .venv/bin/activate  # Linux/Mac

# 运行下载脚本
python scripts/download_models.py
```

下载完成后，模型会保存在 `./models` 目录，后续启动不再需要联网下载。

### 方案 2：使用国内镜像（推荐，不需要代理）

把 HuggingFace 的下载端点换成镜像站即可，不需要任何代理软件：

```bash
# Windows
set HF_ENDPOINT=https://hf-mirror.com

# Linux/Mac
export HF_ENDPOINT=https://hf-mirror.com
```

然后重新运行 `python scripts/download_models.py`（脚本会自动临时关闭离线模式）。

### 方案 3：配置代理

如果你本地已经跑着代理客户端（Clash / sing-box / v2ray 等），可以把**它自己的端口**通过环境变量告诉 Python：

```bash
# Windows（把 <端口> 换成你客户端真实监听的端口）
set HTTP_PROXY=http://127.0.0.1:<端口>
set HTTPS_PROXY=http://127.0.0.1:<端口>

# Linux/Mac
export HTTP_PROXY=http://127.0.0.1:<端口>
export HTTPS_PROXY=http://127.0.0.1:<端口>
```

> ⚠️ 不要照抄端口：7890 只是 Clash 的常见默认值，很多机器上并没有进程在监听它。
> 端口填错或代理没启动时，下载会以"连接被拒绝"失败，比不设代理更难看懂。

然后重新启动服务。

### 方案 4：手动下载模型

1. 访问 HuggingFace 模型页面：
   - Embedding 模型：https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2
   - Rerank 模型：https://huggingface.co/cross-encoder/ms-marco-MiniLM-L-6-v2

2. 下载所有文件到本地目录：
   ```
   ./models/sentence-transformers_paraphrase-multilingual-MiniLM-L12-v2/
   ./models/cross-encoder_ms-marco-MiniLM-L-6-v2/
   ```

3. 修改代码，使用本地路径加载模型

### 方案 5：使用备用模型

如果主模型下载失败，系统会自动尝试使用更小的备用模型 `all-MiniLM-L6-v2`。

## 模型说明

### Embedding 模型

- **主模型**：`paraphrase-multilingual-MiniLM-L12-v2`
  - 大小：约 470MB
  - 支持多语言（包括中文）
  - 用于文本向量化

- **备用模型**：`all-MiniLM-L6-v2`
  - 大小：约 90MB
  - 英文为主，中文支持较弱
  - 下载速度更快

### Rerank 模型

- **模型**：`cross-encoder/ms-marco-MiniLM-L-6-v2`
  - 大小：约 90MB
  - 用于检索结果重排序
  - 提高检索准确度

## 启动流程优化

系统已优化启动流程：

1. ✅ 优先初始化不依赖网络的模块（模板引擎）
2. ✅ 模型加载失败时自动尝试备用模型
3. ✅ 提供详细的错误信息和解决建议
4. ✅ 支持降级模式运行（部分功能可用）

## 验证模型是否下载成功

检查 `./models` 目录是否包含以下文件：

```
./models/
├── sentence-transformers_paraphrase-multilingual-MiniLM-L12-v2/
│   ├── config.json
│   ├── pytorch_model.bin
│   └── ...
└── cross-encoder_ms-marco-MiniLM-L-6-v2/
    ├── config.json
    ├── pytorch_model.bin
    └── ...
```

## 常见问题

### Q: 下载速度很慢怎么办？

A: 使用代理或者在网络较好的时段下载。也可以考虑使用备用模型。

### Q: 模型下载到一半中断了怎么办？

A: 重新运行下载脚本，HuggingFace 会自动续传。

### Q: 可以使用其他模型吗？

A: 可以。修改 `app/config/ai_config.py` 中的 `EMBEDDING_MODEL` 配置。

## 技术支持

如果遇到其他问题，请查看日志文件或提交 Issue。
