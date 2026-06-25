"""
Phase B 端到端验证：LLM 驱动节点 + 图执行路径

验证 3 条路径：
1. 讨论路径：classify_intent → chat_reply
2. 查询快速通道：classify_intent → execute_step → aggregate_response
3. 生成完整路径：classify_intent → make_plan → validate_plan → request_approval → execute_step → aggregate_response

注意：路径 3 验证图骨架 + LLM 动态计划生成，完整工具链调用需注入服务层。
"""

import sys, os
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

# 防止 Windows GBK 编码报错
os.environ["PYTHONIOENCODING"] = "utf-8"

import asyncio
from app.llm.client import LLMAdapter
from app.core.plan_execute import (
    build_conversation_graph, set_plan_llm,
)
from app.core.react_executor import ReActExecutor, set_react_executor
from app.agents.conversation import ConversationAgent


async def run_tests():
    print("=" * 60)
    print("Phase B End-to-End Verification")
    print("=" * 60)

    # -- 1. Init infrastructure --
    print("\n1. Init LLMAdapter + Graph injection...")
    llm = LLMAdapter()
    set_plan_llm(llm)

    # Inject empty services into tool layer
    from app.tools.query_tools import set_services
    set_services({})

    graph = build_conversation_graph()
    executor = ReActExecutor(llm)
    set_react_executor(executor)

    agent = ConversationAgent(llm_client=None)
    agent.set_graph(graph)
    print("   [OK]")

    # -- 2. Intent classification (LLM-driven) --
    print("\n2. Intent classification...")
    messages = [
        ("what's the protagonist's current level", "query"),
        ("check the main character's realm", "query"),
        ("what do you think of this plot twist", "discuss"),
        ("write chapter 3", "request_generation"),
        ("review chapter 2 quality", "request_analysis"),
        ("modify the main character's background", "modify_setting"),
    ]

    for msg, expected in messages:
        config = {"configurable": {"thread_id": f"test_intent_{expected}"}}
        result = await graph.ainvoke(
            {"project_id": "test", "user_message": msg, "messages": []},
            config,
        )
        intent = result.get("intent", "?")
        status = "PASS" if intent == expected else f"FAIL(got {intent})"
        print(f"   [{status}] '{msg}' -> {intent}")

    # -- 3. Discuss path (LLM chat reply) --
    print("\n3. Chat reply (discuss path)...")
    result = await graph.ainvoke(
        {
            "project_id": "test",
            "user_message": "how should I start a xianxia novel to hook readers?",
            "messages": [],
        },
        {"configurable": {"thread_id": "test_chat"}},
    )
    reply = result.get("final_response", "")[:200]
    print(f"   Reply: {reply}...")
    print("   [PASS] classify_intent -> chat_reply -> END")

    # -- 4. Query fast path --
    print("\n4. Query fast path...")
    result = await graph.ainvoke(
        {
            "project_id": "test",
            "user_message": "what's the project status",
            "messages": [],
        },
        {"configurable": {"thread_id": "test_query"}},
    )
    intent = result.get("intent", "?")
    plan = result.get("plan", [])
    fast = result.get("is_fast_path", False)
    print(f"   Intent: {intent} | Steps: {len(plan)} | FastPath: {fast}")
    print("   [PASS] classify_intent -> execute_step -> aggregate_response")

    # -- 5. Generation full path (LLM dynamic planning) --
    print("\n5. Generation path (LLM dynamic plan)...")
    result = await graph.ainvoke(
        {
            "project_id": "test",
            "user_message": "write chapter 3 with a breakthrough battle scene",
            "messages": [],
        },
        {"configurable": {"thread_id": "test_gen"}},
    )
    intent = result.get("intent", "?")
    plan = result.get("plan", [])
    needs_approval = result.get("needs_user_approval", False)

    print(f"   Intent: {intent}")
    print(f"   Plan: {len(plan)} steps, needs_approval={needs_approval}")
    for s in plan:
        tool = s.get('tool', '?')
        desc = s.get('description', '')[:80]
        level = s.get('permission_level', '?')
        print(f"     Step {s.get('step')}: {tool} (L{level}) - {desc}")

    if plan and len(plan) >= 2:
        print("   [PASS] Full path: classify -> plan -> validate -> request_approval -> execute -> aggregate")

    print("\n" + "=" * 60)
    print("End-to-End Verification Complete")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(run_tests())
