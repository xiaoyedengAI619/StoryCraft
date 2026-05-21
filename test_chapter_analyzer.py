"""
测试章节分析器

验证单次 LLM 调用能否返回完整的结构化分析
"""

import asyncio
import json
from loguru import logger

from app.ai_core.llm_client import LLMClient
from app.core.chapter_analyzer import ChapterAnalyzer


async def test_chapter_analyzer():
    """测试章节分析器"""

    # 测试章节内容
    test_chapter = """
    第一章 废材少年

    天元城，张家。

    "张凡，你这个废物！三年前还是天才，现在连灵气都感应不到，简直是我张家的耻辱！"

    大长老张烈冷笑着，手中的退婚书狠狠砸在张凡脸上。

    周围的族人纷纷嘲笑，曾经的天才少年，如今沦为笑柄。

    张凡低着头，拳头紧握，指甲深深陷入掌心。三年了，整整三年，他从天才跌落到废材，没有人知道他经历了什么。

    "退婚就退婚，李家的千金，我张凡不稀罕！"

    张凡抬起头，眼中闪过一丝寒光。就在这时，他胸口的玉佩突然发出微弱的光芒，一股神秘的力量涌入体内。

    【系统激活：废材逆袭系统】
    【宿主：张凡】
    【当前等级：炼气一层】
    【任务：在三个月内突破到筑基期，打脸所有嘲笑你的人】

    张凡嘴角勾起一抹冷笑。

    三年的沉寂，今日，便是他重新崛起的开始！

    "张烈，三个月后，我会让你跪下求我回来！"

    说完，张凡转身离去，留下一群目瞪口呆的族人。

    大长老张烈冷哼一声："狂妄！三个月后，我倒要看看你如何打脸！"

    然而，他不知道的是，一场风暴，即将席卷整个天元城...
    """

    try:
        # 初始化
        logger.info("=== 开始测试章节分析器 ===")

        llm_client = LLMClient()
        analyzer = ChapterAnalyzer(llm_client)

        # 分析章节
        logger.info("正在分析章节...")
        analysis = await analyzer.analyze(
            content=test_chapter,
            genre="玄幻"
        )

        # 打印结果
        logger.info("=== 分析结果 ===")
        print(json.dumps(analysis, ensure_ascii=False, indent=2))

        # 验证结果
        logger.info("\n=== 验证结果 ===")
        assert "hook" in analysis, "缺少 hook 字段"
        assert "strand" in analysis, "缺少 strand 字段"
        assert "ending_emotion" in analysis, "缺少 ending_emotion 字段"

        logger.success("✅ 章节分析器测试通过！")

        # 打印关键信息
        logger.info(f"\n钩子类型: {analysis['hook']['type']}")
        logger.info(f"钩子强度: {analysis['hook']['strength']}")
        logger.info(f"Strand: {analysis['strand']}")
        logger.info(f"章末情绪: {analysis['ending_emotion']}")
        logger.info(f"爽点数量: {len(analysis.get('cool_points', []))}")
        logger.info(f"新实体数量: {len(analysis.get('entities', []))}")
        logger.info(f"伏笔数量: {len(analysis.get('foreshadowing', []))}")

    except Exception as e:
        logger.error(f"❌ 测试失败: {e}")
        raise


if __name__ == "__main__":
    asyncio.run(test_chapter_analyzer())
