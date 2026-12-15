"""实体创建的幂等（Codex 遗留项"持久幂等"里能立刻堵住的那半）。

为什么这类工具最危险：改正文的重复执行会撞版本冲突（revision/CAS），
但**创建实体是"写新行"**——重放、重启后续跑、或多 worker 并行跑同一轮，
都不会报错，只会悄悄多出一条同名实体，之后按名字查询命中哪一条不确定。

不变量：同一项目里 (类型, 名字) 已存在 → 复用旧 ID，不新增行。
"""
import shutil
import tempfile
from pathlib import Path

import pytest

from app.db import DatabaseManager
from app.db.models import Entity, Project
from app.services.entity_manager import EntityManager


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    base = Path.cwd() / "data"
    base.mkdir(parents=True, exist_ok=True)
    path = Path(tempfile.mkdtemp(prefix="sc_entity_idem_", dir=base))
    db = DatabaseManager(str(path / "storycraft.db"))
    with db.get_session() as session:
        session.add(Project(project_id="p", user_id="u", title="测试", status="active", config={}))
    try:
        yield db, path
    finally:
        db.close()
        shutil.rmtree(path, ignore_errors=True)


async def test_same_name_is_not_created_twice(env):
    db, _path = env
    manager = EntityManager(db)

    first = await manager.create_entity("p", "character", "墨笑", description="主角")
    second = await manager.create_entity("p", "character", "墨笑", description="主角（重放）")

    assert first == second, "同名实体被重复创建了"
    with db.get_session() as session:
        rows = session.query(Entity).filter_by(project_id="p", name="墨笑").all()
        assert len(rows) == 1, f"数据库里出现了 {len(rows)} 条同名实体"


async def test_type_is_normalized_before_dedup(env):
    """"角色" 与 "character" 归一后算同一个类型 → 不该各建一条。"""
    db, _path = env
    manager = EntityManager(db)

    first = await manager.create_entity("p", "character", "陆青")
    second = await manager.create_entity("p", "角色", "陆青")

    assert first == second, "归一后的类型没有参与幂等判定"
    with db.get_session() as session:
        assert session.query(Entity).filter_by(project_id="p", name="陆青").count() == 1


async def test_different_type_or_project_still_creates(env):
    """同名但类型不同、或属于不同项目 → 是不同实体，照常创建（幂等不能过度合并）。"""
    db, _path = env
    manager = EntityManager(db)
    with db.get_session() as session:
        session.add(Project(project_id="other", user_id="u", title="另一个", status="active", config={}))

    a = await manager.create_entity("p", "character", "临江")
    b = await manager.create_entity("p", "location", "临江")
    c = await manager.create_entity("other", "character", "临江")

    assert len({a, b, c}) == 3
    with db.get_session() as session:
        assert session.query(Entity).filter_by(name="临江").count() == 3
