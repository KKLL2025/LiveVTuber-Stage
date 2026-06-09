"""
consciousness/inner_world.py — 内心世界状态模块（v3 新版意识流）

v3 改动（新版意识流系统）：
  - 新增 ActiveSpeechThread：主动表达线程
  - 新增 SpeechPlan + Beat：轻量表达计划骨架
  - ThoughtItem 保留但降级为短表达/瞬时念头通道
  - 线程模型成为主动表达的核心组织单位

设计原则：
  - InnerWorld 只负责"状态"，不做决策
  - 同一时刻只允许一个 ActiveSpeechThread
  - SpeechPlan 通常 2-5 个 beats
  - 系统管结构，LLM 管语言
"""

import time
import uuid
from dataclasses import dataclass, field
from typing import Optional


# ============================================================
# 可调参数
# ============================================================

# 情绪衰减：每秒衰减量
EMOTION_DECAY_PER_SEC = 0.02

# 情绪惯性
EMOTION_MOMENTUM = 0.3

# 情绪清理阈值
EMOTION_CLEANUP_THRESHOLD = 0.05

# 无聊度
BOREDOM_RISE_PER_SEC = 0.015
BOREDOM_DROP_PER_SEC = 0.05

# 投入度衰减
ENGAGEMENT_DECAY_PER_SEC = 0.008

# 话题兴趣度衰减
TOPIC_INTEREST_DECAY_PER_SEC = 0.01

# neutral 回归
NEUTRAL_BASELINE = 0.4

# 想法队列最大长度
THOUGHT_QUEUE_MAX = 5

# 线程 drive 衰减（每秒）
THREAD_DRIVE_DECAY_PER_SEC = 0.005

# 线程无进展超时（秒）- 超过此时间没有推进 beat 则线程自动降低 drive
THREAD_STALE_SEC = 45.0
THREAD_STALE_DRIVE_PENALTY = 0.03


# ============================================================
# 数据结构：情绪
# ============================================================

@dataclass
class EmotionState:
    """多维连续情绪状态。"""
    dimensions: dict[str, float] = field(default_factory=lambda: {"neutral": 0.4})

    def get_dominant(self) -> tuple[str, float]:
        if not self.dimensions:
            return ("neutral", 0.4)
        tag = max(self.dimensions, key=self.dimensions.get)
        return (tag, self.dimensions[tag])

    def get_dominant_tag(self) -> str:
        tag, strength = self.get_dominant()
        if strength < 0.2:
            return "neutral"
        return tag

    def get_blend(self, top_n: int = 3) -> dict[str, float]:
        sorted_dims = sorted(
            self.dimensions.items(), key=lambda x: x[1], reverse=True
        )
        return {k: round(v, 3) for k, v in sorted_dims[:top_n] if v > EMOTION_CLEANUP_THRESHOLD}

    def to_text(self) -> str:
        blend = self.get_blend()
        if not blend:
            return "情绪平静(neutral)"
        parts = [f"{tag}({val:.1f})" for tag, val in blend.items()]
        if len(parts) == 1:
            return f"当前情绪：{parts[0]}"
        return f"主要感到 {parts[0]}，同时有些 {'、'.join(parts[1:])}"


# ============================================================
# 数据结构：ThoughtItem（降级为短表达/瞬时念头）
# ============================================================

@dataclass
class ThoughtItem:
    """想法队列中的一个条目。
    
    v3 角色变更：不再是主动表达的主通道。
    现在只负责：
      - 半表达（语气词、短反应）
      - 瞬时念头（微表情触发源）
      - 意识流内心独白的副产物
    完整的主动表达现在走 ActiveSpeechThread。
    """
    text: str
    emotion_tag: str = "neutral"
    urgency: float = 0.5
    created_at: float = field(default_factory=time.time)
    source: str = "consciousness"  # "consciousness" / "response" / "delayed"


# ============================================================
# 数据结构：Beat（表达计划的最小步骤）
# ============================================================

