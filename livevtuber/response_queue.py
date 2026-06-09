"""
response_queue.py — 回应队列系统（阶段A 核心模块）

所有输出的统一调度中心。不管来源是弹幕回复、礼物感谢、SC、进场欢迎、
意识流自言自语还是对话回应，全部进入这个队列，由它决定什么时候说、
说什么、跳过什么。

核心机制：
  1. 优先级排序 + FIFO兜底（同优先级按时间排）
  2. 互斥锁：TTS播放中 → 队列暂停出队，绝不打断
  3. TTL超时踢除：每种条目有不同生存时间，过期自动丢弃
  4. 合并能力：同类小礼物、批量进场可以合并
  5. 取消能力：外部可按ID或按类型取消
  6. 让位机制：自言自语/走神类，有任何其他条目就自动让位
  7. 密度控制：感谢类消息有密度上限，避免全是感谢

使用方式：
    queue = ResponseQueue(on_execute=my_execute_callback)
    await queue.start()        # 启动后台消费循环
    queue.enqueue(item)        # 任何地方都可以投入
    queue.on_speech_done()     # 前端TTS播完后调用
"""

import asyncio
import time
import uuid
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Optional, Callable, Awaitable, List


# ============================================================
# 优先级枚举（数字越大越优先）
# ============================================================

class ResponsePriority(IntEnum):
    """回应优先级。数字越大越优先。"""
    SELF_TALK = 0           # 自言自语/走神（最低，任何其他条目都能挤掉它）
    SYSTEM_REACT = 5        # 点赞/关注/分享感谢
    ENTER_WELCOME = 10      # 进场欢迎
    DANMAKU_REPLY = 20      # 普通弹幕回复
    GIFT_THANKS = 30        # 普通礼物感谢
    FAN_BADGE_FIRST = 35    # 粉丝团首次点亮
    FAN_BADGE_LEVEL = 35    # 粉丝团等级里程碑
    GIFT_BIG = 40           # 大额礼物
    GUARD_BUY = 50          # 上舰（舰长/提督/总督）
    SUPER_CHAT = 50         # 醒目留言
    VIOLATION_WARN = 99     # 违规警告（最高，立即插队）


# ============================================================
# 条目类型
# ============================================================

class ResponseType:
    """条目类型常量。"""
    # 弹幕相关
    DANMAKU_REPLY = "danmaku_reply"     # 弹幕回复
    
    # 付费相关
    GIFT_THANKS = "gift_thanks"         # 普通礼物感谢
    GIFT_BIG_THANKS = "gift_big_thanks" # 大额礼物感谢
    GIFT_COMBO = "gift_combo"           # 连击礼物感谢
    SUPER_CHAT = "super_chat"           # SC回复
    GUARD_BUY = "guard_buy"             # 上舰感谢
    FAN_BADGE_FIRST = "fan_badge_first" # 粉丝团首次点亮
    FAN_BADGE_LEVEL = "fan_badge_level" # 粉丝团等级里程碑
    BLIND_BOX = "blind_box"             # 盲盒礼物
    
    # 进场相关
    ENTER_GUARD = "enter_guard"         # 舰长进场欢迎
    ENTER_BATCH = "enter_batch"         # 批量普通用户欢迎
    
    # 系统消息
    SYSTEM_FOLLOW = "system_follow"     # 关注/点赞感谢
    VIOLATION_WARN = "violation_warn"   # 违规警告反应
    
    # 意识流
    SELF_TALK = "self_talk"             # 自言自语
    CONSCIOUSNESS_FULL = "consciousness_full"  # 意识流完整表达
    CONSCIOUSNESS_HALF = "consciousness_half"  # 意识流半表达
    
    # 对话
    DIALOGUE_REPLY = "dialogue_reply"   # 对话引擎回复（个人版/调试）


# ============================================================
# TTL 配置（秒）——每种类型的最大存活时间
# ============================================================

