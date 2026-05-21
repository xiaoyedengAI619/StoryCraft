#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
StoryCraft 一键停止脚本（Python 版本）
跨平台支持 Windows/Linux/Mac
"""

import os
import sys
import signal
import platform
import subprocess
from pathlib import Path

# Windows 下设置 UTF-8 输出
if platform.system() == "Windows":
    import codecs
    sys.stdout = codecs.getwriter("utf-8")(sys.stdout.detach())

def print_header(text):
    """打印标题"""
    print("\n" + "=" * 60)
    print(text)
    print("=" * 60)

def print_step(step, total, text):
    """打印步骤"""
    print(f"\n[{step}/{total}] {text}")

def kill_process_by_port(port):
    """根据端口号杀死进程"""
    try:
        if platform.system() == "Windows":
            # 查找占用端口的进程
            result = subprocess.run(
                f'netstat -ano | findstr :{port}',
                shell=True,
                capture_output=True,
                text=True
            )

            if result.stdout:
                lines = result.stdout.strip().split('\n')
                pids = set()
                for line in lines:
                    parts = line.split()
                    if len(parts) >= 5 and parts[-1].isdigit():
                        pids.add(parts[-1])

                killed_count = 0
                for pid in pids:
                    try:
                        result = subprocess.run(
                            f'taskkill /F /PID {pid}',
                            shell=True,
                            capture_output=True,
                            text=True
                        )
                        if result.returncode == 0:
                            killed_count += 1
                            print(f"  已杀死进程 PID: {pid}")
                    except Exception as e:
                        print(f"  无法杀死进程 {pid}: {e}")

                # 额外：杀死所有 python.exe 进程（uvicorn 的父进程）
                subprocess.run(
                    'taskkill /F /IM python.exe',
                    shell=True,
                    capture_output=True
                )

                return killed_count > 0
            return False
        else:
            # Linux/Mac
            result = subprocess.run(
                f'lsof -ti:{port}',
                shell=True,
                capture_output=True,
                text=True
            )

            if result.stdout:
                pids = result.stdout.strip().split('\n')
                for pid in pids:
                    try:
                        os.kill(int(pid), signal.SIGTERM)
                    except:
                        pass
                return True
            return False
    except Exception as e:
        print(f"  错误: {e}")
        return False

def stop_redis():
    """停止 Redis 服务"""
    print_step(3, 3, "停止 Redis 服务...")

    try:
        if platform.system() == "Windows":
            result = subprocess.run(
                'taskkill /IM redis-server.exe /F',
                shell=True,
                capture_output=True
            )
            if result.returncode == 0:
                print("Redis 服务已停止")
                return True
            else:
                print("Redis 服务未运行")
                return False
        else:
            result = subprocess.run(
                'pkill -f redis-server',
                shell=True,
                capture_output=True
            )
            if result.returncode == 0:
                print("Redis 服务已停止")
                return True
            else:
                print("Redis 服务未运行")
                return False
    except Exception as e:
        print(f"停止 Redis 失败: {e}")
        return False

def main():
    """主函数"""
    print_header("StoryCraft - 停止所有服务")

    # 停止前端服务（端口 5173）
    print_step(1, 3, "停止前端服务...")
    if kill_process_by_port(5173):
        print("[OK] 前端服务已停止")
    else:
        print("[SKIP] 前端服务未运行")

    # 停止后端服务（端口 8000）
    print_step(2, 3, "停止后端服务...")
    if kill_process_by_port(8000):
        print("[OK] 后端服务已停止")
    else:
        print("[SKIP] 后端服务未运行")

    # 停止 Redis 服务
    stop_redis()

    # 完成
    print_header("所有服务已停止")

    # Windows 下自动退出，不需要按 Enter
    if platform.system() != "Windows":
        print("\n按 Enter 键退出...")
        input()

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n\n用户中断，退出...")
        sys.exit(0)
    except Exception as e:
        print(f"\n停止失败: {e}")
        sys.exit(1)
