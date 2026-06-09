"""
memory/stage_memory.py — 直播阶段记忆（StageMemory）

记忆系统三层之一，负责"本场/当天"和"最近几场直播"的运行时上下文。

内部固定两块：
  1. global_stage_summary — 本场直播的全局状态（话题、氛围、关键事件、摘要）
  2. user_scratch — 所有活跃用户的临时记忆池（当天有效，次日过期）

核心设计原则：
  - 所有用户（不管付费/免费）先写 user_scratch
  - 直播过程中不做重 LLM 操作，只做轻量内存读写
  - 付费用户下播后再从 scratch 固化到长期 UserMemory
  - JSON 是真相源，MD 只做展示/导出

使用方式：
    stage = StageMemory(data_dir="data/stage_memory")
    stage.start_session()

    # 用户发言
    stage.record_user_message(user_id="123", user_name="星之守护者",
                              text="你好啊", is_paid=True)

    # 角色回复某用户
    stage.record_reply(user_id="123", reply_text="你好~欢迎回来",
                       emotion="happy")

    # 获取 prompt 上下文
    ctx = stage.get_prompt_context(user_id="123")

    # 下播
    summary = stage.end_session()
"""

import json
import os
import time
from dataclasses import dataclass, field, asdict
from datetime import datetime, date
from typing import Optional


# ============================================================
# 可调参数
# ============================================================

# user_scratch 最大消息条数（超出后丢弃最旧的）
SCRATCH_MAX_MESSAGES = 30

# user_scratch 最大回复记录条数
SCRATCH_MAX_REPLIES = 15

# global_stage_summary 关键事件最大条数
SUMMARY_MAX_EVENTS = 30

# global_stage_summary 话题历史最大条数
SUMMARY_MAX_TOPICS = 10

# 角色最近发言历史最大条数（从 server.py 的 _recent_speech 迁移过来）
SPEECH_HISTORY_MAX = 20

# 最近几场直播摘要保留数
RECENT_STREAMS_KEEP = 3


# ============================================================
# 数据结构：global_stage_summary
# ============================================================

@dataclass
class GlobalStageSummary:
    """本场直播的全局状态。

    JSON 文件路径: data/stage_memory/current/global_stage_summary.json
    """
    # 场次信息
    session_id: str = ""                    # 场次ID（日期+序号）
    start_time: str = ""                    # 开播时间 ISO格式
    stream_date: str = ""                   # 直播日期 YYYY-MM-DD

    # 当前状态（实时更新）
    current_topic: str = ""                 # 当前主要话题
    current_mood: str = "平静"              # 当前直播氛围
    active_user_count: int = 0              # 最近5分钟活跃用户数
    viewer_count: int = 0                   # 当前观众人数
    total_messages: int = 0                 # 本场总弹幕数
    total_gifts_rmb: float = 0.0            # 本场总礼物金额（元）

    # 话题历史
    topic_history: list[str] = field(default_factory=list)
    # ["聊猫的话题 (19:30)", "讨论最近的动漫 (20:00)", ...]

    # 关键事件日志（时间+事件描述）
    key_events: list[str] = field(default_factory=list)
    # ["19:25 舰长星之守护者进场", "19:40 收到SC ¥50", ...]

    # 角色最近发言（从 server.py 的 _recent_speech 迁移到这里）
    speech_history: list[dict] = field(default_factory=list)
    # [{"text": "你好~", "target_user": "xxx", "type": "dialogue", "emotion": "happy", "time": 1234}, ...]

    # 当天摘要（下播时或定时生成）
    day_summary: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> 'GlobalStageSummary':
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


# ============================================================
# 数据结构：user_scratch
# ============================================================