DEFAULT_TTL: dict[str, float] = {
    ResponseType.DANMAKU_REPLY:     45.0,
    ResponseType.GIFT_THANKS:       30.0,
    ResponseType.GIFT_BIG_THANKS:   60.0,
    ResponseType.GIFT_COMBO:        30.0,
    ResponseType.SUPER_CHAT:       120.0,   # SC 必须回复，给长时间
    ResponseType.GUARD_BUY:        120.0,   # 上舰必须感谢
    ResponseType.FAN_BADGE_FIRST:   45.0,
    ResponseType.FAN_BADGE_LEVEL:   45.0,
    ResponseType.BLIND_BOX:         30.0,
    ResponseType.ENTER_GUARD:       30.0,
    ResponseType.ENTER_BATCH:       30.0,
    ResponseType.SYSTEM_FOLLOW:     30.0,
    ResponseType.VIOLATION_WARN:    10.0,   # 必须立即处理
    ResponseType.SELF_TALK:         15.0,   # 自言自语很快过时
    ResponseType.CONSCIOUSNESS_FULL: 20.0,
    ResponseType.CONSCIOUSNESS_HALF: 10.0,
    ResponseType.DIALOGUE_REPLY:   300.0,   # 对话回复几乎不超时
}

# ============================================================
# 感谢密度控制
# ============================================================

# 在此窗口内，感谢类消息最多这么多条
THANKS_DENSITY_WINDOW_SEC = 60.0
THANKS_DENSITY_MAX = 6

# 属于"感谢类"的 ResponseType
THANKS_TYPES = {
    ResponseType.GIFT_THANKS,
    ResponseType.GIFT_BIG_THANKS,
    ResponseType.GIFT_COMBO,
    ResponseType.FAN_BADGE_FIRST,
    ResponseType.FAN_BADGE_LEVEL,
    ResponseType.BLIND_BOX,
    ResponseType.SYSTEM_FOLLOW,
}


# ============================================================
# 队列条目
# ============================================================

@dataclass
class ResponseItem:
    """队列中的一个条目。"""
    
    # 身份
    item_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    
    # 内容
    text: str = ""                          # 要说的话（由LLM生成或模板生成）
    emotion_tag: str = "neutral"            # 情感标签
    action_tag: Optional[str] = None        # 动作标签
    volume: float = 1.0                     # 音量 0~1
    
    # 分类
    response_type: str = ResponseType.DANMAKU_REPLY
    priority: int = ResponsePriority.DANMAKU_REPLY
    
    # 来源信息（用于合并/去重/显示）
    user_id: Optional[str] = None
    user_name: Optional[str] = None
    gift_name: Optional[str] = None
    gift_amount: float = 0.0
    sc_amount: float = 0.0
    guard_level: Optional[str] = None       # "captain"/"admiral"/"governor"
    is_first_guard: bool = False            # 首次上舰 vs 续费
    
    # 合并支持
    merged_users: list[str] = field(default_factory=list)    # 合并了哪些用户
    merged_names: list[str] = field(default_factory=list)    # 合并了哪些用户名
    merge_count: int = 1                    # 合并了几条
    mergeable: bool = True                  # 是否允许被合并
    
    # 生命周期
    created_at: float = field(default_factory=time.time)
    ttl: float = 45.0                       # 存活时间（秒）
    
    # 执行控制
    needs_llm: bool = False                 # 是否还需要调LLM生成文本
    llm_context: Optional[dict] = None      # LLM调用需要的上下文
    
    # 内部状态
    cancelled: bool = False
    
    @property
    def is_expired(self) -> bool:
        """是否已过期。"""
        return time.time() - self.created_at > self.ttl
    
    @property
    def age(self) -> float:
        return time.time() - self.created_at
    
    @property
    def is_thanks_type(self) -> bool:
        return self.response_type in THANKS_TYPES
    
    @property
    def is_yielding_type(self) -> bool:
        """是否属于'让位'类型——有任何其他条目就自动跳过。"""
        return self.response_type in (
            ResponseType.SELF_TALK,
            ResponseType.CONSCIOUSNESS_FULL,
            ResponseType.CONSCIOUSNESS_HALF,
        )