@dataclass
class Beat:
    """SpeechPlan 中的一个表达步骤。
    
    系统只定义步骤骨架，LLM 负责填充具体语言。
    
    beat_type: opener / setup / point / extension / wrap
    beat_goal: 这一步要达到的表达目的（自然语言描述）
    must_cover: 这一步必须覆盖的核心内容
    optional_color: 可选的情绪/风格着色
    """
    beat_type: str = "point"        # opener / setup / point / extension / wrap
    beat_goal: str = ""             # "把话题开出来"
    must_cover: str = ""            # "想起昨天那件事"
    optional_color: str = ""        # "带一点好笑和无语"

    # 运行时状态（由引擎更新，不由 LLM 生成）
    completed: bool = False
    generated_text: str = ""        # LLM 为此 beat 生成的实际文本
    generated_emotion: str = ""     # LLM 为此 beat 生成的情绪标签
    generated_action: str = ""      # LLM 为此 beat 生成的动作标签


# ============================================================
# 数据结构：SpeechPlan（轻量表达计划）
# ============================================================

class PlanType:
    """表达计划类型。"""
    SHARE_STORY = "share_story"             # 小故事、小经历
    SHARE_OPINION = "share_opinion"         # 表达观点
    FOLLOW_TOPIC = "follow_topic"           # 顺着话题展开
    FILL_SILENCE = "fill_silence"           # 空场时找话题
    LIGHT_TEASE = "light_tease"             # 轻吐槽、轻调侃
    EMOTIONAL_REFLECTION = "emotional_reflection"  # 对氛围/心情的感想


class ResumeStrategy:
    """恢复策略。"""
    RESUME_SAME_BEAT = "resume_same_beat"   # 回到原 beat 重新说
    RESUME_NEXT_BEAT = "resume_next_beat"   # 跳到下一个 beat
    RESUME_WRAP = "resume_wrap"             # 直接收尾


@dataclass
class SpeechPlan:
    """一段主动表达的轻量句序骨架。
    
    不是剧本，不是全文，只是一个 2-5 步的表达顺序。
    系统控制顺序，LLM 控制每一步怎么说。
    """
    goal: str = ""                          # 这段话的表达目的
    plan_type: str = PlanType.FILL_SILENCE  # 计划类型
    beats: list[Beat] = field(default_factory=list)
    current_beat_index: int = 0             # 当前进行到哪一步
    flexibility: float = 0.5                # 被打断后改变原顺序的容易度 0~1
    resume_strategy: str = ResumeStrategy.RESUME_NEXT_BEAT

    @property
    def completion_ratio(self) -> float:
        """计划完成度 0~1。"""
        if not self.beats:
            return 1.0
        completed = sum(1 for b in self.beats if b.completed)
        return completed / len(self.beats)

    @property
    def current_beat(self) -> Optional[Beat]:
        """获取当前 beat。"""
        if 0 <= self.current_beat_index < len(self.beats):
            return self.beats[self.current_beat_index]
        return None

    @property
    def is_finished(self) -> bool:
        """计划是否已全部完成。"""
        return self.current_beat_index >= len(self.beats)

    @property
    def remaining_beats(self) -> int:
        """剩余未完成的 beat 数。"""
        return max(0, len(self.beats) - self.current_beat_index)

    def advance(self):
        """推进到下一个 beat。"""
        if self.current_beat_index < len(self.beats):
            self.beats[self.current_beat_index].completed = True
            self.current_beat_index += 1

    def skip_to_wrap(self):
        """跳到最后一个 wrap beat（用于 resume_wrap 策略）。"""
        for i, beat in enumerate(self.beats):
            if beat.beat_type == "wrap" and not beat.completed:
                self.current_beat_index = i
                return
        # 没有 wrap beat，直接标记完成
        self.current_beat_index = len(self.beats)


# ============================================================
# 数据结构：ActiveSpeechThread（主动表达线程）
# ============================================================

