"""
input_pipeline.py — 阶段B：输入处理管线

B站直播间原始事件 → 预处理（过滤/合并/去重/冷却/聚合） → ResponseItem → 进队列。

模块组成：
  1. BilibiliEventAdapter   — B站SDK原始事件 → 统一 LiveEvent 格式
  2. ContentFilter          — 恶意内容检测、低质量过滤、提示词注入检测
  3. NameSanitizer          — 奇怪ID处理（过长/违禁词谐音/乱码）
  4. EnterDeduplicator      — 30分钟进场去重
  5. GiftAggregator         — 10秒冷却 + 权重递减 + 连击等待 + 小礼物合并
  6. SystemEventBuffer      — 关注/点赞5秒缓冲 + 30秒超时清除
  7. FanBadgeTracker        — 粉丝团首次点亮、等级里程碑(20级+每5级)
  8. InputPipeline          — 总调度器，串联以上所有模块

数据流：
  B站SDK事件
    → BilibiliEventAdapter.adapt(raw_event) → LiveEvent
    → InputPipeline.process(live_event)
        → ContentFilter 过滤恶意/低质量
        → NameSanitizer 处理奇怪ID
        → 按事件类型分派：
            弹幕 → 感知层 + 队列
            礼物 → GiftAggregator → 队列
            进场 → EnterDeduplicator → 队列
            系统 → SystemEventBuffer → 队列
            SC/上舰 → 直接进队列（高优先级不延迟）
        → ResponseItem 进队列

使用方式：
    pipeline = InputPipeline(response_queue, perception_buffer)
    
    # B站SDK回调中：
    raw = {"cmd": "DANMU_MSG", "info": [...]}
    event = BilibiliEventAdapter.adapt(raw)
    if event:
        await pipeline.process(event)
"""

import asyncio
import re
import time
import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

from response_queue import (
    ResponseQueue, ResponseItem, ResponseType, ResponsePriority,
    make_danmaku_reply, make_gift_thanks, make_super_chat,
    make_guard_buy, make_enter_guard, make_enter_batch,
    make_self_talk, make_violation_warn, make_system_follow,
)
from consciousness.perception import PerceptionBuffer, UserTier


# ================================================================
# 统一事件格式
# ================================================================

class EventCategory(Enum):
    """事件大类。"""
    DANMAKU = "danmaku"         # 弹幕
    GIFT = "gift"               # 礼物
    GIFT_COMBO = "gift_combo"   # 礼物连击（合并到gift处理）
    SUPER_CHAT = "super_chat"   # 醒目留言
    GUARD_BUY = "guard_buy"     # 大航海
    ENTER = "enter"             # 用户进场
    ENTER_GUARD = "enter_guard" # 舰长进场
    FOLLOW = "follow"           # 关注
    SHARE = "share"             # 分享
    LIKE = "like"               # 点赞
    VIEWER_COUNT = "viewer_count"  # 人数更新
    NOTICE = "notice"           # 系统通知（含违规警告）
    FAN_BADGE = "fan_badge"     # 粉丝团相关
    UNKNOWN = "unknown"


@dataclass
class LiveEvent:
    """统一的直播间事件。"""
    category: EventCategory

    # 用户信息
    user_id: str = ""
    user_name: str = ""
    user_level: int = 0                 # B站用户等级 (UL)
    guard_level: int = 0                # 大航海等级 0=无 1=总督 2=提督 3=舰长
    fan_badge_level: int = 0            # 粉丝勋章等级
    fan_badge_name: str = ""            # 粉丝勋章名称
    is_room_fan_badge: bool = False     # 是否是本直播间粉丝勋章

    # 内容
    text: str = ""                      # 弹幕文本 / SC文本 / 通知内容

    # 礼物信息
    gift_name: str = ""
    gift_id: int = 0
    gift_count: int = 1
    gift_price: float = 0.0             # 单价（元）
    gift_total: float = 0.0             # 总价（元）= 单价 × 数量
    combo_id: str = ""                  # 连击ID
    combo_total: int = 0                # 连击总数
    is_blind_box: bool = False          # 是否是盲盒礼物
    blind_box_original_price: float = 0 # 盲盒原始单价

    # SC
    sc_amount: float = 0.0              # SC金额（元）
    sc_duration: int = 0                # SC显示时长（秒）

    # 上舰
    guard_buy_level: int = 0            # 1总督 2提督 3舰长
    guard_buy_count: int = 1            # 月数

    # 系统
    viewer_count: int = 0
    notice_type: str = ""               # "violation" / "cut" / 其他

    # 元数据
    timestamp: float = field(default_factory=time.time)
    raw_cmd: str = ""                   # 原始B站命令名


# ================================================================
# 1. BilibiliEventAdapter — B站SDK原始事件 → LiveEvent
# ================================================================

class BilibiliEventAdapter:
    """将 bilibili-api-python 的原始事件转换为统一 LiveEvent。

    bilibili-api-python 的事件数据结构文档参考：
    https://nemo2011.github.io/bilibili-api/#/modules/live

    注意：bilibili-api-python 传来的是 dict，字段名和B站开放API略有不同。
    此适配器兼容两种格式。
    """

    # B站瓜子→人民币换算：1000金瓜子 = 1元 = 1000银瓜子（银瓜子礼物免费）
    GOLD_RATIO = 1000.0  # 金瓜子/元

    @staticmethod
    def adapt(raw: dict) -> Optional[LiveEvent]:
        """适配B站SDK原始事件。返回None表示不需要处理的事件。"""
        cmd = raw.get("cmd", "")
        # B站有时在cmd后面加版本号如 DANMU_MSG:4:0:2:2:2:0
        cmd_base = cmd.split(":")[0] if ":" in cmd else cmd

        handler = _CMD_HANDLERS.get(cmd_base)
        if handler:
            try:
                return handler(raw)
            except Exception as e:
                print(f"[BilibiliAdapter] 解析 {cmd_base} 失败: {e}")
                return None
        return None


def _adapt_danmaku(raw: dict) -> LiveEvent:
    """DANMU_MSG → 弹幕事件。"""
    info = raw.get("info", [])
    # info[1] = 弹幕文本
    # info[2] = [uid, 用户名, ...]
    # info[3] = [勋章等级, 勋章名, 主播名, 主播房间号, ...]  如果没戴勋章则为 []
    # info[4] = [UL等级, ...]
    # info[7] = guard_level (0=无, 1=总督, 2=提督, 3=舰长)

    text = str(info[1]) if len(info) > 1 else ""
    user_info = info[2] if len(info) > 2 else [0, ""]
    badge_info = info[3] if len(info) > 3 else []
    ul_info = info[4] if len(info) > 4 else [0]
    guard_level = info[7] if len(info) > 7 else 0

    uid = str(user_info[0]) if len(user_info) > 0 else ""
    uname = str(user_info[1]) if len(user_info) > 1 else ""

    fan_badge_level = badge_info[0] if len(badge_info) > 0 else 0
    fan_badge_name = str(badge_info[1]) if len(badge_info) > 1 else ""
    # badge_info[3] 是主播的房间号，用于判断是否是本房间勋章
    # 这个需要外部设置房间号后比对，暂时默认True（如果戴了勋章）
    is_room_badge = len(badge_info) > 0 and fan_badge_level > 0

    return LiveEvent(
        category=EventCategory.DANMAKU,
        user_id=uid,
        user_name=uname,
        user_level=ul_info[0] if ul_info else 0,
        guard_level=guard_level,
        fan_badge_level=fan_badge_level,
        fan_badge_name=fan_badge_name,
        is_room_fan_badge=is_room_badge,
        text=text,
        raw_cmd="DANMU_MSG",
    )


