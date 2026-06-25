#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
测试新的 ProjectManager（使用 SQLite）
"""
import sys
import os
import requests
import json

# 设置控制台编码为 UTF-8
if sys.platform == 'win32':
    os.system('chcp 65001 > nul')
    sys.stdout.reconfigure(encoding='utf-8')

BASE_URL = "http://localhost:8000/api/v1"

print("=" * 60)
print("测试新的 ProjectManager（SQLite 版本）")
print("=" * 60)

# 1. 测试创建项目
print("\n[1/4] 测试创建项目...")
response = requests.post(f"{BASE_URL}/projects", json={
    "title": "SQLite 测试项目",
    "description": "测试使用 SQLite 存储的项目",
    "config": {
        "genre": "玄幻",
        "plot_tags": ["冒险", "成长"],
        "emotion_tags": ["热血"],
        "time_setting": "古代",
        "world_setting": "修仙世界",
        "max_tokens": 2000,
        "temperature": 0.8
    }
})

if response.status_code == 200:
    project = response.json()
    project_id = project["project_id"]
    print(f"✓ 项目创建成功: {project_id}")
    print(f"  - 标题: {project['title']}")
    print(f"  - 状态: {project['status']}")
else:
    print(f"✗ 创建失败: {response.status_code}")
    print(f"  错误: {response.text}")
    sys.exit(1)

# 2. 测试获取项目详情
print("\n[2/4] 测试获取项目详情...")
response = requests.get(f"{BASE_URL}/projects/{project_id}")
if response.status_code == 200:
    project_detail = response.json()
    print(f"✓ 获取成功")
    print(f"  - 标题: {project_detail['project']['title']}")
    print(f"  - 人物数量: {project_detail['character_count']}")
    print(f"  - 章节数量: {project_detail['chapter_count']}")
    print(f"  - 进度: {project_detail['progress']}%")
else:
    print(f"✗ 获取失败: {response.status_code}")

# 3. 测试获取项目列表
print("\n[3/4] 测试获取项目列表...")
response = requests.get(f"{BASE_URL}/projects")
if response.status_code == 200:
    projects = response.json()
    print(f"✓ 获取成功，共 {len(projects)} 个项目")
    # 显示最新的 3 个项目
    for i, proj in enumerate(projects[:3]):
        print(f"  {i+1}. {proj['project']['title']} ({proj['project']['status']})")
else:
    print(f"✗ 获取失败: {response.status_code}")

# 4. 验证数据库中的数据
print("\n[4/4] 验证 SQLite 数据库...")
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from app.db import DatabaseManager, Project as DBProject

db = DatabaseManager(db_path="./data/storycraft.db")
with db.get_session() as session:
    db_project = session.query(DBProject).filter_by(project_id=project_id).first()
    if db_project:
        print(f"✓ 数据库验证成功")
        print(f"  - 项目 ID: {db_project.project_id}")
        print(f"  - 标题: {db_project.title}")
        print(f"  - 用户 ID: {db_project.user_id}")
        print(f"  - 状态: {db_project.status}")
    else:
        print(f"✗ 数据库中未找到项目")

print("\n" + "=" * 60)
print("测试完成！")
print("=" * 60)
