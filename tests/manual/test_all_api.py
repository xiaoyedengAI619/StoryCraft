#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
全量 API 端点测试
覆盖前后端对接的所有 REST 端点
"""

import requests
import json
import sys
import os

BASE = "http://localhost:8000/api/v1"
ROOT = "http://localhost:8000"

PASS = 0
FAIL = 0
SKIP = 0

def ok(msg):
    global PASS
    PASS += 1
    print(f"  [PASS] {msg}")

def bad(msg, resp=None):
    global FAIL
    FAIL += 1
    detail = ""
    if resp is not None:
        try:
            detail = resp.text[:200]
        except:
            detail = str(resp.status_code)
    print(f"  [FAIL] {msg} | status={resp.status_code if resp else 'N/A'} {detail}")

def skip(msg):
    global SKIP
    SKIP += 1
    print(f"  [SKIP] {msg}")

def check(r, expected=200):
    if r.status_code == expected:
        return True
    return False

# ── 0. Health ──
print("\n" + "=" * 60)
print("[0] 健康检查 & 文档")
print("=" * 60)

r = requests.get(f"{ROOT}/health")
if check(r): ok("GET /health")
else: bad("GET /health", r)

r = requests.get(f"{ROOT}/docs")
if check(r): ok("GET /docs")
else: bad("GET /docs", r)

# ── 1. Projects ──
print("\n" + "=" * 60)
print("[1] 项目管理")
print("=" * 60)

# List
r = requests.get(f"{BASE}/projects")
if check(r): ok("GET /projects")
else: bad("GET /projects", r)

# Create
proj_data = {
    "title": "API全量测试项目",
    "description": "自动化测试",
    "config": {
        "genre": "玄幻",
        "time_setting": "架空",
        "max_tokens": 2000,
        "temperature": 0.8
    }
}
r = requests.post(f"{BASE}/projects", json=proj_data)
if check(r):
    data = r.json().get("data", {})
    pid = data.get("project", {}).get("project_id", "") or data.get("project_id", "")
    ok(f"POST /projects -> {pid}")
else:
    bad("POST /projects", r)
    pid = None

if pid:
    # Get
    r = requests.get(f"{BASE}/projects/{pid}")
    if check(r): ok(f"GET /projects/{pid}")
    else: bad(f"GET /projects/{pid}", r)

    # Update
    r = requests.put(f"{BASE}/projects/{pid}", json={"title": "已更新测试项目"})
    if check(r): ok(f"PUT /projects/{pid}")
    else: bad(f"PUT /projects/{pid}", r)

    # Status
    r = requests.put(f"{BASE}/projects/{pid}/status", json={"status": "writing"})
    if check(r): ok(f"PUT /projects/{pid}/status")
    else: bad(f"PUT /projects/{pid}/status", r)

    # Definition
    r = requests.get(f"{BASE}/projects/{pid}/definition")
    if check(r): ok(f"GET /projects/{pid}/definition")
    else: bad(f"GET /projects/{pid}/definition", r)

    r = requests.put(f"{BASE}/projects/{pid}/definition", json={"genre": "玄幻", "time_setting": "架空"})
    if check(r): ok(f"PUT /projects/{pid}/definition")
    else: bad(f"PUT /projects/{pid}/definition", r)

    # ── 2. Characters (in project_routes) ──
    print("\n" + "=" * 60)
    print("[2] 角色管理")
    print("=" * 60)

    char_data = {
        "character_id": "char_test_main",
        "name": "林风",
        "role": "protagonist",
        "age": 18,
        "gender": "male",
        "personality": "坚韧不拔",
        "background": "出身平凡",
        "abilities": ["剑法"],
        "relationships": {}
    }
    r = requests.post(f"{BASE}/projects/{pid}/character", json=char_data)
    if check(r):
        ok(f"POST /projects/{pid}/character")
        cid = r.json().get("character_id", "char_test_main")
    else:
        bad(f"POST /projects/{pid}/character", r)
        cid = None

    r = requests.get(f"{BASE}/projects/{pid}/characters")
    if check(r): ok(f"GET /projects/{pid}/characters")
    else: bad(f"GET /projects/{pid}/characters", r)

    if cid:
        r = requests.get(f"{BASE}/projects/{pid}/character/{cid}")
        if check(r): ok(f"GET /projects/{pid}/character/{cid}")
        else: bad(f"GET /projects/{pid}/character/{cid}", r)

        r = requests.put(f"{BASE}/projects/{pid}/character/{cid}", json={"name": "林风(改)"})
        if check(r): ok(f"PUT /projects/{pid}/character/{cid}")
        else: bad(f"PUT /projects/{pid}/character/{cid}", r)

    r = requests.get(f"{BASE}/projects/{pid}/characters/search", params={"query": "林"})
    if check(r): ok(f"GET /projects/{pid}/characters/search")
    else: bad(f"GET /projects/{pid}/characters/search", r)

    # ── 3. Volumes ──
    print("\n" + "=" * 60)
    print("[3] 分卷管理")
    print("=" * 60)

    # Create
    # 尝试创建新分卷 (volume_number=2，因为 ensure_default_volume 已创建 volume_number=1)
    vol_data2 = {"title": "第二卷", "volume_number": 2, "chapter_start": 11, "chapter_end": 20, "description": "发展"}
    r = requests.post(f"{BASE}/projects/{pid}/volumes", json=vol_data2)
    if check(r):
        vid2 = r.json().get("data", {}).get("volume_id", "") or r.json().get("volume_id", "")
        ok(f"POST /projects/{pid}/volumes -> {vid2}")
    else:
        bad(f"POST /projects/{pid}/volumes", r)
        vid2 = None

    # 使用已有的默认卷 (volume_number=1) 继续测试
    r = requests.get(f"{BASE}/projects/{pid}/volumes")
    vid = None
    if check(r):
        data = r.json().get("data", []) or []
        if isinstance(data, dict):
            data = data.get("volumes", []) or []
        if data:
            vid = data[0].get("volume_id", "")
            ok(f"使用已有分卷: {vid}")
        else:
            bad("分卷列表为空，无法继续测试", r)

    r = requests.get(f"{BASE}/projects/{pid}/volumes")
    if check(r): ok(f"GET /projects/{pid}/volumes")
    else: bad(f"GET /projects/{pid}/volumes", r)

    if vid:
        r = requests.get(f"{BASE}/projects/{pid}/volumes/{vid}")
        if check(r): ok(f"GET /projects/{pid}/volumes/{vid}")
        else: bad(f"GET /projects/{pid}/volumes/{vid}", r)

        r = requests.put(f"{BASE}/projects/{pid}/volumes/{vid}", json={"title": "第一卷(改)"})
        if check(r): ok(f"PUT /projects/{pid}/volumes/{vid}")
        else: bad(f"PUT /projects/{pid}/volumes/{vid}", r)

        # Beat sheet
        r = requests.get(f"{BASE}/projects/{pid}/volumes/{vid}/beats")
        if check(r): ok(f"GET /projects/{pid}/volumes/{vid}/beats")
        else: bad(f"GET /projects/{pid}/volumes/{vid}/beats", r)

        beat_data = {"crisis_chain": [{"chapter_number": 1, "title": "开篇", "purpose": "引入主角"}]}
        r = requests.put(f"{BASE}/projects/{pid}/volumes/{vid}/beats", json=beat_data)
        if check(r): ok(f"PUT /projects/{pid}/volumes/{vid}/beats")
        else: bad(f"PUT /projects/{pid}/volumes/{vid}/beats", r)

        # Timeline
        r = requests.get(f"{BASE}/projects/{pid}/volumes/{vid}/timeline")
        if check(r): ok(f"GET /projects/{pid}/volumes/{vid}/timeline")
        else: bad(f"GET /projects/{pid}/volumes/{vid}/timeline", r)

        tl_data = {"timeline": [{"chapter_number": 1, "timepoint": "黎明", "event": "主角觉醒"}]}
        r = requests.put(f"{BASE}/projects/{pid}/volumes/{vid}/timeline", json=tl_data)
        if check(r): ok(f"PUT /projects/{pid}/volumes/{vid}/timeline")
        else: bad(f"PUT /projects/{pid}/volumes/{vid}/timeline", r)

    # ── 4. Chapters ──
    print("\n" + "=" * 60)
    print("[4] 章节管理")
    print("=" * 60)

    r = requests.get(f"{BASE}/projects/{pid}/chapters")
    if check(r): ok(f"GET /projects/{pid}/chapters")
    else: bad(f"GET /projects/{pid}/chapters", r)

    ch_data = {"title": "第1章 觉醒", "content": "测试内容", "chapter_number": 1}
    r = requests.post(f"{BASE}/projects/{pid}/chapters", json=ch_data)
    if check(r):
        ok(f"POST /projects/{pid}/chapters")
    else:
        bad(f"POST /projects/{pid}/chapters", r)

    r = requests.get(f"{BASE}/projects/{pid}/chapters/1")
    if check(r): ok(f"GET /projects/{pid}/chapters/1")
    else: bad(f"GET /projects/{pid}/chapters/1", r)

    r = requests.put(f"{BASE}/projects/{pid}/chapters/1", json={"title": "第1章(改)", "content": "更新内容"})
    if check(r): ok(f"PUT /projects/{pid}/chapters/1")
    else: bad(f"PUT /projects/{pid}/chapters/1", r)

    r = requests.get(f"{BASE}/projects/{pid}/chapters/1/rag-context")
    if check(r): ok(f"GET /projects/{pid}/chapters/1/rag-context")
    else: bad(f"GET /projects/{pid}/chapters/1/rag-context", r)

    r = requests.put(f"{BASE}/projects/{pid}/chapters/reorder", json={"chapter_order": [1]})
    if check(r): ok(f"PUT /projects/{pid}/chapters/reorder")
    else: bad(f"PUT /projects/{pid}/chapters/reorder", r)

    # ── 5. Outline ──
    print("\n" + "=" * 60)
    print("[5] 大纲 & 细纲")
    print("=" * 60)

    r = requests.get(f"{BASE}/projects/{pid}/detailed-outline")
    if check(r):
        ok(f"GET /projects/{pid}/detailed-outline")
        data = r.json().get("data")
        # 提取 outline_id 用于后续测试
        oid = data.get("outline_id") if data else None
    else:
        bad(f"GET /projects/{pid}/detailed-outline", r)
        oid = None

    r = requests.put(f"{BASE}/projects/{pid}/detailed-outline", json={"content": "# 测试大纲\n\n## 开篇\n\n测试内容"})
    if check(r): ok(f"PUT /projects/{pid}/detailed-outline")
    else: bad(f"PUT /projects/{pid}/detailed-outline", r)

    r = requests.get(f"{BASE}/projects/{pid}/rhythm-budget")
    if check(r): ok(f"GET /projects/{pid}/rhythm-budget")
    else: bad(f"GET /projects/{pid}/rhythm-budget", r)

    # 注意：PUT /outline 需要 {outline: Dict, chapters: List}
    r = requests.put(f"{BASE}/projects/{pid}/outline", json={
        "outline": {"title": "测试大纲", "theme": "成长"},
        "chapters": [{"chapter_number": 1, "title": "觉醒", "word_count": 3000}]
    })
    if check(r): ok(f"PUT /projects/{pid}/outline")
    else: bad(f"PUT /projects/{pid}/outline", r)

    if oid:
        r = requests.get(f"{BASE}/projects/{pid}/outline/{oid}")
        if check(r): ok(f"GET /projects/{pid}/outline/{oid}")
        else: bad(f"GET /projects/{pid}/outline/{oid}", r)

    r = requests.post(f"{BASE}/projects/{pid}/estimate-words/1")
    if check(r): ok(f"POST /projects/{pid}/estimate-words/1")
    else: bad(f"POST /projects/{pid}/estimate-words/1", r)

    # ── 6. Entities ──
    print("\n" + "=" * 60)
    print("[6] 实体管理")
    print("=" * 60)

    r = requests.get(f"{BASE}/projects/{pid}/entities")
    if check(r): ok(f"GET /projects/{pid}/entities")
    else: bad(f"GET /projects/{pid}/entities", r)

    r = requests.get(f"{BASE}/projects/{pid}/entities/search", params={"query": "test"})
    if check(r): ok(f"GET /projects/{pid}/entities/search")
    else: bad(f"GET /projects/{pid}/entities/search", r)

    ent_data = {"name": "测试角色", "entity_type": "character", "description": "测试"}
    r = requests.post(f"{BASE}/projects/{pid}/entities", json=ent_data)
    if check(r):
        eid = r.json().get("data", {}).get("entity_id", "") or r.json().get("entity_id", "")
        ok(f"POST /projects/{pid}/entities -> {eid}")
    else:
        bad(f"POST /projects/{pid}/entities", r)
        eid = None

    if eid:
        r = requests.get(f"{BASE}/projects/{pid}/entities/{eid}")
        if check(r): ok(f"GET /projects/{pid}/entities/{eid}")
        else: bad(f"GET /projects/{pid}/entities/{eid}", r)

        r = requests.put(f"{BASE}/projects/{pid}/entities/{eid}", json={"name": "测试角色(改)"})
        if check(r): ok(f"PUT /projects/{pid}/entities/{eid}")
        else: bad(f"PUT /projects/{pid}/entities/{eid}", r)

        # Status
        r = requests.put(f"{BASE}/projects/{pid}/entities/{eid}/status", json={"status": "healthy"})
        if check(r): ok(f"PUT /projects/{pid}/entities/{eid}/status")
        else: bad(f"PUT /projects/{pid}/entities/{eid}/status", r)

        r = requests.get(f"{BASE}/projects/{pid}/entities/{eid}/status-history")
        if check(r): ok(f"GET /projects/{pid}/entities/{eid}/status-history")
        else: bad(f"GET /projects/{pid}/entities/{eid}/status-history", r)

        r = requests.get(f"{BASE}/projects/{pid}/entities/{eid}/relationships")
        if check(r): ok(f"GET /projects/{pid}/entities/{eid}/relationships")
        else: bad(f"GET /projects/{pid}/entities/{eid}/relationships", r)

    r = requests.get(f"{BASE}/projects/{pid}/entities/status-board")
    if check(r): ok(f"GET /projects/{pid}/entities/status-board")
    else: bad(f"GET /projects/{pid}/entities/status-board", r)

    # Relationships
    r = requests.get(f"{BASE}/projects/{pid}/relationships")
    if check(r): ok(f"GET /projects/{pid}/relationships")
    else: bad(f"GET /projects/{pid}/relationships", r)

    rel_data = {"source_entity_id": "char_test_main", "target_entity_id": eid or "char_test_002", "relation_type": "友情", "strength": 0.7}
    r = requests.post(f"{BASE}/projects/{pid}/relationships", json=rel_data)
    if check(r): ok(f"POST /projects/{pid}/relationships")
    else: bad(f"POST /projects/{pid}/relationships", r)

    # Graph
    r = requests.get(f"{BASE}/projects/{pid}/graph")
    if check(r): ok(f"GET /projects/{pid}/graph")
    else: bad(f"GET /projects/{pid}/graph", r)

    r = requests.get(f"{BASE}/projects/{pid}/graph/subplots")
    if check(r): ok(f"GET /projects/{pid}/graph/subplots")
    else: bad(f"GET /projects/{pid}/graph/subplots", r)

    # ── 7. Settings ──
    print("\n" + "=" * 60)
    print("[7] 设定管理")
    print("=" * 60)

    r = requests.get(f"{BASE}/projects/{pid}/world-setting")
    if check(r): ok(f"GET /projects/{pid}/world-setting")
    else: bad(f"GET /projects/{pid}/world-setting", r)

    r = requests.put(f"{BASE}/projects/{pid}/world-setting", json={"power_system": [{"name": "灵力", "description": "修仙基础能量"}]})
    if check(r): ok(f"PUT /projects/{pid}/world-setting")
    else: bad(f"PUT /projects/{pid}/world-setting", r)

    r = requests.get(f"{BASE}/projects/{pid}/hard-rules")
    if check(r): ok(f"GET /projects/{pid}/hard-rules")
    else: bad(f"GET /projects/{pid}/hard-rules", r)

    r = requests.put(f"{BASE}/projects/{pid}/hard-rules", json={"rules": ["不可复活主角", "境界突破需渡天劫"]})
    if check(r): ok(f"PUT /projects/{pid}/hard-rules")
    else: bad(f"PUT /projects/{pid}/hard-rules", r)

    # ── 8. State ──
    print("\n" + "=" * 60)
    print("[8] 状态追踪")
    print("=" * 60)

    r = requests.get(f"{BASE}/projects/{pid}/state")
    if check(r): ok(f"GET /projects/{pid}/state")
    else: bad(f"GET /projects/{pid}/state", r)

    r = requests.get(f"{BASE}/projects/{pid}/foreshadowing")
    if check(r): ok(f"GET /projects/{pid}/foreshadowing")
    else: bad(f"GET /projects/{pid}/foreshadowing", r)

    r = requests.get(f"{BASE}/projects/{pid}/strands")
    if check(r): ok(f"GET /projects/{pid}/strands")
    else: bad(f"GET /projects/{pid}/strands", r)

    r = requests.get(f"{BASE}/projects/{pid}/trends")
    if check(r): ok(f"GET /projects/{pid}/trends")
    else: bad(f"GET /projects/{pid}/trends", r)

    # ── 9. Review ──
    print("\n" + "=" * 60)
    print("[9] 章节审查")
    print("=" * 60)

    r = requests.get(f"{BASE}/projects/{pid}/chapters/1/review")
    if check(r): ok(f"GET /projects/{pid}/chapters/1/review")
    else: bad(f"GET /projects/{pid}/chapters/1/review", r)

    # ── 10. Diagnostics ──
    print("\n" + "=" * 60)
    print("[10] 故事诊断")
    print("=" * 60)

    r = requests.get(f"{BASE}/projects/{pid}/diagnostics")
    if check(r): ok(f"GET /projects/{pid}/diagnostics")
    else: bad(f"GET /projects/{pid}/diagnostics", r)

    # ── 11. Pipelines (read-only) ──
    print("\n" + "=" * 60)
    print("[11] 管道信息")
    print("=" * 60)

    r = requests.get(f"{BASE}/projects/{pid}/pipelines")
    if check(r): ok(f"GET /projects/{pid}/pipelines")
    else: bad(f"GET /projects/{pid}/pipelines", r)

    r = requests.get(f"{BASE}/projects/{pid}/pipeline/graph")
    if check(r): ok(f"GET /projects/{pid}/pipeline/graph")
    else: bad(f"GET /projects/{pid}/pipeline/graph", r)

    # ── 12. References ──
    print("\n" + "=" * 60)
    print("[12] 参考资料")
    print("=" * 60)

    r = requests.get(f"{BASE}/projects/{pid}/references")
    if check(r): ok(f"GET /projects/{pid}/references")
    else: bad(f"GET /projects/{pid}/references", r)

    # ── 13. Conversations ──
    print("\n" + "=" * 60)
    print("[13] 对话管理")
    print("=" * 60)

    # 项目级列表
    r = requests.get(f"{BASE}/projects/{pid}/conversations")
    if check(r): ok(f"GET /projects/{pid}/conversations")
    else: bad(f"GET /projects/{pid}/conversations", r)

    # 项目级创建
    r = requests.post(f"{BASE}/projects/{pid}/conversations", json={"title": "测试对话"})
    if check(r):
        sid = r.json().get("data", {}).get("session_id", "") or r.json().get("session_id", "")
        ok(f"POST /projects/{pid}/conversations -> {sid}")
    else:
        bad(f"POST /projects/{pid}/conversations", r)
        sid = None

    if sid:
        r = requests.get(f"{BASE}/conversations/{sid}/history")
        if check(r): ok(f"GET /conversations/{sid}/history")
        else: bad(f"GET /conversations/{sid}/history", r)

        # 注意: chat 会触发 AI 调用，此处仅验证端点可达 (可能返回 422 验证错误而非 404)
        r = requests.post(f"{BASE}/conversations/{sid}/chat", json={"message": "你好"})
        if r.status_code < 500:
            ok(f"POST /conversations/{sid}/chat (code={r.status_code})")
        else:
            bad(f"POST /conversations/{sid}/chat", r)

    # 独立端点
    r = requests.get(f"{BASE}/conversations/projects/{pid}")
    if check(r): ok(f"GET /conversations/projects/{pid}")
    else: bad(f"GET /conversations/projects/{pid}", r)

    # ── 14. Cleanup ──
    print("\n" + "=" * 60)
    print("[14] 清理")
    print("=" * 60)

    if cid:
        r = requests.delete(f"{BASE}/projects/{pid}/character/{cid}")
        if check(r): ok(f"DELETE /projects/{pid}/character/{cid}")
        else: bad(f"DELETE /projects/{pid}/character/{cid}", r)

    if eid:
        r = requests.delete(f"{BASE}/projects/{pid}/entities/{eid}")
        if check(r): ok(f"DELETE /projects/{pid}/entities/{eid}")
        else: bad(f"DELETE /projects/{pid}/entities/{eid}", r)

    r = requests.delete(f"{BASE}/projects/{pid}/chapters/1")
    if check(r): ok(f"DELETE /projects/{pid}/chapters/1")
    else: bad(f"DELETE /projects/{pid}/chapters/1", r)

    if vid2:
        r = requests.delete(f"{BASE}/projects/{pid}/volumes/{vid2}")
        if check(r): ok(f"DELETE /projects/{pid}/volumes/{vid2}")
        else: bad(f"DELETE /projects/{pid}/volumes/{vid2}", r)
    if vid:
        r = requests.delete(f"{BASE}/projects/{pid}/volumes/{vid}")
        if check(r): ok(f"DELETE /projects/{pid}/volumes/{vid}")
        else: bad(f"DELETE /projects/{pid}/volumes/{vid}", r)

    if sid:
        r = requests.delete(f"{BASE}/conversations/{sid}")
        if check(r): ok(f"DELETE /conversations/{sid}")
        else: bad(f"DELETE /conversations/{sid}", r)

    r = requests.delete(f"{BASE}/projects/{pid}")
    if check(r): ok(f"DELETE /projects/{pid}")
    else: bad(f"DELETE /projects/{pid}", r)

else:
    skip("无项目 ID，跳过项目相关测试")
    # 尝试获取已有项目继续测试
    r = requests.get(f"{BASE}/projects")
    if check(r) and r.json():
        resp = r.json()
        items = []
        if isinstance(resp, dict):
            items = resp.get("data", [])
        elif isinstance(resp, list):
            items = resp
        if items:
            first = items[0]
            if isinstance(first, dict):
                pid = first.get("project_id") or first.get("project", {}).get("project_id", "")
            if pid:
                print(f"  使用已有项目: {pid}")

# ── Summary ──
print("\n" + "=" * 60)
total = PASS + FAIL + SKIP
print(f"结果: {PASS} 通过 / {FAIL} 失败 / {SKIP} 跳过 (共 {total})")
if FAIL == 0:
    print("全部接口可用!")
else:
    print(f"存在 {FAIL} 个失败项，请检查")
print("=" * 60)

sys.exit(0 if FAIL == 0 else 1)