@dataclass
class UserScratch:
    """单个用户的当天临时记忆。

    JSON 文件路径: data/stage_memory/current/users/{user_id}.json

    所有用户（付费/免费）先写这里。
    普通用户：当天有效，次日过期。
    付费用户：下播后从这里提取长期记忆固化到 UserMemory。
    """
    user_id: str = ""
    user_name: str = ""

    # 用户身份
    is_paid: bool = False                   # 是否付费用户（舰长/提督/总督）
    guard_level: str = ""                   # "captain"/"admiral"/"governor"/""
    fan_badge_level: int = 0                # 粉丝勋章等级

    # 统计
    day_seen_count: int = 0                 # 当天出现次数（进场次数）
    day_message_count: int = 0              # 当天发言数
    day_gift_total: float = 0.0             # 当天礼物总额
    first_seen_today: str = ""              # 今天第一次出现的时间
    last_seen_at: str = ""                  # 最后活跃时间

    # 最近消息（用户发的弹幕）
    recent_messages: list[dict] = field(default_factory=list)
    # [{"text": "你好", "time": "19:30:15", "type": "danmaku"}, ...]

    # 角色对此用户的回复历史
    reply_history: list[dict] = field(default_factory=list)
    # [{"text": "你好~", "emotion": "happy", "time": "19:30:20"}, ...]

    # 临时事实（当天从对话中提取的信息，未确认真伪）
    temp_facts: list[str] = field(default_factory=list)
    # ["说自己家里养了一只猫", "提到最近在准备考试"]

    # 事件标记
    event_marks: list[str] = field(default_factory=list)
    # ["首次进场", "送了10个小心心", "上舰了"]

    # 固化标记
    need_consolidation: bool = False        # 下播后是否需要固化到长期层

    # 过期控制
    scratch_date: str = ""                  # 创建日期 YYYY-MM-DD（次日自动过期）

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> 'UserScratch':
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})

    @property
    def is_expired(self) -> bool:
        """是否已过期（次日自动过期）。"""
        if not self.scratch_date:
            return True
        return self.scratch_date != date.today().isoformat()


# ============================================================
# 数据结构：直播场次摘要（下播后保存）
# ============================================================

@dataclass
class StreamSessionSummary:
    """一场直播的摘要（下播后生成并保存）。

    JSON 文件路径: data/stage_memory/recent_streams/{session_id}.json
    """
    session_id: str = ""
    stream_date: str = ""
    start_time: str = ""
    end_time: str = ""
    duration_minutes: float = 0.0

    # 统计
    total_messages: int = 0
    peak_viewers: int = 0
    total_gifts_rmb: float = 0.0
    unique_users: int = 0

    # 内容摘要
    topics: list[str] = field(default_factory=list)
    key_events: list[str] = field(default_factory=list)
    mood_summary: str = ""                  # "整体氛围轻松愉快，中间有一波恶意弹幕"
    day_summary: str = ""                   # LLM生成的文字摘要

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> 'StreamSessionSummary':
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


# ============================================================
# StageMemory 主类
# ============================================================

