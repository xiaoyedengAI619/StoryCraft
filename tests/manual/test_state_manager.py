#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
测试 StateManager
"""
import sys
import os
import asyncio
from pathlib import Path

# 设置控制台编码为 UTF-8
if sys.platform == 'win32':
    os.system('chcp 65001 > nul')
    sys.stdout.reconfigure(encoding='utf-8')

# 添加项目根目录到路径
project_root = Path(__file__).parent
sys.path.insert(0, str(project_root))

from app.db import DatabaseManager
from app.services.state_manager import StateManager

async def test_state_manager():
    print("=" * 60)
    print("测试 StateManager")
    print("=" * 60)

    # 初始化
    db = DatabaseManager(db_path="./data/storycraft.db")
    state_manager = StateManager(db_manager=db)

    project_id = "test_proj_001"

    # 1. 获取项目状态
    print("\n[1/8] 测试获取项目状态...")
    state = await state_manager.get_project_state(project_id)
    if state:
        print(f"✓ 项目状态:")
        print(f"  - 当前章节: {state['current_chapter']}")
        print(f"  - 人物状态: {len(state['characters_state'])} 个")
        print(f"  - 节奏统计: {state['strand_stats']}")
    else:
        print("✗ 项目状态不存在")

    # 2. 更新当前章节
    print("\n[2/8] 测试更新当前章节...")
    await state_manager.update_current_chapter(project_id, 5)
    print("✓ 当前章节更新为第 5 章")

    # 3. 更新人物状态
    print("\n[3/8] 测试更新人物状态...")
    await state_manager.update_character_state(
        project_id=project_id,
        character_id="char_0dd6895a",  # 李明
        state_updates={
            "location": "天剑峰",
            "emotion": "兴奋",
            "cultivation": "金丹期"
        }
    )
    print("✓ 人物状态更新成功")

    # 4. 获取人物状态
    print("\n[4/8] 测试获取人物状态...")
    char_state = await state_manager.get_character_state(project_id, "char_0dd6895a")
    print(f"✓ 人物状态:")
    for key, value in char_state.items():
        print(f"  - {key}: {value}")

    # 5. 更新世界状态
    print("\n[5/8] 测试更新世界状态...")
    await state_manager.update_world_state(
        project_id=project_id,
        world_updates={
            "current_season": "春季",
            "major_event": "宗门大比即将开始"
        }
    )
    print("✓ 世界状态更新成功")

    # 6. 埋伏笔
    print("\n[6/8] 测试埋伏笔...")
    foreshadow_id = await state_manager.plant_foreshadowing(
        project_id=project_id,
        chapter_number=5,
        description="主角在山洞中发现了一块神秘玉佩"
    )
    print(f"✓ 伏笔已埋下: {foreshadow_id}")

    # 7. 查看未回收伏笔
    print("\n[7/8] 测试查看未回收伏笔...")
    unresolved = await state_manager.list_unresolved_foreshadowing(project_id)
    print(f"✓ 未回收伏笔: {len(unresolved)} 个")
    for f in unresolved:
        print(f"  - 第 {f['planted_chapter']} 章: {f['description']}")

    # 8. 更新节奏统计并检查平衡
    print("\n[8/8] 测试节奏统计...")
    await state_manager.update_strand_stats(project_id, "quest", 3)
    await state_manager.update_strand_stats(project_id, "fire", 1)
    await state_manager.update_strand_stats(project_id, "constellation", 1)

    balance = await state_manager.check_strand_balance(project_id)
    print(f"✓ 节奏统计:")
    print(f"  - Quest: {balance['ratios']['quest']}")
    print(f"  - Fire: {balance['ratios']['fire']}")
    print(f"  - Constellation: {balance['ratios']['constellation']}")
    print(f"  - 平衡状态: {'✓ 平衡' if balance['balanced'] else '✗ 不平衡'}")
    if balance['warnings']:
        print(f"  - 警告:")
        for warning in balance['warnings']:
            print(f"    - {warning}")

    print("\n" + "=" * 60)
    print("测试完成！")
    print("=" * 60)

if __name__ == "__main__":
    asyncio.run(test_state_manager())
