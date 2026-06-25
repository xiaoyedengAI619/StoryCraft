"""
Prompt 管理模块

负责 Prompt 的组装与管理
"""

from typing import List, Dict, Any
from loguru import logger

from app.config.schemas import RAGContext, ShortMemory


class PromptManager:
    """
    Prompt 管理器

    负责组装最终发送给 AI 模型的 Prompt，包括系统提示词、RAG 上下文、短期记忆等
    """

    def __init__(self, system_prompt_template: str = None):
        """
        初始化 Prompt 管理器

        Args:
            system_prompt_template: 自定义系统提示词模板
        """
        self.system_prompt_template = system_prompt_template or self._default_system_prompt()

    @staticmethod
    def _default_system_prompt() -> str:
        """
        默认的系统提示词模板

        Returns:
            系统提示词字符串
        """
        return """你是一位顶尖的网络小说作家，擅长创作引人入胜的故事情节。

【核心要求】
1. 严格遵循用户的指令进行续写
2. 保持与前文的文风、语气、节奏完全一致
3. 充分利用提供的世界观设定和角色信息，确保不出现设定冲突
4. 参考历史剧情，保持故事连贯性，避免重复或矛盾
5. 注重细节描写，让场景生动、人物鲜活
6. 控制节奏，避免剧情推进过快或过慢

【写作风格】
- 使用生动的描写和对话推动剧情
- 注重人物心理刻画和情感变化
- 适当使用环境描写烘托氛围
- 保持叙事流畅，避免生硬转折

【禁止事项】
- 不要擅自修改已有的世界观设定
- 不要让角色做出与其性格严重不符的行为
- 不要引入与故事主线无关的新元素
- 不要使用过于现代化或不符合故事背景的词汇

现在，请根据以下信息进行创作："""

    def build_final_prompt(
        self,
        instruction: str,
        rag_context: RAGContext,
        short_memory: ShortMemory,
        current_context: str = None
    ) -> List[Dict[str, str]]:
        """
        构建最终的 Prompt 消息列表

        Args:
            instruction: 用户指令（如"描写一场战斗"）
            rag_context: RAG 检索到的上下文
            short_memory: 短期记忆
            current_context: 当前正在写的最后几段话

        Returns:
            OpenAI 格式的消息列表
        """
        messages = []

        # 1. 构建系统消息
        system_content_parts = [self.system_prompt_template]

        # 添加 RAG 上下文
        rag_text = rag_context.to_text()
        if rag_text:
            system_content_parts.append("\n\n" + rag_text)

        # 添加当前上下文
        if current_context:
            system_content_parts.append(
                f"\n\n【当前正文（最后几段）】\n{current_context}"
            )

        system_message = {
            "role": "system",
            "content": "\n".join(system_content_parts)
        }
        messages.append(system_message)

        # 2. 添加短期记忆（历史对话）
        history_messages = short_memory.to_messages()
        if history_messages:
            # 只保留最近的几轮对话，避免上下文过长
            messages.extend(history_messages[-10:])  # 最多保留 10 条

        # 3. 添加当前用户指令
        user_message = {
            "role": "user",
            "content": f"【创作指令】\n{instruction}\n\n请开始创作，直接输出小说正文，不要有任何多余的说明或解释。"
        }
        messages.append(user_message)

        logger.info(
            f"Prompt 构建完成 (total_messages={len(messages)}, "
            f"has_rag={bool(rag_text)}, has_context={bool(current_context)})"
        )

        return messages

    def build_simple_prompt(
        self,
        instruction: str,
        current_context: str = None
    ) -> List[Dict[str, str]]:
        """
        构建简化版 Prompt（不使用 RAG 和记忆）

        Args:
            instruction: 用户指令
            current_context: 当前上下文

        Returns:
            消息列表
        """
        messages = [
            {
                "role": "system",
                "content": self.system_prompt_template
            }
        ]

        if current_context:
            messages.append({
                "role": "system",
                "content": f"【当前正文（最后几段）】\n{current_context}"
            })

        messages.append({
            "role": "user",
            "content": f"【创作指令】\n{instruction}\n\n请开始创作，直接输出小说正文。"
        })

        return messages

    def update_system_prompt(self, new_template: str) -> None:
        """
        更新系统提示词模板

        Args:
            new_template: 新的系统提示词模板
        """
        self.system_prompt_template = new_template
        logger.info("系统提示词模板已更新")

    @staticmethod
    def format_rag_context(rag_context: RAGContext) -> str:
        """
        格式化 RAG 上下文为可读文本

        Args:
            rag_context: RAG 上下文对象

        Returns:
            格式化后的文本
        """
        return rag_context.to_text()
