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

    def add_project(self, project_id: str, config=None):
        self._projects[project_id] = SimpleNamespace(config=config or {})

    async def get_project(self, project_id: str):
        return self._projects.get(project_id)


class StubOutlineGenerator:
    async def generate_outline(self, project_id: str, config, num_chapters: int = 10):
        return {
            "outline_id": f"outline_stub_{num_chapters}",
            "title": "stub",
            "theme": "stub-theme",
            "core_conflict": "stub-conflict",
            "sections": [],
        }

    async def generate_detailed_outline(self, project_id: str, outline_id: str):
        return {
            "detailed_outline_id": f"detailed_{outline_id}",
            "project_id": project_id,
            "outline_id": outline_id,
            "sections": [],
        }


@pytest.fixture
def outline_client():
    db_path = Path("data") / f"test_storycraft_{uuid4().hex}.db"
    db = DatabaseManager(str(db_path))
    project_manager = StubProjectManager(db)
    outline_generator = StubOutlineGenerator()

    app = FastAPI()
    app.include_router(project_routes.router)
    app.state.project_manager = project_manager
    app.state.outline_generator = outline_generator
    app.state.entity_manager = object()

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
    project_manager.add_project(project_id, config={})


def _seed_outline(db: DatabaseManager, project_id: str, outline_id: str):
    with db.get_session() as session:
        session.add(
            DBOutline(
                outline_id=outline_id,
                project_id=project_id,
                title="o1",
                theme="t1",
                core_conflict="c1",
                sections=[],
            )
        )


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
    assert "outline_stub_8" in response.text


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
    _seed_outline(db, project_id, outline_id)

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
