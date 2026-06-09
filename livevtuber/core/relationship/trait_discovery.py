"""
Trait Discovery - 特质发现

从 Consolidator 的 trait_signals 中累积信号，
同一特质积累 3 个信号后确认发现并写入 SemanticMemory。
参照 architecture_v3.md 第 3.3.3 节。
"""

import random
from datetime import date
from typing import Optional
from collections import defaultdict

import os
import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))

from core.models import UserTrait
from core.memory.semantic import SemanticMemory


# 可识别的特质模板
TRAIT_TEMPLATES = [
    "善于倾听", "幽默感", "温柔体贴", "有责任心", "独立思考",
    "坚韧", "对美的感知", "真诚", "好奇心", "创造力",
    "同理心", "乐观", "勇敢", "细心", "有耐心",
    "热情", "包容", "果断", "浪漫", "理性",
]

# 信号匹配的同义词/近义词映射（信号文本 -> 标准特质名）
SIGNAL_SYNONYMS = {
    "倾听": "善于倾听",
    "认真听": "善于倾听",
    "耐心听": "善于倾听",
    "幽默": "幽默感",
    "搞笑": "幽默感",
    "有趣": "幽默感",
    "温柔": "温柔体贴",
    "体贴": "温柔体贴",
    "关心": "温柔体贴",
    "责任": "有责任心",
    "负责": "有责任心",
    "担当": "有责任心",
    "独立": "独立思考",
    "有主见": "独立思考",
    "坚强": "坚韧",
    "坚持": "坚韧",
    "不放弃": "坚韧",
    "真诚": "真诚",
    "诚实": "真诚",
    "坦率": "真诚",
    "好奇": "好奇心",
    "求知": "好奇心",
    "创造": "创造力",
    "创新": "创造力",
    "共情": "同理心",
    "理解他人": "同理心",
    "乐观": "乐观",
    "积极": "乐观",
    "勇敢": "勇敢",
    "勇气": "勇敢",
    "细心": "细心",
    "细致": "细心",
    "耐心": "有耐心",
    "热情": "热情",
    "包容": "包容",
    "宽容": "包容",
}

# 确认特质所需的信号数量
CONFIRM_THRESHOLD = 3


class TraitDiscovery:
    """特质发现：从对话信号中累积证据，确认用户特质。"""

    def __init__(self, semantic: SemanticMemory):
        self.semantic = semantic

        # 待确认的信号：{特质名: [证据列表]}
        self.pending_signals: dict[str, list[str]] = defaultdict(list)

        # 已确认的特质列表（内存缓存）
        self.confirmed_traits: list[UserTrait] = []

        # 从 semantic memory 加载已有特质
        self._load_existing_traits()

    def check_signals(self, trait_signals: list[str]) -> list[str]:
        """
        从 Consolidator 结果中接收特质信号，累积证据。

        Args:
            trait_signals: LLM提取的特质信号列表，
                           如 ["有责任心", "善于倾听", "对家人很关心"]

        Returns:
            本次新确认的特质名列表（通常为空或1个）
        """
        newly_confirmed = []

        for signal in trait_signals:
            if not signal:
                continue

            # 匹配到标准特质名
            matched_trait = self._match_signal(signal)
            if not matched_trait:
                continue

            # 如果已确认，跳过
            if any(t.trait == matched_trait for t in self.confirmed_traits):
                continue

            # 累积信号（去重）
            if signal not in self.pending_signals[matched_trait]:
                self.pending_signals[matched_trait].append(signal)

            # 检查是否达到确认阈值
            if len(self.pending_signals[matched_trait]) >= CONFIRM_THRESHOLD:
                self._confirm_trait(matched_trait)
                newly_confirmed.append(matched_trait)

        return newly_confirmed

    def get_trait_to_express(self) -> Optional[UserTrait]:
        """
        完全重构时调用，决定是否在接下来几轮表达对某个特质的欣赏。

        Returns:
            需要表达欣赏的特质，或 None
        """
        expressible = [
            t for t in self.confirmed_traits
            if t.mentioned_count < 3
        ]
        if not expressible:
            return None

        # 30% 概率触发表达
        if random.random() < 0.3:
            return random.choice(expressible)
        return None

    def get_all_confirmed(self) -> list[UserTrait]:
        """返回所有已确认的特质。"""
        return list(self.confirmed_traits)

    def get_confirmed_count(self) -> int:
        """返回已确认特质数量。"""
        return len(self.confirmed_traits)

    def get_pending_summary(self) -> dict[str, int]:
        """返回待确认特质的信号计数。"""
        return {k: len(v) for k, v in self.pending_signals.items() if v}

    # ========== 内部方法 ==========

    def _match_signal(self, signal: str) -> Optional[str]:
        """将信号文本匹配到标准特质名。"""
        # 先检查是否直接就是标准特质名
        if signal in TRAIT_TEMPLATES:
            return signal

        # 再检查同义词映射
        for keyword, trait_name in SIGNAL_SYNONYMS.items():
            if keyword in signal:
                return trait_name

        return None

    def _confirm_trait(self, trait_name: str) -> None:
        """确认一个特质：创建 UserTrait 并写入 SemanticMemory。"""
        signals = self.pending_signals.pop(trait_name, [])

        trait = UserTrait(
            trait=trait_name,
            evidence=signals[:5],  # 最多保留5条证据
            discovery_date=date.today().isoformat(),
            confidence=min(0.5 + 0.1 * len(signals), 1.0),  # 基础0.5，每条+0.1
            mentioned_count=0,
        )

        self.confirmed_traits.append(trait)
        self.semantic.add_trait(trait)
        print(f"[特质发现] 确认新特质: {trait_name} (证据: {len(signals)}条)")

    def _load_existing_traits(self) -> None:
        """从 SemanticMemory 加载已有的特质。"""
        existing = self.semantic.get_traits()
        for trait_name in existing:
            if trait_name and not any(t.trait == trait_name for t in self.confirmed_traits):
                self.confirmed_traits.append(UserTrait(
                    trait=trait_name,
                    evidence=[],
                    confidence=0.5,
                ))
