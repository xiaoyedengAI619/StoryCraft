"""
端到端测试

测试完整的章节生成和分析流程：
1. 创建项目
2. 生成章节
3. DataAgent 分析章节
4. 验证状态更新
"""

import asyncio
import json
from loguru import logger

from app.db.database import DatabaseManager
from app.services.project_manager import ProjectManager
from app.services.entity_manager import EntityManager
from app.services.state_manager import StateManager
from app.services.data_agent import DataAgent
from app.ai_core.rag_engine import RAGEngine
from app.ai_core.llm_client import LLMClient
from app.models.project import ProjectCreateRequest, ProjectConfig


async def test_end_to_end():
    """端到端测试"""

    try:
        logger.info("=== 开始端到端测试 ===")

        # 初始化所有组件
        db = DatabaseManager("./data/test_storycraft.db")
        rag_engine = RAGEngine()
        llm_client = LLMClient()

        project_manager = ProjectManager(db, rag_engine)
        entity_manager = EntityManager(db)
        state_manager = StateManager(db)

        data_agent = DataAgent(
            db_manager=db,
            entity_manager=entity_manager,
            state_manager=state_manager,
            rag_engine=rag_engine,
            llm_client=llm_client
        )

        # Step 1: 创建测试项目
        logger.info("\n=== Step 1: 创建测试项目 ===")

        request = ProjectCreateRequest(
            title="废材逆袭传",
            description="一个废材少年获得系统后逆袭的故事",
            config=ProjectConfig(
                genre="玄幻",
                style="热血",
                target_length=100,
                emotion_tags=["热血", "爽文", "逆袭"]
            )
        )

        project = await project_manager.create_project(
            user_id="test_user",
            request=request
        )
        project_id = project.project_id
        logger.success(f"✅ 项目创建成功: {project_id}")

        # Step 2: 模拟章节内容
        logger.info("\n=== Step 2: 准备章节内容 ===")
        chapter_content = """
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

        # Step 3: DataAgent 处理章节
        logger.info("\n=== Step 3: DataAgent 处理章节 ===")
        result = await data_agent.process_chapter(
            project_id=project_id,
            chapter_number=1,
            chapter_content=chapter_content,
            genre="玄幻"
        )

        logger.info("\n=== 处理结果 ===")
        print(json.dumps(result, ensure_ascii=False, indent=2))

        # Step 4: 验证状态更新
        logger.info("\n=== Step 4: 验证状态更新 ===")
        state = await state_manager.load_state(project_id)

        logger.info(f"总章节数: {state.total_chapters}")
        logger.info(f"总字数: {state.total_words}")
        logger.info(f"Strand: {state.strand_tracker.recent_chapters}")
        logger.info(f"预警: {state.strand_tracker.warnings}")
        logger.info(f"章节元数据: {len(state.chapter_meta)} 章")

        # 验证
        assert state.total_chapters == 1, "总章节数应该为 1"
        assert len(state.chapter_meta) == 1, "应该有 1 章元数据"
        assert 1 in state.chapter_meta, "第 1 章元数据应该存在"

        chapter_meta = state.chapter_meta[1]
        logger.info(f"\n第 1 章元数据:")
        logger.info(f"  钩子: {chapter_meta.hook.type.value} ({chapter_meta.hook.strength.value})")
        logger.info(f"  Strand: {chapter_meta.strand.value}")
        logger.info(f"  爽点数量: {len(chapter_meta.cool_points)}")
        logger.info(f"  章末情绪: {chapter_meta.ending_emotion}")

        logger.success("\n✅ 端到端测试通过！")

        # 清理
        logger.info("\n=== 清理测试数据 ===")
        import os
        if os.path.exists("./data/test_storycraft.db"):
            os.remove("./data/test_storycraft.db")
            logger.info("测试数据库已删除")

    except Exception as e:
        logger.error(f"❌ 测试失败: {e}")
        import traceback
        traceback.print_exc()
        raise


if __name__ == "__main__":
    asyncio.run(test_end_to_end())
