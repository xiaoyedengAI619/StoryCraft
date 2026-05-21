#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
测试完整的 API 路由系统
"""
import sys
import os
import asyncio
import httpx
from pathlib import Path

# 设置控制台编码为 UTF-8
if sys.platform == 'win32':
    os.system('chcp 65001 > nul')
    sys.stdout.reconfigure(encoding='utf-8')

BASE_URL = "http://localhost:8000"


async def test_api_routes():
    print("=" * 60)
    print("测试 StoryCraft API 路由系统")
    print("=" * 60)

    async with httpx.AsyncClient(timeout=30.0) as client:
        # 1. 健康检查
        print("\n[1/7] 测试健康检查...")
        try:
            response = await client.get(f"{BASE_URL}/health")
            if response.status_code == 200:
                data = response.json()
                print(f"✓ 健康检查通过")
                print(f"  版本: {data.get('version')}")
                print(f"  状态: {data.get('status')}")
            else:
                print(f"× 健康检查失败: {response.status_code}")
        except Exception as e:
            print(f"× 健康检查失败: {e}")

        # 2. 获取项目列表
        print("\n[2/7] 测试获取项目列表...")
        try:
            response = await client.get(f"{BASE_URL}/api/v1/projects")
            if response.status_code == 200:
                data = response.json()
                if data.get("success"):
                    projects = data.get("data", [])
                    print(f"✓ 获取项目列表成功: {len(projects)} 个项目")
                else:
                    print(f"× 获取项目列表失败: {data}")
            else:
                print(f"× 获取项目列表失败: {response.status_code}")
        except Exception as e:
            print(f"× 获取项目列表失败: {e}")

        # 3. 创建项目
        print("\n[3/7] 测试创建项目...")
        try:
            project_data = {
                "title": "API 测试项目",
                "description": "测试新的 API 路由系统",
                "config": {
                    "genre": "玄幻",
                    "tags": ["热血", "冒险"],
                    "emotion_tags": ["热血"],
                    "time_setting": "古代",
                    "world_setting": "修仙世界",
                    "power_system": "境界体系"
                }
            }
            response = await client.post(
                f"{BASE_URL}/api/v1/projects",
                json=project_data
            )
            if response.status_code == 200:
                data = response.json()
                if data.get("success"):
                    project_data = data.get("data", {})
                    # 兼容不同的响应格式
                    project_id = project_data.get("project_id") or project_data.get("project", {}).get("project_id")
                    if project_id:
                        print(f"✓ 创建项目成功: {project_id}")
                        print(f"  标题: {project_data.get('title', project_data.get('project', {}).get('title', 'N/A'))}")
                    else:
                        print(f"× 创建项目失败: 响应中没有 project_id")
                        print(f"  响应数据: {project_data}")
                        return
                else:
                    print(f"× 创建项目失败: {data}")
                    return
            else:
                print(f"× 创建项目失败: {response.status_code}")
                return
        except Exception as e:
            print(f"× 创建项目失败: {e}")
            return

        # 4. 生成大纲
        print("\n[4/7] 测试生成大纲...")
        try:
            response = await client.post(
                f"{BASE_URL}/api/v1/outlines/projects/{project_id}/generate",
                json={"num_chapters": 5}
            )
            if response.status_code == 200:
                data = response.json()
                if data.get("success"):
                    outline_id = data["data"]["outline_id"]
                    print(f"✓ 生成大纲成功: {outline_id}")
                    print(f"  标题: {data['data'].get('title', 'N/A')}")
                else:
                    print(f"× 生成大纲失败: {data}")
            else:
                print(f"× 生成大纲失败: {response.status_code}")
                print(f"  响应: {response.text}")
        except Exception as e:
            print(f"× 生成大纲失败: {e}")

        # 5. 获取实体列表
        print("\n[5/7] 测试获取实体列表...")
        try:
            response = await client.get(
                f"{BASE_URL}/api/v1/entities/projects/{project_id}"
            )
            if response.status_code == 200:
                data = response.json()
                if data.get("success"):
                    entities = data.get("data", [])
                    print(f"✓ 获取实体列表成功: {len(entities)} 个实体")
                else:
                    print(f"× 获取实体列表失败: {data}")
            else:
                print(f"× 获取实体列表失败: {response.status_code}")
        except Exception as e:
            print(f"× 获取实体列表失败: {e}")

        # 6. 获取项目状态
        print("\n[6/7] 测试获取项目状态...")
        try:
            response = await client.get(
                f"{BASE_URL}/api/v1/states/projects/{project_id}"
            )
            if response.status_code == 200:
                data = response.json()
                if data.get("success"):
                    state = data.get("data", {})
                    print(f"✓ 获取项目状态成功")
                    print(f"  当前章节: {state.get('current_chapter', 0)}")
                else:
                    print(f"× 获取项目状态失败: {data}")
            else:
                print(f"× 获取项目状态失败: {response.status_code}")
        except Exception as e:
            print(f"× 获取项目状态失败: {e}")

        # 7. 获取章节列表
        print("\n[7/7] 测试获取章节列表...")
        try:
            response = await client.get(
                f"{BASE_URL}/api/v1/chapters/projects/{project_id}"
            )
            if response.status_code == 200:
                data = response.json()
                if data.get("success"):
                    chapters = data.get("data", [])
                    print(f"✓ 获取章节列表成功: {len(chapters)} 个章节")
                else:
                    print(f"× 获取章节列表失败: {data}")
            else:
                print(f"× 获取章节列表失败: {response.status_code}")
        except Exception as e:
            print(f"× 获取章节列表失败: {e}")

    print("\n" + "=" * 60)
    print("测试完成！")
    print("=" * 60)


if __name__ == "__main__":
    print("请确保后端服务已启动（python app/api/main.py）")
    print("开始测试...")

    asyncio.run(test_api_routes())
