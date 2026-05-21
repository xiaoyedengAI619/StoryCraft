#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
测试 EntityManager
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
from app.services.entity_manager import EntityManager

async def test_entity_manager():
    print("=" * 60)
    print("测试 EntityManager")
    print("=" * 60)

    # 初始化
    db = DatabaseManager(db_path="./data/storycraft.db")
    entity_manager = EntityManager(db_manager=db)

    project_id = "test_proj_001"

    # 1. 创建人物实体
    print("\n[1/7] 测试创建人物实体...")
    char_id = await entity_manager.create_entity(
        project_id=project_id,
        entity_type="character",
        name="李明",
        description="主角，修仙者",
        attributes={"age": 20, "gender": "male", "cultivation": "筑基期"},
        first_appearance_chapter=1
    )
    print(f"✓ 人物创建成功: {char_id}")

    # 2. 添加别名
    print("\n[2/7] 测试添加别名...")
    await entity_manager.add_alias(char_id, "老李", "朋友之间的称呼")
    await entity_manager.add_alias(char_id, "李师兄", "同门师弟的称呼")
    print("✓ 别名添加成功")

    # 3. 解析别名
    print("\n[3/7] 测试解析别名...")
    resolved_id = await entity_manager.resolve_alias(project_id, "老李")
    print(f"✓ 别名解析: '老李' -> {resolved_id}")
    assert resolved_id == char_id, "别名解析失败"

    # 4. 创建第二个人物
    print("\n[4/7] 测试创建第二个人物...")
    char2_id = await entity_manager.create_entity(
        project_id=project_id,
        entity_type="character",
        name="王芳",
        description="女主角",
        attributes={"age": 19, "gender": "female", "cultivation": "练气期"},
        first_appearance_chapter=2
    )
    print(f"✓ 人物创建成功: {char2_id}")

    # 5. 创建关系
    print("\n[5/7] 测试创建关系...")
    rel_id = await entity_manager.create_relationship(
        project_id=project_id,
        entity_a_id=char_id,
        entity_b_id=char2_id,
        relationship_type="friend",
        strength=0.6,
        description="青梅竹马"
    )
    print(f"✓ 关系创建成功: {rel_id}")

    # 6. 记录状态变化
    print("\n[6/7] 测试记录状态变化...")
    await entity_manager.record_state_change(
        entity_id=char_id,
        chapter_id="chap_001",
        change_type="location",
        old_value="青云宗",
        new_value="天剑峰",
        description="前往天剑峰修炼"
    )
    await entity_manager.record_state_change(
        entity_id=char_id,
        chapter_id="chap_001",
        change_type="cultivation",
        old_value="筑基期",
        new_value="金丹期",
        description="突破到金丹期"
    )
    print("✓ 状态变化记录成功")

    # 7. 获取实体详情
    print("\n[7/7] 测试获取实体详情...")
    entity = await entity_manager.get_entity(char_id)
    print(f"✓ 实体详情:")
    print(f"  - 名称: {entity['name']}")
    print(f"  - 类型: {entity['entity_type']}")
    print(f"  - 描述: {entity['description']}")
    print(f"  - 别名: {', '.join([a['alias'] for a in entity['aliases']])}")

    # 获取关系
    relationships = await entity_manager.get_entity_relationships(char_id)
    print(f"  - 关系数量: {len(relationships)}")
    for rel in relationships:
        print(f"    - {rel['relationship_type']}: {rel['other_entity']['name']}")

    # 获取当前状态
    current_state = await entity_manager.get_entity_current_state(char_id)
    print(f"  - 当前状态:")
    for key, value in current_state.items():
        print(f"    - {key}: {value}")

    print("\n" + "=" * 60)
    print("测试完成！")
    print("=" * 60)

if __name__ == "__main__":
    asyncio.run(test_entity_manager())
