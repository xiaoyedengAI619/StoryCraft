"""
Context Agent 提示词模板
基于 prompt/agents/context-agent.md 的最佳实践
"""


class ContextAgentTemplate:
    """Context Agent 提示词模板"""

    # 9 板块任务书模板
    TASK_BRIEF_TEMPLATE = """
# 第 {chapter_number} 章创作任务书

## 1. 本章核心任务
**目标**：{goal}
**阻力**：{obstacle}
**代价**：{cost}
**核心冲突**：{conflict}
**必须完成**：{must_complete}
**绝对不能**：{must_not}
**反派层级**：{villain_level}

## 2. 接住上章
**上章钩子**：{previous_hook}
**读者期待**：{reader_expectation}
**开头建议**：{opening_suggestion}

## 3. 出场角色
{characters_info}

**角色状态冲突预警**：{status_warning}

## 4. 场景与力量约束
**地点**：{location}
**可用能力**：{available_abilities}
**禁用能力**：{forbidden_abilities}

## 5. 时间约束
**上章时间锚点**：{previous_time}
**本章时间锚点**：{current_time}
**允许推进跨度**：{time_span}
**时间过渡要求**：{time_transition}
**倒计时状态**：{countdown_status}

## 6. 风格指导
**本章类型**：{chapter_type}
**参考样本**：{reference_samples}
**最近模式**：{recent_patterns}
**本章建议**：{style_suggestion}

## 7. 连续性与伏笔
**时间/位置/情绪连贯**：{continuity}
**必须处理的伏笔**：{must_handle_foreshadowing}
**可选伏笔**：{optional_foreshadowing}

## 8. 追读力策略
**未闭合问题**：{open_questions}
**钩子类型/强度**：{hook_type_strength}
**微兑现建议**：{micro_payoff}
**差异化提示**：{differentiation}

## 9. Strand Weave 节奏
**本章 Strand 类型**：{strand_type}
**Quest 连续数**：{quest_streak}
**Fire 断档数**：{fire_gap}
**Constellation 断档数**：{constellation_gap}
**节奏预警**：{pacing_warning}
"""

    # Writing Contract 模板
    WRITING_CONTRACT_TEMPLATE = """
# 写作合同（Context Contract）

## 核心要素
- **目标**：{goal}
- **阻力**：{obstacle}
- **代价**：{cost}
- **本章变化**：{chapter_change}
- **未闭合问题**：{open_questions}
- **核心冲突一句话**：{core_conflict}

## 开篇设计
- **开头类型**：{opening_type}
- **情绪节奏**：{emotion_rhythm}
- **信息密度**：{info_density}
- **是否过渡章**：{is_transition}

## 追读力设计
- **钩子类型**：{hook_type}
- **钩子强度**：{hook_strength}
- **微兑现清单**：{micro_payoffs}
- **爽点模式**：{cool_point_pattern}
"""

    # Execution Package 模板
    EXECUTION_PACKAGE_TEMPLATE = """
# 执行包（Step 2A 直写提示词）

## 章节节拍
1. **开场触发**：{opening_trigger}
2. **推进/受阻**：{progress_or_block}
3. **反转/兑现**：{reversal_or_payoff}
4. **章末钩子**：{ending_hook}

## 不可变事实清单
### 大纲事实
{outline_facts}

### 设定事实
{setting_facts}

### 承接事实
{continuation_facts}

## 禁止事项
- ❌ 越级能力：{forbidden_power_ups}
- ❌ 无因果跳转：{forbidden_jumps}
- ❌ 设定冲突：{setting_conflicts}
- ❌ 剧情硬拐：{plot_force}

## 终检清单
### 本章必须满足
{must_satisfy}

### Fail 条件
{fail_conditions}
"""

    @classmethod
    def build_task_brief(cls, **kwargs) -> str:
        """构建任务书"""
        return cls.TASK_BRIEF_TEMPLATE.format(**kwargs)

    @classmethod
    def build_writing_contract(cls, **kwargs) -> str:
        """构建写作合同"""
        return cls.WRITING_CONTRACT_TEMPLATE.format(**kwargs)

    @classmethod
    def build_execution_package(cls, **kwargs) -> str:
        """构建执行包"""
        return cls.EXECUTION_PACKAGE_TEMPLATE.format(**kwargs)

    # 红线校验系统（基于 context-agent.md Step 6）
    RED_LINE_CHECK_PROMPT = """
## 🔴 红线校验（必须全部通过）

请自查以下 6 条红线：

| # | 红线 | 检查内容 |
|---|------|---------|
| 1 | 不可变事实冲突 | 本章内容是否违反了大纲事实、设定事实、承接事实？ |
| 2 | 时空跳跃无承接 | 场景转换是否有时间/空间标记？是否出现瞬移？ |
| 3 | 能力或信息无因果来源 | 新能力/新信息是否有铺垫？符合因果关系？ |
| 4 | 角色动机断裂 | 角色行为是否有可追溯的动机？是否 OOC？ |
| 5 | 合同与任务书冲突 | 本任务书的字段是否自相矛盾？ |
| 6 | 时间逻辑错误 | 时间锚点是否前后一致？倒计时是否正确？ |

**判定**: 任一红线未通过 → 必须修正后再写。
"""

    @classmethod
    def build_redline_check(cls) -> str:
        """构建红线校验提示词"""
        return cls.RED_LINE_CHECK_PROMPT

    @classmethod
    def build_complete_brief(
        cls,
        task_brief_params: dict,
        contract_params: dict,
        execution_params: dict,
        volume_section: str = "",
        genre_section: str = "",
        hot_section: str = "",
        memory_section: str = "",
    ) -> str:
        """构建完整的创作任务书

        可选板块（按注入顺序）：热点实体 → 长期记忆 → 题材指导 → 分卷约束。
        memory_section 由 ContextAgent._build_long_term_memory 生成，
        是三层记忆中 Tier-2 首次真正进入生成 prompt 的通道。
        """
        parts = [cls.build_task_brief(**task_brief_params)]
        if hot_section:
            parts.append(hot_section)
        if memory_section:
            parts.append(memory_section)
        if genre_section:
            parts.append(genre_section)
        if volume_section:
            parts.append(volume_section)
        parts.extend([
            cls.build_writing_contract(**contract_params),
            cls.build_execution_package(**execution_params),
            cls.build_redline_check(),
        ])
        return "\n\n---\n\n".join(parts)