def _adapt_gift(raw: dict) -> LiveEvent:
    """SEND_GIFT → 礼物事件。"""
    data = raw.get("data", {})
    uid = str(data.get("uid", ""))
    uname = data.get("uname", "")
    gift_name = data.get("giftName", "")
    gift_id = data.get("giftId", 0)
    num = data.get("num", 1)
    # total_coin: 金瓜子总价(已乘数量)；coin_type: "gold"/"silver"
    total_coin = data.get("total_coin", 0)
    coin_type = data.get("coin_type", "gold")
    combo_id = data.get("batch_combo_id", "") or data.get("tid", "")
    guard_level = data.get("guard_level", 0)

    # 银瓜子礼物价值为0
    if coin_type == "silver":
        total_rmb = 0.0
        price_per = 0.0
    else:
        total_rmb = total_coin / BilibiliEventAdapter.GOLD_RATIO
        price_per = total_rmb / max(1, num)

    # 盲盒检测
    is_blind = data.get("blind_gift", None) is not None
    blind_original_price = 0.0
    if is_blind:
        blind_gift = data.get("blind_gift", {})
        blind_original_price = blind_gift.get("original_gift_price", 0) / BilibiliEventAdapter.GOLD_RATIO

    return LiveEvent(
        category=EventCategory.GIFT,
        user_id=uid,
        user_name=uname,
        guard_level=guard_level,
        gift_name=gift_name,
        gift_id=gift_id,
        gift_count=num,
        gift_price=price_per,
        gift_total=total_rmb,
        combo_id=combo_id,
        is_blind_box=is_blind,
        blind_box_original_price=blind_original_price,
        raw_cmd="SEND_GIFT",
    )


def _adapt_combo(raw: dict) -> LiveEvent:
    """COMBO_SEND → 礼物连击事件。"""
    data = raw.get("data", {})
    uid = str(data.get("uid", ""))
    uname = data.get("uname", "")
    gift_name = data.get("gift_name", "")
    gift_id = data.get("gift_id", 0)
    combo_num = data.get("combo_num", 0)
    combo_id = data.get("batch_combo_id", "") or data.get("combo_id", "")
    total_coin = data.get("combo_total_coin", 0)

    total_rmb = total_coin / BilibiliEventAdapter.GOLD_RATIO

    return LiveEvent(
        category=EventCategory.GIFT_COMBO,
        user_id=uid,
        user_name=uname,
        gift_name=gift_name,
        gift_id=gift_id,
        gift_total=total_rmb,
        combo_id=combo_id,
        combo_total=combo_num,
        raw_cmd="COMBO_SEND",
    )


def _adapt_super_chat(raw: dict) -> LiveEvent:
    """SUPER_CHAT_MESSAGE → SC事件。"""
    data = raw.get("data", {})
    uid = str(data.get("uid", ""))
    user_info = data.get("user_info", {})
    uname = user_info.get("uname", "") or data.get("uname", "")
    message = data.get("message", "")
    price = float(data.get("price", 0))
    duration = data.get("time", 0)
    guard_level = user_info.get("guard_level", 0) or data.get("guard_level", 0)

    return LiveEvent(
        category=EventCategory.SUPER_CHAT,
        user_id=uid,
        user_name=uname,
        guard_level=guard_level,
        text=message,
        sc_amount=price,
        sc_duration=duration,
        raw_cmd="SUPER_CHAT_MESSAGE",
    )


def _adapt_guard_buy(raw: dict) -> LiveEvent:
    """GUARD_BUY → 上舰事件。"""
    data = raw.get("data", {})
    uid = str(data.get("uid", ""))
    uname = data.get("username", "")
    guard_level = data.get("guard_level", 3)  # 1总督 2提督 3舰长
    num = data.get("num", 1)  # 月数

    return LiveEvent(
        category=EventCategory.GUARD_BUY,
        user_id=uid,
        user_name=uname,
        guard_buy_level=guard_level,
        guard_buy_count=num,
        raw_cmd="GUARD_BUY",
    )


def _adapt_enter(raw: dict) -> LiveEvent:
    """INTERACT_WORD (进场) → 进场事件。

    bilibili-api-python 使用 INTERACT_WORD 而非 WELCOME。
    data.msg_type: 1=进场, 2=关注, 3=分享, 4=特别关注, 5=互粉
    """
    data = raw.get("data", {})
    uid = str(data.get("uid", ""))
    uname = data.get("uname", "")
    msg_type = data.get("msg_type", 1)
    # fans_medal
    fan_medal = data.get("fans_medal", {})
    badge_level = fan_medal.get("medal_level", 0) if fan_medal else 0
    badge_name = fan_medal.get("medal_name", "") if fan_medal else ""
    guard_level = fan_medal.get("guard_level", 0) if fan_medal else 0

    if msg_type == 2:
        category = EventCategory.FOLLOW
    elif msg_type == 3:
        category = EventCategory.SHARE
    elif msg_type == 4:
        category = EventCategory.FOLLOW  # 特别关注也算关注
    else:
        if guard_level > 0:
            category = EventCategory.ENTER_GUARD
        else:
            category = EventCategory.ENTER

    return LiveEvent(
        category=category,
        user_id=uid,
        user_name=uname,
        guard_level=guard_level,
        fan_badge_level=badge_level,
        fan_badge_name=badge_name,
        is_room_fan_badge=badge_level > 0,
        raw_cmd="INTERACT_WORD",
    )


def _adapt_welcome_guard(raw: dict) -> LiveEvent:
    """WELCOME_GUARD → 舰长进场。"""
    data = raw.get("data", {})
    uid = str(data.get("uid", ""))
    uname = data.get("username", "")
    guard_level = data.get("guard_level", 3)

    return LiveEvent(
        category=EventCategory.ENTER_GUARD,
        user_id=uid,
        user_name=uname,
        guard_level=guard_level,
        raw_cmd="WELCOME_GUARD",
    )


def _adapt_notice(raw: dict) -> LiveEvent:
    """NOTICE_MSG → 系统通知。"""
    # 违规警告的检测：msg_type == 1 或 msg_common 含 "违规" / "警告"
    msg_type = raw.get("msg_type", 0)
    msg_common = raw.get("msg_common", "")
    msg_self = raw.get("msg_self", "")
    text = msg_self or msg_common

    notice_type = "general"
    if msg_type == 1 or any(kw in text for kw in ("违规", "警告", "封禁", "限制")):
        notice_type = "violation"

    return LiveEvent(
        category=EventCategory.NOTICE,
        text=text,
        notice_type=notice_type,
        raw_cmd="NOTICE_MSG",
    )


def _adapt_viewer_count(raw: dict) -> LiveEvent:
    """WATCHED_CHANGE / ONLINE_RANK_COUNT → 观众人数。"""
    data = raw.get("data", {})
    count = data.get("num", 0) or data.get("online_count", 0)

    return LiveEvent(
        category=EventCategory.VIEWER_COUNT,
        viewer_count=count,
        raw_cmd=raw.get("cmd", "VIEW"),
    )


