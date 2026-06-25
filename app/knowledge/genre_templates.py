"""
题材模板管理器
从 prompt/templates/genres/ 加载题材模板，支持 37+ 个题材的详细创作指导。
"""

from typing import Dict, Optional
from loguru import logger
from app.knowledge.prompt_loader import PromptLoader


class GenreTemplates:
    """题材模板管理器 —— 优先从 prompt/ 目录加载，硬编码模板作为备用"""

    # 题材名到模板文件的映射（中文名 → prompt/templates/genres/ 下的文件名）
    GENRE_TEMPLATE_MAP = {
        # 玄幻系
        "xuanhuan": "修仙", "玄幻": "修仙", "修仙": "修仙",
        "高武": "高武", "都市异能": "都市异能", "系统流": "系统流", "西幻": "西幻",
        # 言情系
        "古言": "古言", "period-drama": "古言",
        "幻想言情": "幻想言情", "民国言情": "民国言情",
        "狗血言情": "狗血言情", "dog-blood-romance": "狗血言情", "狗血": "狗血言情",
        "职场婚恋": "职场婚恋", "青春甜宠": "青春甜宠", "替身文": "替身文",
        "豪门总裁": "豪门总裁", "多子多福": "多子多福",
        # 现实系
        "realistic": "现实题材", "现实题材": "现实题材", "现言": "现实题材",
        "年代": "年代", "种田": "种田",
        # 悬疑系
        "rules-mystery": "规则怪谈", "规则怪谈": "规则怪谈",
        "悬疑灵异": "悬疑灵异", "悬疑脑洞": "悬疑脑洞",
        "女频悬疑": "女频悬疑", "克苏鲁": "克苏鲁",
        # 都市系
        "都市": "都市异能", "都市日常": "都市日常", "都市脑洞": "都市脑洞",
        "电竞": "电竞", "直播文": "直播文", "游戏体育": "游戏体育",
        # 脑洞系
        "现言脑洞": "现言脑洞", "历史脑洞": "历史脑洞",
        "无限流": "无限流", "末世": "末世", "科幻": "科幻",
        "黑暗题材": "黑暗题材",
        # 特殊题材
        "zhihu-short": "知乎短篇", "知乎短篇": "知乎短篇",
        "历史古代": "历史古代", "宫斗宅斗": "宫斗宅斗",
        "抗战谍战": "抗战谍战",
    }

    # 备用硬编码模板（当 .md 文件不可用时使用）
    _FALLBACK_TEMPLATES = {}

    @classmethod
    def _get_fallback_template(cls, genre: str) -> str:
        """获取备用模板（仅对原先支持的 4 个题材）"""
        if not cls._FALLBACK_TEMPLATES:
            cls._FALLBACK_TEMPLATES = {
                "xuanhuan": cls._xuanhuan_fallback(),
                "玄幻": cls._xuanhuan_fallback(),
                "period-drama": cls._period_drama_fallback(),
                "古言": cls._period_drama_fallback(),
                "realistic": cls._realistic_fallback(),
                "现言": cls._realistic_fallback(),
                "dog-blood-romance": cls._dog_blood_fallback(),
                "狗血": cls._dog_blood_fallback(),
            }
        return cls._FALLBACK_TEMPLATES.get(genre, "")

    @classmethod
    def _xuanhuan_fallback(cls):
        return """## 玄幻小说创作指导\n### 经典开局：废柴流/穿越流/重生流/退婚流/系统流\n### 爽点密度：每5000字≥1个小爽点\n### 主线模板：复仇线/争霸线/寻宝线/成神线"""

    @classmethod
    def _period_drama_fallback(cls):
        return """## 古言小说创作指导\n### 经典框架：宫斗/宅斗/权谋/甜宠\n### 经典桥段：救命之恩/替嫁冲喜/误会分离\n### 节奏控制：入宫20%→争宠30%→危机30%→结局20%"""

    @classmethod
    def _realistic_fallback(cls):
        return """## 现言小说创作指导\n### 核心原则：真实感/情感深度/逻辑严密\n### 情感线：相遇→相处→心动→表白→小虐→和好→结局"""

    @classmethod
    def _dog_blood_fallback(cls):
        return """## 狗血言情创作指导\n### 核心要素：虐点密集/情感浓烈/反转频繁\n### 经典套路：替身梗/误会梗/虐恋梗/追妻火葬场"""

    @classmethod
    def get_template(cls, genre: str) -> str:
        """
        获取题材模板（优先从 prompt/ 加载 .md 文件）

        Args:
            genre: 题材类型（中文名或英文代码）

        Returns:
            题材模板文本
        """
        if not genre:
            return ""

        # 查找对应的模板文件名
        template_name = cls.GENRE_TEMPLATE_MAP.get(genre, genre)
        template_text = PromptLoader.load_genre_template(template_name)

        if template_text:
            return template_text

        # .md 文件不存在，使用备用模板
        logger.debug(f"题材 '{genre}' 无对应 .md 文件，使用备用模板")
        return cls._get_fallback_template(genre)

    @classmethod
    def get_outline_guidance(cls, genre: str, num_chapters: int) -> str:
        """
        获取大纲生成指导

        Args:
            genre: 题材类型
            num_chapters: 章节数量

        Returns:
            大纲生成指导文本
        """
        template = cls.get_template(genre)

        if not template:
            return ""

        return f"""
{template}

### 本次大纲要求
- 总章节数：{num_chapters} 章
- 请根据以上题材特点设计章节结构
- 确保爽点/虐点密度符合题材要求
- 每章都要有明确的钩子
"""

    @classmethod
    def get_genre_reference(cls, genre_dir: str, file_name: str) -> str:
        """
        加载题材专用参考文件（prompt/genres/ 目录下）

        Args:
            genre_dir: 题材目录（如 "xuanhuan", "dog-blood-romance"）
            file_name: 文件名（如 "xuanhuan-cool-points"）

        Returns:
            题材参考文本
        """
        return PromptLoader.load_genre_reference(genre_dir, file_name)

    @classmethod
    def get_available_genres(cls) -> list:
        """获取所有支持的题材名称"""
        return sorted(set(cls.GENRE_TEMPLATE_MAP.values()))

    @classmethod
    def list_genre_files(cls, genre: str) -> Optional[list]:
        """
        列出某题材目录下的所有参考文件

        Args:
            genre: 题材目录名

        Returns:
            文件列表（不含扩展名）
        """
        genre_dirs = {
            "xuanhuan": ["cultivation-levels", "power-systems", "xuanhuan-cool-points", "xuanhuan-plot-patterns"],
            "dog-blood-romance": ["character-archetypes", "emotional-tension", "plot-templates", "romance-pacing", "romance-tropes", "sweet-moments", "torture-points"],
            "period-drama": ["ancient-dialogue", "character-design", "historical-setting", "palace-intrigue", "plot-patterns"],
            "realistic": ["character-depth", "dialogue-authenticity", "plot-logic", "reality-anchoring", "social-issues"],
            "rules-mystery": ["clue-design", "core-elements", "detective-design", "revelation-design", "structure-pacing", "suspect-management", "trick-design"],
            "zhihu-short": ["character-quick-build", "emotional-peaks", "ending-patterns", "genre-templates", "hook-techniques", "pacing-rhythm", "plot-compression"],
        }
        return genre_dirs.get(genre)
