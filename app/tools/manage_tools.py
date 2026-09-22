"""
管理工具（6 个，Level 2/3）

用于管理实体、设定、配置和参考资料。
"""

from typing import Any
import json
from pydantic import BaseModel, Field
from langchain_core.tools import tool
from loguru import logger

from .registry import register_tool
from .query_tools import _svc
from .results import ToolReceipt, tool_receipt
from app.services.entity_manager import ENTITY_TYPES, normalize_entity_type


def _services() -> dict[str, Any]:
    return _svc()


def _describe_updates(updates: dict[str, Any], limit: int = 200) -> str:
    """把写入的字段与取值拼成可读回执（工具回执要能复述，不能只有字段名）。"""
    parts = []
    for key, value in updates.items():
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        text = str(text).strip()
        if len(text) > limit:
            text = text[:limit] + "…"
        parts.append(f"{key}={text}")
    return "；".join(parts)


def _entity_field(entity: Any, key: str) -> Any:
    """兼容 dict 与 ORM 对象两种返回形态（entity_type / type 两种命名）。"""
    if isinstance(entity, dict):
        if key == "entity_type":
            return entity.get("entity_type") or entity.get("type")
        return entity.get(key)
    if key == "entity_type":
        return getattr(entity, "entity_type", None) or getattr(entity, "type", None)
    return getattr(entity, key, None)


async def _readback(project_id: str, name: str, expected: dict[str, Any]) -> ToolReceipt:
    """写后回读：把真正落库的内容回显给模型。

    为什么要回读：模型会"凭印象宣布成功"，而工具回执只写了我们打算写的东西。
    回读值来自数据库，是机器可核对的事实，也是提示词里"没有回执不得宣布成功"的依据。
    """
    entity_mgr = _services().get("entity_manager")
    if not entity_mgr:
        return ToolReceipt(status="unverified", message="落库核对未通过：实体服务不可用", write_may_have_occurred=True)
    try:
        entity = await entity_mgr.find_entity_by_name(project_id, name)
    except Exception as e:
        return ToolReceipt(status="unverified", message=f"落库核对：读取失败（{e}）", write_may_have_occurred=True)
    if not entity:
        return ToolReceipt(status="unverified", message="落库核对：回读不到该实体，写入可能已发生，请先查询确认，不要自动重复写入", write_may_have_occurred=True)

    facts = {key: _entity_field(entity, key) for key in expected}
    mismatch = []
    for key, expected_value in expected.items():
        actual = facts.get(key)
        left = expected_value if isinstance(expected_value, dict) else str(expected_value or "").strip()
        right = actual if isinstance(actual, dict) else str(actual or "").strip()
        if left != right:
            mismatch.append(f"{key}（期望 {left}，实际 {right}）")

    readback_line = "\n落库核对：" + "；".join(
        f"{key}={value if not isinstance(value, dict) else json.dumps(value, ensure_ascii=False)}"
        for key, value in facts.items()
    )
    if mismatch:
        return ToolReceipt(status="unverified", message=readback_line + "\n与预期不一致：" + "；".join(mismatch), write_may_have_occurred=True)
    return ToolReceipt(status="success", message=readback_line + "（与预期一致）", write_may_have_occurred=True)


# ══════════════════════════════════════════════
# Level 2: 管理工具（5 个）
# ══════════════════════════════════════════════


class UpdateCharacterArgs(BaseModel):
    project_id: str = Field(description="项目ID")
    character_name: str = Field(description="角色名称")
    description: str = Field(default="", description="新的角色描述")
    status: str = Field(default="", description="角色当前状态，如'炼气五层'")
    emotion: str = Field(default="", description="角色当前情绪，如'愤怒'")
    attributes: dict | None = Field(default=None, description="其他属性更新")


class CreateEntityArgs(BaseModel):
    project_id: str = Field(description="项目ID")
    entity_type: str = Field(description="实体类型：character/location/item/faction/organization/concept")
    name: str = Field(description="名称")
    description: str = Field(default="", description="描述（角色可写身份、性格、能力）")
    attributes: dict | None = Field(default=None, description="其它结构化属性")


