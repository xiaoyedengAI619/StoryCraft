#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
测试数据库初始化
"""
import sys
import os
from pathlib import Path

# 设置控制台编码为 UTF-8
if sys.platform == 'win32':
    os.system('chcp 65001 > nul')
    sys.stdout.reconfigure(encoding='utf-8')

# 添加项目根目录到路径
project_root = Path(__file__).parent
sys.path.insert(0, str(project_root))

from app.db import DatabaseManager, Project, Entity, Chapter

print("=" * 60)
print("测试 SQLite 数据库初始化")
print("=" * 60)

# 1. 初始化数据库
print("\n[1/4] 初始化数据库...")
db = DatabaseManager(db_path="./data/storycraft.db")
print("✓ 数据库初始化成功")

# 2. 测试创建项目
print("\n[2/4] 测试创建项目...")
with db.get_session() as session:
    project = Project(
        project_id="test_proj_001",
        user_id="test_user",
        title="测试项目",
        description="这是一个测试项目",
        status="created",
        config={
            "genre": "玄幻",
            "time_setting": "古代"
        }
    )
    session.add(project)
print("✓ 项目创建成功")

# 3. 测试查询项目
print("\n[3/4] 测试查询项目...")
with db.get_session() as session:
    project = session.query(Project).filter_by(project_id="test_proj_001").first()
    if project:
        print(f"✓ 查询成功: {project.title}")
        print(f"  - 项目 ID: {project.project_id}")
        print(f"  - 用户 ID: {project.user_id}")
        print(f"  - 状态: {project.status}")
        print(f"  - 配置: {project.config}")
    else:
        print("✗ 查询失败")

# 4. 测试创建实体
print("\n[4/4] 测试创建实体...")
with db.get_session() as session:
    entity = Entity(
        entity_id="char_001",
        project_id="test_proj_001",
        entity_type="character",
        name="张三",
        description="主角",
        attributes={"age": 20, "gender": "male"}
    )
    session.add(entity)
print("✓ 实体创建成功")

# 5. 测试查询实体
print("\n[5/5] 测试查询实体...")
with db.get_session() as session:
    entities = session.query(Entity).filter_by(project_id="test_proj_001").all()
    print(f"✓ 找到 {len(entities)} 个实体")
    for entity in entities:
        print(f"  - {entity.name} ({entity.entity_type})")

print("\n" + "=" * 60)
print("数据库测试完成！")
print("=" * 60)
