"""
测试流式生成 API

验证完整的流式章节生成流程：
1. 启动后端服务
2. 发送 POST 请求
3. 接收 SSE 流
4. 验证数据格式
"""

import asyncio
import httpx
import json
from loguru import logger


async def test_stream_api():
    """测试流式生成 API"""

    try:
        logger.info("=== 开始测试流式生成 API ===")

        # API 地址
        api_url = "http://localhost:8000/api/v1/chapters/generate/stream"

        # 请求数据
        request_data = {
            "project_id": "test_project_001",
            "chapter_number": 1,
            "genre": "玄幻",
            "user_instruction": "第一章要有爽点",
            "current_context": "这是一个废材逆袭的故事..."
        }

        logger.info(f"请求地址: {api_url}")
        logger.info(f"请求数据: {json.dumps(request_data, ensure_ascii=False, indent=2)}")

        # 发送流式请求
        async with httpx.AsyncClient(timeout=120.0) as client:
            async with client.stream(
                "POST",
                api_url,
                json=request_data,
                headers={
                    "Content-Type": "application/json",
                    "Accept": "text/event-stream"
                }
            ) as response:
                logger.info(f"响应状态码: {response.status_code}")
                logger.info(f"响应头: {dict(response.headers)}")

                if response.status_code != 200:
                    error_text = await response.aread()
                    logger.error(f"请求失败: {error_text.decode()}")
                    return

                logger.info("\n" + "="*50)
                logger.info("开始接收流式数据...")
                logger.info("="*50 + "\n")

                # 统计
                brief_received = False
                content_chunks = []
                done_received = False
                error_received = False

                # 逐行读取 SSE 流
                async for line in response.aiter_lines():
                    if not line or line.startswith(":"):
                        continue

                    if line.startswith("data: "):
                        data_str = line[6:]  # 去掉 "data: " 前缀

                        try:
                            data = json.loads(data_str)
                            event_type = data.get("type")

                            if event_type == "brief":
                                logger.info("📋 收到写作简报")
                                brief_received = True
                                # 打印简报摘要
                                brief_data = data.get("data", {})
                                logger.info(f"  - 核心任务: {brief_data.get('core_mission', {}).get('goal', 'N/A')}")

                            elif event_type == "content":
                                content = data.get("data", "")
                                content_chunks.append(content)
                                print(content, end="", flush=True)  # 实时打印内容

                            elif event_type == "generating":
                                logger.info(f"\n\n⏳ {data.get('data')}")

                            elif event_type == "done":
                                logger.info("\n\n✅ 生成完成")
                                done_received = True
                                done_data = data.get("data", {})
                                logger.info(f"  - 总字数: {done_data.get('word_count', 0)}")

                            elif event_type == "error":
                                logger.error(f"\n\n❌ 生成失败: {data.get('message')}")
                                error_received = True
                                break

                        except json.JSONDecodeError as e:
                            logger.warning(f"无法解析 JSON: {data_str[:100]}")
                            continue

                # 验证结果
                logger.info("\n" + "="*50)
                logger.info("测试结果验证")
                logger.info("="*50)

                full_content = "".join(content_chunks)

                logger.info(f"✓ 写作简报: {'已接收' if brief_received else '❌ 未接收'}")
                logger.info(f"✓ 内容块数: {len(content_chunks)}")
                logger.info(f"✓ 总字数: {len(full_content)}")
                logger.info(f"✓ 完成信号: {'已接收' if done_received else '❌ 未接收'}")
                logger.info(f"✓ 错误信号: {'有错误' if error_received else '无错误'}")

                # 判断测试是否通过
                if brief_received and len(content_chunks) > 0 and done_received and not error_received:
                    logger.success("\n✅ 流式生成 API 测试通过！")
                else:
                    logger.error("\n❌ 流式生成 API 测试失败！")

    except httpx.ConnectError:
        logger.error("❌ 无法连接到后端服务，请确保后端已启动（python main.py）")
    except Exception as e:
        logger.error(f"❌ 测试失败: {e}")
        import traceback
        traceback.print_exc()


if __name__ == "__main__":
    asyncio.run(test_stream_api())