@tool(args_schema=UpdateCharacterArgs)
async def update_character(
    project_id: str,
    character_name: str,
    description: str = "",
    status: str = "",
    emotion: str = "",
    attributes: dict | None = None,
) -> str:
    """手动修改角色属性/状态。

    使用场景：
    - 用户说"主角现在应该升到炼气五层了"
    - 修正 AI 生成的角色偏差

    参数:
        project_id: 项目ID
        character_name: 角色名称
        description: 新的角色描述
        status: 角色当前状态
        emotion: 角色当前情绪
        attributes: 其他属性更新
    """
    services = _services()
    entity_mgr = services.get("entity_manager")

    if not entity_mgr:
        return "错误：entity_manager 未注入"

    # 组装更新参数
    updates = {}
    if description:
        updates["description"] = description
    if status:
        updates["status"] = status
    if emotion:
        updates["emotion"] = emotion
    if attributes:
        updates["attributes"] = attributes

    if not updates:
        return "错误：没有要更新的字段。提供 description/status/emotion/attributes 中至少一个。"

    try:
        entity = await entity_mgr.find_entity_by_name(project_id, character_name)
        if not entity:
            return f"未找到角色 '{character_name}'"

        await entity_mgr.update_entity(entity["entity_id"], updates)
        # 回执必须带上"写进去了什么"：只报字段名会让模型无法向用户复述，
        # 从而出现"我已更新角色，但请把角色卡再发我一份"这种自相矛盾的回复。
        written = _describe_updates(updates)
        receipt = f"角色 '{character_name}' 已更新：{written}"
        # 写后回读：回执里的落库内容来自数据库，是模型"据实汇报"的依据
        checked = await _readback(project_id, character_name, updates)
        checked.message = receipt + "\n" + checked.message
        return checked.model_dump_json()
    except Exception as e:
        logger.error(f"更新角色失败: {e}")
        return tool_receipt("error", f"更新失败: {e}")


@tool(args_schema=CreateEntityArgs)
async def create_entity(
    project_id: str,
    entity_type: str,
    name: str,
    description: str = "",
    attributes: dict | None = None,
) -> str:
    """新增实体（角色/地点/物品/势力/概念）并注册进实体图谱。

    使用场景：
    - 用户说"新增一个角色""补一个宗门/地点设定"
    - 此前项目里没有专门的"新增实体"工具，模型只能用 update_project_config /
      update_outline 硬写，回执里只有"已更新 characters"，既写不进实体图谱，
      也无法复述"新角色到底填了什么"

    参数:
        project_id: 项目ID
        entity_type: 实体类型（character/location/item/faction/organization/concept）
        name: 名称
        description: 描述（角色可写身份、性格、能力）
        attributes: 其它结构化属性
    """
    services = _services()
    entity_mgr = services.get("entity_manager")
    if not entity_mgr:
        return "错误：entity_manager 未注入"

    name = (name or "").strip()
    if not name:
        return "错误：实体名称不能为空"

    # 类型必须在白名单内，否则实体照样落库、但按类型过滤的代码路径永远查不到它
    entity_type, known_type = normalize_entity_type(entity_type)
    if not known_type:
        return (
            f"错误：实体类型 '{entity_type}' 不在支持范围内。"
            f"请改用其中之一：{', '.join(ENTITY_TYPES)}"
        )

    try:
        existing = await entity_mgr.find_entity_by_name(project_id, name)
        if existing:
            existing_id = existing.get("entity_id") if isinstance(existing, dict) else getattr(existing, "entity_id", "")
            return (
                f"实体 '{name}' 已存在（id={existing_id}），未重复创建。"
                f"要改内容请用 update_character；要先删除请用 delete_entity。"
            )

        entity_id = await entity_mgr.create_entity(
            project_id=project_id,
            entity_type=entity_type,
            name=name,
            description=description or None,
            attributes=attributes or {},
        )
        attrs = json.dumps(attributes or {}, ensure_ascii=False)
        receipt = (
            f"已新增{entity_type} '{name}'（id={entity_id}）："
            f"description={description or '（空）'}；attributes={attrs}"
        )
        # 写后回读：回执里的"落库内容"来自数据库，而不是我们打算写的内容
        checked = await _readback(project_id, name, {"description": description or "", "attributes": attributes or {}})
        checked.message = receipt + "\n" + checked.message
        return checked.model_dump_json()
    except Exception as e:
        logger.error(f"新增实体失败: {e}")
        return tool_receipt("error", f"新增实体失败: {e}")


