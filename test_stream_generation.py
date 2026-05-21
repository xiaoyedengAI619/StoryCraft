"""
测试流式生成 API

验证 LLM 流式调用功能
"""

import asyncio
from loguru import logger

from app.ai_core.llm_client import LLMClient


async def test_stream_generation():
    """测试流式生成"""

    try:
        logger.info("=== 测试 LLM 流式生成 ===")

        # 初始化 LLM 客户端
        llm_client = LLMClient()

        # 测试 Prompt
        prompt = """请写一段100字的小说开头，描述一个废材少年获得系统的场景。

要求：
1. 100字左右
2. 有冲突
3. 有悬念

开始创作："""

        logger.info("\n开始流式生成...")
        print("\n" + "="*50)
        print("生成内容：")
        print("="*50 + "\n")

        full_content = ""
        chunk_count = 0

        async for chunk in llm_client.chat_stream(
            messages=[{"role": "user", "content": prompt}],
            temperature=0.8,
            max_tokens=500
        ):
            full_content += chunk
            chunk_count += 1
            # 实时打印
            print(chunk, end="", flush=True)

        print("\n\n" + "="*50)
        logger.info(f"\n生成完成！")
        logger.info(f"总字数: {len(full_content)}")
        logger.info(f"总块数: {chunk_count}")
        logger.success("✅ 流式生成测试通过！")

    except Exception as e:
        logger.error(f"❌ 测试失败: {e}")
        import traceback
        traceback.print_exc()
        raise


if __name__ == "__main__":
    asyncio.run(test_stream_generation())
