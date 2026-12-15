"""正文存储层：**唯一允许写正文的地方**。

为什么需要它
------------
正文以前散落在 6 处写入，其中 3 处是 `open(path, "w")` / `write_text()` 这类
**截断写**（写一半崩了就是半截正文，且没有快照），另有 2 处先写文件再提交数据库
（提交失败后磁盘与数据库不一致）。同一个"保存正文"的动作在不同入口有不同后果，
出事时无法解释"这次保存到底做了什么"。

存储模型：不可变版本文件 + 原子指针切换
--------------------------------------
```
projects/<project_id>/chapters/
    chapter_0001.md                      # 旧布局（仍能读；首次写入时被迁成版本）
    versions/<chapter_id>/v000001.md     # 每写一次落一份，**写完后永不修改**
```
- 写入顺序固定：**先落新的版本文件 → 再在一个事务里插版本记录并把
  `Chapter.file_path` 指过去**。`file_path` 就是"当前正文"的指针，
  它的切换是**一次数据库提交**——要么整章换到新版本，要么一个字都不变。
- 提交失败：新版本文件成为孤立文件（无害、可清理），指针仍指向旧版本，
  **当前正文一个字都没变**。这也是为什么旧布局文件是**复制**而不是搬走：
  搬走的话，提交失败会让指针指向一个已经不存在的文件。
- 版本文件用 `"x"`（独占创建）打开：目标名已存在就换下一个空号，
  **绝不覆盖任何已存在的版本文件**。
- 因此磁盘上不可能出现"半截的当前正文"。写入过程中崩掉只会留下一个
  没有版本记录的孤立文件，指针没动，用户读到的还是上一份完整正文。

旧数据兼容
----------
老项目里正文是 `chapter_0001.md`（按章号命名）。第一次通过本层写入时：
把当前正文**复制**成一份版本（内容 = 迁移前正文），旧文件留在原地不动，
再把新正文写成下一个版本并把指针指过去。旧文件是纯备份：
本层与所有读取入口都只认 `Chapter.file_path`，不会再读它。

不负责的事
----------
- 不改章节号、不搬文件（重排由 `ChapterGenerator.reorder_chapters` 负责）；
- 不做并发互斥：同一章并发写入仍可能算到同一个版本号，靠独占创建退避到下一个空号，
  真正的串行化在"会话互斥"批次里做；
- 不删文件：删除章节时由调用方在**提交成功之后**清理版本目录。
"""

from __future__ import annotations

import os
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from loguru import logger
from sqlalchemy import JSON, bindparam, or_, select, update
from sqlalchemy import inspect as sa_inspect

from app.core.word_count import count_words
from app.db.models import Chapter, ChapterVersion

#: 项目根目录。与 project_manager / project_definition / diagnostics 保持一致，
#: 不要改成 `data/projects`：那条路径谁都不会读（曾经有兜底写入写到这里，正文就"丢了"）。
DEFAULT_ROOT = Path("./projects")

#: 版本目录名：projects/<project_id>/chapters/versions/<chapter_id>/vNNNNNN.md
VERSIONS_DIRNAME = "versions"
_VERSION_FILE = re.compile(r"^v(\d{6})\.md$")
#: 章节 ID 会进文件名，必须挡住路径穿越
_UNSAFE_ID = re.compile(r"[\\/\x00]|\.\.")


class StaleRevisionError(ValueError):
    """调用方手里的基准版本已经过期（用户读到的正文与当前正文不一致）。

    与 `ConcurrentWriteConflict` 的区别在于**时间尺度**：
    - `ConcurrentWriteConflict`：本次保存事务内，指针在读到之后被别的会话换掉了（毫秒级窗口）；
    - `StaleRevisionError`：用户/编辑器拿着几分钟前的旧稿来保存，AI 在这期间已经改过正文
      （整个编辑过程）。它必须也失败：否则"编辑器旧稿静默覆盖 AI 新稿"照样发生。
    继承 ValueError 是为了兼容既有调用方（它们按"章节已被修改"的 ValueError 处理）。
    """


