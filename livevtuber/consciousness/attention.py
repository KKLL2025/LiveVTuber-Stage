"""
consciousness/attention.py — 注意力系统（v2 大改）

v2 改动：
  - 多维权重选择：优先级×用户权重×话题相关×情感强度×消息数量
  - 焦点带权重传递给表达决策器
  - consume_focus 自动调用 perception.mark_processed
  - 从 pending 队列消费，不再从全量缓冲区选
"""

import random
import time
from dataclasses import dataclass, field
from typing import Optional

from consciousness.perception import PerceptionItem, PerceptionSnapshot, PerceptionBuffer
from consciousness.inner_world import InnerWorld
from consciousness.topic_matcher import topic_matcher


# ============================================================
# 可调参数
# ============================================================

FOCUS_HOLD_SEC = 3.0
FOCUS_RANDOM_JITTER = 0.08        # 降低随机性（从0.1降到0.08）

# 多维权重
W_PRIORITY = 1.0                  # 基础优先级权重
W_USER_WEIGHT = 0.8               # 用户权重
W_TOPIC_RELEVANCE = 0.4           # 话题相关度权重
W_SENTIMENT_STRENGTH = 0.2        # 情感强度权重
W_MESSAGE_COUNT = 0.3             # 聚合消息数量权重（一个人说了好几句）
W_FRESHNESS = 0.2                 # 新鲜度权重

DRIFT_BOREDOM_THRESHOLD = 0.4
PREEMPT_PRIORITY_THRESHOLD = 0.7

ATMOSPHERE_HOT_THRESHOLD = 5
ATMOSPHERE_WARM_THRESHOLD = 2

# 走神话题（保留作为 LLM 走神的种子，但不再作为输出）
DRIFT_TOPICS = [
    "今天的天气好像不错", "好想吃甜食...", "最近有什么好看的番吗",
    "那首歌怎么唱来着...", "如果能飞就好了", "窗外的云好好看",
    "下次直播做什么呢", "想起之前聊的那个话题", "手指头好闲",
]


# ============================================================
# 数据结构
# ============================================================

class AttentionMode:
    FOCUS = "focus"
    PERIPHERAL = "peripheral"
    DRIFTING = "drifting"
    PREEMPTED = "preempted"


@dataclass
class AttentionState:
    mode: str = AttentionMode.PERIPHERAL
    focus_item: Optional[PerceptionItem] = None
    focus_score: float = 0.0                # v2: 焦点的综合权重分
    peripheral_summary: str = ""
    drift_topic: Optional[str] = None
    focus_age: float = 0.0


# ============================================================
# AttentionFocus 主类
# ============================================================

