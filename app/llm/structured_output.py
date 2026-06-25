"""
结构化输出 — instructor + Pydantic，替换手写正则 JSON 解析

提供 AgentResponse 统一响应格式（双结构输出）：
- markdown_view: 人类可读的 Markdown 文本
- structured_data: 前端组件消费的结构化数据
"""

from pydantic import BaseModel, Field
from typing import Any


class QualityReviewResult(BaseModel):
    """六维质量审查结果"""
    total_score: float = Field(..., ge=0, le=100, description="总分 0-100")
    dimension_scores: dict[str, float] = Field(
        default_factory=dict,
        description="分项得分: shuang/pacing/consistency/ooc/continuity/readability"
    )
    key_issues: list[str] = Field(default_factory=list, description="关键问题列表")
    suggestions: list[str] = Field(default_factory=list, description="改进建议")
    overall_assessment: str = Field(..., description="总体评价")


class AgentResponse(BaseModel):
    """Agent 统一响应格式 — 双结构输出"""

    # ── 人类可读层 ──
    markdown_view: str = Field(
        default="",
        description="用户可见的 Markdown 文本。前端用 marked 渲染。"
    )

    # ── 结构化数据层 ──
    structured_data: dict[str, Any] = Field(
        default_factory=dict,
        description="机器可读的结构化数据，驱动前端组件。"
    )

    # ── 元数据 ──
    intent: str = Field(default="discuss", description="意图分类")
    executed_steps: list[str] = Field(default_factory=list, description="已执行的工具列表")
    permission_required: str = Field(default="none", description="需确认的操作")


class IntentClassification(BaseModel):
    """意图分类结果"""
    intent: str = Field(description="意图类型: query/discuss/suggest_intent/request_generation/request_analysis/modify_setting")
    confidence: float = Field(default=1.0, ge=0, le=1, description="置信度")
    reasoning: str = Field(default="", description="分类理由")
    translated_message: str = Field(default="", description="翻译后的精确指令（suggest_intent 时）")


class ExecutionPlan(BaseModel):
    """执行计划"""
    steps: list[dict[str, Any]] = Field(description="执行步骤列表")
    needs_approval: bool = Field(default=False, description="是否需要用户确认")
    summary: str = Field(default="", description="计划摘要")
