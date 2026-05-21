"""
多信号相关性模型（LLM Wiki P0）
用 4 个独立信号替代简单的关系强度值，提升关系评估精度
"""

from typing import Dict, List, Any, Optional, Set
from math import log
from collections import defaultdict
from loguru import logger


class RelationshipSignalModel:
    """多信号相关性计算器

    4 个正交信号：
    - directLink (权重 0.40): 直接互动频率/密度
    - sourceOverlap (权重 0.25): 共现场景/地点重叠度
    - adamicAdar (权重 0.20): 共享熟人网络得分
    - typeAffinity (权重 0.15): 关系类型兼容性
    """

    WEIGHTS = {
        "directLink": 0.40,
        "sourceOverlap": 0.25,
        "adamicAdar": 0.20,
        "typeAffinity": 0.15,
    }

    # 关系类型亲和力矩阵（类型对→兼容度 0-1）
    TYPE_AFFINITY = {
        ("mentor", "student"): 0.95,
        ("friend", "friend"): 0.85,
        ("lover", "lover"): 0.90,
        ("family", "family"): 0.80,
        ("rival", "rival"): 0.70,
        ("enemy", "enemy"): 0.60,
        ("friend", "rival"): 0.40,
        ("family", "enemy"): 0.10,
        ("mentor", "enemy"): 0.15,
        ("friend", "lover"): 0.75,
    }

    def compute_all_signals(
        self,
        entity_a: str,
        entity_b: str,
        interactions: List[Dict],
        appearances: Dict[str, List[int]],
        all_relationships: List[Dict],
    ) -> Dict[str, Any]:
        """计算两个角色间的全部 4 个信号

        Args:
            entity_a/b: 角色名称
            interactions: 所有互动记录列表
            appearances: {角色名: [出场章节号]} dict
            all_relationships: 所有关系记录列表
        """
        signals = {
            "directLink": self._direct_link(entity_a, entity_b, interactions),
            "sourceOverlap": self._source_overlap(entity_a, entity_b, appearances),
            "adamicAdar": self._adamic_adar(entity_a, entity_b, interactions),
            "typeAffinity": self._type_affinity(entity_a, entity_b, all_relationships),
        }
        signals["composite"] = sum(
            signals[s] * self.WEIGHTS[s] for s in signals
        )
        return signals

    # ── 信号 1: 直接链接 ──

    def _direct_link(
        self, a: str, b: str, interactions: List[Dict]
    ) -> float:
        """统计两角色间的直接互动密度，映射到 0-1"""
        pair_count = 0
        total_intensity = 0.0
        for ix in interactions:
            participants = set(ix.get("participants", []))
            if a in participants and b in participants:
                pair_count += 1
                total_intensity += ix.get("intensity", 0.5)

        if pair_count == 0:
            return 0.0
        # 对数归一化：1 次互动 ~0.3，10 次 ~0.7，50 次 ~0.95
        freq_score = min(1.0, log(pair_count + 1) / log(10))
        avg_intensity = total_intensity / pair_count
        return round(0.5 * freq_score + 0.5 * avg_intensity, 3)

    # ── 信号 2: 来源重叠（共现章节） ──

    def _source_overlap(
        self, a: str, b: str, appearances: Dict[str, List[int]]
    ) -> float:
        """Jaccard 指数：两角色共同出场的章节比例"""
        ch_a = set(appearances.get(a, []))
        ch_b = set(appearances.get(b, []))
        if not ch_a or not ch_b:
            return 0.0
        intersection = ch_a & ch_b
        union = ch_a | ch_b
        return round(len(intersection) / len(union), 3)

    # ── 信号 3: Adamic-Adar 熟人网络 ──

    def _adamic_adar(
        self, a: str, b: str, interactions: List[Dict]
    ) -> float:
        """计算共享第三方的 Adar 得分（共享熟人数越多→越紧密）"""
        a_neighbors: Set[str] = set()
        b_neighbors: Set[str] = set()
        neighbor_interactions: Dict[str, int] = defaultdict(int)

        for ix in interactions:
            participants = set(ix.get("participants", []))
            if a in participants:
                for p in participants:
                    if p != a:
                        a_neighbors.add(p)
                        neighbor_interactions[p] += 1
            if b in participants:
                for p in participants:
                    if p != b:
                        b_neighbors.add(p)
                        neighbor_interactions[p] += 1

        shared = a_neighbors & b_neighbors
        if not shared:
            return 0.0

        score = sum(
            1.0 / log(neighbor_interactions[n] + 2)
            for n in shared
        )
        return round(min(1.0, score / 5.0), 3)

    # ── 信号 4: 类型亲和力 ──

    def _type_affinity(
        self, a: str, b: str, relationships: List[Dict]
    ) -> float:
        """根据已知关系类型计算兼容性"""
        a_type = None
        for r in relationships:
            participants = {r.get("entity_a", ""), r.get("entity_b", "")}
            if a in participants and b in participants:
                a_type = r.get("relationship_type")
                break

        if a_type is None:
            return 0.5  # 未知关系，中性

        pair = (a_type, a_type)
        return round(self.TYPE_AFFINITY.get(pair, 0.50), 3)


# 全局单例
signal_model = RelationshipSignalModel()