class AttentionFocus:
    """注意力系统 v2。"""
    
    def __init__(self):
        self.focus: Optional[PerceptionItem] = None
        self.focus_score: float = 0.0        # v2: 焦点权重分
        self.focus_set_time: float = 0.0
        
        self.peripheral_summary: str = ""
        self.drift_topic: Optional[str] = None
        self._last_drift_topics: list[str] = []
        
        self.mode: str = AttentionMode.PERIPHERAL
        
        self._tick_count: int = 0
        self._preempt_count: int = 0
        
        # v2: 持有 perception buffer 引用，用于 mark_processed
        self._perception: Optional[PerceptionBuffer] = None
    
    def set_perception_buffer(self, perception: PerceptionBuffer):
        """设置感知缓冲区引用。"""
        self._perception = perception
    
    def tick(self, snapshot: PerceptionSnapshot, inner: InnerWorld):
        self._tick_count += 1
        
        # v2: 从 pending_items 选择（未处理的）
        pending = snapshot.pending_items
        
        # 1. 抢占
        if snapshot.has_high_priority:
            preempt_item, preempt_score = self._get_highest_scored(pending, inner)
            if preempt_item and (
                self.focus is None 
                or preempt_score > self.focus_score + 0.2
            ):
                self._set_focus(preempt_item, preempt_score, AttentionMode.PREEMPTED)
                self.drift_topic = None
                inner.boredom = max(0.0, inner.boredom - 0.3)
                self._preempt_count += 1
                self._update_peripheral(snapshot)
                return
        
        # 2. 焦点持续/切换
        if self.focus and self._focus_age() < FOCUS_HOLD_SEC:
            self.mode = AttentionMode.FOCUS
        elif pending:
            selected, score = self._select_interesting(pending, inner)
            if selected:
                self._set_focus(selected, score, AttentionMode.FOCUS)
                inner.boredom = max(0.0, inner.boredom - 0.1)
                self.drift_topic = None
            else:
                self._clear_focus()
        else:
            self._clear_focus()
        
        # 3. 余光
        self._update_peripheral(snapshot)
        
        # 4. 走神
        if self.focus is None:
            if inner.boredom > DRIFT_BOREDOM_THRESHOLD:
                if self.drift_topic is None:
                    self.drift_topic = self._free_associate(inner)
                    self.mode = AttentionMode.DRIFTING
            else:
                self.drift_topic = None
                self.mode = AttentionMode.PERIPHERAL
    
    # ============================================================
    # 状态查询
    # ============================================================
    
    def get_state(self) -> AttentionState:
        return AttentionState(
            mode=self.mode,
            focus_item=self.focus,
            focus_score=self.focus_score,
            peripheral_summary=self.peripheral_summary,
            drift_topic=self.drift_topic,
            focus_age=self._focus_age() if self.focus else 0.0,
        )
    
    def has_focus(self) -> bool:
        return self.focus is not None
    
    def consume_focus(self) -> Optional[PerceptionItem]:
        """消费焦点并标记为已处理。"""
        item = self.focus
        if item and self._perception:
            self._perception.mark_processed(item)
        self._clear_focus()
        return item
    
    def consume_drift(self) -> Optional[str]:
        topic = self.drift_topic
        self.drift_topic = None
        return topic
    
    def get_context_for_llm(self) -> str:
        parts = []
        if self.focus:
            score_str = f"(权重:{self.focus_score:.2f})"
            if self.focus.user_name:
                parts.append(f"正在关注 {self.focus.user_name} 说的{score_str}：「{self.focus.text}」")
            else:
                parts.append(f"正在关注{score_str}：「{self.focus.text}」")
        if self.peripheral_summary:
            parts.append(f"余光感知：{self.peripheral_summary}")
        if self.drift_topic:
            parts.append(f"走神中，在想：{self.drift_topic}")
        if not parts:
            parts.append("没什么特别在关注的事情")
        return "\n".join(parts)
    
    def get_debug_info(self) -> dict:
        return {
            "mode": self.mode,
            "focus_text": self.focus.text[:30] if self.focus else None,
            "focus_score": round(self.focus_score, 3),
            "focus_age": round(self._focus_age(), 2) if self.focus else 0,
            "peripheral": self.peripheral_summary,
            "drift_topic": self.drift_topic,
            "tick_count": self._tick_count,
            "preempt_count": self._preempt_count,
        }
    
    # ============================================================
    # 内部方法
    # ============================================================
    
    def _set_focus(self, item: PerceptionItem, score: float, mode: str):
        self.focus = item
        self.focus_score = score
        self.focus_set_time = time.time()
        self.mode = mode
    
    def _clear_focus(self):
        self.focus = None
        self.focus_score = 0.0
        self.focus_set_time = 0.0
    
    def _focus_age(self) -> float:
        if self.focus_set_time <= 0:
            return 999.0
        return time.time() - self.focus_set_time
    
    def _score_item(self, item: PerceptionItem, inner: InnerWorld) -> float:
        """多维权重评分。"""
        score = 0.0
        
        # 1. 基础优先级
        score += item.fresh_priority * W_PRIORITY
        
        # 2. 用户权重
        score += item.user_weight * W_USER_WEIGHT
        
        # 3. 话题相关度（#3: 统一走 topic_matcher）
        if inner.current_topic and item.text:
            relevance = topic_matcher.similarity_score(item.text, inner.current_topic)
            score += relevance * W_TOPIC_RELEVANCE
        
        # 4. 情感强度（有强烈情感的更吸引注意）
        score += abs(item.sentiment) * W_SENTIMENT_STRENGTH
        
        # 5. 聚合消息数量（说了好几句的人更值得关注）
        if item.message_count > 1:
            score += min(0.3, item.message_count * 0.08) * W_MESSAGE_COUNT
        
        # 6. 随机扰动
        score += random.uniform(-FOCUS_RANDOM_JITTER, FOCUS_RANDOM_JITTER)
        
        return score
    
    def _get_highest_scored(self, items: list[PerceptionItem], 
                            inner: InnerWorld) -> tuple[Optional[PerceptionItem], float]:
        if not items:
            return None, 0.0
        scored = [(item, self._score_item(item, inner)) for item in items]
        scored.sort(key=lambda x: x[1], reverse=True)
        return scored[0]
    
    def _select_interesting(self, items: list[PerceptionItem], 
                            inner: InnerWorld) -> tuple[Optional[PerceptionItem], float]:
        if not items:
            return None, 0.0
        scored = [(item, self._score_item(item, inner)) for item in items]
        scored.sort(key=lambda x: x[1], reverse=True)
        if scored and scored[0][1] > 0.1:
            return scored[0]
        return None, 0.0
    
    def _update_peripheral(self, snapshot: PerceptionSnapshot):
        if snapshot.density == 0:
            self.peripheral_summary = "直播间/对话很安静"
            return
        parts = []
        if snapshot.density >= ATMOSPHERE_HOT_THRESHOLD:
            parts.append(f"很热闹（{snapshot.density}条消息）")
        elif snapshot.density >= ATMOSPHERE_WARM_THRESHOLD:
            parts.append(f"有些人在互动")
        else:
            parts.append("比较安静")
        if snapshot.user_count > 1:
            parts.append(f"{snapshot.user_count}个人在说话")
        if snapshot.pending_count > 0:
            parts.append(f"还有{snapshot.pending_count}条没回应")
        if snapshot.dominant_sentiment > 0.3:
            parts.append("氛围很积极")
        elif snapshot.dominant_sentiment < -0.3:
            parts.append("氛围有些消极")
        self.peripheral_summary = "，".join(parts)
    
    def _free_associate(self, inner: InnerWorld) -> str:
        available = [t for t in DRIFT_TOPICS if t not in self._last_drift_topics]
        if not available:
            available = DRIFT_TOPICS.copy()
            self._last_drift_topics.clear()
        choice = random.choice(available)
        self._last_drift_topics.append(choice)
        if len(self._last_drift_topics) > len(DRIFT_TOPICS) // 2:
            self._last_drift_topics.pop(0)
        return choice