# ============================================================
# ResponseQueue 主类
# ============================================================

class ResponseQueue:
    """回应队列系统。
    
    所有输出的统一调度中心。
    
    用法：
        queue = ResponseQueue(on_execute=my_callback)
        await queue.start()
        
        # 投入条目
        queue.enqueue(ResponseItem(
            text="欢迎来到直播间！",
            response_type=ResponseType.ENTER_GUARD,
            priority=ResponsePriority.ENTER_WELCOME,
        ))
        
        # 前端TTS播完后通知
        queue.on_speech_done()
    
    Args:
        on_execute: 执行回调，负责推送到前端（TTS + 表情 + 文字显示）
                    签名: async def on_execute(item: ResponseItem) -> None
        on_prepare: 准备回调，在执行前调用（可选）
                    用于需要LLM生成文本的条目
                    签名: async def on_prepare(item: ResponseItem) -> ResponseItem
    """
    
    def __init__(
        self,
        on_execute: Callable[[ResponseItem], Awaitable[None]],
        on_prepare: Optional[Callable[[ResponseItem], Awaitable[ResponseItem]]] = None,
    ):
        self._queue: list[ResponseItem] = []
        self._on_execute = on_execute
        self._on_prepare = on_prepare
        
        # 播放互斥：True = 正在说话，不允许出队
        self._speaking = False
        self._speech_done_event = asyncio.Event()
        self._speech_done_event.set()  # 初始状态：没在说话
        
        # 消费循环控制
        self._running = False
        self._task: Optional[asyncio.Task] = None
        self._has_items = asyncio.Event()  # 有新条目时唤醒消费循环
        
        # 感谢密度追踪
        self._recent_thanks_times: list[float] = []
        
        # 统计
        self._stats = {
            "total_enqueued": 0,
            "total_executed": 0,
            "total_expired": 0,
            "total_cancelled": 0,
            "total_merged": 0,
            "total_yielded": 0,
        }
    
    # ============================================================
    # 生命周期
    # ============================================================
    
    async def start(self):
        """启动后台消费循环。"""
        self._running = True
        self._task = asyncio.create_task(self._consume_loop())
        print("[ResponseQueue] 回应队列启动")
    
    def stop(self):
        """停止队列。"""
        self._running = False
        self._has_items.set()  # 唤醒循环以退出
        if self._task:
            self._task.cancel()
        print("[ResponseQueue] 回应队列停止")
    
    # ============================================================
    # 入队
    # ============================================================
    
    def enqueue(self, item: ResponseItem) -> str:
        """投入一个条目。返回 item_id。
        
        自动处理：
        - 设置默认 TTL
        - 尝试合并同类
        - 让位检查
        - 感谢密度检查
        """
        # 设置 TTL
        if item.ttl == 45.0:  # 默认值，说明没有手动设置
            item.ttl = DEFAULT_TTL.get(item.response_type, 45.0)
        
        # 尝试合并
        if self._try_merge(item):
            self._stats["total_merged"] += 1
            self._has_items.set()
            return item.item_id
        
        self._queue.append(item)
        self._stats["total_enqueued"] += 1
        self._has_items.set()
        
        return item.item_id
    
    # ============================================================
    # 取消
    # ============================================================
    
    def cancel_by_id(self, item_id: str) -> bool:
        """按ID取消。"""
        for item in self._queue:
            if item.item_id == item_id and not item.cancelled:
                item.cancelled = True
                self._stats["total_cancelled"] += 1
                return True
        return False
    
    def cancel_by_type(self, response_type: str) -> int:
        """按类型取消所有。返回取消数量。"""
        count = 0
        for item in self._queue:
            if item.response_type == response_type and not item.cancelled:
                item.cancelled = True
                count += 1
        self._stats["total_cancelled"] += count
        return count
    
    def cancel_by_user(self, user_id: str, response_type: Optional[str] = None) -> int:
        """按用户取消。可选限定类型。"""
        count = 0
        for item in self._queue:
            if item.user_id == user_id and not item.cancelled:
                if response_type is None or item.response_type == response_type:
                    item.cancelled = True
                    count += 1
        self._stats["total_cancelled"] += count
        return count
    
    # ============================================================
    # 播放互斥
    # ============================================================
    
    def on_speech_start(self):
        """通知队列：开始说话（TTS播放中）。"""
        self._speaking = True
        self._speech_done_event.clear()
    
    def on_speech_done(self):
        """通知队列：说完了（TTS播放结束）。"""
        self._speaking = False
        self._speech_done_event.set()
    
    @property
    def is_speaking(self) -> bool:
        return self._speaking
    
    # ============================================================
    # 查询
    # ============================================================
    
    @property
    def size(self) -> int:
        """当前有效条目数（不含已取消/过期的）。"""
        self._cleanup()
        return len(self._queue)
    
    @property
    def has_non_yielding_items(self) -> bool:
        """是否有非让位类型的有效条目。"""
        return any(
            not item.is_yielding_type and not item.cancelled and not item.is_expired
            for item in self._queue
        )
    
    def get_queue_snapshot(self) -> list[dict]:
        """获取队列快照（调试用）。"""
        self._cleanup()
        return [
            {
                "id": item.item_id,
                "type": item.response_type,
                "priority": item.priority,
                "age": round(item.age, 1),
                "ttl": item.ttl,
                "text_preview": (item.text[:30] + "...") if item.text and len(item.text) > 30 else item.text,
                "user_name": item.user_name,
                "needs_llm": item.needs_llm,
                "merge_count": item.merge_count,
            }
            for item in sorted(self._queue, key=lambda x: (-x.priority, x.created_at))
        ]
    
    def get_stats(self) -> dict:
        """获取统计信息。"""
        return {
            **self._stats,
            "current_size": self.size,
            "is_speaking": self._speaking,
        }
    
    # ============================================================
    # 消费循环（核心）
    # ============================================================
    
    async def _consume_loop(self):
        """后台消费循环。
        
        核心逻辑：
        1. 等待有条目
        2. 等待不在说话
        3. 清理过期/取消
        4. 选出最高优先级条目
        5. 让位检查
        6. 感谢密度检查
        7. 执行
        """
        while self._running:
            try:
                # 等待有条目
                await self._has_items.wait()
                if not self._running:
                    break
                
                # 等待不在说话
                await self._speech_done_event.wait()
                if not self._running:
                    break
                
                # 清理
                self._cleanup()
                
                if not self._queue:
                    self._has_items.clear()
                    continue
                
                # 选出下一个要执行的条目
                next_item = self._pick_next()
                if next_item is None:
                    # 全部是让位类型且有其他类型等待中，或全部被跳过
                    self._has_items.clear()
                    await asyncio.sleep(0.5)
                    self._has_items.set()
                    continue
                
                # 从队列中移除
                self._queue.remove(next_item)
                
                # 执行前准备（可能需要调LLM）
                if next_item.needs_llm and self._on_prepare:
                    try:
                        next_item = await self._on_prepare(next_item)
                    except Exception as e:
                        print(f"[ResponseQueue] on_prepare 出错: {e}")
                        continue
                    
                    # 准备完之后再检查是否过期
                    if next_item.is_expired or next_item.cancelled:
                        self._stats["total_expired"] += 1
                        continue
                
                # 如果没有文本，跳过
                if not next_item.text:
                    continue
                
                # 感谢密度检查
                if next_item.is_thanks_type and self._is_thanks_saturated():
                    # 密度过高，延后（重新入队，降低优先级）
                    next_item.priority = max(0, next_item.priority - 5)
                    self._queue.append(next_item)
                    await asyncio.sleep(1.0)
                    continue
                
                # 执行
                self.on_speech_start()
                try:
                    await self._on_execute(next_item)
                    self._stats["total_executed"] += 1
                    
                    # 记录感谢时间
                    if next_item.is_thanks_type:
                        self._recent_thanks_times.append(time.time())
                    
                except Exception as e:
                    print(f"[ResponseQueue] on_execute 出错: {e}")
                    self.on_speech_done()
                
                # 注意：不在这里调 on_speech_done()！
                # 由前端TTS播完后通知，或 on_execute 内部处理。
                # 这保证了"说话时不被打断"。
                
                # 如果队列还有条目，继续循环
                if self._queue:
                    self._has_items.set()
                else:
                    self._has_items.clear()
                
            except asyncio.CancelledError:
                break
            except Exception as e:
                print(f"[ResponseQueue] 消费循环异常: {e}")
                import traceback
                traceback.print_exc()
                await asyncio.sleep(1.0)
        
        print("[ResponseQueue] 消费循环退出")
    
    # ============================================================
    # 选择下一个条目
    # ============================================================
    
    def _pick_next(self) -> Optional[ResponseItem]:
        """选出下一个要执行的条目。
        
        规则：
        1. 排序：priority DESC → created_at ASC（同优先级先来先服务）
        2. 让位类型：如果队列里有非让位类型的条目，跳过所有让位类型
        """
        if not self._queue:
            return None
        
        has_real = self.has_non_yielding_items
        
        # 排序
        candidates = sorted(
            self._queue,
            key=lambda x: (-x.priority, x.created_at)
        )
        
        for item in candidates:
            if item.cancelled or item.is_expired:
                continue
            
            # 让位检查
            if item.is_yielding_type and has_real:
                self._stats["total_yielded"] += 1
                # 不执行，也不取消——等队列清空后它还有机会
                continue
            
            return item
        
        return None
    
    # ============================================================
    # 合并逻辑
    # ============================================================
    
    def _try_merge(self, new_item: ResponseItem) -> bool:
        """尝试将新条目合并到队列中已有的同类条目。
        
        可合并的场景：
        1. 小礼物合并：不同用户送相同小礼物 → "谢谢A和B送的xxx"
        2. 进场合并：多个普通用户进场 → "欢迎 A、B、C"
        3. 关注/点赞合并
        
        返回 True 表示已合并（不需要单独入队）。
        """
        if not new_item.mergeable:
            return False
        
        for existing in self._queue:
            if existing.cancelled or existing.is_expired:
                continue
            
            # 小礼物合并：相同礼物名 + 都是普通礼物感谢
            if (new_item.response_type == ResponseType.GIFT_THANKS
                and existing.response_type == ResponseType.GIFT_THANKS
                and new_item.gift_name == existing.gift_name
                and existing.mergeable
                and existing.merge_count < 5):  # 最多合并5个
                
                existing.merge_count += 1
                if new_item.user_name and new_item.user_name not in existing.merged_names:
                    existing.merged_names.append(new_item.user_name)
                if new_item.user_id and new_item.user_id not in existing.merged_users:
                    existing.merged_users.append(new_item.user_id)
                existing.gift_amount += new_item.gift_amount
                # 标记需要重新生成文本
                existing.needs_llm = True
                return True
            
            # 进场合并：普通用户批量欢迎
            if (new_item.response_type == ResponseType.ENTER_BATCH
                and existing.response_type == ResponseType.ENTER_BATCH
                and existing.mergeable
                and existing.merge_count < 8):  # 最多合并8个
                
                existing.merge_count += 1
                if new_item.user_name and new_item.user_name not in existing.merged_names:
                    existing.merged_names.append(new_item.user_name)
                existing.needs_llm = True
                return True
            
            # 关注合并
            if (new_item.response_type == ResponseType.SYSTEM_FOLLOW
                and existing.response_type == ResponseType.SYSTEM_FOLLOW
                and existing.mergeable
                and existing.merge_count < 10):
                
                existing.merge_count += 1
                if new_item.user_name:
                    existing.merged_names.append(new_item.user_name)
                existing.needs_llm = True
                return True
        
        return False
    
    # ============================================================
    # 感谢密度控制
    # ============================================================
    
    def _is_thanks_saturated(self) -> bool:
        """检查感谢密度是否过高。"""
        now = time.time()
        cutoff = now - THANKS_DENSITY_WINDOW_SEC
        self._recent_thanks_times = [t for t in self._recent_thanks_times if t > cutoff]
        return len(self._recent_thanks_times) >= THANKS_DENSITY_MAX
    
    # ============================================================
    # 清理
    # ============================================================
    
    def _cleanup(self):
        """清理过期和已取消的条目。"""
        before = len(self._queue)
        expired_count = sum(1 for item in self._queue if item.is_expired and not item.cancelled)
        self._queue = [
            item for item in self._queue
            if not item.cancelled and not item.is_expired
        ]
        self._stats["total_expired"] += expired_count


