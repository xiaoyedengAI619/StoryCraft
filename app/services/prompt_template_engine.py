"""
提示词模板引擎

面试考点：
1. 模板模式（Design Pattern）
2. 字符串格式化和模板渲染
3. 配置管理
4. 动态加载
"""

import json
import os
from typing import Dict, Optional, List
from pathlib import Path
from loguru import logger


class PromptTemplateEngine:
    """
    提示词模板引擎

    面试可能问：为什么需要模板引擎？
    答：
    1. 复用性：同一题材的提示词可以复用
    2. 可维护性：修改提示词不需要改代码
    3. 可扩展性：轻松添加新题材
    4. 用户自定义：支持用户创建自己的模板
    """

    def __init__(self, templates_dir: str = "data/templates"):
        """
        初始化模板引擎

        面试考点：单例模式 vs 实例化
        - 这里使用实例化，因为可能需要多个模板引擎实例
        - 如果全局只需要一个，可以使用单例模式
        """
        self.templates_dir = Path(templates_dir)
        self.templates_cache: Dict[str, Dict] = {}
        self._load_all_templates()

    def _load_all_templates(self):
        """
        加载所有模板

        面试考点：
        1. 文件 I/O 操作
        2. 异常处理
        3. 缓存策略
        """
        try:
            if not self.templates_dir.exists():
                logger.warning(f"模板目录不存在: {self.templates_dir}")
                self.templates_dir.mkdir(parents=True, exist_ok=True)
                return

            # 遍历所有 JSON 文件
            for template_file in self.templates_dir.glob("*.json"):
                try:
                    with open(template_file, "r", encoding="utf-8") as f:
                        template_data = json.load(f)

                    genre = template_data.get("genre")
                    if genre:
                        self.templates_cache[genre] = template_data
                        logger.info(f"已加载模板: {genre}")

                except Exception as e:
                    logger.error(f"加载模板失败 {template_file}: {e}")

            logger.info(f"共加载 {len(self.templates_cache)} 个模板")

        except Exception as e:
            logger.error(f"加载模板目录失败: {e}")

    def get_template(self, genre: str) -> Optional[Dict]:
        """
        获取指定题材的模板

        面试考点：缓存的使用
        """
        return self.templates_cache.get(genre)

    def render_prompt(
        self,
        genre: str,
        stage: str,
        variables: Dict
    ) -> Optional[Dict[str, str]]:
        """
        渲染提示词

        面试考点：
        1. 字符串格式化（format vs f-string）
        2. 模板变量替换
        3. 错误处理

        Args:
            genre: 题材类型
            stage: 阶段（outline/detailed_outline/chapter_outline/content_generation）
            variables: 模板变量

        Returns:
            {"system_prompt": "...", "user_prompt": "..."}
        """
        try:
            # 获取模板
            template = self.get_template(genre)
            if not template:
                logger.warning(f"未找到题材模板: {genre}，使用默认模板")
                template = self._get_default_template()

            # 获取对应阶段的模板
            stage_template = template["templates"].get(stage)
            if not stage_template:
                logger.error(f"未找到阶段模板: {stage}")
                return None

            # 渲染系统提示词
            system_prompt = stage_template["system_prompt"]

            # 渲染用户提示词
            user_prompt_template = stage_template["user_prompt_template"]
            user_prompt = self._safe_format(user_prompt_template, variables)

            return {
                "system_prompt": system_prompt,
                "user_prompt": user_prompt
            }

        except Exception as e:
            logger.error(f"渲染提示词失败: {e}")
            return None

    def _safe_format(self, template: str, variables: Dict) -> str:
        """
        安全的字符串格式化

        面试考点：为什么需要"安全"的格式化？
        答：
        1. 避免 KeyError：模板中的变量可能不存在
        2. 提供默认值：缺失的变量使用空字符串
        3. 容错性：即使部分变量缺失，也能生成可用的提示词
        """
        try:
            # 为所有可能的变量提供默认值
            safe_variables = {
                "genre": "",
                "plot_tags": "",
                "emotion_tags": "",
                "time_setting": "",
                "user_input": "",
                "outline_content": "",
                "detailed_outline_content": "",
                "characters_info": "",
                "chapter_number": "",
                "previous_summary": "",
                "chapter_outline": "",
                "relationships": "",
                "previous_content": "",
                "rag_context": "",
                "user_instruction": "",
                "current_context": "",
                "brief_description": "",
                "genre_context": "",
                "role": "",
            }

            # 更新为实际提供的变量
            safe_variables.update(variables)

            # 格式化
            return template.format(**safe_variables)

        except KeyError as e:
            logger.warning(f"模板变量缺失: {e}")
            # 尝试部分格式化
            return template
        except Exception as e:
            logger.error(f"格式化失败: {e}")
            return template

    def _get_default_template(self) -> Dict:
        """
        获取默认模板

        面试考点：降级策略（Fallback）
        - 当找不到特定模板时，使用通用模板
        - 保证系统的鲁棒性
        """
        return {
            "genre": "通用",
            "templates": {
                "outline": {
                    "system_prompt": "你是一位经验丰富的小说作家。",
                    "user_prompt_template": "请为以下小说创作大纲：\n\n{user_input}"
                },
                "detailed_outline": {
                    "system_prompt": "你是一位小说编剧。",
                    "user_prompt_template": "请基于大纲生成细纲：\n\n{outline_content}"
                },
                "chapter_outline": {
                    "system_prompt": "你是一位章节规划师。",
                    "user_prompt_template": "请创建第 {chapter_number} 章的章纲。"
                },
                "content_generation": {
                    "system_prompt": "你是一位小说作家。",
                    "user_prompt_template": "请继续创作：\n\n{user_instruction}\n\n{current_context}"
                }
            }
        }

    def list_available_genres(self) -> List[str]:
        """列出所有可用的题材"""
        return list(self.templates_cache.keys())

    def add_custom_template(
        self,
        genre: str,
        template_data: Dict
    ) -> bool:
        """
        添加自定义模板

        面试考点：
        1. 动态扩展
        2. 数据持久化
        3. 用户自定义功能
        """
        try:
            # 验证模板格式
            if not self._validate_template(template_data):
                logger.error("模板格式不正确")
                return False

            # 保存到文件
            template_file = self.templates_dir / f"{genre}.json"
            with open(template_file, "w", encoding="utf-8") as f:
                json.dump(template_data, f, ensure_ascii=False, indent=2)

            # 更新缓存
            self.templates_cache[genre] = template_data

            logger.info(f"自定义模板已添加: {genre}")
            return True

        except Exception as e:
            logger.error(f"添加自定义模板失败: {e}")
            return False

    def _validate_template(self, template_data: Dict) -> bool:
        """
        验证模板格式

        面试考点：数据验证的重要性
        """
        required_keys = ["genre", "templates"]
        if not all(key in template_data for key in required_keys):
            return False

        required_stages = [
            "outline",
            "detailed_outline",
            "chapter_outline",
            "content_generation"
        ]

        templates = template_data.get("templates", {})
        for stage in required_stages:
            if stage not in templates:
                return False

            stage_template = templates[stage]
            if "system_prompt" not in stage_template:
                return False
            if "user_prompt_template" not in stage_template:
                return False

        return True

    def reload_templates(self):
        """
        重新加载模板

        面试考点：热更新
        - 不需要重启服务就能加载新模板
        - 适用于生产环境的配置更新
        """
        self.templates_cache.clear()
        self._load_all_templates()
        logger.info("模板已重新加载")
