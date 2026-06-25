#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
测试大纲生成完整流程（使用 OverallOutlineGenerator）
"""
import asyncio
import sys
from dotenv import load_dotenv

if sys.platform == 'win32':
    sys.stdout.reconfigure(encoding='utf-8')

load_dotenv()

from app.db import DatabaseManager
from app.llm.llm_client import LLMClient
from app.services.overall_outline_generator import OverallOutlineGenerator
from app.pydantic_models.project import ProjectConfig, GenreType, TimeSettingType


async def test_outline_generation():
    print("=" * 60)
    print("测试大纲生成完整流程 (Layer 1: OverallOutlineGenerator)")
    print("=" * 60)

    db = DatabaseManager(db_path="./data/test_storycraft.db")
    llm_client = LLMClient()
    outline_gen = OverallOutlineGenerator(llm_client=llm_client, db_manager=db)

    config = ProjectConfig(
        genre=GenreType.XUANHUAN,
        plot_tags=["修仙", "热血", "复仇"],
        emotion_tags=["励志", "成长"],
        time_setting=TimeSettingType.ALTERNATE,
        world_setting="一个修仙者遍布的世界，分为凡人界、修仙界、仙界三个层次"
    )

    print("\n项目配置:")
    print(f"  题材: {config.genre}")
    print(f"  情节标签: {', '.join(config.plot_tags)}")
    print(f"  情感标签: {', '.join(config.emotion_tags)}")
    print(f"  时代设定: {config.time_setting}")

    print("\n开始生成大纲...")
    try:
        result = await outline_gen.generate(
            project_id="test_project_001",
            config=config,
        )

        print("\n✓ 大纲生成成功！")
        print(f"标题: {result.get('title')}")
        print(f"主题: {result.get('theme')}")
        print(f"核心冲突: {result.get('core_conflict')}")

        main_characters = result.get('main_characters', [])
        print(f"\n主要人物数量: {len(main_characters)}")

        if main_characters:
            char = main_characters[0]
            print(f"第一个人物: {char.get('name')} ({char.get('role')})")

    except Exception as e:
        print(f"\n✗ 大纲生成失败: {e}")
        import traceback
        traceback.print_exc()

    print("\n" + "=" * 60)


if __name__ == "__main__":
    asyncio.run(test_outline_generation())