# ============================================================
# 便捷构造函数
# ============================================================

def make_danmaku_reply(
    text: str,
    user_id: str = "",
    user_name: str = "",
    emotion_tag: str = "neutral",
    action_tag: Optional[str] = None,
    needs_llm: bool = False,
    llm_context: Optional[dict] = None,
) -> ResponseItem:
    """构造弹幕回复条目。"""
    return ResponseItem(
        text=text,
        emotion_tag=emotion_tag,
        action_tag=action_tag,
        response_type=ResponseType.DANMAKU_REPLY,
        priority=ResponsePriority.DANMAKU_REPLY,
        user_id=user_id,
        user_name=user_name,
        needs_llm=needs_llm,
        llm_context=llm_context,
    )


def make_gift_thanks(
    user_id: str,
    user_name: str,
    gift_name: str,
    gift_amount: float,
    text: str = "",
    needs_llm: bool = True,
) -> ResponseItem:
    """构造礼物感谢条目。"""
    is_big = gift_amount >= 100
    return ResponseItem(
        text=text,
        response_type=ResponseType.GIFT_BIG_THANKS if is_big else ResponseType.GIFT_THANKS,
        priority=ResponsePriority.GIFT_BIG if is_big else ResponsePriority.GIFT_THANKS,
        user_id=user_id,
        user_name=user_name,
        gift_name=gift_name,
        gift_amount=gift_amount,
        merged_users=[user_id],
        merged_names=[user_name],
        needs_llm=needs_llm,
        llm_context={
            "type": "gift_thanks",
            "user_name": user_name,
            "gift_name": gift_name,
            "amount": gift_amount,
            "is_big": is_big,
        },
    )