class StageMemory:
    """直播阶段记忆。

    管理本场直播的全局状态和所有活跃用户的临时记忆。
    替代原来的 WorkingMemory，专为直播多用户场景设计。
    """

    def __init__(self, data_dir: str = "data/stage_memory"):
        self.data_dir = data_dir
        self.current_dir = os.path.join(data_dir, "current")
        self.users_dir = os.path.join(self.current_dir, "users")
        self.recent_dir = os.path.join(data_dir, "recent_streams")

        # 确保目录存在
        os.makedirs(self.users_dir, exist_ok=True)
        os.makedirs(self.recent_dir, exist_ok=True)

        # 运行时状态
        self.summary = GlobalStageSummary()
        self._user_scratches: dict[str, UserScratch] = {}  # 内存缓存

        # 活跃用户追踪（最近5分钟）
        self._user_activity: dict[str, float] = {}  # {user_id: last_active_time}

        # 最近几场直播摘要（启动时加载）
        self._recent_summaries: list[StreamSessionSummary] = []

        # ★ v3: 话题锚点时间戳
        self._topic_anchor_time: float = 0.0

    # ============================================================
    # 生命周期
    # ============================================================

    def start_session(self, session_id: str = ""):
        """开播：初始化本场直播状态。"""
        if not session_id:
            now = datetime.now()
            session_id = now.strftime("%Y-%m-%d_session_%H%M")

        self.summary = GlobalStageSummary(
            session_id=session_id,
            start_time=datetime.now().isoformat(),
            stream_date=date.today().isoformat(),
        )

        # 清理过期的 user_scratch（次日过期）
        self._cleanup_expired_scratches()

        # 加载最近几场摘要
        self._load_recent_summaries()

        print(f"[StageMemory] 场次 {session_id} 开始")

    def end_session(self) -> dict:
        """下播：生成场次摘要、保存数据、返回摘要供固化器使用。

        Returns:
            场次摘要 dict，包含：
            - summary: StreamSessionSummary
            - active_paid_users: 需要固化的付费用户ID列表
            - user_scratches: 所有活跃用户的 scratch（供固化器使用）
        """
        now = datetime.now()
        start = datetime.fromisoformat(self.summary.start_time) if self.summary.start_time else now
        duration = (now - start).total_seconds() / 60

        # 统计唯一用户数
        unique_users = len(self._user_scratches)

        # 生成场次摘要
        session_summary = StreamSessionSummary(
            session_id=self.summary.session_id,
            stream_date=self.summary.stream_date,
            start_time=self.summary.start_time,
            end_time=now.isoformat(),
            duration_minutes=round(duration, 1),
            total_messages=self.summary.total_messages,
            peak_viewers=self.summary.viewer_count,  # 简化处理
            total_gifts_rmb=self.summary.total_gifts_rmb,
            unique_users=unique_users,
            topics=list(self.summary.topic_history),
            key_events=list(self.summary.key_events),
            mood_summary=self.summary.current_mood,
            day_summary=self.summary.day_summary,
        )

        # 保存场次摘要
        self._save_session_summary(session_summary)

        # 收集需要固化的付费用户
        paid_users = [
            uid for uid, scratch in self._user_scratches.items()
            if scratch.is_paid and scratch.day_message_count > 0
        ]

        # 保存所有 scratch 到磁盘
        self._save_all_scratches()
        self._save_global_summary()

        print(f"[StageMemory] 场次 {self.summary.session_id} 结束 | "
              f"{duration:.0f}分钟 | {unique_users}用户 | "
              f"{self.summary.total_messages}条弹幕 | "
              f"¥{self.summary.total_gifts_rmb:.0f}礼物")

        return {
            "summary": session_summary,
            "active_paid_users": paid_users,
            "user_scratches": {uid: s.to_dict() for uid, s in self._user_scratches.items()},
        }

    # ============================================================
    # 写入：用户消息
    # ============================================================

    def record_user_message(
        self,
        user_id: str,
        user_name: str,
        text: str,
        msg_type: str = "danmaku",
        is_paid: bool = False,
        guard_level: str = "",
        fan_badge_level: int = 0,
    ):
        """记录用户发言。

        这是最核心的写入方法。每条弹幕都调这个。
        """
        scratch = self._get_or_create_scratch(
            user_id, user_name, is_paid, guard_level, fan_badge_level
        )

        now_str = datetime.now().strftime("%H:%M:%S")

        # 追加消息
        scratch.recent_messages.append({
            "text": text,
            "time": now_str,
            "type": msg_type,
        })
        # 限制条数
        if len(scratch.recent_messages) > SCRATCH_MAX_MESSAGES:
            scratch.recent_messages = scratch.recent_messages[-SCRATCH_MAX_MESSAGES:]

        scratch.day_message_count += 1
        scratch.last_seen_at = now_str

        # 更新全局统计
        self.summary.total_messages += 1

        # 更新活跃用户追踪
        self._user_activity[user_id] = time.time()

    def record_user_event(
        self,
        user_id: str,
        user_name: str,
        event: str,
        is_paid: bool = False,
        guard_level: str = "",
        fan_badge_level: int = 0,
        gift_amount: float = 0.0,
    ):
        """记录用户事件（礼物/进场/上舰/SC等）。"""
        scratch = self._get_or_create_scratch(
            user_id, user_name, is_paid, guard_level, fan_badge_level
        )

        now_str = datetime.now().strftime("%H:%M:%S")
        scratch.event_marks.append(f"{now_str} {event}")
        scratch.last_seen_at = now_str

        if gift_amount > 0:
            scratch.day_gift_total += gift_amount
            self.summary.total_gifts_rmb += gift_amount

        # 付费用户标记需要固化
        if is_paid:
            scratch.need_consolidation = True

        self._user_activity[user_id] = time.time()

    def record_reply(
        self,
        user_id: str,
        reply_text: str,
        emotion: str = "neutral",
    ):
        """记录角色对某用户的回复。"""
        scratch = self._user_scratches.get(user_id)
        if not scratch:
            return

        now_str = datetime.now().strftime("%H:%M:%S")
        scratch.reply_history.append({
            "text": reply_text,
            "emotion": emotion,
            "time": now_str,
        })
        if len(scratch.reply_history) > SCRATCH_MAX_REPLIES:
            scratch.reply_history = scratch.reply_history[-SCRATCH_MAX_REPLIES:]

    # ============================================================
    # 写入：角色发言历史（替代 server.py 的 _recent_speech）
    # ============================================================

    def record_speech(
        self,
        text: str,
        target_user: str = "",
        speech_type: str = "dialogue",
        emotion: str = "neutral",
    ):
        """记录角色说的每一句话（不管对谁说的）。

        替代 server.py 的 _recent_speech 列表。

        Args:
            text: 角色说的话
            target_user: 对谁说的（用户名，自言自语则为空）
            speech_type: "dialogue" / "self_talk" / "thanks" / "welcome"
            emotion: 情绪标签
        """
        self.summary.speech_history.append({
            "text": text,
            "target_user": target_user,
            "type": speech_type,
            "emotion": emotion,
            "time": time.time(),
        })
        if len(self.summary.speech_history) > SPEECH_HISTORY_MAX:
            self.summary.speech_history = self.summary.speech_history[-SPEECH_HISTORY_MAX:]

    # ============================================================
    # 写入：全局状态更新
    # ============================================================

    def update_topic(self, topic: str):
        """更新当前话题。"""
        self.summary.current_topic = topic
        now_str = datetime.now().strftime("%H:%M")
        entry = f"{topic} ({now_str})"
        self.summary.topic_history.append(entry)
        if len(self.summary.topic_history) > SUMMARY_MAX_TOPICS:
            self.summary.topic_history = self.summary.topic_history[-SUMMARY_MAX_TOPICS:]
        # ★ v3: 更新话题锚点时间戳
        self._topic_anchor_time = time.time()

    def update_mood(self, mood: str):
        """更新直播氛围。"""
        self.summary.current_mood = mood

    def add_key_event(self, event: str):
        """添加关键事件。"""
        now_str = datetime.now().strftime("%H:%M")
        self.summary.key_events.append(f"{now_str} {event}")
        if len(self.summary.key_events) > SUMMARY_MAX_EVENTS:
            self.summary.key_events = self.summary.key_events[-SUMMARY_MAX_EVENTS:]

    def update_viewer_count(self, count: int):
        """更新观众人数。"""
        self.summary.viewer_count = count
        if count > self.summary.viewer_count:
            self.summary.viewer_count = count  # 记录峰值

    # ============================================================
    # ★ v3: 话题锚点接口（供意识流线程系统使用）
    # ============================================================

    def get_topic_anchor(self) -> str:
        """获取当前话题锚点。

        ★ v3 升级：current_topic 从简单记录字段升级为运行时公共话题锚点。
        
        职责：
        - 让主动表达顺着场子走
        - 让线程恢复时判断是否还值得回去
        - 让空场新话题和刚才的话题保持弱连续性
        """
        return self.summary.current_topic or ""

    def get_topic_anchor_age(self) -> float:
        """获取话题锚点的存活时间（秒）。"""
        if not hasattr(self, '_topic_anchor_time') or self._topic_anchor_time <= 0:
            return 999.0
        return time.time() - self._topic_anchor_time

    def get_recent_topics(self, n: int = 3) -> list[str]:
        """获取最近 n 个话题（去除时间标注）。
        
        供意识流系统空场时做话题关联联想。
        """
        topics = []
        for entry in self.summary.topic_history[-n:]:
            # 去掉 " (HH:MM)" 后缀
            topic = entry.rsplit(" (", 1)[0] if " (" in entry else entry
            topics.append(topic)
        return topics

    # ============================================================
    # 读取：为 Prompt 组装提供上下文
    # ============================================================

    def get_prompt_context(self, user_id: str = "") -> dict:
        """获取 prompt 组装所需的全部上下文。

        返回的 dict 直接传给新版 PromptAssembler。

        Args:
            user_id: 当前要回复的用户ID（空=自言自语/意识流）

        Returns:
            {
                "global_context": str,       — 直播间全局状态描述
                "user_context": str,         — 该用户的当天记忆
                "speech_history": str,       — 角色最近说的话
                "recent_streams": str,       — 最近几场直播摘要
                "is_paid_user": bool,        — 是否付费用户
                "user_scratch": UserScratch | None,
            }
        """
        return {
            "global_context": self._format_global_context(),
            "user_context": self._format_user_context(user_id) if user_id else "",
            "speech_history": self._format_speech_history(),
            "recent_streams": self._format_recent_streams(),
            "is_paid_user": self._user_scratches.get(user_id, UserScratch()).is_paid if user_id else False,
            "user_scratch": self._user_scratches.get(user_id),
        }

    def get_speech_history_for_consciousness(self, max_items: int = 5) -> str:
        """获取角色最近发言（供意识流引擎用）。

        ★ v3: 包含对话回复和自言自语（线程输出记录为 self_talk），
        让引擎知道自己刚才说了什么，避免重复。
        """
        items = self.summary.speech_history[-max_items:]
        if not items:
            return "（还没说过话）"

        lines = []
        for s in items:
            stype = s.get("type", "dialogue")
            target = s.get("target_user", "")
            if stype == "dialogue":
                prefix = f"（回复{target}）" if target else "（回复用户）"
            elif stype == "self_talk":
                prefix = "（自言自语）"
            elif stype == "thanks":
                prefix = "（感谢）"
            elif stype == "welcome":
                prefix = "（欢迎）"
            else:
                prefix = ""
            lines.append(f"- {prefix}{s['text']}")
        return "\n".join(lines)

    def get_speech_history_for_assembler(self, max_items: int = 5) -> str:
        """获取角色最近发言（供 assembler 用，全量+标注来源）。

        替代 server.py 的 get_recent_speech_context(for_consciousness=False)。
        """
        items = self.summary.speech_history[-max_items:]
        if not items:
            return "（还没说过话）"

        lines = []
        for s in items:
            if s.get("type") == "dialogue":
                target = s.get("target_user", "")
                prefix = f"（回复{target}）" if target else "（回复用户）"
            else:
                prefix = "（自言自语）"
            lines.append(f"- {prefix}{s['text']}")
        return "\n".join(lines)

    def is_dialogue_active(self, window_sec: float = 30.0) -> bool:
        """检查最近是否有活跃的对话交互。

        替代 server.py 的 _is_dialogue_active()。
        """
        now = time.time()
        for s in reversed(self.summary.speech_history):
            if now - s.get("time", 0) > window_sec:
                break
            if s.get("type") == "dialogue":
                return True
        return False

    # ============================================================
    # 读取：给下播固化器用
    # ============================================================

    def get_paid_user_scratches(self) -> dict[str, UserScratch]:
        """获取所有需要固化的付费用户 scratch。"""
        return {
            uid: s for uid, s in self._user_scratches.items()
            if s.is_paid and s.need_consolidation
        }

    def get_all_scratches(self) -> dict[str, UserScratch]:
        """获取所有 scratch（调试/导出用）。"""
        return dict(self._user_scratches)

    def get_active_user_count(self, window_sec: float = 300.0) -> int:
        """获取最近N秒的活跃用户数。"""
        cutoff = time.time() - window_sec
        return sum(1 for t in self._user_activity.values() if t > cutoff)

    # ============================================================
    # 格式化：内部方法
    # ============================================================

    def _format_global_context(self) -> str:
        """格式化直播间全局状态（注入 prompt）。"""
        active = self.get_active_user_count()
        parts = [
            f"你正在直播，当前有{self.summary.viewer_count}人观看，"
            f"最近5分钟有{active}人在互动。",
        ]
        if self.summary.current_topic:
            parts.append(f"当前话题：{self.summary.current_topic}")
        if self.summary.current_mood:
            parts.append(f"直播间氛围：{self.summary.current_mood}")

        # 最近几个关键事件
        recent_events = self.summary.key_events[-3:]
        if recent_events:
            parts.append("最近发生：" + "；".join(recent_events))

        return "\n".join(parts)

    def _format_user_context(self, user_id: str) -> str:
        """格式化某个用户的当天上下文（注入 prompt）。"""
        scratch = self._user_scratches.get(user_id)
        if not scratch:
            return ""

        parts = []

        # 基础信息
        name = scratch.user_name
        if scratch.guard_level:
            level_cn = {"captain": "舰长", "admiral": "提督", "governor": "总督"}.get(
                scratch.guard_level, "")
            parts.append(f"{name}（{level_cn}）")
        else:
            parts.append(f"{name}")

        if scratch.day_message_count > 1:
            parts.append(f"今天已经聊了{scratch.day_message_count}条弹幕")

        # 这个用户最近说了什么
        recent_msgs = scratch.recent_messages[-5:]
        if recent_msgs:
            msg_lines = [f"  {m['time']} {m['text']}" for m in recent_msgs]
            parts.append("ta最近说的：\n" + "\n".join(msg_lines))

        # 角色之前回复过ta什么
        recent_replies = scratch.reply_history[-3:]
        if recent_replies:
            reply_lines = [f"  {r['time']} {r['text']}" for r in recent_replies]
            parts.append("你之前回复ta：\n" + "\n".join(reply_lines))

        # 当天事件
        if scratch.event_marks:
            parts.append("今天的事件：" + "、".join(scratch.event_marks[-5:]))

        # 临时事实
        if scratch.temp_facts:
            parts.append("你知道的关于ta的信息：" + "、".join(scratch.temp_facts))

        return "\n".join(parts)

    def _format_speech_history(self) -> str:
        """格式化角色最近发言。"""
        return self.get_speech_history_for_assembler(5)

    def _format_recent_streams(self) -> str:
        """格式化最近几场直播摘要。"""
        if not self._recent_summaries:
            return ""
        lines = []
        for s in self._recent_summaries[-RECENT_STREAMS_KEEP:]:
            line = f"- {s.stream_date}: {s.day_summary}" if s.day_summary else \
                   f"- {s.stream_date}: {s.duration_minutes:.0f}分钟, {s.total_messages}条弹幕"
            if s.topics:
                line += f" (聊了{', '.join(s.topics[:3])})"
            lines.append(line)
        return "最近几场直播：\n" + "\n".join(lines) if lines else ""

    # ============================================================
    # user_scratch 管理
    # ============================================================

    def _get_or_create_scratch(
        self,
        user_id: str,
        user_name: str,
        is_paid: bool = False,
        guard_level: str = "",
        fan_badge_level: int = 0,
    ) -> UserScratch:
        """获取或创建用户 scratch。"""
        if user_id in self._user_scratches:
            scratch = self._user_scratches[user_id]
            # 更新可能变化的字段
            if user_name:
                scratch.user_name = user_name
            if is_paid:
                scratch.is_paid = True
            if guard_level:
                scratch.guard_level = guard_level
            if fan_badge_level > scratch.fan_badge_level:
                scratch.fan_badge_level = fan_badge_level
            return scratch

        now_str = datetime.now().strftime("%H:%M:%S")
        scratch = UserScratch(
            user_id=user_id,
            user_name=user_name,
            is_paid=is_paid,
            guard_level=guard_level,
            fan_badge_level=fan_badge_level,
            day_seen_count=1,
            first_seen_today=now_str,
            last_seen_at=now_str,
            scratch_date=date.today().isoformat(),
        )
        self._user_scratches[user_id] = scratch
        return scratch

    def has_scratch(self, user_id: str) -> bool:
        """是否已有此用户的 scratch。"""
        return user_id in self._user_scratches

    # ============================================================
    # 持久化
    # ============================================================

    def _save_global_summary(self):
        """保存全局摘要到磁盘。"""
        path = os.path.join(self.current_dir, "global_stage_summary.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.summary.to_dict(), f, ensure_ascii=False, indent=2)

    def _save_all_scratches(self):
        """保存所有 scratch 到磁盘。"""
        for uid, scratch in self._user_scratches.items():
            path = os.path.join(self.users_dir, f"{uid}.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(scratch.to_dict(), f, ensure_ascii=False, indent=2)

    def _save_session_summary(self, summary: StreamSessionSummary):
        """保存场次摘要。"""
        path = os.path.join(self.recent_dir, f"{summary.session_id}.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(summary.to_dict(), f, ensure_ascii=False, indent=2)

        # 清理旧摘要（只保留最近N场）
        self._cleanup_old_summaries()

    def _load_recent_summaries(self):
        """加载最近几场直播摘要。"""
        self._recent_summaries = []
        if not os.path.exists(self.recent_dir):
            return

        files = sorted([
            f for f in os.listdir(self.recent_dir)
            if f.endswith(".json")
        ])

        for fname in files[-RECENT_STREAMS_KEEP:]:
            path = os.path.join(self.recent_dir, fname)
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                self._recent_summaries.append(StreamSessionSummary.from_dict(data))
            except Exception as e:
                print(f"[StageMemory] 加载摘要失败 {fname}: {e}")

    def _cleanup_expired_scratches(self):
        """清理过期的 scratch 文件（次日过期）。"""
        today = date.today().isoformat()
        if not os.path.exists(self.users_dir):
            return

        removed = 0
        for fname in os.listdir(self.users_dir):
            if not fname.endswith(".json"):
                continue
            path = os.path.join(self.users_dir, fname)
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if data.get("scratch_date", "") != today:
                    os.remove(path)
                    removed += 1
            except Exception:
                pass

        if removed:
            print(f"[StageMemory] 清理了 {removed} 个过期 scratch")

    def _cleanup_old_summaries(self):
        """清理多余的场次摘要文件（只保留最近N场）。"""
        if not os.path.exists(self.recent_dir):
            return

        files = sorted([
            f for f in os.listdir(self.recent_dir)
            if f.endswith(".json")
        ])

        while len(files) > RECENT_STREAMS_KEEP:
            old = files.pop(0)
            path = os.path.join(self.recent_dir, old)
            try:
                os.remove(path)
            except Exception:
                pass

    # ============================================================
    # 定时保存（防崩溃丢数据）
    # ============================================================

    def periodic_save(self):
        """定时保存到磁盘（建议每5分钟调用一次）。

        防止直播中途崩溃导致所有内存数据丢失。
        """
        try:
            self._save_global_summary()
            self._save_all_scratches()
        except Exception as e:
            print(f"[StageMemory] 定时保存失败: {e}")

    # ============================================================
    # 统计与调试
    # ============================================================

    def get_stats(self) -> dict:
        """获取统计信息。"""
        return {
            "session_id": self.summary.session_id,
            "total_messages": self.summary.total_messages,
            "total_gifts_rmb": self.summary.total_gifts_rmb,
            "viewer_count": self.summary.viewer_count,
            "active_users_5min": self.get_active_user_count(),
            "total_scratches": len(self._user_scratches),
            "paid_scratches": sum(1 for s in self._user_scratches.values() if s.is_paid),
            "current_topic": self.summary.current_topic,
            "current_mood": self.summary.current_mood,
            "speech_count": len(self.summary.speech_history),
            "recent_streams_loaded": len(self._recent_summaries),
        }
