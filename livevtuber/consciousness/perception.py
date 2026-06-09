"""
consciousness/perception.py — 感知缓冲区（v2 大改）

v2 改动：
  - 双队列模式：pending（待处理）+ processed（已处理）替代单缓冲区
  - 缓冲区窗口从5秒扩大到30秒，pending 队列无过期（由注意力系统消费）
  - 用户权重系统：长期权重（熟悉度）+ 短期权重（身份+礼物）
  - 同一用户弹幕在 pending 队列内全部聚合
"""

import time
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


# ============================================================
# 可调参数
# ============================================================

# processed 队列保留时间（秒）——已处理的条目保留用于"余光感知"
PROCESSED_RETAIN_SEC = 30.0

# 优先级基础分
PRIORITY_BASE = {
    "danmaku": 0.3,
    "question": 0.5,
    "mention": 0.7,
    "gift": 0.8,
    "super_gift": 1.0,
    "super_chat": 1.0,
    "enter": 0.15,
    "follow": 0.25,
    "subscribe": 0.6,
    "system": 0.1,
    "personal_input": 0.9,
    "viewer_count": 0.05,
    "bgm_change": 0.2,
}

EMOTION_BONUS = 0.2
FRESHNESS_DECAY_PER_SEC = 0.02   # 降低衰减速度（从0.05降到0.02）

# 用户短期权重（直播间身份）
USER_TIER_WEIGHT = {
    "governor": 0.25,     # 总督
    "admiral": 0.20,      # 提督
    "captain": 0.15,      # 舰长
    "regular": 0.08,      # 常客
    "normal": 0.0,        # 普通
}

# pending 队列最大长度（防止内存泄漏）
PENDING_MAX = 50

# 情感词表
POSITIVE_WORDS = {"好", "棒", "喜欢", "爱", "赞", "厉害", "可爱", "漂亮", "哈哈", "笑死",
                  "太强了", "牛", "666", "好听", "感动", "谢谢", "❤", "🥰", "😍"}
NEGATIVE_WORDS = {"差", "烂", "讨厌", "恶心", "无聊", "垃圾", "滚", "傻", "丑", "难听",
                  "失望", "生气", "😡", "💢"}

QUESTION_PATTERNS = re.compile(r'[?？]|吗$|呢$|么$|什么|怎么|为什么|哪|谁|几|多少|是不是|能不能|可以.{0,2}吗')
MENTION_PATTERN = re.compile(r'@')


# ============================================================
# 枚举
# ============================================================

class UserTier(Enum):
    GOVERNOR = "governor"    # 总督
    ADMIRAL = "admiral"      # 提督
    CAPTAIN = "captain"      # 舰长
    REGULAR = "regular"      # 常客
    NORMAL = "normal"        # 普通


# ============================================================
# 用户权重
# ============================================================

@dataclass
class UserWeight:
    """用户综合权重。
    
    总权重 = 短期权重（身份+本次礼物）+ 长期权重（熟悉度）
    """
    user_id: str
    tier: UserTier = UserTier.NORMAL
    
    # 短期：本次直播内的礼物总额
    session_gift_total: float = 0.0
    
    # 长期：熟悉度 0~1（由外部 UserMemoryManager 提供）
    familiarity: float = 0.0
    
    @property
    def total_weight(self) -> float:
        """计算总权重 0~1。"""
        # 短期：身份权重
        tier_w = USER_TIER_WEIGHT.get(self.tier.value, 0.0)
        
        # 短期：礼物权重（对数缩放，100元=0.1，1000元=0.2，10000元=0.3）
        import math
        gift_w = min(0.3, math.log10(max(1, self.session_gift_total)) * 0.1) if self.session_gift_total > 0 else 0.0
        
        # 长期：熟悉度权重
        fam_w = self.familiarity * 0.15  # 最高贡献 0.15
        
        return min(1.0, tier_w + gift_w + fam_w)