def make_super_chat(
    user_id: str,
    user_name: str,
    text: str,
    amount: float,
) -> ResponseItem:
    """构造SC回复条目。SC必须阅读并回复，needs_llm=True。"""
    return ResponseItem(
        text="",  # 需要LLM生成
        response_type=ResponseType.SUPER_CHAT,
        priority=ResponsePriority.SUPER_CHAT,
        user_id=user_id,
        user_name=user_name,
        sc_amount=amount,
        mergeable=False,  # SC不可合并
        needs_llm=True,
        llm_context={
            "type": "super_chat",
            "user_name": user_name,
            "sc_text": text,
            "amount": amount,
        },
    )


def make_guard_buy(
    user_id: str,
    user_name: str,
    guard_level: str,   # "captain" / "admiral" / "governor"
    is_first: bool = True,
) -> ResponseItem:
    """构造上舰感谢条目。"""
    return ResponseItem(
        text="",  # 需要LLM生成
        response_type=ResponseType.GUARD_BUY,
        priority=ResponsePriority.GUARD_BUY,
        user_id=user_id,
        user_name=user_name,
        guard_level=guard_level,
        is_first_guard=is_first,
        mergeable=False,  # 上舰不可合并
        needs_llm=True,
        llm_context={
            "type": "guard_buy",
            "user_name": user_name,
            "guard_level": guard_level,
            "is_first": is_first,
        },
    )


