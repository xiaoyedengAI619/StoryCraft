#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
API 测试脚本 - 测试后端 API 是否正常工作
"""

import requests
import json

BASE_URL = "http://localhost:8000"

def test_api():
    """测试 API 端点"""

    print("=" * 60)
    print("StoryCraft API 测试")
    print("=" * 60)

    # 1. 测试健康检查
    print("\n[1/5] 测试健康检查...")
    try:
        response = requests.get(f"{BASE_URL}/docs")
        if response.status_code == 200:
            print("✓ API 文档可访问")
        else:
            print(f"× API 文档访问失败: {response.status_code}")
    except Exception as e:
        print(f"× 连接失败: {e}")
        return

    # 2. 测试获取项目列表
    print("\n[2/5] 测试获取项目列表...")
    try:
        response = requests.get(f"{BASE_URL}/api/v1/projects")
        if response.status_code == 200:
            projects = response.json()
            print(f"✓ 获取项目列表成功，共 {len(projects)} 个项目")
            if projects:
                print(f"  第一个项目: {projects[0]['project']['title']}")
        else:
            print(f"× 获取项目列表失败: {response.status_code}")
            print(f"  错误信息: {response.text}")
    except Exception as e:
        print(f"× 请求失败: {e}")

    # 3. 测试创建项目
    print("\n[3/5] 测试创建项目...")
    try:
        project_data = {
            "title": "测试项目",
            "description": "这是一个测试项目",
            "config": {
                "genre": "玄幻",
                "plot_tags": ["adventure", "growth"],
                "emotion_tags": ["passion", "friendship"],
                "time_setting": "古代",
                "world_setting": "修仙世界",
                "custom_rules": "主角不能轻易死亡",
                "max_tokens": 2000,
                "temperature": 0.8
            }
        }

        response = requests.post(
            f"{BASE_URL}/api/v1/projects",
            json=project_data
        )

        if response.status_code == 200:
            project = response.json()
            project_id = project['project']['project_id']
            print(f"✓ 创建项目成功: {project_id}")
            print(f"  项目标题: {project['project']['title']}")

            # 4. 测试获取项目详情
            print("\n[4/5] 测试获取项目详情...")
            response = requests.get(f"{BASE_URL}/api/v1/projects/{project_id}")
            if response.status_code == 200:
                project_detail = response.json()
                print(f"✓ 获取项目详情成功")
                print(f"  人物数量: {project_detail['character_count']}")
                print(f"  章节数量: {project_detail['chapter_count']}")
                print(f"  进度: {project_detail['progress']}%")
            else:
                print(f"× 获取项目详情失败: {response.status_code}")

            # 5. 测试创建人物
            print("\n[5/5] 测试创建人物...")
            character_data = {
                "character_id": "char_test_001",
                "name": "林枫",
                "role": "protagonist",
                "age": 18,
                "gender": "male",
                "appearance": "英俊少年，剑眉星目",
                "personality": "坚韧不拔，重情重义",
                "background": "出身平凡，意外获得修仙机缘",
                "abilities": ["剑法", "炼丹"],
                "relationships": {}
            }

            response = requests.post(
                f"{BASE_URL}/api/v1/projects/{project_id}/character",
                json=character_data
            )

            if response.status_code == 200:
                character = response.json()
                print(f"✓ 创建人物成功: {character['name']}")
                print(f"  角色: {character['role']}")
            else:
                print(f"× 创建人物失败: {response.status_code}")
                print(f"  错误信息: {response.text}")

        else:
            print(f"× 创建项目失败: {response.status_code}")
            print(f"  错误信息: {response.text}")

    except Exception as e:
        print(f"× 请求失败: {e}")

    print("\n" + "=" * 60)
    print("测试完成")
    print("=" * 60)

if __name__ == "__main__":
    test_api()
