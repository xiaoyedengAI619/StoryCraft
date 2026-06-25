"""
参考资料上传/管理 API 路由
"""

import os
import shutil
import uuid
from pathlib import Path
from fastapi import APIRouter, Request, HTTPException, UploadFile, File, Form
from loguru import logger

router = APIRouter(prefix="/references", tags=["references"])

UPLOAD_DIR = Path("./data/uploads/references")
SUPPORTED_EXTENSIONS = {".pdf", ".txt", ".md", ".epub"}
MAX_UPLOAD_SIZE = 50 * 1024 * 1024  # 50MB


def _get_indexer(request: Request):
    return request.app.state.reference_indexer


@router.post("/upload")
async def upload_reference(
    project_id: str,
    request: Request,
    file: UploadFile = File(...),
    domain: str = Form(""),
    tags: str = Form(""),
    is_global: str = Form("false"),
):
    """上传参考资料文件并自动向量化索引"""
    indexer = _get_indexer(request)

    if not file.filename:
        raise HTTPException(400, "未选择文件")

    suffix = Path(file.filename).suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        raise HTTPException(400, f"不支持的文件格式: {suffix}。支持: {', '.join(SUPPORTED_EXTENSIONS)}")

    # 保存到临时目录
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    file_id = str(uuid.uuid4())[:12]
    safe_name = f"{file_id}_{file.filename}"
    save_path = UPLOAD_DIR / safe_name

    try:
        content = await file.read()
        if len(content) > MAX_UPLOAD_SIZE:
            raise HTTPException(400, f"文件过大 ({len(content) / 1024 / 1024:.1f}MB)，上限 50MB")

        save_path.write_bytes(content)

        tag_list = [t.strip() for t in tags.split(",") if t.strip()]
        global_flag = is_global.lower() == "true"

        result = await indexer.index_file(
            file_path=str(save_path),
            project_id=project_id,
            tags=tag_list,
            is_global=global_flag,
            domain=domain,
        )
        return {"success": True, **result}
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        logger.error(f"上传参考资料失败: {e}")
        raise HTTPException(500, f"上传失败: {e}")
    finally:
        if save_path.exists():
            try:
                save_path.unlink()
            except Exception:
                pass


@router.get("")
async def list_references(project_id: str, request: Request):
    """列出项目已索引的参考资料"""
    indexer = _get_indexer(request)
    try:
        files = await indexer.list_files(project_id=project_id)
        return {"success": True, "files": files}
    except Exception as e:
        logger.error(f"列出参考资料失败: {e}")
        raise HTTPException(500, f"查询失败: {e}")


@router.delete("/{file_id}")
async def delete_reference(project_id: str, file_id: str, request: Request):
    """删除参考资料"""
    indexer = _get_indexer(request)
    try:
        count = await indexer.remove_file(file_id)
        return {"success": True, "deleted_chunks": count}
    except Exception as e:
        logger.error(f"删除参考资料失败: {e}")
        raise HTTPException(500, f"删除失败: {e}")
