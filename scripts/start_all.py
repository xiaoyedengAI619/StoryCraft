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

    # 4) 大模型接口：模型名 / 余额 / 思考模式
    #    这三样任一不对，应用能起来但"生成"整条链路必失败，因此也在启动前拦下来。
    notes = []
    try:
        from dotenv import dotenv_values
        import httpx

        env = dotenv_values(env_file) if env_file.exists() else {}
        api_key = (env.get("DEEPSEEK_API_KEY") or os.getenv("DEEPSEEK_API_KEY") or "").strip()
        base_url = (env.get("DEEPSEEK_BASE_URL") or os.getenv("DEEPSEEK_BASE_URL") or "https://api.deepseek.com").rstrip("/")
        model = (env.get("DEEPSEEK_MODEL") or os.getenv("DEEPSEEK_MODEL") or "deepseek-flash").strip()

        if api_key:
            headers = {"Authorization": f"Bearer {api_key}"}
            try:
                resp = httpx.get(f"{base_url}/models", headers=headers, timeout=15)
                if resp.status_code == 200:
                    supported = [m.get("id") for m in (resp.json().get("data") or []) if m.get("id")]
                    if supported and model not in supported:
                        # 不做硬失败：文档用的 deepseek-v4-flash 这类名字与服务端 /models 不一致，
                        # 但别名通常仍可用（实测可解析）。这里只提示，避免把能跑的配置拦在门外。
                        import re as _re

                        candidates = [
                            _re.sub(r"-v\d+", "", model, count=1),
                            _re.sub(r"v\d+-", "", model, count=1),
                        ]
                        suggestion = next((c for c in candidates if c in supported), None)
                        hint = f"，建议改成 {suggestion}" if suggestion else ""
                        notes.append(
                            f"DEEPSEEK_MODEL={model} 不在 /models 返回的列表（{', '.join(supported)}）中{hint}；"
                            "别名通常仍可用，但改名后可能直接返回 HTTP 400"
                        )
                elif resp.status_code == 401:
                    problems.append("DEEPSEEK_API_KEY 无效（HTTP 401）。请检查 .env 中的 Key。")
                else:
                    notes.append(f"未能确认模型列表（HTTP {resp.status_code}），跳过模型名校验")
            except Exception as e:
                notes.append(f"未能连接 {base_url}（{type(e).__name__}），跳过模型名/余额校验；用代理时请确认代理可用")

            try:
                resp = httpx.get(f"{base_url}/user/balance", headers=headers, timeout=15)
                if resp.status_code == 200:
                    payload = resp.json()
                    infos = payload.get("balance_infos") or []
                    total = infos[0].get("total_balance") if infos else None
                    currency = infos[0].get("currency", "") if infos else ""
                    try:
                        exhausted = total is not None and float(total) <= 0
                    except (TypeError, ValueError):
                        exhausted = False
                    if payload.get("is_available") is False or exhausted:
                        problems.append(
                            f"DeepSeek 余额不足（total_balance={total} {currency}）。生成类接口会返回 HTTP 402。\n"
                            f"        请先充值后再启动：https://platform.deepseek.com/top_up"
                        )
                    else:
                        notes.append(f"DeepSeek 余额可用：{total} {currency}")
            except Exception:
                pass
    except Exception as e:
        notes.append(f"跳过大模型接口检查：{e}")

    # 5) 思考模式：默认关闭；显式开启会与工具调用（ReAct）冲突
    try:
        sys.path.insert(0, str(project_root))
        from app.llm.llm_client import deepseek_thinking_mode

        try:
            mode = deepseek_thinking_mode()
        except ValueError as e:
            problems.append(f"{e}\n        请修正或删除 .env 中的 DEEPSEEK_THINKING。")
            mode = "disabled"
        if mode == "enabled":
            problems.append(
                "DEEPSEEK_THINKING=enabled 与工具调用不兼容：DeepSeek 要求携带 tools 的请求在后续每一轮\n"
                "        完整回传 reasoning_content，否则返回 HTTP 400，工具链会直接断。\n"
                "        请删除该配置或设为 disabled（默认）。"
            )
        else:
            notes.append("已显式关闭思考模式（thinking=disabled，避免思维链吃光输出预算）")
    except Exception as e:
        notes.append(f"跳过思考模式检查：{e}")

    if problems:
        print_header("启动前检查未通过")
        for i, p in enumerate(problems, 1):
            print(f"  {i}. {p}")
        print("\n修复后再重新运行本脚本。")
        return False

    print("[OK] 启动前检查通过（.env / 模型缓存 / 前端依赖 / 大模型接口）")
    for note in notes:
        print(f"  · {note}")
    return True

def start_backend():
    """启动后端服务"""
    print_step(1, 3, "启动后端服务...")

    project_root = Path(__file__).parent.parent

    if is_port_in_use(8000):
        print("[WARN] 端口 8000 已被占用，后端可能已在运行。")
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

        print("[OK] 后端服务正在启动（端口 8000）")
        return True

    except Exception as e:
        print(f"[ERROR] 后端服务启动失败: {e}")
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

        print("[OK] 前端服务正在启动（端口 5173）")
        return True

    except Exception as e:
        print(f"[ERROR] 前端服务启动失败: {e}")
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
            print("[OK] 后端服务启动完成")
        else:
            print("[WARN] 后端服务启动超时，但可能仍在加载中")

    # 启动前端
    start_frontend()
    time.sleep(5)

    # 完成
    print_header("[OK] StoryCraft 启动完成！")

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
        print("[WARN] 无法自动打开浏览器，请手动访问 http://localhost:5173")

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
        print(f"\n[ERROR] 启动失败: {e}")
        sys.exit(1)