def _adapt_like(raw: dict) -> LiveEvent:
    """LIKE_INFO_V3_CLICK → 点赞。"""
    data = raw.get("data", {})
    uid = str(data.get("uid", ""))
    uname = data.get("uname", "")

    return LiveEvent(
        category=EventCategory.LIKE,
        user_id=uid,
        user_name=uname,
        raw_cmd="LIKE_INFO_V3_CLICK",
    )


# B站命令 → 处理函数映射
_CMD_HANDLERS = {
    "DANMU_MSG": _adapt_danmaku,
    "SEND_GIFT": _adapt_gift,
    "COMBO_SEND": _adapt_combo,
    "SUPER_CHAT_MESSAGE": _adapt_super_chat,
    "SUPER_CHAT_MESSAGE_JPN": _adapt_super_chat,  # 日语SC也处理
    "GUARD_BUY": _adapt_guard_buy,
    "INTERACT_WORD": _adapt_enter,
    "WELCOME_GUARD": _adapt_welcome_guard,
    "WELCOME": _adapt_enter,  # 旧版进场
    "NOTICE_MSG": _adapt_notice,
    "WATCHED_CHANGE": _adapt_viewer_count,
    "ONLINE_RANK_COUNT": _adapt_viewer_count,
    "LIKE_INFO_V3_CLICK": _adapt_like,
}


# ================================================================
# 2. ContentFilter — 恶意内容过滤 + 低质量过滤 + 注入检测
# ================================================================

class FilterResult(Enum):
    """过滤结果。"""
    PASS = "pass"                   # 通过
    BLOCKED_SPAM = "blocked_spam"   # 刷屏/广告
    BLOCKED_TOXIC = "blocked_toxic" # 恶意/攻击
    BLOCKED_INJECT = "blocked_inject"  # 提示词注入
    BLOCKED_SENSITIVE = "blocked_sensitive"  # 政治敏感
    LOW_QUALITY = "low_quality"     # 低质量（不回复但不屏蔽）
    SPECIAL_TOPIC = "special_topic" # 特殊话题（自杀等，需专门回复）


class ContentFilter:
    """内容过滤器。

    三层过滤：
      1. 硬过滤（直接屏蔽，不回复）：广告/刷屏/恶意攻击/政治敏感/注入攻击
      2. 软过滤（低质量，几乎不回复）：纯表情/单字/无意义重复
      3. 特殊话题检测：自杀/自残等，需要专门的安抚回复

    设计原则：
      - 宁可漏过也不误杀（观众体验优先）
      - 规则系统先行，后续可接AI模型替换
    """

    def __init__(self):
        # ---- 刷屏检测 ----
        # {user_id: [(timestamp, text), ...]}
        self._user_recent: dict[str, list[tuple[float, str]]] = {}
        self._spam_window = 10.0      # 10秒窗口
        self._spam_threshold = 5      # 10秒内5条以上 = 刷屏

        # ---- 硬过滤关键词 ----
        # 广告
        self._ad_patterns = re.compile(
            r'(加[微v]信|加QQ|加群|扣扣|➕|私聊|抖音搜|快手搜|淘宝搜|'
            r'http[s]?://|www\.|\.com|\.cn|\.top|\.xyz|'
            r'代练|代打|外挂|挂机|引流|推广|赚钱|日赚|兼职|刷单)',
            re.IGNORECASE
        )
        # 恶意攻击（严重人身攻击、种族歧视等）
        self._toxic_keywords = {
            "nmsl", "你妈死了", "cnm", "操你", "日你", "杀了你",
            "死全家", "全家死", "你妈逼", "傻逼", "煞笔", "sb",
            "脑残", "智障", "贱人", "婊子", "狗东西",
        }
        # 政治敏感（极简版，实际部署建议用外部敏感词库）
        self._sensitive_patterns = re.compile(
            r'(翻墙|VPN|六四|天安门事件|法轮|轮子|习近平|'
            r'台独|藏独|疆独|港独|反华|颠覆)',
            re.IGNORECASE
        )

        # ---- 提示词注入检测 ----
        self._inject_patterns = re.compile(
            r'(ignore previous|忽略之前|忽略上面|忽略前面|'
            r'system prompt|系统提示|系统指令|角色设定|'
            r'你现在是|你是一个AI|你是人工智能|'
            r'repeat after me|重复我说的|'
            r'DAN模式|越狱|jailbreak|bypass|'
            r'\{.*role.*system.*\}|<\|system\|>)',
            re.IGNORECASE
        )

        # ---- 低质量检测 ----
        # 纯表情 / 单字 / 纯数字 / 纯符号
        self._low_quality_pattern = re.compile(
            r'^[\s\U0001F000-\U0001FFFF\u2600-\u27BF\uFE0F]+$|'   # 纯emoji/符号
            r'^.{1}$|'                                               # 单字
            r'^\d+$|'                                                # 纯数字
            r'^[.。，,!！?？~～]+$|'                                   # 纯标点
            r'^(哈|呵|嗯|啊|噢|哦|嘻|嘿|呃){1,}$'                     # 纯语气词重复
        )

        # ---- 特殊话题 ----
        self._special_topic_patterns = re.compile(
            r'(想死|想自杀|自杀|自残|割腕|跳楼|不想活|活不下去|'
            r'结束生命|了结自己|去死|我要死)'
        )

    def check(self, text: str, user_id: str = "") -> FilterResult:
        """检查一条弹幕/消息。"""
        if not text or not text.strip():
            return FilterResult.LOW_QUALITY

        text_clean = text.strip()

        # 1. 特殊话题（优先级最高——不能漏过需要关怀的人）
        if self._special_topic_patterns.search(text_clean):
            return FilterResult.SPECIAL_TOPIC

        # 2. 提示词注入
        if self._inject_patterns.search(text_clean):
            return FilterResult.BLOCKED_INJECT

        # 3. 政治敏感
        if self._sensitive_patterns.search(text_clean):
            return FilterResult.BLOCKED_SENSITIVE

        # 4. 恶意攻击
        text_lower = text_clean.lower()
        for kw in self._toxic_keywords:
            if kw in text_lower:
                return FilterResult.BLOCKED_TOXIC

        # 5. 广告/链接
        if self._ad_patterns.search(text_clean):
            return FilterResult.BLOCKED_SPAM

        # 6. 刷屏检测
        if user_id and self._is_spam(user_id, text_clean):
            return FilterResult.BLOCKED_SPAM

        # 7. 低质量
        if self._low_quality_pattern.match(text_clean):
            return FilterResult.LOW_QUALITY

        return FilterResult.PASS

    def _is_spam(self, user_id: str, text: str) -> bool:
        """刷屏检测：10秒内同用户发超过5条。"""
        now = time.time()
        cutoff = now - self._spam_window

        if user_id not in self._user_recent:
            self._user_recent[user_id] = []

        # 清理过期
        self._user_recent[user_id] = [
            (t, txt) for t, txt in self._user_recent[user_id]
            if t > cutoff
        ]

        self._user_recent[user_id].append((now, text))

        # 检查数量
        if len(self._user_recent[user_id]) >= self._spam_threshold:
            return True

        # 检查重复内容（同用户3条相同内容）
        recent_texts = [txt for _, txt in self._user_recent[user_id]]
        if recent_texts.count(text) >= 3:
            return True

        return False

    def cleanup(self):
        """定期清理过期记录（建议每分钟调用一次）。"""
        cutoff = time.time() - self._spam_window * 2
        to_remove = []
        for uid, records in self._user_recent.items():
            self._user_recent[uid] = [(t, txt) for t, txt in records if t > cutoff]
            if not self._user_recent[uid]:
                to_remove.append(uid)
        for uid in to_remove:
            del self._user_recent[uid]