class ConcurrentWriteConflict(RuntimeError):
    """指针切换的乐观锁失败：这一章的当前正文已经被别的会话改过了。

    典型场景：AI 与编辑器同时基于同一份正文改写。谁先提交谁的结果成为当前正文，
    后提交的一方若还拿着旧基准，**必须失败**而不是把旧结果静默盖上去——
    旧结果本身不会丢（它已经是磁盘上的一份版本文件），但"谁是当前正文"只能有一个。
    """

    def __init__(self, message: str, expected_path: str | None = None,
                 current_path: str | None = None):
        super().__init__(message)
        self.expected_path = expected_path
        self.current_path = current_path


@dataclass
class WriteOutcome:
    """一次正文写入的结果。"""
    #: 这次写入落成的版本号；内容未变化而跳过时为 None
    version_number: Optional[int]
    #: 当前正文文件（指针目标）
    file_path: str
    word_count: int
    #: 是否顺带把旧布局正文迁成了版本
    migrated: bool = False
    #: 内容与当前正文一致，什么都没写
    unchanged: bool = False


class ChapterStore:
    """正文读写层（无状态，全部方法为类方法，便于测试直接替换 root）。"""

    root: Path = DEFAULT_ROOT

    # ── 路径 ──────────────────────────────────────────────

    @classmethod
    def chapter_dir(cls, project_id: str) -> Path:
        return cls.root / cls._safe(project_id) / "chapters"

    @classmethod
    def version_dir(cls, project_id: str, chapter_id: str) -> Path:
        return cls.chapter_dir(project_id) / VERSIONS_DIRNAME / cls._safe(chapter_id)

    @staticmethod
    def _safe(name: str) -> str:
        """挡住路径穿越：章节 ID / 项目 ID 会直接进目录名。"""
        if not name or _UNSAFE_ID.search(name):
            raise ValueError(f"非法标识（不能作为目录名）: {name!r}")
        return name

    @classmethod
    def is_managed(cls, file_path: Optional[str], chapter_id: str) -> bool:
        """`file_path` 是否已经是本层的不可变版本文件（而不是旧布局的 chapter_NNNN.md）。"""
        if not file_path:
            return False
        # 统一分隔符：Windows 存进库的是反斜杠，POSIX 上 Path 不会把它当分隔符，
        # 那样会把已管理的文件误判成旧布局，于是又去"迁移"一次。
        path = Path(str(file_path).replace("\\", "/"))
        return path.parent.name == chapter_id and path.parent.parent.name == VERSIONS_DIRNAME

    # ── 读 ────────────────────────────────────────────────

    @staticmethod
    def read_text(file_path: Optional[str]) -> str:
        """读正文；文件不存在返回空串（不抛错，调用方按"没有正文"处理）。"""
        if not file_path:
            return ""
        path = Path(file_path)
        if not path.exists():
            return ""
        try:
            return path.read_text(encoding="utf-8")
        except OSError as e:
            logger.error(f"读取正文失败: {path} ({e})")
            return ""

    @classmethod
    def current_content(cls, chapter: Chapter) -> str:
        return cls.read_text(getattr(chapter, "file_path", None))

    # ── 版本号 ────────────────────────────────────────────

    @staticmethod
    def latest_version_number(session, chapter_id: str) -> int:
        latest = (
            session.query(ChapterVersion)
            .filter_by(chapter_id=chapter_id)
            .order_by(ChapterVersion.version_number.desc())
            .first()
        )
        return (latest.version_number or 0) if latest else 0

    @classmethod
    def _reserve(
        cls, project_id: str, chapter_id: str, start: int
    ) -> tuple[Path, int]:
        """从 start 起找第一个**文件名未被占用**的版本号。

        已存在的版本文件永不覆盖，也永不复用：孤立文件（上次提交失败留下的）
        只会让编号往后跳一格。数据库里已登记的号更不会被复用——起点是 max+1。
        """
        directory = cls.version_dir(project_id, chapter_id)
        number = max(1, int(start))
        while True:
            path = directory / f"v{number:06d}.md"
            if not path.exists():
                return path, number
            number += 1

    @staticmethod
    def _create_new_file(path: Path, text: str) -> None:
        """独占创建版本文件（"x"）：文件已存在直接失败，绝不覆盖。"""
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "x", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())

    # ── 写 ────────────────────────────────────────────────

    @classmethod
    def write(
        cls,
        session,
        chapter: Chapter,
        text: str,
        *,
        summary: str = "",
        skip_if_unchanged: bool = True,
    ) -> WriteOutcome:
        """把 `text` 写成新版本并切换指针（**不提交**：提交由调用方的事务负责）。

        `session` 必须是已经把 `chapter` 挂在上面的会话；`text` 是**渲染后**的
        完整文件内容（含 `# 标题` 行）。

        不变量：
        1. 函数返回时，磁盘上一定存在一份内容等于 `text` 的完整版本文件；
           `chapter.file_path` 也已指向它（提交后生效）。
        2. 抛异常时，`chapter.file_path` / `word_count` 可以保持原样，
           但**磁盘上不会出现内容不完整的"当前正文"**——新文件要么完整要么不存在。
        3. 已存在的版本文件永不被覆盖。
        """
        text = text or ""
        current = cls.current_content(chapter)

        if skip_if_unchanged and current == text:
            return WriteOutcome(
                version_number=None,
                file_path=chapter.file_path or "",
                word_count=chapter.word_count or count_words(current),
                unchanged=True,
            )

        project_id = chapter.project_id
        chapter_id = chapter.chapter_id
        base_path = chapter.file_path
        number = cls.latest_version_number(session, chapter_id) + 1
        migrated = False

        # ① 旧布局：当前正文先复制成一份版本（**只复制不搬动**，见模块 docstring）
        if current and not cls.is_managed(chapter.file_path, chapter_id):
            old_path, number = cls._reserve(project_id, chapter_id, number)
            cls._create_new_file(old_path, current)
            session.add(cls._version_row(chapter, number, current, "[迁移] 旧布局正文导入版本"))
            migrated = True
            number += 1
            logger.info(
                f"[chapter_store] 第 {chapter.chapter_number} 章旧布局正文已导入版本 "
                f"v{number - 1}（原文件保留为备份: {chapter.file_path}）"
            )

        # ② 新正文落成新的不可变版本文件
        new_path, number = cls._reserve(project_id, chapter_id, number)
        cls._create_new_file(new_path, text)
        session.add(
            cls._version_row(chapter, number, text, summary or "保存正文")
        )

        # ③ 指针切换：**带乐观锁**（CAS），随本次事务提交生效
        cls._switch_pointer(session, chapter, str(new_path), count_words(text), base_path)
        logger.info(
            f"[chapter_store] 第 {chapter.chapter_number} 章已写入 v{number}: "
            f"{new_path}（{chapter.word_count} 字）"
        )
        return WriteOutcome(
            version_number=number,
            file_path=str(new_path),
            word_count=chapter.word_count,
            migrated=migrated,
        )

    @staticmethod
    def write_outline(session, chapter: Chapter, value) -> None:
        """章纲也按读取时的值原子比较并交换，不能先校验再无条件覆盖。"""
        previous = chapter.chapter_outline
        guard = (
            or_(Chapter.chapter_outline.is_(None), Chapter.chapter_outline == JSON.NULL)
            if previous is None else Chapter.chapter_outline == bindparam(
                "previous_outline", previous, type_=Chapter.chapter_outline.type,
            )
        )
        with session.no_autoflush:
            result = session.execute(
                update(Chapter).where(
                    Chapter.chapter_id == chapter.chapter_id,
                    Chapter.project_id == chapter.project_id,
                    guard,
                ).values(chapter_outline=value),
                execution_options={"synchronize_session": False},
            )
        if result.rowcount != 1:
            raise ConcurrentWriteConflict("章纲已被其他会话修改或章节已删除，请重新读取后再提交")
        # 防止 ORM 在提交时用旧属性发出无守卫的更新。
        session.expire(chapter, ["chapter_outline"])

    @classmethod
    def _switch_pointer(
        cls, session, chapter: Chapter, new_path: str, word_count: int,
        base_path: Optional[str],
    ) -> None:
        """把"当前正文"指针从 `base_path` 换到 `new_path`（比较并交换）。

        为什么必须是 CAS：写前的 `expected_revision` 检查与真正落库之间存在窗口，
        两个会话可以同时通过检查；直接赋值 `chapter.file_path = ...` 会让**后提交的旧结果
        覆盖先提交的新结果**（Codex 2026-09 P1 的复现：B 先提交、A 后提交 → 当前正文变成 A，
        最大版本号却是 B，静默丢失一次修改）。
        `file_path` 天然就是版本令牌——每次写入都换一个新的文件名，所以
        `WHERE file_path = 读到的基准` 命不中就意味着"这一章已经被别人改过"。

        行不存在（被别的会话删掉）也走同一条冲突路径：宁可报错，不要凭空复活一行。
        """
        values = {"file_path": new_path, "word_count": word_count}
        if cls._is_pending(session, chapter):
            # 本章是本次事务里刚 INSERT 的（别的会话根本看不到它）：不存在旧基准
            chapter.file_path = new_path
            chapter.word_count = word_count
            return

        guard = (
            Chapter.file_path.is_(None) if base_path is None else Chapter.file_path == base_path
        )
        result = session.execute(
            update(Chapter).where(Chapter.chapter_id == chapter.chapter_id, guard).values(**values),
            execution_options={"synchronize_session": False},
        )
        if result.rowcount != 1:
            current = session.execute(
                select(Chapter.file_path).where(Chapter.chapter_id == chapter.chapter_id)
            ).scalar_one_or_none()
            if current is None:
                raise ConcurrentWriteConflict(
                    f"第 {chapter.chapter_number} 章已被删除，本次写入未生效"
                    f"（基准 {base_path}）",
                    expected_path=base_path, current_path=None,
                )
            raise ConcurrentWriteConflict(
                f"第 {chapter.chapter_number} 章的当前正文已被其他会话修改，"
                f"本次写入未生效（基准 {base_path}，当前 {current}）。"
                f"请重新读取正文后再提交。",
                expected_path=base_path, current_path=current,
            )
        # 值已由这条 UPDATE 落库：让 ORM 丢掉旧值，避免提交时再发一条**不带守卫**的
        # UPDATE 把并发写入的结果盖回去（那样 CAS 就白做了）。
        session.expire(chapter, ["file_path", "word_count"])

    @staticmethod
    def _is_pending(session, chapter: Chapter) -> bool:
        """本章是否只存在于当前事务（刚 `session.add`，数据库里还看不到）。"""
        state = sa_inspect(chapter)
        return not state.persistent and not state.deleted

    @classmethod
    def ensure_managed(cls, session, chapter: Chapter) -> Optional[int]:
        """把旧布局的当前正文迁进稳定 ID 目录（复制成版本 + 切指针）。

        与 `write()` 的区别：**不写新内容**，只是把"按章号命名"的旧文件纳入版本体系。
        返回新版本号；本来就在新布局、或没有正文可迁时返回 None。

        用途：重排章节号前把正文迁到与章号无关的位置，于是重排不必再改文件名——
        也就不可能覆盖任何文件（旧做法在"部分迁移"的项目里会被迁移备份挡住，
        实测 A 已迁移保留 chapter_0001.md、B 还是旧布局时，互换直接失败）。
        """
        current = cls.current_content(chapter)
        if not current or cls.is_managed(chapter.file_path, chapter.chapter_id):
            return None

        base_path = chapter.file_path
        number = cls.latest_version_number(session, chapter.chapter_id) + 1
        path, number = cls._reserve(chapter.project_id, chapter.chapter_id, number)
        cls._create_new_file(path, current)
        session.add(cls._version_row(chapter, number, current, "[迁移] 旧布局正文导入版本"))
        cls._switch_pointer(session, chapter, str(path), count_words(current), base_path)
        logger.info(
            f"[chapter_store] 第 {chapter.chapter_number} 章旧布局正文已迁入版本 v{number}"
            f"（原文件保留为备份: {base_path}）"
        )
        return number

    @staticmethod
    def _version_row(
        chapter: Chapter, number: int, content: str, summary: str
    ) -> ChapterVersion:
        return ChapterVersion(
            version_id=f"ver_{uuid.uuid4().hex[:8]}",
            chapter_id=chapter.chapter_id,
            project_id=chapter.project_id,
            chapter_number=chapter.chapter_number,
            version_number=number,
            content=content,
            word_count=count_words(content),
            change_summary=summary,
        )

    # ── 维护 ──────────────────────────────────────────────
    #
    # 删除章节时刻意**不清理**版本文件与版本记录：它们是"删错了还能找回"的唯一凭据，
    # 而且按 chapter_id 归档，不会被同号的新章节误认（版本查询一律按 chapter_id 过滤）。
    # 彻底删除（连带版本历史）属于后续"软删除/彻底删除"批次，需要用户明确知情后再做；
    # 删整个项目时 `ProjectManager.delete_project` 会 rmtree 项目目录，一并清掉。
