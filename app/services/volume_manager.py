"""
卷管理器（Volume Manager）
负责卷的 CRUD、节拍表管理、时间线管理
支持"总纲→卷→章"三级大纲结构
"""

import uuid
from typing import Optional, List, Dict, Any
from datetime import datetime
from loguru import logger

from app.db import DatabaseManager, Volume as DBVolume, Chapter as DBChapter


class VolumeManager:
    """卷管理器"""

    def __init__(self, db_manager: DatabaseManager):
        self.db = db_manager
        logger.info("卷管理器初始化完成")

    # ── 卷 CRUD ──

    async def create_volume(
        self,
        project_id: str,
        volume_number: int,
        title: str,
        chapter_start: int,
        chapter_end: int,
    ) -> Dict[str, Any]:
        """创建卷"""
        try:
            volume_id = f"vol_{uuid.uuid4().hex[:8]}"
            with self.db.get_session() as session:
                volume = DBVolume(
                    volume_id=volume_id,
                    project_id=project_id,
                    volume_number=volume_number,
                    title=title,
                    chapter_start=chapter_start,
                    chapter_end=chapter_end,
                )
                session.add(volume)
            logger.info(f"卷创建成功: {title} ({volume_id})")
            return self._to_dict(volume_id, project_id, volume_number, title, chapter_start, chapter_end)
        except Exception as e:
            logger.error(f"创建卷失败: {e}")
            raise

    async def list_volumes(self, project_id: str) -> List[Dict[str, Any]]:
        """获取项目卷列表"""
        try:
            with self.db.get_session() as session:
                volumes = (
                    session.query(DBVolume)
                    .filter_by(project_id=project_id)
                    .order_by(DBVolume.volume_number)
                    .all()
                )
                return [self._volume_to_dict(v) for v in volumes]
        except Exception as e:
            logger.error(f"获取卷列表失败: {e}")
            return []

    async def get_volume(self, volume_id: str) -> Optional[Dict[str, Any]]:
        """获取卷详情"""
        try:
            with self.db.get_session() as session:
                volume = session.query(DBVolume).filter_by(volume_id=volume_id).first()
                if not volume:
                    return None
                result = self._volume_to_dict(volume)
                # 附带该卷包含的章节
                chapters = (
                    session.query(DBChapter)
                    .filter(
                        DBChapter.project_id == volume.project_id,
                        DBChapter.volume_id == volume_id,
                    )
                    .order_by(DBChapter.chapter_number)
                    .all()
                )
                result["chapters"] = [
                    {
                        "chapter_id": c.chapter_id,
                        "chapter_number": c.chapter_number,
                        "title": c.title,
                        "status": c.status,
                        "word_count": c.word_count,
                    }
                    for c in chapters
                ]
                return result
        except Exception as e:
            logger.error(f"获取卷详情失败: {e}")
            return None

    async def update_volume(
        self,
        volume_id: str,
        title: Optional[str] = None,
        chapter_start: Optional[int] = None,
        chapter_end: Optional[int] = None,
    ) -> Optional[Dict[str, Any]]:
        """更新卷基本信息"""
        try:
            with self.db.get_session() as session:
                volume = session.query(DBVolume).filter_by(volume_id=volume_id).first()
                if not volume:
                    return None
                if title is not None:
                    volume.title = title
                if chapter_start is not None:
                    volume.chapter_start = chapter_start
                if chapter_end is not None:
                    volume.chapter_end = chapter_end
                volume.updated_at = datetime.now()
                session.commit()
                return self._volume_to_dict(volume)
        except Exception as e:
            logger.error(f"更新卷失败: {e}")
            return None

    async def delete_volume(self, volume_id: str) -> bool:
        """删除卷"""
        try:
            with self.db.get_session() as session:
                volume = session.query(DBVolume).filter_by(volume_id=volume_id).first()
                if not volume:
                    return False
                # 解除该卷下章节的 volume_id 绑定
                session.query(DBChapter).filter_by(volume_id=volume_id).update(
                    {DBChapter.volume_id: None}
                )
                session.delete(volume)
                return True
        except Exception as e:
            logger.error(f"删除卷失败: {e}")
            return False

    # ── 节拍表管理 ──

    async def save_beat_sheet(
        self,
        volume_id: str,
        data: Dict[str, Any],
    ) -> Optional[Dict[str, Any]]:
        """保存卷节拍表"""
        try:
            with self.db.get_session() as session:
                volume = session.query(DBVolume).filter_by(volume_id=volume_id).first()
                if not volume:
                    return None
                volume.core_conflict = data.get("core_conflict", "")
                volume.climax = data.get("climax", "")
                volume.promise = data.get("promise", {})
                volume.catalyst = data.get("catalyst", {})
                volume.crisis_chain = data.get("crisis_chain", [])
                volume.mid_reversal = data.get("mid_reversal", {})
                volume.lowest_point = data.get("lowest_point", {})
                volume.payoff = data.get("payoff", {})
                volume.updated_at = datetime.now()
                session.commit()
                return self._volume_to_dict(volume)
        except Exception as e:
            logger.error(f"保存节拍表失败: {e}")
            return None

    async def get_beat_sheet(self, volume_id: str) -> Optional[Dict[str, Any]]:
        """获取卷节拍表"""
        try:
            with self.db.get_session() as session:
                volume = session.query(DBVolume).filter_by(volume_id=volume_id).first()
                if not volume:
                    return None
                return {
                    "volume_id": volume.volume_id,
                    "volume_number": volume.volume_number,
                    "title": volume.title,
                    "core_conflict": volume.core_conflict or "",
                    "climax": volume.climax or "",
                    "promise": volume.promise or {},
                    "catalyst": volume.catalyst or {},
                    "crisis_chain": volume.crisis_chain or [],
                    "mid_reversal": volume.mid_reversal or {},
                    "lowest_point": volume.lowest_point or {},
                    "payoff": volume.payoff or {},
                }
        except Exception as e:
            logger.error(f"获取节拍表失败: {e}")
            return None

    # ── 时间线管理 ──

    async def save_timeline(
        self,
        volume_id: str,
        timeline: List[Dict[str, Any]],
    ) -> Optional[Dict[str, Any]]:
        """保存卷时间线"""
        try:
            with self.db.get_session() as session:
                volume = session.query(DBVolume).filter_by(volume_id=volume_id).first()
                if not volume:
                    return None
                volume.timeline = timeline
                volume.updated_at = datetime.now()
                session.commit()
                return self._volume_to_dict(volume)
        except Exception as e:
            logger.error(f"保存时间线失败: {e}")
            return None

    async def get_timeline(self, volume_id: str) -> Optional[List[Dict[str, Any]]]:
        """获取卷时间线"""
        try:
            with self.db.get_session() as session:
                volume = session.query(DBVolume).filter_by(volume_id=volume_id).first()
                if not volume:
                    return None
                return volume.timeline or []
        except Exception as e:
            logger.error(f"获取时间线失败: {e}")
            return None

    # ── 章节分配 ──

    async def assign_chapter_to_volume(
        self,
        chapter_id: str,
        volume_id: str,
    ) -> bool:
        """将章节分配到卷"""
        try:
            with self.db.get_session() as session:
                chapter = session.query(DBChapter).filter_by(chapter_id=chapter_id).first()
                if not chapter:
                    return False
                chapter.volume_id = volume_id
                return True
        except Exception as e:
            logger.error(f"分配章节到卷失败: {e}")
            return False

    async def get_volume_by_chapter(self, chapter_id: str) -> Optional[Dict[str, Any]]:
        """获取章节所属的卷"""
        try:
            with self.db.get_session() as session:
                chapter = session.query(DBChapter).filter_by(chapter_id=chapter_id).first()
                if not chapter or not chapter.volume_id:
                    return None
                volume = session.query(DBVolume).filter_by(volume_id=chapter.volume_id).first()
                if not volume:
                    return None
                return self._volume_to_dict(volume)
        except Exception as e:
            logger.error(f"获取章节所属卷失败: {e}")
            return None

    async def find_volume_for_chapter(
        self,
        project_id: str,
        chapter_number: int,
    ) -> Optional[str]:
        """根据项目ID和章节号查找匹配的卷，返回 volume_id 或 None"""
        try:
            with self.db.get_session() as session:
                volume = (
                    session.query(DBVolume)
                    .filter(
                        DBVolume.project_id == project_id,
                        DBVolume.chapter_start <= chapter_number,
                        DBVolume.chapter_end >= chapter_number,
                    )
                    .order_by(DBVolume.volume_number)
                    .first()
                )
                return volume.volume_id if volume else None
        except Exception as e:
            logger.warning(f"查找章节对应卷失败: {e}")
            return None

    # ── 自动创建默认卷 ──

    async def ensure_default_volume(self, project_id: str) -> str:
        """如果项目还没卷，自动创建第1卷"""
        try:
            with self.db.get_session() as session:
                existing = (
                    session.query(DBVolume)
                    .filter_by(project_id=project_id)
                    .first()
                )
                if existing:
                    return existing.volume_id
            # 没有卷，自动创建
            result = await self.create_volume(
                project_id=project_id,
                volume_number=1,
                title="第一卷",
                chapter_start=1,
                chapter_end=999,
            )
            return result["volume_id"]
        except Exception as e:
            logger.warning(f"自动创建默认卷失败: {e}")
            return ""

    # ── 内部方法 ──

    def _volume_to_dict(self, volume: DBVolume) -> Dict[str, Any]:
        return {
            "volume_id": volume.volume_id,
            "project_id": volume.project_id,
            "volume_number": volume.volume_number,
            "title": volume.title,
            "chapter_start": volume.chapter_start,
            "chapter_end": volume.chapter_end,
            "core_conflict": volume.core_conflict or "",
            "climax": volume.climax or "",
            "promise": volume.promise or {},
            "catalyst": volume.catalyst or {},
            "crisis_chain": volume.crisis_chain or [],
            "mid_reversal": volume.mid_reversal or {},
            "lowest_point": volume.lowest_point or {},
            "payoff": volume.payoff or {},
            "timeline": volume.timeline or [],
            "created_at": volume.created_at.isoformat() if volume.created_at else None,
            "updated_at": volume.updated_at.isoformat() if volume.updated_at else None,
        }

    def _to_dict(self, volume_id, project_id, volume_number, title, chapter_start, chapter_end):
        return {
            "volume_id": volume_id,
            "project_id": project_id,
            "volume_number": volume_number,
            "title": title,
            "chapter_start": chapter_start,
            "chapter_end": chapter_end,
        }
