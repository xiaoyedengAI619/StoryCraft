"""
顶层项目定义文件（LLM Wiki P2）
每个项目一个 storycraft.toml，作为所有 Agent 的权威设定来源

对应 BRAINSTORM.md 第 9.7 节：Schema + Purpose 驱动
"""

import tomllib
from pathlib import Path
from typing import Optional, Dict, Any, List, Union
from dataclasses import dataclass, field, asdict
from loguru import logger


@dataclass
class StyleGuide:
    """写作风格指南"""
    narrative_pov: str = "third_person_limited"  # 叙事视角
    tense: str = "past"  # 时态
    description_density: str = "medium"  # 描写密度: sparse/medium/rich
    dialogue_ratio: float = 0.4  # 对话占比目标
    chapter_word_target: int = 3500  # 每章目标字数
    sentence_style: str = "mixed"  # 句式: simple/flowery/mixed


@dataclass
class WorldSetting:
    """世界观设定"""
    time_period: str = ""  # 时代背景
    location: str = ""  # 主要地点
    physics: str = ""  # 物理法则（魔法/科技体系）
    society: str = ""  # 社会结构
    history: str = ""  # 关键历史事件
    rules: List[str] = field(default_factory=list)  # 不可违背的世界规则


@dataclass
class CharacterConstraint:
    """角色约束"""
    name: str = ""
    core_traits: List[str] = field(default_factory=list)  # 核心性格特质
    must_not_do: List[str] = field(default_factory=list)  # 绝对不能做的事
    arc_summary: str = ""  # 角色弧线摘要
    voice_notes: str = ""  # 语言风格备注


