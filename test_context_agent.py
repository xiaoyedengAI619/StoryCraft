#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
测试 Context Agent
"""
import sys
import os
import asyncio
import json
from pathlib import Path

# 设置控制台编码为 UTF-8
if sys.platform == 'win32':
    os.system('chcp 65001 > nul')
    sys.stdout.reconfigure(encoding='utf-8')

# 添加项目根目录到路径
project_root = Path(__file__).parent
sys.path.insert(0, str(project_root))

from app.db import DatabaseManager
from app.services.project_manager import ProjectManager
from app.services.entity_manager import EntityManager
from app.services.state_manager import StateManager
from app.services.context_agent import ContextAgent
from app.ai_core.rag_engine import RAGEngine

async def test_context_agent():
    print("=" * 60)
    print("测试 Context Agent")
    print("=" * 60)

    # 初始化所有依赖
    print("\n[1/3] 初始化依赖...")
    db = DatabaseManager(db_path="./data/storycraft.db")
    rag_engine = RAGEngine(chroma_path="./data/chroma")

    project_manager = ProjectManager(
        db_manager=db,
        rag_engine=rag_engine
    )

    entity_manager = EntityManager(db_manager=db)
    state_manager = StateManager(db_manager=db)

    context_agent = ContextAgent(
        db_manager=db,
        project_manager=project_manager,
        entity_manager=entity_manager,
        state_manager=state_manager,
        rag_engine=rag_engine
    )
    print("✓ 依赖初始化完成")

    # 使用已存在的项目
    project_id = "proj_a3eb00ff"
    chapter_number = 1

    # 生成创作任务书
    print(f"\n[2/3] 生成第 {chapter_number} 章的创作任务书...")
    writing_brief = await context_agent.generate_writing_brief(
        project_id=project_id,
        chapter_number=chapter_number
    )
    print("✓ 创作任务书生成完成")

    # 显示任务书内容
    print(f"\n[3/3] 创作任务书内容:")
    print("\n" + "=" * 60)
    print("【任务书 - 9个板块】")
    print("=" * 60)

    task_brief = writing_brief["task_brief"]

    print("\n1. 本章核心任务:")
    print(f"  - 目标: {task_brief['core_mission']['goal']}")
    print(f"  - 阻力: {task_brief['core_mission']['obstacle']}")
    print(f"  - 代价: {task_brief['core_mission']['cost']}")
    print(f"  - 冲突: {task_brief['core_mission']['conflict_summary']}")

    print("\n2. 接住上章:")
    print(f"  - 上章钩子: {task_brief['previous_chapter_hook']['last_hook']}")
    print(f"  - 读者期待: {task_brief['previous_chapter_hook']['reader_expectation']}")
    print(f"  - 开头建议: {task_brief['previous_chapter_hook']['opening_suggestion']}")

    print("\n3. 出场角色:")
    for char in task_brief['characters'][:2]:  # 只显示前2个
        print(f"  - {char['name']}:")
        print(f"    状态: {char['current_state']}")
        print(f"    关系: {len(char['relationships'])} 个")

    print("\n4. 场景约束:")
    print(f"  - 地点: {task_brief['scene_constraints']['location']}")
    print(f"  - 环境: {task_brief['scene_constraints']['environment']}")

    print("\n5. 时间约束:")
    print(f"  - 本章时间锚点: {task_brief['time_constraints']['this_chapter_anchor']}")
    print(f"  - 允许跨度: {task_brief['time_constraints']['allowed_span']}")

    print("\n6. 风格指导:")
    print(f"  - 章节类型: {task_brief['style_guide']['chapter_type']}")
    print(f"  - 建议: {task_brief['style_guide']['suggestion']}")

    print("\n7. 连续性与伏笔:")
    print(f"  - 必须处理伏笔: {len(task_brief['continuity']['must_handle_foreshadowing'])} 个")
    print(f"  - 可选伏笔: {len(task_brief['continuity']['optional_foreshadowing'])} 个")

    print("\n8. 追读力策略:")
    print(f"  - 钩子类型: {task_brief['reading_power']['hook_type']}")
    print(f"  - 钩子强度: {task_brief['reading_power']['hook_strength']}")

    print("\n9. 节奏控制:")
    print(f"  - 本章重点: {task_brief['pacing_control']['strand_focus']}")
    print(f"  - 节奏统计: {task_brief['pacing_control']['strand_stats']}")

    print("\n" + "=" * 60)
    print("【写作合同】")
    print("=" * 60)

    contract = writing_brief["writing_contract"]
    print(f"目标: {contract['goal']}")
    print(f"阻力: {contract['obstacle']}")
    print(f"核心冲突: {contract['core_conflict']}")
    print(f"开头类型: {contract['opening_type']}")

    print("\n" + "=" * 60)
    print("【执行包】")
    print("=" * 60)

    execution = writing_brief["execution_package"]
    print(f"章节节拍:")
    for key, value in execution['beat_structure'].items():
        print(f"  - {key}: {value}")

    print(f"\n禁止事项: {len(execution['forbidden'])} 项")
    print(f"终检清单: {len(execution['final_checklist']['must_satisfy'])} 项")

    # 保存完整任务书到文件
    print("\n" + "=" * 60)
    print("保存完整任务书到文件...")
    with open("writing_brief_sample.json", "w", encoding="utf-8") as f:
        json.dump(writing_brief, f, ensure_ascii=False, indent=2)
    print("✓ 已保存到: writing_brief_sample.json")

    print("\n" + "=" * 60)
    print("测试完成！")
    print("=" * 60)

if __name__ == "__main__":
    asyncio.run(test_context_agent())
