"""
提示词加载器（Prompt Loader）
从 prompt/ 目录加载 markdown 提示词文件，剥离 agent 操作指令，
保留领域知识内容，转换为 LLM 可用的提示词。
"""

import re
from pathlib import Path
from typing import Optional, List
from loguru import logger


class PromptLoader:
    """提示词加载器 —— 从 prompt/ 目录加载 .md 文件并处理为 LLM 可用提示词"""

    PROMPT_ROOT = Path(__file__).parent.parent.parent / "prompt"

    _cache = {}

    @classmethod
    def _read_file(cls, relative_path: str) -> str:
        file_path = cls.PROMPT_ROOT / relative_path
        if not file_path.exists():
            logger.warning(f"提示词文件不存在: {file_path}")
            return ""
        with open(file_path, "r", encoding="utf-8") as f:
            return f.read()

    @classmethod
    def _strip_frontmatter(cls, text: str) -> str:
        """移除 YAML frontmatter (开头的 --- ... ---)"""
        if text.startswith("---"):
            second_dash = text.find("---", 3)
            if second_dash != -1:
                return text[second_dash + 3:].lstrip("\n")
        return text

    @classmethod
    def _resolve_variables(cls, text: str) -> str:
        """替换 ${CLAUDE_PLUGIN_ROOT} 变量引用"""
        text = text.replace(
            "${CLAUDE_PLUGIN_ROOT:?CLAUDE_PLUGIN_ROOT is required}",
            "prompt"
        )
        text = text.replace("${CLAUDE_PLUGIN_ROOT}", "prompt")
        text = re.sub(
            r'`\$\{CLAUDE_PLUGIN_ROOT\}/references/([^`]+)`',
            r'[参考: prompt/references/\1]',
            text
        )
        return text

    @classmethod
    def _clean_agent_text(cls, text: str) -> str:
        """清理 agent .md 文件，移除操作指令，保留领域知识"""
        # 移除 bash 代码块（包含脚本调用、CLI 命令）
        text = re.sub(r'```bash[\s\S]*?```', '', text)
        # 移除 JSON 输入参数块（agent 自己的输入协议）
        text = re.sub(
            r'\*\*输入参数\*\*:\s*\n```json\s*\n\{.*?\}\s*\n```',
            '',
            text,
            flags=re.DOTALL
        )
        # 移除"并行读取"指令块
        text = re.sub(
            r'\*\*并行读取\*\*:[\s\S]*?(?=\*\*|###|#)',
            '',
            text
        )
        # 移除"输入:" JSON 块
        text = re.sub(
            r'## 输入\s*\n```json[\s\S]*?```',
            '',
            text
        )
        # 移除 CLI 入口步骤 (Step -1)
        text = re.sub(
            r'### Step -1: CLI 入口.*?(?=###|$)', '', text, flags=re.DOTALL
        )
        # 移除"可选: 使用 status_reporter" 等 bash 相关内容
        text = re.sub(
            r'\*\*可选:.*?status.*?\*\*[\s\S]*?(?=\*\*|###)',
            '',
            text
        )
        # 移除多余的连续空行
        text = re.sub(r'\n{3,}', '\n\n', text)
        return text.strip()

    @classmethod
    def load_agent_spec(cls, agent_name: str) -> str:
        """
        加载 agent 规范并转换为 LLM 可用提示词。
        处理：剥离 frontmatter → 解析变量 → 清理操作指令 → 保留领域知识
        """
        cache_key = f"agent:{agent_name}"
        if cache_key in cls._cache:
            return cls._cache[cache_key]

        text = cls._read_file(f"agents/{agent_name}.md")
        if not text:
            return ""

        text = cls._strip_frontmatter(text)
        text = cls._resolve_variables(text)
        text = cls._clean_agent_text(text)

        cls._cache[cache_key] = text
        logger.info(f"加载 agent 提示词: {agent_name} ({len(text)} 字符)")
        return text

    @classmethod
    def load_reference(cls, ref_name: str) -> str:
        """加载 references/ 下的共享参考文档"""
        cache_key = f"reference:{ref_name}"
        if cache_key in cls._cache:
            return cls._cache[cache_key]

        text = cls._read_file(f"references/{ref_name}.md")
        if not text:
            return ""

        text = cls._strip_frontmatter(text)
        cls._cache[cache_key] = text
        return text

    @classmethod
    def load_genre_template(cls, genre_name: str) -> str:
        """加载 templates/genres/ 下的题材模板"""
        cache_key = f"genre_template:{genre_name}"
        if cache_key in cls._cache:
            return cls._cache[cache_key]

        text = cls._read_file(f"templates/genres/{genre_name}.md")
        if not text:
            return ""

        text = cls._strip_frontmatter(text)
        text = cls._resolve_variables(text)
        cls._cache[cache_key] = text
        return text

    @classmethod
    def load_genre_reference(cls, genre_dir: str, file_name: str) -> str:
        """加载 prompt/genres/ 下的题材参考文件"""
        cache_key = f"genre_ref:{genre_dir}/{file_name}"
        if cache_key in cls._cache:
            return cls._cache[cache_key]

        text = cls._read_file(f"genres/{genre_dir}/{file_name}.md")
        if not text:
            return ""

        text = cls._strip_frontmatter(text)
        text = cls._resolve_variables(text)
        cls._cache[cache_key] = text
        return text

    @classmethod
    def get_checker_output_schema(cls) -> str:
        """获取统一的 checker 输出格式说明（仅含 Schema、字段说明、严重度定义）"""
        text = cls.load_reference("checker-output-schema")
        if not text:
            return ""

        sections = []
        for heading in ["标准 JSON Schema", "字段说明", "问题严重度定义"]:
            pattern = rf'^#+\s+{re.escape(heading)}.*?\n([\s\S]*?)(?=^#+\s|\Z)'
            match = re.search(pattern, text, re.MULTILINE)
            if match:
                sections.append(f"## {heading}\n\n{match.group(1).strip()}")

        return "\n\n".join(sections) if sections else ""

    @classmethod
    def clear_cache(cls):
        """清除缓存（测试用）"""
        cls._cache.clear()
