#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
StoryCraft 一键启动脚本（Python 版本）
跨平台支持 Windows/Linux/Mac
"""

import os
import sys
import time
import subprocess
import platform
import webbrowser
from pathlib import Path

def print_header(text):
    """打印标题"""
    print("\n" + "=" * 60)
    print(text)
    print("=" * 60)

def print_step(step, total, text):
    """打印步骤"""
    print(f"\n[{step}/{total}] {text}")

def is_port_in_use(port):
    """检查端口是否被占用"""
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(('localhost', port)) == 0


def preflight(project_root):
    """启动前检查：把"必然导致启动失败"的问题提前拦下来并给出修复指引。

    此前一键启动不做任何检查，全新 clone 的用户会遇到三类硬失败：
      1. 没有 .env           → DEEPSEEK_API_KEY 缺失，LLM 全部不可用
      2. 没有 models/        → RAGEngine 加载 embedding 模型失败，后端直接起不来
      3. 没有 frontend/node_modules → npm run dev 报错
    """
    problems = []

    # 1) .env
    env_file = project_root / ".env"
    if not env_file.exists():
        problems.append(
            "缺少 .env 文件。请复制模板并填入 DeepSeek API Key：\n"
            "        copy .env.example .env        (Windows)\n"
            "        cp .env.example .env          (Linux/Mac)"
        )
    else:
        try:
            content = env_file.read_text(encoding="utf-8", errors="ignore")
            if "DEEPSEEK_API_KEY" not in content or "your_api_key_here" in content:
                problems.append(
                    ".env 中的 DEEPSEEK_API_KEY 看起来还没填写，LLM 功能将不可用。"
                )
        except Exception:
            pass

    # 2) 模型缓存
    try:
        sys.path.insert(0, str(project_root))
        from app.rag.embeddings import get_model_cache_dir
        cache_dir = project_root / get_model_cache_dir()
    except Exception:
        cache_dir = project_root / "models"

    embedding_dir = cache_dir / "models--sentence-transformers--paraphrase-multilingual-MiniLM-L12-v2"
    if not embedding_dir.exists():
        problems.append(
            "缺少 Embedding 模型缓存，后端将无法启动。请先执行：\n"
            "        python scripts/download_models.py"
        )

    # 3) 前端依赖
    if not (project_root / "frontend" / "node_modules").exists():
        problems.append(
            "前端依赖未安装。请执行：\n"
            "        cd frontend && npm install"
        )

    if problems:
        print_header("启动前检查未通过")
        for i, p in enumerate(problems, 1):
            print(f"  {i}. {p}")
        print("\n修复后再重新运行本脚本。")
        return False

    print("✓ 启动前检查通过（.env / 模型缓存 / 前端依赖）")
    return True

def start_backend():
    """启动后端服务"""
    print_step(1, 3, "启动后端服务...")

    project_root = Path(__file__).parent.parent

    if is_port_in_use(8000):
        print("⚠️ 端口 8000 已被占用，后端可能已在运行。")
        print("   为确保加载最新代码，请先运行 stop_all.py 再重新启动。")
        return False

    try:
        if platform.system() == "Windows":
            python_exe = project_root / ".venv" / "Scripts" / "python.exe"
            subprocess.Popen(
                [str(python_exe), "-m", "uvicorn",
                 "main:app", "--host", "0.0.0.0",
                 "--port", "8000", "--reload"],
                cwd=str(project_root),
                creationflags=subprocess.CREATE_NEW_CONSOLE
            )
        else:
            python_exe = project_root / ".venv" / "bin" / "python"
            subprocess.Popen(
                [str(python_exe), "-m", "uvicorn",
                 "main:app", "--host", "0.0.0.0",
                 "--port", "8000", "--reload"],
                cwd=str(project_root),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL
            )

        print("✓ 后端服务正在启动（端口 8000）")
        return True

    except Exception as e:
        print(f"✗ 后端服务启动失败: {e}")
        return False

def start_frontend():
    """启动前端服务"""
    print_step(3, 3, "启动前端服务...")

    project_root = Path(__file__).parent.parent
    frontend_dir = project_root / "frontend"

    try:
        if platform.system() == "Windows":
            subprocess.Popen(
                ["npm", "run", "dev"],
                cwd=str(frontend_dir),
                creationflags=subprocess.CREATE_NEW_CONSOLE,
                shell=True
            )
        else:
            subprocess.Popen(
                ["npm", "run", "dev"],
                cwd=str(frontend_dir),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL
            )

        print("✓ 前端服务正在启动（端口 5173）")
        return True

    except Exception as e:
        print(f"✗ 前端服务启动失败: {e}")
        return False

def wait_for_service(port, timeout=30):
    """等待服务启动"""
    start_time = time.time()
    while time.time() - start_time < timeout:
        if is_port_in_use(port):
            return True
        time.sleep(1)
    return False

def main():
    """主函数"""
    print_header("StoryCraft AI 小说创作平台 - 一键启动")

    project_root = Path(__file__).parent.parent

    # 启动前检查：把必然导致失败的问题提前拦下
    if not preflight(project_root):
        return 1

    # 启动后端
    if start_backend():
        print_step(2, 3, "等待后端服务启动...")
        if wait_for_service(8000, timeout=30):
            print("✓ 后端服务启动完成")
        else:
            print("⚠ 后端服务启动超时，但可能仍在加载中")

    # 启动前端
    start_frontend()
    time.sleep(5)

    # 完成
    print_header("✓ StoryCraft 启动完成！")

    print("\n服务地址：")
    print("  前端界面: http://localhost:5173")
    print("  后端 API: http://localhost:8000")
    print("  API 文档: http://localhost:8000/docs")

    print("\n提示：")
    print("  - 服务已在后台运行")
    print("  - 使用 stop_all 脚本可以停止所有服务")
    print("  - 或者直接关闭对应的命令行窗口")

    # 打开浏览器
    print("\n正在打开浏览器...")
    time.sleep(3)
    try:
        webbrowser.open("http://localhost:5173")
    except:
        print("⚠ 无法自动打开浏览器，请手动访问 http://localhost:5173")

    print("\n按 Enter 键退出（服务将继续运行）...")
    input()
    return 0

if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n\n用户中断，退出...")
        sys.exit(0)
    except Exception as e:
        print(f"\n✗ 启动失败: {e}")
        sys.exit(1)