class ThreadMode:
    """线程模式。"""
    TOPIC_SEEK = "topic_seek"       # 还在找合适的开口点
    TOPIC_EXPAND = "topic_expand"   # 围绕话题展开
    STORYTELLING = "storytelling"   # 讲述/分享态
    WRAP_UP = "wrap_up"             # 准备收住
    PAUSED = "paused"               # 因外部事件暂停


class ThreadSource:
    """线程来源。"""
    FOCUS_FOLLOW = "focus_follow"           # 焦点跟随（观众话题）
    IDLE_FILL = "idle_fill"                 # 空场补位
    CHARACTER_TRIGGER = "character_trigger"  # 角色经历触发
    TOPIC_EXTEND = "topic_extend"           # 直播间话题延展
    DRIFT = "drift"                         # 走神联想


@dataclass
class ActiveSpeechThread:
    """主动表达线程。
    
    同一时刻只允许一个。
    表示角色当前正在进行（或暂停中的）一段主动表达。
    """
    thread_id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    mode: str = ThreadMode.TOPIC_SEEK
    source: str = ThreadSource.IDLE_FILL

    # 话题
    topic_anchor: str = ""          # 核心话题锚点
    topic_summary: str = ""         # 粗粒度摘要

    # 驱动力与可打断性
    drive: float = 0.6              # 继续推进的强度 0~1
    interrupt_threshold: float = 0.5  # 新输入达到什么级别才打断
    dropability: float = 0.5        # 被扰动后多容易被放弃 0~1
    resume_after_interrupt: bool = True  # 打断后是否允许恢复

    # 进度
    turns_spoken: int = 0           # 已输出句数
    paused: bool = False
    pause_reason: str = ""

    # ★ 打断追踪（防止同一事件反复打断）
    interrupt_event_id: str = ""    # 当前导致 pause 的事件标识
    _pre_pause_mode: str = ""       # pause 前的 mode（用于恢复）

    # 时间
    created_at: float = field(default_factory=time.time)
    last_progress_at: float = field(default_factory=time.time)

    # 最近输出（短距离连续性）
    last_utterances: list[str] = field(default_factory=list)  # 最近几句

    # 绑定的表达计划
    plan: Optional[SpeechPlan] = None

    # ---- 运行时方法 ----

    @property
    def age(self) -> float:
        """线程存活时间（秒）。"""
        return time.time() - self.created_at

    @property
    def stale_seconds(self) -> float:
        """距上次推进的时间（秒）。"""
        return time.time() - self.last_progress_at

    @property
    def is_active(self) -> bool:
        """线程是否仍然活跃（有 drive 且未完成）。"""
        if self.drive <= 0.05:
            return False
        if self.plan and self.plan.is_finished:
            return False
        return True

    def record_utterance(self, text: str):
        """记录一句输出。"""
        self.last_utterances.append(text)
        if len(self.last_utterances) > 5:
            self.last_utterances.pop(0)
        self.turns_spoken += 1
        self.last_progress_at = time.time()

    def pause_thread(self, reason: str = "", event_id: str = ""):
        """暂停线程。
        
        Args:
            reason: 暂停原因描述
            event_id: 导致暂停的事件标识（用于防止同一事件反复打断）
        """
        if not self.paused:
            self._pre_pause_mode = self.mode
        self.paused = True
        self.pause_reason = reason
        self.interrupt_event_id = event_id
        self.mode = ThreadMode.PAUSED

    def resume_thread(self):
        """恢复线程。"""
        self.paused = False
        self.pause_reason = ""
        self.interrupt_event_id = ""  # 清除打断标记
        # 恢复到 pause 前的 mode，如果有的话
        if self._pre_pause_mode:
            self.mode = self._pre_pause_mode
            self._pre_pause_mode = ""

    def get_context_for_llm(self) -> str:
        """生成供 LLM 使用的线程上下文描述。"""
        parts = []
        if self.topic_anchor:
            parts.append(f"正在聊的话题：{self.topic_anchor}")
        if self.topic_summary:
            parts.append(f"大致在说：{self.topic_summary}")
        if self.last_utterances:
            recent = self.last_utterances[-3:]
            parts.append("刚刚说了：" + " → ".join(f"「{u}」" for u in recent))
        if self.plan and self.plan.current_beat:
            beat = self.plan.current_beat
            parts.append(f"接下来要：{beat.beat_goal}")
            if beat.must_cover:
                parts.append(f"要提到：{beat.must_cover}")
        if self.paused:
            parts.append(f"（被打断了，原因：{self.pause_reason}）")
        return "\n".join(parts) if parts else "没有正在进行的表达"


