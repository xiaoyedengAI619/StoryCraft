#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
测试 DeepSeek API 直接调用
"""
import asyncio
import os
import sys
from dotenv import load_dotenv

# 设置 UTF-8 输出
if sys.platform == 'win32':
    sys.stdout.reconfigure(encoding='utf-8')

# 加载环境变量
load_dotenv()

from app.ai_core.llm_client import LLMClient

async def test_deepseek_api():
    print("=" * 60)
    print("测试 DeepSeek API")
    print("=" * 60)

    # 创建客户端
    client = LLMClient()

    print(f"\nAPI Key: {client.api_key[:20]}...")
    print(f"Base URL: {client.base_url}")
    print(f"Model: {client.model}")

    # 测试简单调用
    print("\n[1/2] 测试简单文本生成...")
    try:
        response = await client.chat(
            messages=[
                {"role": "user", "content": "请用一句话介绍你自己"}
            ],
            temperature=0.7
        )
        print("OK - 成功")
        print(f"响应: {response}")
    except Exception as e:
        print(f"ERROR - 失败: {e}")
        return

    # 测试 JSON 格式
    print("\n[2/2] 测试 JSON 格式生成...")
    try:
        response = await client.chat(
            messages=[
                {"role": "system", "content": "你是一个 JSON 生成助手"},
                {"role": "user", "content": "请生成一个包含 name 和 age 字段的 JSON 对象"}
            ],
            temperature=0.7,
            response_format={"type": "json_object"}
        )
        print("OK - 成功")
        print(f"响应: {response}")
        print(f"响应类型: {type(response)}")
        print(f"响应长度: {len(response)}")
    except Exception as e:
        print(f"ERROR - 失败: {e}")

    print("\n" + "=" * 60)

if __name__ == "__main__":
    asyncio.run(test_deepseek_api())