@tool
async def update_world_setting(
    project_id: str,
    category: str,
    updates: dict,
) -> str:
    """修改世界观设定。

    使用场景：
    - 用户说"把力量体系改成魔法侧"
    - 调整世界规则

    参数:
        project_id: 项目ID
        category: 设定类别（如 power_system/factions/locations/hard_rules）
        updates: 要更新的设定内容
    """
    services = _services()
    setting_mgr = services.get("setting_manager")

    if not setting_mgr:
        return "错误：setting_manager 未注入"

    try:
        if category == "hard_rules":
            await setting_mgr.update_hard_rules(project_id, updates)
        else:
            await setting_mgr.create_or_update_world_setting(
                project_id, {category: updates}
            )
        return f"世界观设定已更新（{category}）：{_describe_updates({category: updates})}"
    except Exception as e:
        logger.error(f"更新设定失败: {e}")
        return tool_receipt("error", f"更新失败: {e}")


@tool
async def update_project_config(
    project_id: str,
    config_updates: dict,
) -> str:
    """修改项目配置（题材偏好、节奏偏好等）。

    使用场景：
    - 用户说"改成快节奏"
    - 调整生成参数

    参数:
        project_id: 项目ID
        config_updates: 配置更新，如 {"genre": "玄幻", "temperature": 0.9}
    """
    services = _services()
    pm = services.get("project_manager")

    if not pm:
        return "错误：project_manager 未注入"

    try:
        await pm.update_project(project_id, config_updates)
        return f"项目配置已更新：{_describe_updates(config_updates)}"
    except Exception as e:
        logger.error(f"更新配置失败: {e}")
        return tool_receipt("error", f"更新失败: {e}")


@tool
async def upload_reference_material(
    project_id: str,
    file_path: str,
    tags: list[str] | None = None,
    is_global: bool = False,
) -> str:
    """上传参考资料文件（PDF/TXT/Markdown/EPUB），自动向量化索引。

    支持: .pdf, .txt, .md, .epub
    最大: 50MB

    参数:
        project_id: 项目ID
        file_path: 文件路径
        tags: 标签，如["明朝", "火器"]
        is_global: 是否跨项目共享
    """
    services = _services()
    indexer = services.get("reference_indexer")

    if not indexer:
        return "错误：reference_indexer 未注入"

    try:
        # 从 tags 推断 domain
        domain = ""
        if tags:
            domain_map = {
                "历史": "历史", "科技": "科技", "文化": "文化",
                "军事": "军事", "医学": "医学", "科学": "科技",
                "政治": "历史", "经济": "其他",
            }
            for t in tags:
                for k, v in domain_map.items():
                    if k in t:
                        domain = v
                        break
                if domain:
                    break

        result = await indexer.index_file(
            file_path=file_path,
            project_id=project_id,
            tags=tags or [],
            is_global=is_global,
            domain=domain,
        )
        return (
            f"参考资料已索引：\n"
            f"  文件: {result.get('source_file', 'N/A')}\n"
            f"  分块: {result.get('chunks_count', 0)} 个\n"
            f"  领域: {result.get('domain', 'N/A')}\n"
            f"  作用域: {result.get('scope', 'N/A')}\n"
            f"  file_id: {result.get('file_id', 'N/A')}"
        )
    except Exception as e:
        logger.error(f"上传参考资料失败: {e}")
        return tool_receipt("error", f"上传失败: {e}")


