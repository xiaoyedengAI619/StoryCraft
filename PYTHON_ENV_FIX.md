# Python 环境问题修复指南

## 问题描述

```
UnicodeDecodeError: 'utf-8' codec can't decode byte 0xe6 in position 17461: invalid continuation byte
```

这是 Python 3.14 与某些包（特别是 `transformers` 和 `importlib_metadata`）的兼容性问题。

## 解决方案

### 方案一：降级到 Python 3.11 或 3.12（推荐）

1. **下载 Python 3.11**
   - 访问：https://www.python.org/downloads/
   - 下载 Python 3.11.x（稳定版）

2. **重新创建虚拟环境**
   ```bash
   # 删除旧的虚拟环境
   rm -rf .venv

   # 使用 Python 3.11 创建新环境
   python3.11 -m venv .venv

   # 激活虚拟环境
   .venv\Scripts\activate  # Windows
   source .venv/bin/activate  # Linux/Mac

   # 安装依赖
   pip install -r requirements.txt
   ```

### 方案二：修复当前环境（临时）

1. **设置环境变量**
   ```bash
   # Windows
   set PYTHONIOENCODING=utf-8

   # Linux/Mac
   export PYTHONIOENCODING=utf-8
   ```

2. **重新安装问题包**
   ```bash
   pip uninstall transformers importlib_metadata -y
   pip install transformers importlib_metadata --no-cache-dir
   ```

### 方案三：使用旧的 routes.py（临时绕过）

如果暂时无法修复环境，可以使用旧的 `routes.py` 启动：

```bash
# 停止所有 Python 进程
taskkill /F /IM python.exe

# 使用旧的 routes.py 启动
uvicorn app.api.routes:app --host 0.0.0.0 --port 8000 --reload
```

**注意**：旧的 `routes.py` 不包含新的路由（outline、chapter、entity、state），但项目管理功能可以正常使用。

## 验证修复

启动后端后，运行测试：

```bash
# 健康检查
curl http://localhost:8000/health

# 运行完整测试
python test_api_routes.py
```

## 推荐配置

### Python 版本
- ✅ Python 3.11.x（最稳定）
- ✅ Python 3.12.x（较新）
- ⚠️ Python 3.14.x（可能有兼容性问题）

### 依赖版本
```
fastapi>=0.104.0
uvicorn>=0.24.0
sqlalchemy>=2.0.0
sentence-transformers>=2.2.0
transformers>=4.30.0
chromadb>=0.4.0
```

## 常见问题

### Q: 为什么会出现这个问题？
A: Python 3.14 是较新的版本，某些包的 METADATA 文件可能包含非 UTF-8 编码的字符，导致解析失败。

### Q: 是否影响代码质量？
A: 不影响。这是纯粹的环境问题，所有代码都是正确的。

### Q: 如何避免类似问题？
A: 使用稳定版本的 Python（3.11 或 3.12），并定期更新依赖包。

## 联系支持

如果问题仍然存在，请提供以下信息：
1. Python 版本：`python --version`
2. 操作系统：Windows/Linux/Mac
3. 错误日志：完整的错误堆栈

---

**最后更新**：2026-03-17