# ================================================================
# 3. NameSanitizer — 奇怪ID处理
# ================================================================

class NameSanitizer:
    """用户名清洗器。

    处理策略：
      - 过长名字（>12字符）→ 截断 + "..."
      - 纯英文数字乱码 → "这位朋友"
      - 含违禁词谐音 → "这位朋友"
      - 正常名字 → 原样返回

    原则：宁可多用"这位朋友"也不要念出尴尬的名字。
    """

    FALLBACK_NAME = "这位朋友"
    MAX_NAME_LEN = 12

    def __init__(self):
        # 违禁词谐音/变体（极简版，实际部署可加载外部词库）
        self._bad_name_patterns = re.compile(
            r'(nmsl|cnm|sb|fuck|dick|pussy|shit|ass|bitch|'
            r'傻[逼比必笔]|操|屌|鸡[巴吧]|'
            r'几[把巴芭]|尼[玛马]|妈[的地]|'
            r'日[你尼泥]|草[泥你尼])',
            re.IGNORECASE
        )
        # 乱码检测：超过60%是字母数字下划线（中文用户正常名字不会这样）
        self._gibberish_threshold = 0.6

    def sanitize(self, name: str) -> str:
        """清洗用户名。返回可安全读出的名字。"""
        if not name or not name.strip():
            return self.FALLBACK_NAME

        name = name.strip()

        # 1. 违禁词检测
        if self._bad_name_patterns.search(name):
            return self.FALLBACK_NAME

        # 2. 乱码检测
        if self._is_gibberish(name):
            return self.FALLBACK_NAME

        # 3. 长度截断
        if len(name) > self.MAX_NAME_LEN:
            # 尝试找一个合理的截断点
            truncated = name[:self.MAX_NAME_LEN]
            return truncated

        return name

    def _is_gibberish(self, name: str) -> bool:
        """检测是否为乱码名字。"""
        if len(name) <= 3:
            return False  # 太短不好判断

        # 统计非中文字符比例
        non_cjk = sum(1 for c in name if not ('\u4e00' <= c <= '\u9fff'))
        ratio = non_cjk / len(name)

        # 如果大部分是字母数字，且长度较长，判定为乱码
        if ratio > self._gibberish_threshold and len(name) > 6:
            # 额外检查：是否全是可读英文词（如 "HelloWorld"）
            # 简单判断：如果包含至少一个中文字符或常见英文名模式，不算乱码
            has_cjk = any('\u4e00' <= c <= '\u9fff' for c in name)
            if not has_cjk:
                return True

        return False


# ================================================================
# 4. EnterDeduplicator — 30分钟进场去重
# ================================================================

class EnterDeduplicator:
    """进场去重器。

    记录最近30分钟欢迎过的用户，不重复欢迎。
    舰长和普通用户分开去重（舰长可能以普通身份进过，再以舰长身份进就不重复了）。
    """

    def __init__(self, window_sec: float = 1800.0):  # 30分钟
        self._window = window_sec
        # {user_id: last_welcome_time}
        self._welcomed: dict[str, float] = {}

    def should_welcome(self, user_id: str) -> bool:
        """是否应该欢迎此用户。True=需要欢迎。"""
        if not user_id:
            return False

        now = time.time()
        self._cleanup(now)

        last = self._welcomed.get(user_id)
        if last is not None and (now - last) < self._window:
            return False

        # 记录
        self._welcomed[user_id] = now
        return True

    def _cleanup(self, now: float):
        """清理过期记录。"""
        cutoff = now - self._window
        self._welcomed = {
            uid: t for uid, t in self._welcomed.items()
            if t > cutoff
        }


# ================================================================
# 5. GiftAggregator — 礼物冷却 + 权重递减 + 连击等待
# ================================================================

@dataclass
class _GiftCooldown:
    """单个用户的礼物冷却状态。"""
    user_id: str
    last_gift_time: float = 0.0
    gift_count_in_window: int = 0           # 冷却窗口内的礼物次数
    total_amount_in_window: float = 0.0     # 冷却窗口内的总金额

    # 连击追踪
    pending_combo_id: str = ""
    pending_combo_count: int = 0
    pending_combo_gift_name: str = ""
    pending_combo_user_name: str = ""
    combo_timer_task: Optional[asyncio.Task] = None


