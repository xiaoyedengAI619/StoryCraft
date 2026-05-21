"""
DAG 编排引擎（DAG Orchestrator）
将硬编码串行管道替换为声明式 DAG 调度，支持拓扑排序 + 并行执行 + 计时追踪
"""

import asyncio
import time
from dataclasses import dataclass, field
from typing import Callable, Any, Dict, List, Optional
from collections import defaultdict, deque
from loguru import logger


@dataclass
class TaskNode:
    """DAG 任务节点"""
    name: str
    func: Callable  # async (ctx: dict) -> Any
    depends_on: List[str] = field(default_factory=list)
    description: str = ""

    def __hash__(self):
        return hash(self.name)


class DAGOrchestrator:
    """DAG 编排引擎 —— 拓扑排序 + 分层并行执行"""

    def __init__(self):
        self._pipelines: Dict[str, List[TaskNode]] = {}
        logger.info("DAG 编排引擎初始化完成")

    def register(self, name: str, tasks: List[TaskNode]):
        """注册管道定义"""
        self._validate_dag(tasks)
        self._pipelines[name] = tasks
        logger.info(f"管道已注册: {name} ({len(tasks)} 个节点)")

    def _validate_dag(self, tasks: List[TaskNode]):
        """验证管道为合法 DAG（无环）"""
        task_names = {t.name for t in tasks}
        for t in tasks:
            for dep in t.depends_on:
                if dep not in task_names:
                    raise ValueError(f"任务 '{t.name}' 依赖了不存在的任务 '{dep}'")

        # 拓扑排序检测环
        in_degree = {t.name: len(t.depends_on) for t in tasks}
        adj = defaultdict(list)
        for t in tasks:
            for dep in t.depends_on:
                adj[dep].append(t.name)

        q = deque([name for name, deg in in_degree.items() if deg == 0])
        visited = 0
        while q:
            node = q.popleft()
            visited += 1
            for neighbor in adj[node]:
                in_degree[neighbor] -= 1
                if in_degree[neighbor] == 0:
                    q.append(neighbor)

        if visited != len(tasks):
            raise ValueError(f"管道包含环！已访问 {visited}/{len(tasks)} 个节点")

    def _topological_levels(self, tasks: List[TaskNode]) -> List[List[TaskNode]]:
        """将任务按拓扑层级分组，同一层级内的任务可并行执行"""
        task_map = {t.name: t for t in tasks}
        in_degree = {t.name: len(t.depends_on) for t in tasks}
        adj = defaultdict(list)
        for t in tasks:
            for dep in t.depends_on:
                adj[dep].append(t.name)

        # 统一使用任务名字符串
        q = deque([t.name for t in tasks if len(t.depends_on) == 0])
        levels = []

        while q:
            level = [task_map[name] for name in q]
            levels.append(level)

            next_q = deque()
            for node_name in q:
                for neighbor in adj[node_name]:
                    in_degree[neighbor] -= 1
                    if in_degree[neighbor] == 0:
                        next_q.append(neighbor)
            q = next_q

        return levels

    async def execute(self, pipeline_name: str, ctx: Dict[str, Any] = None) -> Dict[str, Any]:
        """
        执行管道

        Args:
            pipeline_name: 注册的管道名
            ctx: 共享上下文字典（任务间传递数据）

        Returns:
            {task_name: result, ..., "_timing": {...}, "_ctx": ctx}
        """
        if pipeline_name not in self._pipelines:
            raise ValueError(f"未知管道: {pipeline_name}。已注册: {list(self._pipelines.keys())}")

        tasks = self._pipelines[pipeline_name]
        if ctx is None:
            ctx = {}

        results: Dict[str, Any] = {}
        timing: Dict[str, float] = {}
        levels = self._topological_levels(tasks)

        logger.info(f"开始执行管道 '{pipeline_name}' ({len(tasks)} 节点, {len(levels)} 层)")

        pipe_start = time.perf_counter()

        for level_idx, level in enumerate(levels):
            level_names = [t.name for t in level]
            if len(level) == 1:
                task = level[0]
                logger.debug(f"  层级 {level_idx+1}: {task.name} (串行)")
                t0 = time.perf_counter()
                try:
                    results[task.name] = await task.func(ctx)
                except Exception as e:
                    logger.error(f"任务 '{task.name}' 执行失败: {e}")
                    raise
                timing[task.name] = round(time.perf_counter() - t0, 3)
            else:
                logger.debug(f"  层级 {level_idx+1}: {', '.join(level_names)} (并行)")

                async def run_task(task: TaskNode):
                    t0 = time.perf_counter()
                    try:
                        result = await task.func(ctx)
                    except Exception as e:
                        logger.error(f"任务 '{task.name}' 执行失败: {e}")
                        raise
                    elapsed = time.perf_counter() - t0
                    return task.name, result, elapsed

                parallel_results = await asyncio.gather(*[run_task(t) for t in level])
                for name, result, elapsed in parallel_results:
                    results[name] = result
                    timing[name] = round(elapsed, 3)

        total_time = round(time.perf_counter() - pipe_start, 3)
        logger.info(f"管道 '{pipeline_name}' 执行完成，总耗时 {total_time}s")

        # 计算并行节省的时间
        sequential_time = sum(timing.values())
        saved = round(sequential_time - total_time, 3) if len(levels) < len(tasks) else 0

        results["_timing"] = {
            "total": total_time,
            "sequential_equivalent": sequential_time,
            "parallel_saved": saved,
            "task_times": timing,
            "levels": len(levels),
        }
        results["_ctx"] = ctx

        return results

    def get_pipeline_graph(self, pipeline_name: str) -> Dict[str, Any]:
        """获取管道 DAG 结构（用于可视化）"""
        if pipeline_name not in self._pipelines:
            raise ValueError(f"未知管道: {pipeline_name}")
        tasks = self._pipelines[pipeline_name]
        levels = self._topological_levels(tasks)
        return {
            "name": pipeline_name,
            "task_count": len(tasks),
            "levels": [[t.name for t in level] for level in levels],
            "edges": [
                {"from": dep, "to": t.name}
                for t in tasks
                for dep in t.depends_on
            ],
        }
