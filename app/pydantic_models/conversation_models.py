"""
对话相关 Pydantic 模型
ConversationSession / Message / TaskProposal
"""

from datetime import datetime
from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field
import uuid


# ── 消息模型 ──

class Message(BaseModel):
    """对话消息"""
    role: str  # "user" | "agent" | "system"
    content: str
    timestamp: datetime = Field(default_factory=datetime.now)
    metadata: Dict[str, Any] = Field(default_factory=dict)


# ── 任务提案 ──

class TaskProposal(BaseModel):
    """Agent 提出的任务提案（需用户确认）"""
    task_id: str = Field(default_factory=lambda: f"task_{uuid.uuid4().hex[:8]}")
    intent: str  # "request_generation" | "request_analysis" | "modify_setting"
    title: str
    description: str
    params: Dict[str, Any] = Field(default_factory=dict)  # 执行参数
    status: str = "pending"  # pending | approved | rejected | executed
    result: Optional[Dict[str, Any]] = None


# ── 对话会话 ──

class ConversationSession(BaseModel):
    """对话会话"""
    session_id: str = Field(default_factory=lambda: f"conv_{uuid.uuid4().hex[:8]}")
    project_id: str
    title: str = "新对话"
    messages: List[Message] = Field(default_factory=list)
    task_proposals: List[TaskProposal] = Field(default_factory=list)
    novel_context: Dict[str, Any] = Field(default_factory=dict)  # 缓存的小说状态
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)
    max_messages: int = 50  # 保留最近 N 条消息


# ── 请求模型 ──

class CreateConversationRequest(BaseModel):
    """创建对话请求"""
    project_id: str
    title: str = "新对话"


class ChatRequest(BaseModel):
    """发送消息请求"""
    message: str
    #: 用户当前正在查看的章节（前端带上；"改正文"没指明章节时用它消歧，避免规划器猜错章）
    chapter_number: Optional[int] = None


class ExecuteTaskRequest(BaseModel):
    """执行任务请求"""
    params: Optional[Dict[str, Any]] = None


# ── 响应模型 ──

class ChatResponse(BaseModel):
    """对话响应"""
    session_id: str
    message: Message
    task_proposals: List[TaskProposal] = Field(default_factory=list)
    novel_context: Optional[Dict[str, Any]] = None


class IntentClassification(BaseModel):
    """意图分类结果"""
    intent: str  # discuss | suggest_intent | request_generation | request_analysis | modify_setting
    confidence: float
    reasoning: str
