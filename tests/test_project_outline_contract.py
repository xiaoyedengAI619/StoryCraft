from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from app.api import project_routes
from app.db import DatabaseManager
from app.db import Project as DBProject
from app.db import Outline as DBOutline


class StubProjectManager:
    def __init__(self, db: DatabaseManager):
        self.db = db
        self._projects = {}

    def add_project(self, project_id: str, config=None, title: str = "p1", description: str = "d1"):
        # 路由会读取 project.title / project.description / project.config，
        # 因此 stub 必须提供这三个属性（此前只给了 config，导致 AttributeError）。
        self._projects[project_id] = SimpleNamespace(
            project_id=project_id,
            title=title,
            description=description,
            config=config or {},
        )

    async def get_project(self, project_id: str):
        return self._projects.get(project_id)


class StubOutlineGenerator:
    """总纲生成器 stub —— 对齐 project_routes.generate_outline 的真实调用签名。

    真实调用：
        await overall_gen.generate(project_id=, config=, num_chapters=,
                                   project_title=, project_desc=)
    """

    async def generate(self, project_id, config, num_chapters=10,
                       project_title="", project_desc=""):
        return {
            "outline_id": f"outline_stub_{num_chapters}",
            "title": "stub",
            "theme": "stub-theme",
            "core_conflict": "stub-conflict",
            "story_arc": {"opening": "o", "twist": "t", "climax": "c"},
            "main_characters": [{"name": "主角"}],
            "world_setting": {"power_system": "ps", "factions": [], "locations": [], "hard_rules": []},
            "volume_plan": [],
            "sections": [],
        }


class StubVolumeStructureGenerator:
    """分卷生成器 stub —— 调用签名：
        await volume_structure_gen.generate(project_id=, overall_outline=,
                                            volume_plan=, target_chapters=)
    """

    async def generate(self, project_id, overall_outline, volume_plan=None, target_chapters=10):
        return {"volumes": [{"volume_number": 1, "title": "第一卷"}]}


class StubChapterOutlineGenerator:
    """章纲生成器 stub —— 调用签名：
        await chapter_outline_gen.generate(project_id=, chapter_number=)
        await chapter_outline_gen.save_chapter_outline(project_id, n, outline)
    """

    async def generate(self, project_id, chapter_number):
        return {"chapter_number": chapter_number, "goal": "g", "conflict": "c", "key_scenes": []}

    def capture_base(self, project_id, chapter_number):
        return ("c1", "r1")

    async def save_chapter_outline(self, project_id, chapter_number, outline, base=None):
        return True


@pytest.fixture
def outline_client():
    db_path = Path("data") / f"test_storycraft_{uuid4().hex}.db"
    db = DatabaseManager(str(db_path))
    project_manager = StubProjectManager(db)

    app = FastAPI()
    app.include_router(project_routes.router)
    app.state.project_manager = project_manager
    app.state.entity_manager = object()

    # 状态名必须与路由里的 get_* 依赖一致，否则依赖返回 None 并抛 503：
    #   get_overall_outline_generator     -> app.state.overall_outline_generator
    #   get_volume_structure_generator    -> app.state.volume_structure_generator
    #   generate_detailed_outline         -> app.state.chapter_outline_generator
    # 此前夹具只设了 app.state.outline_generator（名字对不上），3 个用例因此恒为 503。
    app.state.overall_outline_generator = StubOutlineGenerator()
    app.state.volume_structure_generator = StubVolumeStructureGenerator()
    app.state.chapter_outline_generator = StubChapterOutlineGenerator()

    with TestClient(app) as client:
        yield client, db, project_manager

    db.close()
    if db_path.exists():
        db_path.unlink()


def _seed_project(db: DatabaseManager, project_manager: StubProjectManager, project_id: str):
    with db.get_session() as session:
        session.add(
            DBProject(
                project_id=project_id,
                user_id="u1",
                title="p1",
                description="d1",
                status="created",
                config={},
            )
        )
    project_manager.add_project(project_id, config={}, title="p1", description="d1")


def _seed_outline(db: DatabaseManager, project_id: str, outline_id: str, sections=None):
    """写入一条大纲。

    sections 默认为空列表；但细纲生成接口需要从 sections 里读出章节号，
    没有章节信息会提前 return（"大纲中未找到章节信息"）而永远走不到 complete，
    因此需要章节的用例请显式传入 sections。
    """
    with db.get_session() as session:
        session.add(
            DBOutline(
                outline_id=outline_id,
                project_id=project_id,
                title="o1",
                theme="t1",
                core_conflict="c1",
                sections=sections if sections is not None else [],
            )
        )