@tool
async def manage_references(
    project_id: str,
    action: str,
    file_id: str = "",
) -> str:
    """查看/删除/更新已上传的参考资料。

    参数:
        project_id: 项目ID
        action: 操作类型 list/delete/info
        file_id: 文件ID（delete/info 时必填）
    """
    services = _services()
    indexer = services.get("reference_indexer")

    if not indexer:
        return "错误：reference_indexer 未注入"

    try:
        if action == "list":
            files = await indexer.list_files(project_id=project_id)
            if not files:
                return "暂无已索引的参考资料。使用 upload_reference_material 上传。"
            lines = [f"已索引参考资料（共 {len(files)} 个）："]
            for f in files:
                lines.append(
                    f"  [{f['file_id']}] {f['source_file']} "
                    f"({f.get('domain', 'N/A')}, {f.get('scope', 'N/A')})"
                )
            return "\n".join(lines)

        elif action == "delete":
            if not file_id:
                return "错误：delete 操作需要 file_id 参数"
            count = await indexer.remove_file(file_id)
            return f"已删除 {count} 条记录（file_id: {file_id}）"

        elif action == "info":
            if not file_id:
                return "错误：info 操作需要 file_id 参数"
            files = await indexer.list_files(project_id=project_id)
            for f in files:
                if f["file_id"] == file_id:
                    return (
                        f"文件信息：\n"
                        f"  名称: {f['source_file']}\n"
                        f"  领域: {f.get('domain', 'N/A')}\n"
                        f"  时代: {f.get('era', 'N/A')}\n"
                        f"  作用域: {f.get('scope', 'N/A')}\n"
                        f"  格式: {f.get('format', 'N/A')}\n"
                        f"  分块数: {f.get('total_chunks', 0)}"
                    )
            return f"未找到 file_id={file_id} 的资料"

        else:
            return f"不支持的操作: {action}。支持: list/delete/info"
    except Exception as e:
        logger.error(f"管理参考资料失败: {e}")
        return tool_receipt("error", f"操作失败: {e}")


# ══════════════════════════════════════════════
# Level 3: 破坏性工具（1 个，double-confirm）
# ══════════════════════════════════════════════


@tool
async def rollback_chapter(
    project_id: str,
    chapter_number: int,
    reason: str = "",
    version_number: int = 0,
) -> str:
    """回退某章到上一版本，或恢复到指定的历史版本。

    ⚠️ 此操作需二次确认（Level 3）！

    参数:
        project_id: 项目ID
        chapter_number: 章节编号
        reason: 回退原因
        version_number: 要恢复的版本号（0=默认，回退到最新版本）。
            **找回被误覆盖的正文时必须指定版本**：事故里最新版本往往就是那份被截断的稿子，
            默认回退只会把它再写一遍。版本号不合法时回执会列出可用版本。
    """
    if not reason:
        return "错误：回退操作需要提供原因"

    services = _services()
    chapter_gen = services.get("chapter_generator")

    if not chapter_gen:
        return "错误：chapter_generator 未注入"

    try:
        result = await chapter_gen.rollback_chapter(
            project_id=project_id,
            chapter_number=chapter_number,
            reason=reason,
            version_number=version_number or None,
        )
        backup = result.get("backup_version")
        return (
            f"第 {chapter_number} 章已回退\n"
            f"回退到版本: v{result.get('rollback_to_version', 0)}\n"
            f"当前字数: {result.get('word_count', 0)}\n"
            f"原因: {reason}\n"
            + (f"（回退前的正文已备份为 v{backup}，可再次回退找回）\n" if backup else "")
            + "提示：回退后需重新提取实体和关系。"
        )
    except Exception as e:
        logger.error(f"回退失败: {e}")
        return tool_receipt("error", f"回退失败: {e}")


@tool
async def delete_entity(
    project_id: str,
    entity_name: str,
    reason: str = "",
) -> str:
    """删除指定角色/地点/物品。此操作不可逆！

    参数:
        project_id: 项目ID
        entity_name: 要删除的实体名称
        reason: 删除原因
    """
    services = _services()
    entity_mgr = services.get("entity_manager")

    if not entity_mgr:
        return "错误：entity_manager 未注入"

    try:
        entity = await entity_mgr.find_entity_by_name(project_id, entity_name)
        if not entity:
            return f"未找到实体 '{entity_name}'"

        result = await entity_mgr.delete_entity(entity["entity_id"])
        return (
            f"实体 '{entity_name}'（{entity.get('entity_type', 'N/A')}）已删除\n"
            + (f"原因: {reason}" if reason else "")
        )
    except Exception as e:
        return tool_receipt("error", f"删除失败: {e}")


# ── 注册所有管理工具 ──

_mgmt_tools = [
    ("create_entity", create_entity, 2),
    ("update_character", update_character, 2),
    ("update_world_setting", update_world_setting, 2),
    ("update_project_config", update_project_config, 2),
    ("upload_reference_material", upload_reference_material, 2),
    ("manage_references", manage_references, 2),
    ("delete_entity", delete_entity, 2),
    ("rollback_chapter", rollback_chapter, 3),
]

for _name, _func, _level in _mgmt_tools:
    register_tool(_name, _func, level=_level)
    logger.debug(f"[ToolRegistry] 注册 Level {_level}: {_name}")