def make_enter_guard(
    user_id: str,
    user_name: str,
    guard_level: str,
) -> ResponseItem:
    """构造舰长进场欢迎。舰长独立欢迎，不合并。"""
    return ResponseItem(
        text="",
        response_type=ResponseType.ENTER_GUARD,
        priority=ResponsePriority.ENTER_WELCOME + 5,  # 比普通进场高一点
        user_id=user_id,
        user_name=user_name,
        guard_level=guard_level,
        mergeable=False,
        needs_llm=True,
        llm_context={
            "type": "enter_guard",
            "user_name": user_name,
            "guard_level": guard_level,
        },
    )


def make_enter_batch(
    user_id: str,
    user_name: str,
) -> ResponseItem:
    """构造普通用户进场欢迎。可合并。"""
    return ResponseItem(
        text="",
        response_type=ResponseType.ENTER_BATCH,
        priority=ResponsePriority.ENTER_WELCOME,
        user_id=user_id,
        user_name=user_name,
        merged_users=[user_id],
        merged_names=[user_name],
        mergeable=True,
        needs_llm=True,
        llm_context={
            "type": "enter_batch",
            "user_names": [user_name],
        },
    )


def make_self_talk(
    text: str,
    emotion_tag: str = "neutral",
    volume: float = 0.4,
) -> ResponseItem:
    """构造自言自语条目。最低优先级，有其他任何条目就让位。"""
    return ResponseItem(
        text=text,
        emotion_tag=emotion_tag,
        volume=volume,
        response_type=ResponseType.SELF_TALK,
        priority=ResponsePriority.SELF_TALK,
        mergeable=False,
    )