@dataclass
class ProjectDefinition:
    """顶层项目定义"""

    # 元数据
    project_name: str = ""
    genre: str = ""
    sub_genres: List[str] = field(default_factory=list)
    target_audience: str = ""
    total_chapters_target: int = 100
    total_words_target: int = 350000

    # 一句话梗概
    logline: str = ""
    # 核心主题
    themes: List[str] = field(default_factory=list)
    # 核心冲突
    core_conflict: str = ""

    # 风格
    style: StyleGuide = field(default_factory=StyleGuide)

    # 世界观
    world: WorldSetting = field(default_factory=WorldSetting)

    # 角色约束
    character_constraints: List[CharacterConstraint] = field(default_factory=list)

    # 写作约束
    forbidden_elements: List[str] = field(default_factory=list)  # 禁止出现的元素
    required_elements: List[str] = field(default_factory=list)  # 必须包含的元素
    tone: str = ""  # 基调: dark/light/epic/intimate

    # 参考作品
    reference_works: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        result = {}
        for k, v in asdict(self).items():
            if isinstance(v, (StyleGuide, WorldSetting)):
                result[k] = asdict(v)
            elif isinstance(v, list) and v and isinstance(v[0], CharacterConstraint):
                result[k] = [asdict(c) for c in v]
            else:
                result[k] = v
        return result

    def to_toml(self) -> str:
        """导出为 TOML 格式"""
        lines = []
        d = self.to_dict()

        # [project]
        lines.append("[project]")
        for k in ("project_name", "genre", "target_audience", "total_chapters_target",
                   "total_words_target", "logline", "core_conflict", "tone"):
            v = d.get(k, "")
            if isinstance(v, list):
                lines.append(f"{k} = {v}")
            elif isinstance(v, (int, float)):
                lines.append(f"{k} = {v}")
            else:
                lines.append(f'{k} = "{v}"')
        lines.append(f'sub_genres = {d.get("sub_genres", [])}')
        lines.append(f'themes = {d.get("themes", [])}')
        lines.append(f'reference_works = {d.get("reference_works", [])}')
        lines.append(f'forbidden_elements = {d.get("forbidden_elements", [])}')
        lines.append(f'required_elements = {d.get("required_elements", [])}')

        # [style]
        lines.append("\n[style]")
        s = d.get("style", {})
        for k, v in s.items():
            if isinstance(v, str):
                lines.append(f'{k} = "{v}"')
            else:
                lines.append(f"{k} = {v}")

        # [world]
        lines.append("\n[world]")
        w = d.get("world", {})
        for k, v in w.items():
            if isinstance(v, list):
                lines.append(f"{k} = {v}")
            elif isinstance(v, str):
                lines.append(f'{k} = "{v}"')

        # [[character_constraints]]
        for cc in d.get("character_constraints", []):
            lines.append("\n[[character_constraints]]")
            for k, v in cc.items():
                if isinstance(v, list):
                    lines.append(f"{k} = {v}")
                else:
                    lines.append(f'{k} = "{v}"')

        return "\n".join(lines) + "\n"

    @classmethod
    def from_toml(cls, toml_str: str) -> "ProjectDefinition":
        """从 TOML 字符串加载"""
        data = tomllib.loads(toml_str)

        proj = data.get("project", {})
        style_data = data.get("style", {})
        world_data = data.get("world", {})
        chars_data = data.get("character_constraints", [])

        style = StyleGuide(
            narrative_pov=style_data.get("narrative_pov", "third_person_limited"),
            tense=style_data.get("tense", "past"),
            description_density=style_data.get("description_density", "medium"),
            dialogue_ratio=style_data.get("dialogue_ratio", 0.4),
            chapter_word_target=style_data.get("chapter_word_target", 3500),
            sentence_style=style_data.get("sentence_style", "mixed"),
        )

        world = WorldSetting(
            time_period=world_data.get("time_period", ""),
            location=world_data.get("location", ""),
            physics=world_data.get("physics", ""),
            society=world_data.get("society", ""),
            history=world_data.get("history", ""),
            rules=world_data.get("rules", []),
        )

        chars = [
            CharacterConstraint(
                name=c.get("name", ""),
                core_traits=c.get("core_traits", []),
                must_not_do=c.get("must_not_do", []),
                arc_summary=c.get("arc_summary", ""),
                voice_notes=c.get("voice_notes", ""),
            )
            for c in chars_data
        ]

        return cls(
            project_name=proj.get("project_name", ""),
            genre=proj.get("genre", ""),
            sub_genres=proj.get("sub_genres", []),
            target_audience=proj.get("target_audience", ""),
            total_chapters_target=proj.get("total_chapters_target", 100),
            total_words_target=proj.get("total_words_target", 350000),
            logline=proj.get("logline", ""),
            themes=proj.get("themes", []),
            core_conflict=proj.get("core_conflict", ""),
            style=style,
            world=world,
            character_constraints=chars,
            forbidden_elements=proj.get("forbidden_elements", []),
            required_elements=proj.get("required_elements", []),
            tone=proj.get("tone", ""),
            reference_works=proj.get("reference_works", []),
        )

    @classmethod
    def from_project_config(cls, project_name: str, config: Any) -> "ProjectDefinition":
        """从已有项目配置创建（兼容现有项目，支持 dict 和 Pydantic model）"""
        def _get(key: str, default=""):
            if isinstance(config, dict):
                return config.get(key, default)
            return getattr(config, key, default)

        def _get_list(key: str):
            if isinstance(config, dict):
                return config.get(key, [])
            return getattr(config, key, [])

        return cls(
            project_name=project_name,
            genre=_get("genre"),
            themes=_get_list("emotion_tags") + _get_list("plot_tags"),
            target_audience=_get("target_audience"),
            logline=_get("description"),
            core_conflict=_get("core_conflict"),
            world=WorldSetting(
                location=_get("world_setting"),
                rules=_get_list("world_rules"),
            ),
            tone=_get("tone"),
        )

    @staticmethod
    def get_path(project_id: str) -> Path:
        return Path(f"./projects/{project_id}/storycraft.toml")

    def save(self, project_id: str):
        """保存到项目目录"""
        path = self.get_path(project_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        toml_str = self.to_toml()
        path.write_text(toml_str, encoding="utf-8")
        logger.info(f"项目定义已保存: {path}")

    @classmethod
    def load(cls, project_id: str) -> Optional["ProjectDefinition"]:
        """从项目目录加载"""
        path = cls.get_path(project_id)
        if not path.exists():
            return None
        try:
            toml_str = path.read_text(encoding="utf-8")
            return cls.from_toml(toml_str)
        except Exception as e:
            logger.warning(f"加载项目定义失败 {path}: {e}")
            return None

    @classmethod
    def load_or_create(cls, project_id: str, project_name: str = "", config: Dict = None) -> "ProjectDefinition":
        """加载或创建项目定义"""
        existing = cls.load(project_id)
        if existing:
            return existing
        if config:
            return cls.from_project_config(project_name, config)
        return cls(project_name=project_name)

    def to_prompt_context(self) -> str:
        """生成注入 Agent 的上下文文本"""
        d = self.to_dict()
        lines = ["## 项目定义 (storycraft.toml)"]
        lines.append(f"- 作品名: {d.get('project_name', '未命名')}")
        lines.append(f"- 题材: {d.get('genre', '未设定')}")
        lines.append(f"- 一句话: {d.get('logline', '')}")
        lines.append(f"- 核心冲突: {d.get('core_conflict', '')}")
        lines.append(f"- 主题: {', '.join(d.get('themes', []))}")
        lines.append(f"- 基调: {d.get('tone', '')}")

        s = d.get("style", {})
        lines.append(f"- 叙事: {s.get('narrative_pov', '')} / {s.get('tense', '')}")
        lines.append(f"- 章目标字数: {s.get('chapter_word_target', 3500)}")

        w = d.get("world", {})
        if w.get("rules"):
            lines.append(f"- 世界规则: {'; '.join(w['rules'])}")

        if d.get("forbidden_elements"):
            lines.append(f"- 禁止: {', '.join(d['forbidden_elements'])}")

        for cc in d.get("character_constraints", []):
            lines.append(f"- {cc['name']}: {', '.join(cc.get('core_traits', []))}")
            if cc.get("must_not_do"):
                lines.append(f"  绝对不能: {', '.join(cc['must_not_do'])}")

        return "\n".join(lines)