def _sections_with_chapters(*chapter_numbers):
    """构造含 chapters 的 sections，供细纲生成读取章节号。"""
    return [{"section_id": "s1", "chapters": [{"chapter_number": n} for n in chapter_numbers]}]


def test_generate_outline_validates_num_chapters(outline_client):
    client, db, project_manager = outline_client
    project_id = "proj_contract_01"
    _seed_project(db, project_manager, project_id)

    response = client.post(
        f"/api/v1/projects/{project_id}/outline/generate",
        json={"num_chapters": 0},
    )
    assert response.status_code == 422


def test_generate_outline_stream_complete(outline_client):
    client, db, project_manager = outline_client
    project_id = "proj_contract_02"
    _seed_project(db, project_manager, project_id)

    response = client.post(
        f"/api/v1/projects/{project_id}/outline/generate",
        json={"num_chapters": 8},
    )
    assert response.status_code == 200
    assert '"type": "complete"' in response.text
    # 注意：路由会在**自己**里生成 outline_id（ol_{uuid}），并不使用生成器返回值里的
    # outline_id，因此断言不能写成 "outline_stub_8"（旧断言与实现不符）。
    # 这里改为断言生成器输出的内容确实随 complete 事件下发。
    assert '"stub-theme"' in response.text
    assert '"stub-conflict"' in response.text
    # complete 事件必须携带 outline 负载
    assert '"outline"' in response.text


def test_generate_detailed_outline_keeps_sse_error_contract(outline_client):
    client, db, project_manager = outline_client
    project_id = "proj_contract_03"
    _seed_project(db, project_manager, project_id)

    response = client.post(
        f"/api/v1/projects/{project_id}/detailed-outline/generate",
        json={},
    )
    assert response.status_code == 200
    assert "outline_id is required" in response.text

    response_blank = client.post(
        f"/api/v1/projects/{project_id}/detailed-outline/generate",
        json={"outline_id": "   "},
    )
    assert response_blank.status_code == 200
    assert "outline_id is required" in response_blank.text


def test_generate_detailed_outline_project_not_found_returns_sse_error(outline_client):
    client, _, _ = outline_client
    project_id = "proj_contract_missing"

    response = client.post(
        f"/api/v1/projects/{project_id}/detailed-outline/generate",
        json={"outline_id": "outline_demo"},
    )
    assert response.status_code == 200
    assert "项目不存在" in response.text


def test_generate_detailed_outline_validates_outline_ownership(outline_client):
    client, db, project_manager = outline_client
    project_id = "proj_contract_ownership"
    other_project_id = "proj_contract_other"
    _seed_project(db, project_manager, project_id)
    _seed_project(db, project_manager, other_project_id)
    _seed_outline(db, other_project_id, "outline_cross")

    response = client.post(
        f"/api/v1/projects/{project_id}/detailed-outline/generate",
        json={"outline_id": "outline_cross"},
    )
    assert response.status_code == 200
    assert "outline_id does not belong to project" in response.text


def test_generate_detailed_outline_stream_complete_when_outline_matches_project(outline_client):
    client, db, project_manager = outline_client
    project_id = "proj_contract_05"
    outline_id = "outline_ok_05"
    _seed_project(db, project_manager, project_id)
    # 必须给出章节信息：细纲接口从 outline.sections 里解析章节号，
    # 为空会提前 return「大纲中未找到章节信息」，永远到不了 complete。
    _seed_outline(
        db, project_id, outline_id,
        sections=_sections_with_chapters(1, 2),
    )

    response = client.post(
        f"/api/v1/projects/{project_id}/detailed-outline/generate",
        json={"outline_id": outline_id},
    )
    assert response.status_code == 200
    assert '"type": "complete"' in response.text


def test_get_outline_returns_latest_outline(outline_client):
    client, db, project_manager = outline_client
    project_id = "proj_contract_04"
    _seed_project(db, project_manager, project_id)

    now = datetime.now()
    with db.get_session() as session:
        session.add(
            DBOutline(
                outline_id="outline_old",
                project_id=project_id,
                title="old",
                theme="t_old",
                core_conflict="c_old",
                sections=[],
                created_at=now - timedelta(days=1),
            )
        )
        session.add(
            DBOutline(
                outline_id="outline_new",
                project_id=project_id,
                title="new",
                theme="t_new",
                core_conflict="c_new",
                sections=[],
                created_at=now,
            )
        )

    response = client.get(f"/api/v1/projects/{project_id}/outline")
    assert response.status_code == 200
    payload = response.json()
    assert payload["success"] is True
    assert payload["data"]["outline_id"] == "outline_new"
