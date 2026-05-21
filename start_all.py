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

def start_redis():
    """启动 Redis 服务"""
    print_step(1, 4, "检查 Redis 服务...")

    if is_port_in_use(6379):
        print("✓ Redis 服务已运行")
        return True

    print("× Redis 服务未运行，正在启动...")

    try:
        if platform.system() == "Windows":
            subprocess.Popen(["redis-server"],
                           creationflags=subprocess.CREATE_NEW_CONSOLE)
        else:
            subprocess.Popen(["redis-server"],
                           stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)

        time.sleep(2)

        if is_port_in_use(6379):
            print("✓ Redis 服务已启动")
            return True
        else:
            print("⚠ Redis 启动可能失败，但将继续启动其他服务")
            return False

    except FileNotFoundError:
        print("⚠ 未找到 redis-server，请确保 Redis 已安装")
        print("  系统将在没有 Redis 的情况下运行（缓存功能将被禁用）")
        return False

def start_backend():
    """启动后端服务"""
    print_step(2, 4, "启动后端服务...")

    project_root = Path(__file__).parent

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
    print_step(4, 4, "启动前端服务...")

    project_root = Path(__file__).parent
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

    # 启动 Redis
    start_redis()

    # 启动后端
    if start_backend():
        print_step(3, 4, "等待后端服务启动...")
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

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n\n用户中断，退出...")
        sys.exit(0)
    except Exception as e:
        print(f"\n✗ 启动失败: {e}")
        sys.exit(1)
