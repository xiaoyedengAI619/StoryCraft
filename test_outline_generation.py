#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
测试大纲生成完整流程
"""
import asyncio
import sys
from dotenv import load_dotenv

# 设置 UTF-8 输出
if sys.platform == 'win32':
    sys.stdout.reconfigure(encoding='utf-8')

# 加载环境变量
load_dotenv()

from app.db import DatabaseManager
from app.ai_core.llm_client import LLMClient
from app.services.outline_generator import OutlineGenerator
from app.models.project import ProjectConfig, GenreType, TimeSettingType

async def test_outline_generation():
    print("=" * 60)
    print("测试大纲生成完整流程")
    print("=" * 60)

    # 初始化
    db = DatabaseManager(db_path="./data/test_storycraft.db")
    llm_client = LLMClient()
    outline_gen = OutlineGenerator(db, llm_client)

    # 创建测试项目配置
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

    # 生成大纲
    print("\n开始生成大纲...")
    try:
        result = await outline_gen.generate_outline(
            project_id="test_project_001",
            config=config,
            num_chapters=10
        )

        print("\n✓ 大纲生成成功！")
        print(f"\n大纲 ID: {result['outline_id']}")
        print(f"标题: {result['title']}")
        print(f"主题: {result['theme']}")
        print(f"核心冲突: {result['core_conflict']}")
        print(f"\n主要人物数量: {len(result.get('main_characters', []))}")
        print(f"章节规划数量: {len(result.get('sections', []))}")

        # 显示第一个人物
        if result.get('main_characters'):
            char = result['main_characters'][0]
            print(f"\n第一个人物:")
            print(f"  名字: {char.get('name')}")
            print(f"  角色: {char.get('role')}")
            print(f"  简介: {char.get('brief')}")

        # 显示第一章
        if result.get('sections'):
            section = result['sections'][0]
            print(f"\n第一卷:")
            print(f"  标题: {section.get('title')}")
            print(f"  主题: {section.get('theme')}")
            if section.get('chapters'):
                chapter = section['chapters'][0]
                print(f"\n  第一章:")
                print(f"    标题: {chapter.get('title')}")
                print(f"    目标: {chapter.get('goal')}")
                print(f"    冲突: {chapter.get('conflict')}")

    except Exception as e:
        print(f"\n✗ 大纲生成失败: {e}")
        import traceback
        traceback.print_exc()

    print("\n" + "=" * 60)

if __name__ == "__main__":
    asyncio.run(test_outline_generation())
