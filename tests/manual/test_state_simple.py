"""
状态管理器简单测试
"""

import asyncio
import sys
import io

# 设置 UTF-8 输出
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

from app.services.state_manager import StateManager
from app.pydantic_models.state_models import (
    ProjectState,
    StrandType,
    Foreshadowing,
    ForeshadowingPriority
)
from app.db import DatabaseManager


async def test_state_manager():
    """测试状态管理器基本功能"""
    print("=" * 60)
    print("状态管理器测试")
    print("=" * 60)

    # 初始化数据库
    db = DatabaseManager("./data/test_storycraft.db")
    state_manager = StateManager(db)

    project_id = "test_proj_001"

    # 测试 1: 创建和保存状态
    print("\n测试 1: 创建和保存状态")
    state = ProjectState(
        project_id=project_id,
        progress={"current_chapter": 5},
        protagonist_state={"level": 10, "location": "天元城"},
        total_chapters=5,
        total_words=15000
    )

    await state_manager.save_state(project_id, state)
    print("[OK] 状态保存成功")

    # 测试 2: 加载状态
    print("\n测试 2: 加载状态")
    loaded_state = await state_manager.load_state(project_id)
    print(f"[OK] 加载成功: 当前章节 {loaded_state.progress.get('current_chapter')}")
    print(f"   主角等级: {loaded_state.protagonist_state.get('level')}")

    # 测试 3: 更新 Strand
    print("\n测试 3: 更新 Strand")
    await state_manager.update_strand(project_id, 1, StrandType.QUEST)
    await state_manager.update_strand(project_id, 2, StrandType.QUEST)
    await state_manager.update_strand(project_id, 3, StrandType.FIRE)
    await state_manager.update_strand(project_id, 4, StrandType.QUEST)

    state = await state_manager.load_state(project_id)
    print(f"[OK] Strand 更新成功: 共 {len(state.strand_tracker.recent_chapters)} 条记录")
    print(f"   Quest 连续: {state.strand_tracker.quest_streak} 章")
    print(f"   Fire 断档: {state.strand_tracker.fire_gap} 章")

    # 测试 4: Strand 预警
    print("\n测试 4: Strand 预警")
    # 连续添加 6 个 Quest（超过阈值 5）
    for i in range(5, 11):
        await state_manager.update_strand(project_id, i, StrandType.QUEST)

    warnings = await state_manager.check_strand_warnings(project_id)
    if warnings:
        print(f"[OK] 预警触发: {len(warnings)} 条")
        for w in warnings:
            print(f"   {w}")
    else:
        print("[WARN] 未触发预警")

    # 测试 5: 伏笔管理
    print("\n测试 5: 伏笔管理")
    foreshadowing = Foreshadowing(
        id="fh_001",
        content="神秘玉佩的秘密",
        planted_chapter=5,
        target_chapter=20,
        priority=ForeshadowingPriority.MEDIUM,
        remaining=15
    )

    await state_manager.update_foreshadowing(project_id, foreshadowing)
    print("[OK] 伏笔添加成功")

    # 测试 6: 获取紧急伏笔
    print("\n测试 6: 获取紧急伏笔")
    # 添加一个紧急伏笔
    urgent_foreshadowing = Foreshadowing(
        id="fh_002",
        content="即将到来的危机",
        planted_chapter=10,
        target_chapter=15,
        priority=ForeshadowingPriority.URGENT,
        remaining=3
    )
    await state_manager.update_foreshadowing(project_id, urgent_foreshadowing)

    urgent_list = await state_manager.get_urgent_foreshadowing(project_id, 12)
    print(f"[OK] 紧急伏笔: {len(urgent_list)} 条")
    for f in urgent_list:
        print(f"   [{f.priority.value}] {f.content} (剩余 {f.remaining} 章)")

    # 测试 7: Strand 统计
    print("\n测试 7: Strand 统计")
    stats = await state_manager.get_strand_stats(project_id)
    print(f"[OK] 统计结果:")
    print(f"   Quest: {stats['quest']} 章")
    print(f"   Fire: {stats['fire']} 章")
    print(f"   Constellation: {stats['constellation']} 章")

    print("\n" + "=" * 60)
    print("所有测试完成！")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(test_state_manager())