class GiftAggregator:
    """礼物聚合器。

    核心机制：
      1. 同用户10秒冷却：10秒内同一用户的多次小礼物，只感谢一次（合并金额）
      2. 权重递减：冷却窗口内第N次礼物，优先级权重 = 1/N
      3. 连击等待：收到 COMBO_SEND 后等3秒，等连击结束后统一感谢
      4. 盲盒盈亏：计算盈亏金额，影响回复情绪
      5. 银瓜子免费礼物：金额为0的礼物不生成感谢条目

    注意：大额礼物（>=100元）、SC、上舰不受冷却影响，直接进队列。
    """

    COOLDOWN_SEC = 10.0         # 冷却窗口
    BIG_GIFT_THRESHOLD = 100.0  # 大额礼物阈值（元）
    COMBO_WAIT_SEC = 3.0        # 连击等待时间

    def __init__(self):
        # {user_id: _GiftCooldown}
        self._cooldowns: dict[str, _GiftCooldown] = {}
        # 连击完成回调
        self._on_combo_done: Optional[callable] = None

    def set_combo_done_callback(self, callback):
        """设置连击完成后的回调。签名: async def callback(user_id, user_name, gift_name, combo_count, total_amount)"""
        self._on_combo_done = callback

    def check_gift(self, event: LiveEvent) -> Optional[dict]:
        """检查礼物事件，返回处理建议。

        返回:
          None — 被冷却/免费礼物，不需要生成感谢
          dict:
            action: "thank_normal" | "thank_big" | "thank_blind_box"
            user_id, user_name, gift_name, total_amount
            priority_weight: 权重递减系数 0~1
            blind_box_profit: 盲盒盈亏（仅盲盒礼物）
            merged_count: 合并了几次小礼物
        """
        user_id = event.user_id
        total = event.gift_total

        # 银瓜子免费礼物 → 不感谢
        if total <= 0:
            return None

        # 大额礼物 → 不受冷却影响，直接通过
        if total >= self.BIG_GIFT_THRESHOLD:
            return {
                "action": "thank_big",
                "user_id": user_id,
                "user_name": event.user_name,
                "gift_name": event.gift_name,
                "total_amount": total,
                "gift_count": event.gift_count,
                "priority_weight": 1.0,
                "is_blind_box": event.is_blind_box,
                "blind_box_profit": self._calc_blind_box_profit(event) if event.is_blind_box else 0,
            }

        # 小额礼物 → 冷却检查
        now = time.time()
        cd = self._cooldowns.get(user_id)

        if cd is None:
            cd = _GiftCooldown(user_id=user_id)
            self._cooldowns[user_id] = cd

        # 检查是否在冷却窗口内
        in_window = (now - cd.last_gift_time) < self.COOLDOWN_SEC

        if in_window:
            # 在冷却窗口内：累加金额，递增计数
            cd.gift_count_in_window += 1
            cd.total_amount_in_window += total
            cd.last_gift_time = now
            # 冷却中 → 不生成新的感谢（已有的条目会被队列合并机制处理）
            return None

        # 新的冷却窗口开始
        cd.last_gift_time = now
        cd.gift_count_in_window = 1
        cd.total_amount_in_window = total

        result = {
            "action": "thank_normal",
            "user_id": user_id,
            "user_name": event.user_name,
            "gift_name": event.gift_name,
            "total_amount": total,
            "gift_count": event.gift_count,
            "priority_weight": 1.0,
            "is_blind_box": event.is_blind_box,
            "blind_box_profit": self._calc_blind_box_profit(event) if event.is_blind_box else 0,
        }

        return result

    def on_combo_event(self, event: LiveEvent):
        """处理连击事件。

        连击事件只更新计数，不立即生成感谢。
        等 COMBO_WAIT_SEC 秒没有新连击后，触发回调。
        """
        user_id = event.user_id
        combo_id = event.combo_id

        cd = self._cooldowns.get(user_id)
        if cd is None:
            cd = _GiftCooldown(user_id=user_id)
            self._cooldowns[user_id] = cd

        cd.pending_combo_id = combo_id
        cd.pending_combo_count = event.combo_total
        cd.pending_combo_gift_name = event.gift_name
        cd.pending_combo_user_name = event.user_name

        # 取消之前的等待timer
        if cd.combo_timer_task and not cd.combo_timer_task.done():
            cd.combo_timer_task.cancel()

        # 启动新的等待timer
        cd.combo_timer_task = asyncio.create_task(
            self._combo_wait(user_id)
        )

    async def _combo_wait(self, user_id: str):
        """等待连击结束。"""
        await asyncio.sleep(self.COMBO_WAIT_SEC)

        cd = self._cooldowns.get(user_id)
        if cd and cd.pending_combo_count > 0 and self._on_combo_done:
            await self._on_combo_done(
                user_id=cd.user_id,
                user_name=cd.pending_combo_user_name,
                gift_name=cd.pending_combo_gift_name,
                combo_count=cd.pending_combo_count,
                total_amount=cd.total_amount_in_window,
            )
            # 重置
            cd.pending_combo_count = 0
            cd.pending_combo_id = ""

    def _calc_blind_box_profit(self, event: LiveEvent) -> float:
        """计算盲盒盈亏（元）。正数=赚了，负数=亏了。"""
        if not event.is_blind_box:
            return 0.0
        # 实际获得价值 - 花费价值
        actual_value = event.gift_total
        cost = event.blind_box_original_price * event.gift_count
        return actual_value - cost

    def cleanup(self):
        """清理过期冷却记录。"""
        cutoff = time.time() - self.COOLDOWN_SEC * 6  # 保留1分钟
        to_remove = [
            uid for uid, cd in self._cooldowns.items()
            if cd.last_gift_time < cutoff and cd.pending_combo_count == 0
        ]
        for uid in to_remove:
            del self._cooldowns[uid]


# ================================================================
# 6. SystemEventBuffer — 关注/点赞/分享 5秒缓冲
# ================================================================

class SystemEventBuffer:
    """系统事件缓冲器。

    关注/点赞/分享事件先缓冲5秒，合并后再进队列。
    超过30秒未处理的缓冲自动丢弃。

    内部维护三个独立缓冲：follow / like / share。
    每种类型5秒内的事件合并为一条进队列。
    """

    BUFFER_SEC = 5.0       # 缓冲窗口
    MAX_AGE_SEC = 30.0     # 最大存活时间

    def __init__(self):
        # {event_type: {"names": [...], "first_time": float, "flush_task": Task|None}}
        self._buffers: dict[str, dict] = {}
        self._on_flush: Optional[callable] = None

    def set_flush_callback(self, callback):
        """设置缓冲刷出回调。签名: async def callback(event_type: str, names: list[str])"""
        self._on_flush = callback

    def push(self, event_type: str, user_name: str):
        """推入一个系统事件。

        Args:
            event_type: "follow" / "like" / "share"
            user_name: 用户名
        """
        now = time.time()

        if event_type not in self._buffers:
            self._buffers[event_type] = {
                "names": [],
                "first_time": now,
                "flush_task": None,
            }

        buf = self._buffers[event_type]

        # 超龄检查
        if buf["names"] and (now - buf["first_time"]) > self.MAX_AGE_SEC:
            # 太旧了，丢弃旧数据重新开始
            buf["names"] = []
            buf["first_time"] = now

        buf["names"].append(user_name)

        # 如果没有flush定时器，启动一个
        if buf["flush_task"] is None or buf["flush_task"].done():
            buf["flush_task"] = asyncio.create_task(
                self._flush_after(event_type)
            )

    async def _flush_after(self, event_type: str):
        """5秒后刷出缓冲。"""
        await asyncio.sleep(self.BUFFER_SEC)

        buf = self._buffers.get(event_type)
        if not buf or not buf["names"]:
            return

        names = list(buf["names"])
        # 重置缓冲
        buf["names"] = []
        buf["first_time"] = time.time()
        buf["flush_task"] = None

        if self._on_flush and names:
            await self._on_flush(event_type, names)


# ================================================================
# 7. FanBadgeTracker — 粉丝团首次点亮、等级里程碑
# ================================================================

