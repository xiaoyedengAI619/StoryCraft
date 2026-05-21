"""
Louvain 社区检测（LLM Wiki P2）
从角色关系图自动发现子剧情线（社区 = 子剧情）
"""

from typing import Dict, List, Tuple, Set, Any
from collections import defaultdict
from loguru import logger


class LouvainCommunityDetector:
    """Louvain 社区检测器

    用于检测角色关系图中的社区结构，每个社区对应一条子剧情线。
    """

    def __init__(self, max_iterations: int = 100, resolution: float = 1.0):
        self.max_iterations = max_iterations
        self.resolution = resolution  # 分辨率参数，>1 产生更多小社区，<1 产生更少大社区

    def detect(
        self,
        nodes: List[str],
        edges: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """检测社区结构

        Args:
            nodes: 角色名称列表
            edges: 关系边列表，每条边含 entity_a, entity_b, weight (0-1)

        Returns:
            {
                "communities": [{id, nodeCount, cohesion, topNodes, is_subplot}],
                "bridge_nodes": [{name, community_count}],
                "modularity": float,
                "community_count": int,
            }
        """
        if len(nodes) < 3:
            return {
                "communities": [],
                "bridge_nodes": [],
                "modularity": 0.0,
                "community_count": 0,
            }

        # 构建邻接表和边权重
        node_index = {name: i for i, name in enumerate(nodes)}
        n = len(nodes)
        adjacency = defaultdict(float)
        degrees = defaultdict(float)

        for edge in edges:
            a = edge.get("entity_a", "")
            b = edge.get("entity_b", "")
            weight = edge.get("weight", 0.5)
            # 多信号得分优先
            signals = edge.get("_signals", {})
            if signals:
                weight = signals.get("composite", weight)

            if a in node_index and b in node_index:
                i, j = node_index[a], node_index[b]
                if i > j:
                    i, j = j, i
                adjacency[(i, j)] = weight
                degrees[i] += weight
                degrees[j] += weight

        total_weight = sum(adjacency.values())
        if total_weight == 0:
            return {
                "communities": [{"id": 0, "nodeCount": n, "cohesion": 0.0, "topNodes": nodes[:5], "is_subplot": False}],
                "bridge_nodes": [],
                "modularity": 0.0,
                "community_count": 1,
            }

        # Phase 1: 局部移动优化
        communities = list(range(n))  # 每个节点初始在自己社区

        for _ in range(self.max_iterations):
            moved = False
            for node_i in range(n):
                current_community = communities[node_i]

                # 计算将此节点移到各邻居社区后的模块度增益
                neighbor_communities: Dict[int, float] = defaultdict(float)
                for (a, b), w in adjacency.items():
                    if a == node_i and communities[b] != current_community:
                        neighbor_communities[communities[b]] += w
                    elif b == node_i and communities[a] != current_community:
                        neighbor_communities[communities[a]] += w

                if not neighbor_communities:
                    continue

                # 移除当前节点的社区贡献
                ki = degrees[node_i]
                best_community = current_community
                best_gain = 0.0

                for comm, neighbor_weight in neighbor_communities.items():
                    # 模块度增益 = ΔQ = (Σ_in + 2*ki_in) / 2m - ((Σ_tot + ki) / 2m)^2
                    #             - (Σ_in / 2m - (Σ_tot / 2m)^2 - (ki / 2m)^2)
                    # Simplified: gain = neighbor_weight / total_weight
                    #             - resolution * ki * community_total / (2 * total_weight^2)
                    comm_total_degree = sum(
                        degrees[n] for n in range(n) if communities[n] == comm
                    )
                    gain = (
                        neighbor_weight / total_weight
                        - self.resolution * ki * comm_total_degree / (2 * total_weight * total_weight)
                    )

                    if gain > best_gain:
                        best_gain = gain
                        best_community = comm

                if best_community != current_community:
                    communities[node_i] = best_community
                    moved = True

            if not moved:
                break

        # 重组社区为连续 ID
        community_map: Dict[int, int] = {}
        community_members: Dict[int, List[str]] = defaultdict(list)

        for i, comm in enumerate(communities):
            if comm not in community_map:
                community_map[comm] = len(community_map)
            new_id = community_map[comm]
            community_members[new_id].append(nodes[i])

        # 计算每个社区的指标
        result_communities = []
        bridge_nodes = []

        for comm_id, member_names in community_members.items():
            member_set = set(member_names)

            # 凝聚力 = 社区内部边权重 / 社区总度
            internal_weight = 0.0
            external_weight = 0.0
            community_edges = 0

            for (a, b), w in adjacency.items():
                a_in = communities[a] == list(community_map.keys())[
                    list(community_map.values()).index(comm_id)
                ]
                b_in = communities[b] == list(community_map.keys())[
                    list(community_map.values()).index(comm_id)
                ]

                # 简化：通过 node_index 映射判断
                pass

            # 使用更简单的方法计算凝聚力
            member_indices = {node_index[name] for name in member_names}
            for (a, b), w in adjacency.items():
                a_in = a in member_indices
                b_in = b in member_indices
                if a_in and b_in:
                    internal_weight += w
                    community_edges += 1

            total_degree = sum(degrees[node_index[name]] for name in member_names)
            cohesion = internal_weight / max(total_degree, 0.001)

            # 桥接节点检测
            for name in member_names:
                ni = node_index[name]
                bridge_count = 0
                connected_comms = set()
                for (a, b), w in adjacency.items():
                    if a == ni and communities[b] != communities[ni]:
                        connected_comms.add(communities[b])
                    elif b == ni and communities[a] != communities[ni]:
                        connected_comms.add(communities[a])
                if len(connected_comms) >= 2:
                    bridge_nodes.append({
                        "name": name,
                        "community_count": len(connected_comms),
                        "bridges_between": [
                            list(community_members[community_map[c]])[:3]
                            for c in connected_comms
                            if c in community_map
                        ],
                    })

            is_subplot = len(member_names) >= 3 and cohesion > 0.1
            result_communities.append({
                "id": comm_id,
                "nodeCount": len(member_names),
                "cohesion": round(cohesion, 3),
                "topNodes": member_names[:5],
                "is_subplot": is_subplot,
                "internal_edges": community_edges,
            })

        # 按规模排序
        result_communities.sort(key=lambda c: c["nodeCount"], reverse=True)

        # 计算模块度 Q
        modularity = 0.0
        for i in range(n):
            for j in range(n):
                if communities[i] == communities[j]:
                    a_ij = adjacency.get((min(i, j), max(i, j)), 0)
                    expected = degrees[i] * degrees[j] / (2 * total_weight) if total_weight > 0 else 0
                    modularity += a_ij - expected
        modularity = modularity / (2 * total_weight) if total_weight > 0 else 0.0
        modularity *= self.resolution

        logger.info(
            f"Louvain 检测: {len(result_communities)} 个社区, "
            f"{sum(1 for c in result_communities if c['is_subplot'])} 条子剧情线, "
            f"模块度 Q={modularity:.3f}, {len(bridge_nodes)} 个桥接节点"
        )

        return {
            "communities": result_communities,
            "bridge_nodes": bridge_nodes[:10],
            "modularity": round(modularity, 4),
            "community_count": len(result_communities),
        }