# ============================================================
# 数据结构
# ============================================================

@dataclass
class PerceptionItem:
    """感知条目。"""
    text: str
    item_type: str = "danmaku"
    
    user_id: Optional[str] = None
    user_name: Optional[str] = None
    user_tier: UserTier = UserTier.NORMAL
    user_weight: float = 0.0               # v2: 综合用户权重
    
    gift_name: Optional[str] = None
    gift_amount: float = 0.0
    
    priority: float = 0.3
    sentiment: float = 0.0
    
    timestamp: float = field(default_factory=time.time)
    
    message_count: int = 1
    original_texts: list[str] = field(default_factory=list)
    
    # v2: 处理状态
    processed: bool = False                # 是否已被注意力系统消费
    
    @property
    def age(self) -> float:
        return time.time() - self.timestamp
    
    @property
    def fresh_priority(self) -> float:
        decay = self.age * FRESHNESS_DECAY_PER_SEC
        return max(0.0, self.priority - decay)
    
    @property
    def weighted_priority(self) -> float:
        """含用户权重的综合优先级（供注意力系统使用）。"""
        return self.fresh_priority + self.user_weight


@dataclass
class PerceptionSnapshot:
    """感知快照。"""
    pending_items: list[PerceptionItem]    # v2: 待处理条目
    all_items: list[PerceptionItem]        # 全部条目（含已处理，用于氛围感知）
    density: int = 0
    has_high_priority: bool = False
    dominant_sentiment: float = 0.0
    user_count: int = 0
    pending_count: int = 0                 # v2: 待处理数量


# ============================================================
# PerceptionBuffer 主类
# ============================================================