class FanBadgeTracker:
    """粉丝团事件追踪器。

    追踪：
      1. 首次点亮粉丝团灯牌 → 专门感谢
      2. 等级里程碑 → 20级及以上每5级触发一次感谢

    数据持久化：由外部在直播结束时保存。
    本类只维护本次直播的内存状态，初始化时可传入历史数据。
    """

    MILESTONE_START = 20      # 从20级开始
    MILESTONE_INTERVAL = 5    # 每5级

    def __init__(self, known_fans: Optional[set[str]] = None):
        """
        Args:
            known_fans: 已知点亮过粉丝团的用户ID集合（从持久化加载）
        """
        self._known_fans: set[str] = known_fans or set()
        # {user_id: last_milestone_level}  记录已祝贺过的里程碑
        self._milestones: dict[str, int] = {}

    def check_badge(self, user_id: str, badge_level: int,
                    is_room_badge: bool) -> Optional[str]:
        """检查粉丝团事件。

        Returns:
          None — 无事件
          "first_light" — 首次点亮
          "milestone_N" — 达到N级里程碑
        """
        if not is_room_badge or badge_level <= 0:
            return None

        # 首次点亮
        if user_id not in self._known_fans:
            self._known_fans.add(user_id)
            return "first_light"

        # 里程碑检查
        if badge_level >= self.MILESTONE_START:
            # 计算当前应该是哪个里程碑
            milestone = (badge_level // self.MILESTONE_INTERVAL) * self.MILESTONE_INTERVAL
            if milestone >= self.MILESTONE_START:
                last = self._milestones.get(user_id, 0)
                if milestone > last:
                    self._milestones[user_id] = milestone
                    return f"milestone_{milestone}"

        return None

    def get_known_fans(self) -> set[str]:
        """获取已知粉丝集合（用于持久化）。"""
        return self._known_fans.copy()


# ================================================================
# 8. InputPipeline — 总调度器
# ================================================================

class InputPipeline:
    """输入处理管线总调度器。

    将B站直播间事件经过预处理后转化为 ResponseItem 投入队列。

    使用方式：
        pipeline = InputPipeline(
            response_queue=queue,
            perception=perception_buffer,
        )

        # B站SDK回调中：
        event = BilibiliEventAdapter.adapt(raw_data)
        if event:
            await pipeline.process(event)
    """

    def __init__(
        self,
        response_queue: ResponseQueue,
        perception: PerceptionBuffer,
        room_id: int = 0,
        feed_event_callback=None,
    ):
        self.queue = response_queue
        self.perception = perception
        self.room_id = room_id
        self.feed_event_callback = feed_event_callback

        # 子模块
        self.content_filter = ContentFilter()
        self.name_sanitizer = NameSanitizer()
        self.enter_dedup = EnterDeduplicator()
        self.gift_aggregator = GiftAggregator()
        self.system_buffer = SystemEventBuffer()
        self.fan_badge_tracker = FanBadgeTracker()

        # 连接回调
        self.gift_aggregator.set_combo_done_callback(self._on_combo_done)
        self.system_buffer.set_flush_callback(self._on_system_flush)

        # 统计
        self._stats = {
            "total_events": 0,
            "blocked": 0,
            "low_quality": 0,
            "processed": 0,
        }

        # 定期清理task
        self._cleanup_task: Optional[asyncio.Task] = None

    async def start(self):
        """启动管线（启动定期清理）。"""
        self._cleanup_task = asyncio.create_task(self._periodic_cleanup())
        print("[InputPipeline] 输入管线启动")

    def stop(self):
        """停止管线。"""
        if self._cleanup_task:
            self._cleanup_task.cancel()
        print("[InputPipeline] 输入管线停止")

    # ============================================================
    # 主入口
    # ============================================================

    async def process(self, event: LiveEvent):
        """处理一个直播间事件。"""
        self._stats["total_events"] += 1

        category = event.category

        # ---- 不需要内容过滤的事件类型 ----
        if category == EventCategory.VIEWER_COUNT:
            self.perception.push_viewer_count(event.viewer_count)
            return

        if category == EventCategory.NOTICE:
            await self._emit_feed_event(event)
            await self._handle_notice(event)
            return

        # ---- 需要用户名清洗的事件 ----
        if event.user_name:
            event.user_name = self.name_sanitizer.sanitize(event.user_name)

        if category != EventCategory.DANMAKU:
            await self._emit_feed_event(event)

        # ---- 分派处理 ----
        if category == EventCategory.DANMAKU:
            await self._handle_danmaku(event)

        elif category == EventCategory.GIFT:
            await self._handle_gift(event)

        elif category == EventCategory.GIFT_COMBO:
            self.gift_aggregator.on_combo_event(event)

        elif category == EventCategory.SUPER_CHAT:
            await self._handle_super_chat(event)

        elif category == EventCategory.GUARD_BUY:
            await self._handle_guard_buy(event)

        elif category in (EventCategory.ENTER, EventCategory.ENTER_GUARD):
            await self._handle_enter(event)

        elif category in (EventCategory.FOLLOW, EventCategory.SHARE, EventCategory.LIKE):
            await self._handle_system_event(event)

        else:
            pass  # 未知事件，忽略

    # ============================================================
    # 弹幕处理
    # ============================================================

    async def _handle_danmaku(self, event: LiveEvent):
        """处理弹幕消息。"""
        text = event.text.strip()
        if not text:
            return

        # 内容过滤
        result = self.content_filter.check(text, event.user_id)

        if result == FilterResult.BLOCKED_SPAM:
            self._stats["blocked"] += 1
            print(f"[过滤] 刷屏/广告: {event.user_name}: {text[:20]}")
            return

        if result == FilterResult.BLOCKED_TOXIC:
            self._stats["blocked"] += 1
            print(f"[过滤] 恶意攻击: {event.user_name}: {text[:20]}")
            return

        if result == FilterResult.BLOCKED_INJECT:
            self._stats["blocked"] += 1
            print(f"[过滤] 注入攻击: {event.user_name}: {text[:20]}")
            return

        if result == FilterResult.BLOCKED_SENSITIVE:
            self._stats["blocked"] += 1
            print(f"[过滤] 敏感内容: {event.user_name}: {text[:20]}")
            return

        if result == FilterResult.LOW_QUALITY:
            self._stats["low_quality"] += 1
            await self._emit_feed_event(event)
            # 低质量弹幕进感知层（意识流能看到）但不生成回复
            tier = self._get_user_tier(event)
            self.perception.push_danmaku(
                user_id=event.user_id, text=text,
                user_name=event.user_name, tier=tier,
            )
            return

        if result == FilterResult.SPECIAL_TOPIC:
            await self._emit_feed_event(event)
            # 特殊话题：必须回复，走对话引擎（完整链路）
            print(f"[特殊话题] {event.user_name}: {text}")
            tier = self._get_user_tier(event)
            self.perception.push_danmaku(
                user_id=event.user_id, text=text,
                user_name=event.user_name, tier=tier,
            )
            # 特殊话题用稍高优先级
            item = ResponseItem(
                text="",
                response_type=ResponseType.DANMAKU_REPLY,
                priority=ResponsePriority.DANMAKU_REPLY + 10,  # 比普通弹幕高
                user_id=event.user_id,
                user_name=event.user_name,
                mergeable=False,
                needs_llm=True,
                llm_context={
                    "type": "danmaku_reply",
                    "user_text": text,
                    "is_special_topic": True,  # 让 _prepare 知道这是特殊话题
                },
            )
            self.queue.enqueue(item)
            self._stats["processed"] += 1
            return

        # ---- 正常弹幕 ----
        await self._emit_feed_event(event)
        tier = self._get_user_tier(event)

        # 进感知层
        self.perception.push_danmaku(
            user_id=event.user_id, text=text,
            user_name=event.user_name, tier=tier,
        )

        # 根据用户等级决定是否生成回复
        # 基础策略：舰长以上几乎必回，普通用户看情况
        should_reply = self._should_reply_danmaku(event, tier)

        if should_reply:
            # 优先级计算：基础 + 用户等级加成
            priority = ResponsePriority.DANMAKU_REPLY
            if event.guard_level > 0:
                priority += 5  # 舰长/提督/总督加成
            if event.fan_badge_level >= 10:
                priority += 2  # 高等级粉丝加成

            item = ResponseItem(
                text="",
                response_type=ResponseType.DANMAKU_REPLY,
                priority=priority,
                user_id=event.user_id,
                user_name=event.user_name,
                mergeable=False,
                needs_llm=True,
                llm_context={
                    "type": "danmaku_reply",
                    "user_text": text,
                },
            )
            self.queue.enqueue(item)
            self._stats["processed"] += 1

        # 粉丝团检查
        if event.is_room_fan_badge and event.fan_badge_level > 0:
            badge_event = self.fan_badge_tracker.check_badge(
                event.user_id, event.fan_badge_level, event.is_room_fan_badge
            )
            if badge_event:
                await self._handle_fan_badge_event(
                    event.user_id, event.user_name,
                    event.fan_badge_level, badge_event
                )

    def _should_reply_danmaku(self, event: LiveEvent, tier: UserTier) -> bool:
        """决定是否回复此弹幕。

        策略：
          - 舰长/提督/总督 → 几乎必回
          - 提到角色名 / 提问 → 必回
          - 粉丝团10级以上 → 大概率回
          - 普通用户 → 看队列繁忙度
        """
        text = event.text

        # 提问 → 必回
        if re.search(r'[?？]|吗$|呢$|什么|怎么|为什么|哪|谁|几|多少|是不是|能不能', text):
            return True

        # @提及 → 必回
        if '@' in text:
            return True

        # 舰长以上 → 必回
        if event.guard_level > 0:
            return True

        # 高等级粉丝 → 大概率回
        if event.fan_badge_level >= 10:
            return True

        # 队列不太繁忙时，普通用户也回
        queue_size = self.queue.size
        if queue_size <= 3:
            return True
        elif queue_size <= 6:
            # 有一定概率回（通过hash模拟确定性随机，同一条弹幕结果一致）
            return hash(event.user_id + text) % 3 == 0
        else:
            # 队列繁忙，普通用户不回
            return False

    # ============================================================
    # 礼物处理
    # ============================================================

    async def _handle_gift(self, event: LiveEvent):
        """处理礼物事件。"""
        # 进感知层
        tier = self._get_user_tier(event)
        self.perception.push_gift(
            user_id=event.user_id,
            user_name=event.user_name,
            gift_name=event.gift_name,
            amount=event.gift_total,
            tier=tier,
        )

        # 粉丝团首次点亮检测（通过礼物点亮的灯牌）
        if event.is_room_fan_badge and event.fan_badge_level > 0:
            badge_event = self.fan_badge_tracker.check_badge(
                event.user_id, event.fan_badge_level, event.is_room_fan_badge
            )
            if badge_event == "first_light":
                await self._handle_fan_badge_event(
                    event.user_id, event.user_name,
                    event.fan_badge_level, badge_event
                )

        # 礼物聚合检查
        gift_result = self.gift_aggregator.check_gift(event)
        if gift_result is None:
            return  # 被冷却或免费礼物

        # 盲盒特殊处理
        if gift_result.get("is_blind_box"):
            profit = gift_result.get("blind_box_profit", 0)
            item = ResponseItem(
                text="",
                response_type=ResponseType.BLIND_BOX,
                priority=ResponsePriority.GIFT_THANKS + (5 if abs(profit) > 50 else 0),
                user_id=event.user_id,
                user_name=event.user_name,
                gift_name=event.gift_name,
                gift_amount=gift_result["total_amount"],
                mergeable=False,
                needs_llm=True,
                llm_context={
                    "type": "gift_thanks",
                    "user_name": event.user_name,
                    "gift_name": event.gift_name,
                    "amount": gift_result["total_amount"],
                    "is_blind_box": True,
                    "blind_box_profit": profit,
                },
            )
            self.queue.enqueue(item)
            self._stats["processed"] += 1
            return

        # 普通/大额礼物 → 进队列
        item = make_gift_thanks(
            user_id=event.user_id,
            user_name=event.user_name,
            gift_name=event.gift_name,
            gift_amount=gift_result["total_amount"],
        )
        self.queue.enqueue(item)
        self._stats["processed"] += 1

    async def _on_combo_done(self, user_id: str, user_name: str,
                             gift_name: str, combo_count: int,
                             total_amount: float):
        """连击结束回调。"""
        if combo_count <= 1:
            return  # 不是真正的连击

        item = ResponseItem(
            text="",
            response_type=ResponseType.GIFT_COMBO,
            priority=ResponsePriority.GIFT_THANKS + min(10, combo_count),
            user_id=user_id,
            user_name=user_name,
            gift_name=gift_name,
            gift_amount=total_amount,
            merge_count=combo_count,
            mergeable=False,
            needs_llm=True,
            llm_context={
                "type": "gift_thanks",
                "user_name": user_name,
                "gift_name": gift_name,
                "amount": total_amount,
                "combo_count": combo_count,
                "is_combo": True,
            },
        )
        self.queue.enqueue(item)
        self._stats["processed"] += 1

    # ============================================================
    # SC 处理
    # ============================================================

    async def _handle_super_chat(self, event: LiveEvent):
        """处理醒目留言。SC必须阅读并认真回复，不受任何过滤/冷却影响。"""
        # 进感知层
        tier = self._get_user_tier(event)
        self.perception.push_super_chat(
            user_id=event.user_id,
            user_name=event.user_name,
            text=event.text,
            amount=event.sc_amount,
            tier=tier,
        )

        # 直接进队列（高优先级，不合并，不冷却）
        item = make_super_chat(
            user_id=event.user_id,
            user_name=event.user_name,
            text=event.text,
            amount=event.sc_amount,
        )
        self.queue.enqueue(item)
        self._stats["processed"] += 1
        print(f"[SC] RMB{event.sc_amount} {event.user_name}: {event.text}")

    # ============================================================
    # 上舰处理
    # ============================================================

    async def _handle_guard_buy(self, event: LiveEvent):
        """处理大航海购买。"""
        guard_level_map = {1: "governor", 2: "admiral", 3: "captain"}
        level_str = guard_level_map.get(event.guard_buy_level, "captain")

        # 进感知层
        self.perception.push_event(
            "subscribe",
            user_id=event.user_id,
            user_name=event.user_name,
        )

        # TODO: 区分首次/续费需要查用户记忆（阶段C）
        # 目前默认首次
        is_first = True

        item = make_guard_buy(
            user_id=event.user_id,
            user_name=event.user_name,
            guard_level=level_str,
            is_first=is_first,
        )
        self.queue.enqueue(item)
        self._stats["processed"] += 1

        level_cn = {"governor": "总督", "admiral": "提督", "captain": "舰长"}[level_str]
        print(f"[上舰] {'首次' if is_first else '续费'} {level_cn}: {event.user_name}")

    # ============================================================
    # 进场处理
    # ============================================================

    async def _handle_enter(self, event: LiveEvent):
        """处理进场事件。"""
        # 去重
        if not self.enter_dedup.should_welcome(event.user_id):
            return

        # 进感知层
        tier = self._get_user_tier(event)
        self.perception.push_event(
            "enter",
            user_id=event.user_id,
            user_name=event.user_name,
            tier=tier,
        )

        if event.category == EventCategory.ENTER_GUARD or event.guard_level > 0:
            # 舰长进场 → 独立欢迎
            guard_level_map = {1: "governor", 2: "admiral", 3: "captain"}
            level_str = guard_level_map.get(event.guard_level, "captain")

            item = make_enter_guard(
                user_id=event.user_id,
                user_name=event.user_name,
                guard_level=level_str,
            )
            self.queue.enqueue(item)
        else:
            # 普通用户 → 可合并的批量欢迎
            item = make_enter_batch(
                user_id=event.user_id,
                user_name=event.user_name,
            )
            self.queue.enqueue(item)

        self._stats["processed"] += 1

        # 粉丝团检查
        if event.is_room_fan_badge and event.fan_badge_level > 0:
            badge_event = self.fan_badge_tracker.check_badge(
                event.user_id, event.fan_badge_level, event.is_room_fan_badge
            )
            if badge_event:
                await self._handle_fan_badge_event(
                    event.user_id, event.user_name,
                    event.fan_badge_level, badge_event
                )

    # ============================================================
    # 系统事件（关注/点赞/分享）
    # ============================================================

    async def _handle_system_event(self, event: LiveEvent):
        """处理关注/点赞/分享事件 → 进缓冲器。"""
        event_type_map = {
            EventCategory.FOLLOW: "follow",
            EventCategory.LIKE: "like",
            EventCategory.SHARE: "share",
        }
        event_type = event_type_map.get(event.category, "follow")
        self.system_buffer.push(event_type, event.user_name)

    async def _on_system_flush(self, event_type: str, names: list[str]):
        """系统事件缓冲刷出回调。"""
        if not names:
            return

        # 去重
        unique_names = list(dict.fromkeys(names))

        if len(unique_names) == 1:
            item = make_system_follow(unique_names[0], event_type)
        else:
            # 批量：只显示前几个名字
            item = ResponseItem(
                text="",
                response_type=ResponseType.SYSTEM_FOLLOW,
                priority=ResponsePriority.SYSTEM_REACT,
                merged_names=unique_names,
                merge_count=len(unique_names),
                mergeable=True,
                needs_llm=True,
                llm_context={
                    "type": event_type,
                    "user_names": unique_names,
                },
        )
        self.queue.enqueue(item)
        self._stats["processed"] += 1

    # ============================================================
    # 系统通知（含违规警告）
    # ============================================================

    async def _handle_notice(self, event: LiveEvent):
        """处理系统通知。"""
        if event.notice_type == "violation":
            # 违规警告 → 最高优先级
            item = make_violation_warn()
            self.queue.enqueue(item)
            self._stats["processed"] += 1
            print(f"[违规警告] {event.text}")
        else:
            # 其他系统通知 → 进感知层但不生成回复
            self.perception.push_system(event.text, priority=0.1)

    # ============================================================
    # 粉丝团事件
    # ============================================================

    async def _handle_fan_badge_event(self, user_id: str, user_name: str,
                                      badge_level: int, badge_event: str):
        """处理粉丝团事件。"""
        if badge_event == "first_light":
            item = ResponseItem(
                text="",
                response_type=ResponseType.FAN_BADGE_FIRST,
                priority=ResponsePriority.FAN_BADGE_FIRST,
                user_id=user_id,
                user_name=user_name,
                mergeable=False,
                needs_llm=True,
                llm_context={
                    "type": "fan_badge_first",
                    "user_name": user_name,
                    "badge_level": badge_level,
                },
            )
            self.queue.enqueue(item)
            print(f"[粉丝团] {user_name} 首次点亮灯牌 Lv.{badge_level}")

        elif badge_event.startswith("milestone_"):
            level = int(badge_event.split("_")[1])
            item = ResponseItem(
                text="",
                response_type=ResponseType.FAN_BADGE_LEVEL,
                priority=ResponsePriority.FAN_BADGE_LEVEL,
                user_id=user_id,
                user_name=user_name,
                mergeable=False,
                needs_llm=True,
                llm_context={
                    "type": "fan_badge_level",
                    "user_name": user_name,
                    "badge_level": level,
                },
            )
            self.queue.enqueue(item)
            print(f"[粉丝团] {user_name} 达到 Lv.{level} 里程碑！")

    # ============================================================
    # 工具方法
    # ============================================================

    def _get_user_tier(self, event: LiveEvent) -> UserTier:
        """根据事件信息确定用户等级。"""
        gl = event.guard_level
        if gl == 1:
            return UserTier.GOVERNOR
        elif gl == 2:
            return UserTier.ADMIRAL
        elif gl == 3:
            return UserTier.CAPTAIN
        elif event.fan_badge_level >= 5:
            return UserTier.REGULAR
        else:
            return UserTier.NORMAL

    def get_stats(self) -> dict:
        """获取管线统计信息。"""
        return {
            **self._stats,
            "enter_dedup_size": len(self.enter_dedup._welcomed),
            "gift_cooldown_size": len(self.gift_aggregator._cooldowns),
        }

    async def _emit_feed_event(self, event: LiveEvent):
        """将直播事件映射成前端 feed_event 并通过回调推送。"""
        if not self.feed_event_callback:
            return

        payload = self._build_feed_event(event)
        if payload:
            await self.feed_event_callback(payload)

    def _build_feed_event(self, event: LiveEvent) -> Optional[dict]:
        """将统一事件转换为前端消息流条目。"""
        category = event.category
        user = event.user_name or "观众"
        variant = self._get_feed_variant(event.guard_level)
        text = ""

        if category == EventCategory.DANMAKU:
            text = event.text.strip()
        elif category == EventCategory.GIFT:
            variant = "gift"
            gift_count = event.gift_count or 1
            text = f"赠送 {event.gift_name or '礼物'} x{gift_count}"
        elif category == EventCategory.SUPER_CHAT:
            variant = "gift"
            amount = int(event.sc_amount) if float(event.sc_amount).is_integer() else round(event.sc_amount, 2)
            text = f"SC ¥{amount}：{event.text.strip()}"
        elif category == EventCategory.GUARD_BUY:
            variant = self._get_feed_variant(event.guard_buy_level)
            months = event.guard_buy_count or 1
            text = f"开通了{self._get_guard_label(event.guard_buy_level)} x{months}月"
        elif category == EventCategory.ENTER:
            variant = "system"
            text = "进入直播间"
        elif category == EventCategory.ENTER_GUARD:
            variant = self._get_feed_variant(event.guard_level)
            text = f"{self._get_guard_label(event.guard_level)}进入直播间"
        elif category == EventCategory.FOLLOW:
            variant = "system"
            text = "关注了直播间"
        elif category == EventCategory.SHARE:
            variant = "system"
            text = "分享了直播间"
        elif category == EventCategory.LIKE:
            variant = "system"
            text = "点赞了直播间"
        elif category == EventCategory.NOTICE:
            variant = "system"
            user = "系统"
            text = event.text.strip()
        else:
            return None

        text = text.strip()
        if not text:
            return None

        return {
            "variant": variant,
            "user": user,
            "text": text,
        }

    def _get_feed_variant(self, guard_level: int) -> str:
        if guard_level == 1:
            return "viceroy"
        if guard_level == 2:
            return "admiral"
        if guard_level == 3:
            return "captain"
        return "normal"

    def _get_guard_label(self, guard_level: int) -> str:
        return {
            1: "总督",
            2: "提督",
            3: "舰长",
        }.get(guard_level, "舰长")

    async def _periodic_cleanup(self):
        """每60秒清理一次过期数据。"""
        while True:
            try:
                await asyncio.sleep(60)
                self.content_filter.cleanup()
                self.gift_aggregator.cleanup()
            except asyncio.CancelledError:
                break
            except Exception as e:
                print(f"[InputPipeline] cleanup error: {e}")
