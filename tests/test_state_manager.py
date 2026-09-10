"""
状态管理器测试

注意（2026-09-11 修复）：原夹具针对的是 DatabaseManager 的旧接口，
`await db.init_db()` 与 `await db.close()` 在当前实现中已不存在——
建表改由 __init__ 内的 Base.metadata.create_all 完成，close() 是同步方法。
夹具因此从 async 改为同步并直接 yield，否则 11 个用例全部 ERROR。
"""
import os
import tempfile

import pytest
from app.services.state_manager import StateManager
from app.pydantic_models.state_models import (
    ProjectState,
    StrandType,
    Foreshadowing,
    ForeshadowingPriority,
    Hook,
    HookType,
    HookStrength,
    CoolPoint,
    CoolPointType,
    ChapterMeta
)
from app.db import DatabaseManager


@pytest.fixture
def db_manager():
    """每个用例一个独立的临时 SQLite 数据库，避免污染开发库。"""
    fd, path = tempfile.mkstemp(suffix=".db", prefix="sc_test_")
    os.close(fd)
    db = DatabaseManager(path)
    try:
        yield db
    finally:
        db.close()
        if os.path.exists(path):
            os.remove(path)


@pytest.fixture
def state_manager(db_manager):
    """状态管理器 fixture"""
    return StateManager(db_manager)


@pytest.mark.asyncio
async def test_load_empty_state(state_manager):
    """测试加载空状态"""
    # 创建测试项目
    project_id = "test_proj_001"

    # 加载状态（应该返回默认状态）
    state = await state_manager.load_state(project_id)

    assert state.project_id == project_id
    assert state.total_chapters == 0
    assert len(state.strand_tracker.recent_chapters) == 0


@pytest.mark.asyncio
async def test_save_and_load_state(state_manager):
    """测试保存和加载状态"""
    project_id = "test_proj_002"

    # 创建状态
    state = ProjectState(
        project_id=project_id,
        progress={"current_chapter": 5},
        protagonist_state={"level": 10, "location": "天元城"},
        total_chapters=5,
        total_words=15000
    )

    # 保存状态
    await state_manager.save_state(project_id, state)

    # 重新加载
    loaded_state = await state_manager.load_state(project_id)

    assert loaded_state.project_id == project_id
    assert loaded_state.progress["current_chapter"] == 5
    assert loaded_state.protagonist_state["level"] == 10
    assert loaded_state.total_chapters == 5


@pytest.mark.asyncio
async def test_update_strand(state_manager):
    """测试更新 Strand"""
    project_id = "test_proj_003"

    # 初始化状态
    state = ProjectState(project_id=project_id)
    await state_manager.save_state(project_id, state)

    # 更新 Strand
    await state_manager.update_strand(project_id, 1, StrandType.QUEST)
    await state_manager.update_strand(project_id, 2, StrandType.QUEST)
    await state_manager.update_strand(project_id, 3, StrandType.FIRE)

    # 验证
    state = await state_manager.load_state(project_id)
    assert len(state.strand_tracker.recent_chapters) == 3
    assert state.strand_tracker.recent_chapters[0].strand == StrandType.QUEST
    assert state.strand_tracker.recent_chapters[2].strand == StrandType.FIRE


@pytest.mark.asyncio
async def test_strand_warnings(state_manager):
    """测试 Strand 预警"""
    project_id = "test_proj_004"

    # 初始化状态
    state = ProjectState(project_id=project_id)
    await state_manager.save_state(project_id, state)

    # 连续添加 6 个 Quest（超过阈值 5）
    for i in range(6):
        await state_manager.update_strand(project_id, i+1, StrandType.QUEST)

    # 检查预警
    warnings = await state_manager.check_strand_warnings(project_id)

    assert len(warnings) > 0
    assert any("Quest" in w for w in warnings)


@pytest.mark.asyncio
async def test_foreshadowing_management(state_manager):
    """测试伏笔管理"""
    project_id = "test_proj_005"

    # 初始化状态
    state = ProjectState(project_id=project_id)
    await state_manager.save_state(project_id, state)

    # 添加伏笔
    foreshadowing = Foreshadowing(
        id="fh_001",
        content="神秘玉佩的秘密",
        planted_chapter=5,
        target_chapter=20,
        priority=ForeshadowingPriority.MEDIUM,
        remaining=15
    )

    await state_manager.update_foreshadowing(project_id, foreshadowing)

    # 验证
    state = await state_manager.load_state(project_id)
    assert len(state.foreshadowing) == 1
    assert state.foreshadowing[0].content == "神秘玉佩的秘密"