def make_consciousness_full(
    text: str,
    emotion_tag: str = "neutral",
    action_tag: Optional[str] = None,
) -> ResponseItem:
    """构造意识流完整表达条目。低优先级，让位。"""
    return ResponseItem(
        text=text,
        emotion_tag=emotion_tag,
        action_tag=action_tag,
        response_type=ResponseType.CONSCIOUSNESS_FULL,
        priority=ResponsePriority.SELF_TALK,
        mergeable=False,
    )


def make_violation_warn(
    text: str = "",
) -> ResponseItem:
    """构造违规警告反应。最高优先级。"""
    return ResponseItem(
        text=text,
        response_type=ResponseType.VIOLATION_WARN,
        priority=ResponsePriority.VIOLATION_WARN,
        mergeable=False,
        needs_llm=True if not text else False,
        llm_context={"type": "violation_warn"},
    )


def make_dialogue_reply(
    text: str,
    emotion_tag: str = "neutral",
    action_tag: Optional[str] = None,
) -> ResponseItem:
    """构造对话引擎回复（个人版/调试用）。高优先级。"""
    return ResponseItem(
        text=text,
        emotion_tag=emotion_tag,
        action_tag=action_tag,
        response_type=ResponseType.DIALOGUE_REPLY,
        priority=ResponsePriority.DANMAKU_REPLY + 5,  # 略高于弹幕
        mergeable=False,
    )


def make_system_follow(
    user_name: str,
    event_type: str = "follow",  # "follow" / "like" / "share"
) -> ResponseItem:
    """构造关注/点赞/分享感谢。"""
    return ResponseItem(
        text="",
        response_type=ResponseType.SYSTEM_FOLLOW,
        priority=ResponsePriority.SYSTEM_REACT,
        user_name=user_name,
        merged_names=[user_name],
        mergeable=True,
        needs_llm=True,
        llm_context={
            "type": event_type,
            "user_names": [user_name],
        },
    )