# ============================================================
# 裁决结果
# ============================================================

class ArbitrationResult:
    """裁决结果常量。"""
    CONTINUE = "continue"   # 当前线程继续
    PAUSE = "pause"         # 暂停当前线程，处理新输入
    PIVOT = "pivot"         # 线程不丢弃但方向被带偏
    DROP = "drop"           # 直接放弃当前线程


# ============================================================
# InnerWorld 主类
# ============================================================

class InnerWorld:
    """角色的内部世界状态。
    
    v3：新增 ActiveSpeechThread 作为主动表达的核心组织单位。
    """

    def __init__(self):
        # ---- 情绪 ----
        self.emotion = EmotionState()

        # ---- 想法（降级：只做短表达通道） ----
        self.current_thought: str = "..."
        self.thought_queue: list[ThoughtItem] = []

        # ---- 话题 ----
        self.current_topic: Optional[str] = None
        self.topic_interest: float = 0.0

        # ---- 社交/能量 ----
        self.boredom: float = 0.0
        self.engagement: float = 0.3

        # ---- 时间追踪 ----
        self.last_input_time: float = time.time()
        self.last_speech_time: float = 0.0
        self._last_tick_time: float = time.time()

        # ---- ★ v3：主动表达线程 ----
        self.active_thread: Optional[ActiveSpeechThread] = None

    # ============================================================
    # 核心 tick
    # ============================================================

    def tick(self, dt: float = 0.0, has_focus: bool = False):
        now = time.time()
        if dt <= 0:
            dt = now - self._last_tick_time
        self._last_tick_time = now
        dt = min(dt, 5.0)

        self._decay_emotions(dt)
        self._update_boredom(dt, has_focus)
        self._decay_engagement(dt)
        self._decay_topic_interest(dt)
        self._cleanup_thought_queue()

        # ★ v3：线程 drive 衰减 + 超时惩罚
        self._decay_thread(dt)

    # ============================================================
    # ★ v3：线程管理
    # ============================================================

    def set_thread(self, thread: ActiveSpeechThread):
        """设置新的主动表达线程（替换旧的）。"""
        self.active_thread = thread

    def clear_thread(self):
        """清除当前线程。"""
        self.active_thread = None

    def has_active_thread(self) -> bool:
        """是否有活跃的表达线程。"""
        return (self.active_thread is not None 
                and self.active_thread.is_active
                and not self.active_thread.paused)

    def has_any_thread(self) -> bool:
        """是否有任何线程（包括暂停的）。"""
        return self.active_thread is not None and self.active_thread.is_active

    def has_resumable_paused_thread(self) -> bool:
        """是否有可恢复的暂停线程。"""
        return (self.active_thread is not None
                and self.active_thread.paused
                and self.active_thread.is_active)

    def get_thread_context_for_llm(self) -> str:
        """获取线程上下文描述。"""
        if self.active_thread:
            return self.active_thread.get_context_for_llm()
        return "没有正在进行的表达"

    def _decay_thread(self, dt: float):
        """线程 drive 自然衰减 + 超时惩罚。"""
        thread = self.active_thread
        if thread is None:
            return

        # drive 自然衰减
        thread.drive = max(0.0, thread.drive - THREAD_DRIVE_DECAY_PER_SEC * dt)

        # 长时间无进展惩罚
        if thread.stale_seconds > THREAD_STALE_SEC and not thread.paused:
            thread.drive = max(0.0, thread.drive - THREAD_STALE_DRIVE_PENALTY * dt)

        # drive 归零 → 清除线程
        if thread.drive <= 0.05:
            self.active_thread = None

    # ============================================================
    # 情绪操作（与 v2 完全相同）
    # ============================================================

    def apply_emotion_shift(self, shift: dict[str, float]):
        for tag, delta in shift.items():
            current = self.emotion.dimensions.get(tag, 0.0)
            if delta > 0:
                effective_delta = delta * (1.0 - EMOTION_MOMENTUM * current)
                effective_delta = max(effective_delta, delta * 0.2)
            else:
                effective_delta = delta
            new_val = max(0.0, min(1.0, current + effective_delta))
            if new_val < EMOTION_CLEANUP_THRESHOLD:
                self.emotion.dimensions.pop(tag, None)
            else:
                self.emotion.dimensions[tag] = new_val
        if not self.emotion.dimensions:
            self.emotion.dimensions["neutral"] = NEUTRAL_BASELINE

    def set_emotion_direct(self, tag: str, value: float):
        if value < EMOTION_CLEANUP_THRESHOLD:
            self.emotion.dimensions.pop(tag, None)
        else:
            self.emotion.dimensions[tag] = max(0.0, min(1.0, value))

    def inject_emotion_from_tag(self, emotion_tag: str, intensity: float = 0.6):
        suppress = {}
        for existing_tag in list(self.emotion.dimensions.keys()):
            if existing_tag != emotion_tag:
                suppress[existing_tag] = -0.15 * intensity
        suppress[emotion_tag] = intensity * 0.5
        self.apply_emotion_shift(suppress)

    # ============================================================
    # 想法队列（与 v2 相同，降级为短表达通道）
    # ============================================================

    def push_thought(self, text: str, emotion_tag: str = "neutral",
                     urgency: float = 0.5, source: str = "consciousness"):
        if len(self.thought_queue) >= THOUGHT_QUEUE_MAX:
            self.thought_queue.sort(key=lambda t: t.urgency, reverse=True)
            self.thought_queue.pop()
        self.thought_queue.append(ThoughtItem(
            text=text, emotion_tag=emotion_tag,
            urgency=urgency, source=source,
        ))

    def pop_thought(self) -> Optional[ThoughtItem]:
        if not self.thought_queue:
            return None
        self.thought_queue.sort(key=lambda t: t.urgency, reverse=True)
        return self.thought_queue.pop(0)

    def peek_thought(self) -> Optional[ThoughtItem]:
        if not self.thought_queue:
            return None
        self.thought_queue.sort(key=lambda t: t.urgency, reverse=True)
        return self.thought_queue[0]

    def has_pending_thoughts(self) -> bool:
        return len(self.thought_queue) > 0

    # ============================================================
    # 话题操作
    # ============================================================

    def set_topic(self, topic: str, interest: float = 0.6):
        self.current_topic = topic
        self.topic_interest = max(0.0, min(1.0, interest))

    def clear_topic(self):
        self.current_topic = None
        self.topic_interest = 0.0

    # ============================================================
    # 外部输入通知
    # ============================================================

    def on_external_input(self, is_direct: bool = True):
        self.last_input_time = time.time()
        if is_direct:
            self.boredom = max(0.0, self.boredom - 0.3)
            self.engagement = min(1.0, self.engagement + 0.2)
        else:
            self.boredom = max(0.0, self.boredom - 0.05)

    def on_speech_complete(self):
        self.last_speech_time = time.time()

    # ============================================================
    # 状态查询
    # ============================================================

    def get_idle_seconds(self) -> float:
        return time.time() - self.last_input_time

    def get_silence_seconds(self) -> float:
        if self.last_speech_time <= 0:
            return self.get_idle_seconds()
        return time.time() - self.last_speech_time

    def get_state_summary(self) -> dict:
        thread_info = None
        if self.active_thread:
            t = self.active_thread
            thread_info = {
                "thread_id": t.thread_id,
                "mode": t.mode,
                "source": t.source,
                "topic": t.topic_anchor,
                "drive": round(t.drive, 3),
                "turns_spoken": t.turns_spoken,
                "paused": t.paused,
                "plan_completion": round(t.plan.completion_ratio, 2) if t.plan else None,
                "current_beat": t.plan.current_beat.beat_type if t.plan and t.plan.current_beat else None,
            }
        return {
            "emotions": self.emotion.get_blend(),
            "dominant_emotion": self.emotion.get_dominant_tag(),
            "current_thought": self.current_thought,
            "pending_thoughts": len(self.thought_queue),
            "current_topic": self.current_topic,
            "topic_interest": round(self.topic_interest, 3),
            "boredom": round(self.boredom, 3),
            "engagement": round(self.engagement, 3),
            "idle_seconds": round(self.get_idle_seconds(), 1),
            "silence_seconds": round(self.get_silence_seconds(), 1),
            "active_thread": thread_info,
        }

    def get_context_for_llm(self) -> str:
        parts = []
        parts.append(self.emotion.to_text())
        if self.current_thought and self.current_thought != "...":
            parts.append(f"刚才在想：{self.current_thought}")
        if self.current_topic:
            interest_desc = "很感兴趣" if self.topic_interest > 0.6 else \
                           "有些兴趣" if self.topic_interest > 0.3 else "兴趣不大"
            parts.append(f"当前话题：{self.current_topic}（{interest_desc}）")
        if self.boredom > 0.6:
            parts.append("感觉有点无聊，想找点事做")
        elif self.boredom > 0.3:
            parts.append("有点走神")
        if self.engagement > 0.7:
            parts.append("互动状态很投入")
        elif self.engagement < 0.3:
            parts.append("互动状态有些敷衍")
        idle = self.get_idle_seconds()
        if idle > 60:
            minutes = int(idle / 60)
            parts.append(f"已经 {minutes} 分钟没人说话了")
        elif idle > 20:
            parts.append(f"已经安静了 {int(idle)} 秒")
        return "\n".join(parts)

    # ============================================================
    # 内部衰减逻辑
    # ============================================================

    def _decay_emotions(self, dt: float):
        decay = EMOTION_DECAY_PER_SEC * dt
        to_remove = []
        for tag in list(self.emotion.dimensions.keys()):
            self.emotion.dimensions[tag] -= decay
            if self.emotion.dimensions[tag] < EMOTION_CLEANUP_THRESHOLD:
                to_remove.append(tag)
        for tag in to_remove:
            del self.emotion.dimensions[tag]
        if not self.emotion.dimensions:
            self.emotion.dimensions["neutral"] = NEUTRAL_BASELINE

    def _update_boredom(self, dt: float, has_focus: bool):
        if has_focus:
            self.boredom = max(0.0, self.boredom - BOREDOM_DROP_PER_SEC * dt)
        else:
            self.boredom = min(1.0, self.boredom + BOREDOM_RISE_PER_SEC * dt)

    def _decay_engagement(self, dt: float):
        self.engagement = max(0.0, self.engagement - ENGAGEMENT_DECAY_PER_SEC * dt)

    def _decay_topic_interest(self, dt: float):
        if self.current_topic:
            self.topic_interest -= TOPIC_INTEREST_DECAY_PER_SEC * dt
            if self.topic_interest <= 0:
                self.clear_topic()

    def _cleanup_thought_queue(self):
        now = time.time()
        self.thought_queue = [
            t for t in self.thought_queue
            if now - t.created_at < 60.0
        ]