class PerceptionBuffer:
    """感知缓冲区 v2。
    
    双队列模式：
    - pending：待处理条目，由注意力系统消费。不会自动过期，只能被 mark_processed 消费。
    - 已处理的条目保留 30 秒用于"余光感知"（氛围计算），之后自动清理。
    - pending 队列有最大长度限制（50），超出时丢弃最低优先级的。
    """
    
    def __init__(self):
        self.buffer: list[PerceptionItem] = []
        self._character_name: str = ""
        
        # v2: 用户权重管理
        self._user_weights: dict[str, UserWeight] = {}
    
    def set_character_name(self, name: str):
        self._character_name = name
    
    # ============================================================
    # 用户权重管理
    # ============================================================
    
    def get_or_create_user_weight(self, user_id: str, tier: UserTier = UserTier.NORMAL) -> UserWeight:
        """获取或创建用户权重。"""
        if user_id not in self._user_weights:
            self._user_weights[user_id] = UserWeight(user_id=user_id, tier=tier)
        uw = self._user_weights[user_id]
        # 更新 tier（可能从普通变成舰长）
        if tier.value != "normal":
            uw.tier = tier
        return uw
    
    def update_user_familiarity(self, user_id: str, familiarity: float):
        """外部设置长期熟悉度（由 UserMemoryManager 调用）。"""
        uw = self.get_or_create_user_weight(user_id)
        uw.familiarity = max(0.0, min(1.0, familiarity))
    
    def add_user_gift(self, user_id: str, amount: float):
        """累加本次直播的礼物总额。"""
        uw = self.get_or_create_user_weight(user_id)
        uw.session_gift_total += amount
    
    # ============================================================
    # 推入方法
    # ============================================================
    
    def push_personal_input(self, text: str) -> PerceptionItem:
        item = PerceptionItem(
            text=text,
            item_type="personal_input",
            priority=PRIORITY_BASE["personal_input"],
            sentiment=self._calc_sentiment(text),
            original_texts=[text],
        )
        self._add_to_buffer(item)
        return item
    
    def push_danmaku(self, user_id: str, text: str, 
                     user_name: str = "", 
                     tier: UserTier = UserTier.NORMAL) -> PerceptionItem:
        self._cleanup_processed()
        
        uw = self.get_or_create_user_weight(user_id, tier)
        
        # 聚合：同一用户在 pending 中的弹幕合并
        existing = self._find_aggregatable(user_id)
        
        if existing is not None:
            existing.original_texts.append(text)
            existing.text = " / ".join(existing.original_texts)
            existing.message_count += 1
            existing.timestamp = time.time()
            existing.priority = self._calc_priority(existing.text, existing.item_type, uw)
            existing.sentiment = self._calc_sentiment(existing.text)
            existing.user_weight = uw.total_weight
            return existing
        
        item_type = self._classify_danmaku(text)
        priority = self._calc_priority(text, item_type, uw)
        
        item = PerceptionItem(
            text=text,
            item_type=item_type,
            user_id=user_id,
            user_name=user_name,
            user_tier=tier,
            user_weight=uw.total_weight,
            priority=priority,
            sentiment=self._calc_sentiment(text),
            original_texts=[text],
        )
        self._add_to_buffer(item)
        return item
    
    def push_gift(self, user_id: str, user_name: str, 
                  gift_name: str, amount: float,
                  tier: UserTier = UserTier.NORMAL) -> PerceptionItem:
        uw = self.get_or_create_user_weight(user_id, tier)
        self.add_user_gift(user_id, amount)
        
        item_type = "super_gift" if amount >= 100 else "gift"
        
        item = PerceptionItem(
            text=f"{user_name} 送了 {gift_name}",
            item_type=item_type,
            user_id=user_id,
            user_name=user_name,
            user_tier=tier,
            user_weight=uw.total_weight,
            gift_name=gift_name,
            gift_amount=amount,
            priority=PRIORITY_BASE[item_type],
            sentiment=0.5,
            original_texts=[f"{gift_name} (¥{amount})"],
        )
        self._add_to_buffer(item)
        return item
    
    def push_super_chat(self, user_id: str, user_name: str,
                        text: str, amount: float,
                        tier: UserTier = UserTier.NORMAL) -> PerceptionItem:
        """醒目留言（SC）。"""
        uw = self.get_or_create_user_weight(user_id, tier)
        self.add_user_gift(user_id, amount)
        
        item = PerceptionItem(
            text=f"[SC ¥{amount}] {user_name}: {text}",
            item_type="super_chat",
            user_id=user_id,
            user_name=user_name,
            user_tier=tier,
            user_weight=uw.total_weight,
            gift_amount=amount,
            priority=1.0,  # SC 最高优先级
            sentiment=0.5,
            original_texts=[text],
        )
        self._add_to_buffer(item)
        return item
    
    def push_event(self, event_type: str, user_id: str = "", 
                   user_name: str = "", tier: UserTier = UserTier.NORMAL) -> PerceptionItem:
        text_map = {
            "enter": f"{user_name} 进入了直播间",
            "follow": f"{user_name} 关注了",
            "subscribe": f"{user_name} 上舰了！",
        }
        item = PerceptionItem(
            text=text_map.get(event_type, f"{user_name} {event_type}"),
            item_type=event_type,
            user_id=user_id,
            user_name=user_name,
            user_tier=tier,
            priority=PRIORITY_BASE.get(event_type, 0.1),
            sentiment=0.3,
            original_texts=[],
        )
        self._add_to_buffer(item)
        return item
    
    def push_viewer_count(self, count: int) -> PerceptionItem:
        """推入人数变化事件。"""
        item = PerceptionItem(
            text=f"当前观众 {count} 人",
            item_type="viewer_count",
            priority=PRIORITY_BASE["viewer_count"],
            original_texts=[],
        )
        # 人数事件不进 pending（不需要回应），直接标记已处理
        item.processed = True
        self.buffer.append(item)
        return item
    
    def push_bgm_change(self, song_name: str, artist: str = "") -> PerceptionItem:
        """BGM 切换事件。"""
        text = f"现在在播放：{song_name}" + (f" - {artist}" if artist else "")
        item = PerceptionItem(
            text=text,
            item_type="bgm_change",
            priority=PRIORITY_BASE["bgm_change"],
            original_texts=[],
        )
        self._add_to_buffer(item)
        return item
    
    def push_system(self, text: str, priority: float = 0.1) -> PerceptionItem:
        item = PerceptionItem(
            text=text, item_type="system",
            priority=priority, original_texts=[],
        )
        self._add_to_buffer(item)
        return item
    
    # ============================================================
    # 快照输出
    # ============================================================
    
    def get_snapshot(self) -> PerceptionSnapshot:
        self._cleanup_processed()
        
        pending = [i for i in self.buffer if not i.processed]
        all_items = list(self.buffer)
        user_ids = set(i.user_id for i in all_items if i.user_id)
        
        return PerceptionSnapshot(
            pending_items=pending,
            all_items=all_items,
            density=len(all_items),
            has_high_priority=any(i.weighted_priority > 0.7 for i in pending),
            dominant_sentiment=self._calc_overall_sentiment(all_items),
            user_count=len(user_ids),
            pending_count=len(pending),
        )
    
    def mark_processed(self, item: PerceptionItem):
        """标记条目已处理（注意力系统消费后调用）。"""
        item.processed = True
    
    def is_empty(self) -> bool:
        self._cleanup_processed()
        return not any(not i.processed for i in self.buffer)
    
    def clear(self):
        self.buffer.clear()
    
    # ============================================================
    # 内部方法
    # ============================================================
    
    def _add_to_buffer(self, item: PerceptionItem):
        """添加到缓冲区，维护 pending 上限。"""
        self.buffer.append(item)
        
        # pending 上限检查
        pending = [i for i in self.buffer if not i.processed]
        if len(pending) > PENDING_MAX:
            # 丢弃优先级最低的 pending
            pending.sort(key=lambda i: i.weighted_priority)
            to_discard = pending[0]
            to_discard.processed = True  # 标记为已处理（不删除，保留给余光感知）
    
    def _find_aggregatable(self, user_id: str) -> Optional[PerceptionItem]:
        """在 pending 队列中查找同一用户的可聚合条目。"""
        if not user_id:
            return None
        for item in reversed(self.buffer):
            if (item.user_id == user_id 
                and not item.processed
                and item.item_type in ("danmaku", "question", "mention")):
                return item
        return None
    
    def _classify_danmaku(self, text: str) -> str:
        if MENTION_PATTERN.search(text):
            if self._character_name and self._character_name in text:
                return "mention"
            return "mention"
        if QUESTION_PATTERNS.search(text):
            return "question"
        return "danmaku"
    
    def _calc_priority(self, text: str, item_type: str, uw: UserWeight) -> float:
        base = PRIORITY_BASE.get(item_type, 0.3)
        sentiment = self._calc_sentiment(text)
        if abs(sentiment) > 0.3:
            base += EMOTION_BONUS
        base += uw.total_weight
        return min(1.0, base)
    
    def _calc_sentiment(self, text: str) -> float:
        pos = sum(1 for w in POSITIVE_WORDS if w in text)
        neg = sum(1 for w in NEGATIVE_WORDS if w in text)
        total = pos + neg
        if total == 0:
            return 0.0
        return (pos - neg) / total
    
    def _calc_overall_sentiment(self, items: list[PerceptionItem]) -> float:
        if not items:
            return 0.0
        weighted_sum = sum(i.sentiment * i.fresh_priority for i in items)
        weight_total = sum(i.fresh_priority for i in items)
        if weight_total == 0:
            return 0.0
        return weighted_sum / weight_total
    
    def _cleanup_processed(self):
        """清理过期的已处理条目。"""
        cutoff = time.time() - PROCESSED_RETAIN_SEC
        self.buffer = [
            i for i in self.buffer
            if not i.processed or i.timestamp > cutoff
        ]