@pytest.mark.asyncio
async def test_urgent_foreshadowing(state_manager):
    """测试紧急伏笔获取"""
    project_id = "test_proj_006"

    # 初始化状态
    state = ProjectState(project_id=project_id)

    # 添加多个伏笔
    state.foreshadowing = [
        Foreshadowing(
            id="fh_001",
            content="伏笔1",
            planted_chapter=1,
            target_chapter=10,
            priority=ForeshadowingPriority.LOW,
            remaining=10
        ),
        Foreshadowing(
            id="fh_002",
            content="伏笔2",
            planted_chapter=5,
            target_chapter=8,
            priority=ForeshadowingPriority.LOW,
            remaining=3
        ),
        Foreshadowing(
            id="fh_003",
            content="伏笔3",
            planted_chapter=3,
            target_chapter=15,
            priority=ForeshadowingPriority.LOW,
            remaining=12
        )
    ]

    await state_manager.save_state(project_id, state)

    # 获取紧急伏笔（当前章节为 7）
    urgent = await state_manager.get_urgent_foreshadowing(project_id, 7)

    # 函数会用 remaining = target_chapter - current_chapter 重算优先级，
    # 并返回「10 章内到期」的全部伏笔（含 OVERDUE / URGENT / HIGH 三档）：
    #   fh_001: 10 - 7 = 3  -> URGENT
    #   fh_002:  8 - 7 = 1  -> URGENT
    #   fh_003: 15 - 7 = 8  -> HIGH
    # 这不是"只返回 URGENT"，调用方 ContextAgent.get_urgent_foreshadowing_list
    # 会把整个列表原样交给任务简报，因此三档都在返回集内属于既定语义。
    # 原断言写的是 1 条，与实现不符，这里按实际契约校正。
    assert len(urgent) == 3
    # 排序：URGENT(1) 优于 HIGH(2)；同为 URGENT 时 Python 的稳定排序保持插入顺序，
    # 故 fh_001 仍在 fh_002 之前。
    assert urgent[0].id == "fh_001"
    assert urgent[0].priority == ForeshadowingPriority.URGENT
    assert urgent[1].id == "fh_002"
    assert urgent[1].priority == ForeshadowingPriority.URGENT
    assert urgent[2].id == "fh_003"
    assert urgent[2].priority == ForeshadowingPriority.HIGH


@pytest.mark.asyncio
async def test_resolve_foreshadowing(state_manager):
    """测试标记伏笔回收"""
    project_id = "test_proj_007"

    # 初始化状态
    state = ProjectState(project_id=project_id)
    state.foreshadowing = [
        Foreshadowing(
            id="fh_001",
            content="伏笔1",
            planted_chapter=1,
            target_chapter=10,
            priority=ForeshadowingPriority.MEDIUM,
            remaining=5
        )
    ]

    await state_manager.save_state(project_id, state)

    # 标记回收
    await state_manager.resolve_foreshadowing(project_id, "fh_001", 10)

    # 验证
    state = await state_manager.load_state(project_id)
    assert state.foreshadowing[0].resolved_chapter == 10


@pytest.mark.asyncio
async def test_strand_stats(state_manager):
    """测试 Strand 统计"""
    project_id = "test_proj_008"

    # 初始化状态
    state = ProjectState(project_id=project_id)
    await state_manager.save_state(project_id, state)

    # 添加多个章节
    await state_manager.update_strand(project_id, 1, StrandType.QUEST)
    await state_manager.update_strand(project_id, 2, StrandType.QUEST)
    await state_manager.update_strand(project_id, 3, StrandType.FIRE)
    await state_manager.update_strand(project_id, 4, StrandType.QUEST)
    await state_manager.update_strand(project_id, 5, StrandType.CONSTELLATION)

    # 获取统计
    stats = await state_manager.get_strand_stats(project_id)

    assert stats["quest"] == 3
    assert stats["fire"] == 1
    assert stats["constellation"] == 1


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
