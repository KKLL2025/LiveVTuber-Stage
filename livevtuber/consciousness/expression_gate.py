"""
consciousness/expression_gate.py — 表达决策器（v3 新版意识流）

v3 改动：
  - 优先消费 ActiveSpeechThread 的线程输出（thread_utterance）
  - ThoughtItem 退回到短表达和半表达通道
  - 新增 THREAD_FULL 表达类型
  - 线程输出不受 SPEECH_COOLDOWN 限制（线程有自己的节奏控制）
  - 保留原有微表情、动作、半表达能力
"""

import time
import random
from dataclasses import dataclass, field
from typing import Optional

from consciousness.inner_world import InnerWorld, ThoughtItem
from consciousness.attention import AttentionFocus, AttentionState, AttentionMode
from consciousness.stream_engine import ConsciousnessOutput


# ============================================================
# 可调参数
# ============================================================

# ThoughtItem 通道（降级后的门槛）
FULL_EXPRESSION_ENGAGEMENT = 0.25
FULL_EXPRESSION_URGENCY = 0.35

HALF_EXPRESSION_URGENCY = 0.15

SPEECH_COOLDOWN_SEC = 5.0
HALF_SPEECH_COOLDOWN_SEC = 3.0

LONG_SILENCE_SEC = 20.0
SELF_TALK_BOREDOM = 0.35

HIGH_FOCUS_SCORE_THRESHOLD = 0.6

# ★ v3: 线程输出冷却（比 ThoughtItem 短，因为线程有连续性）
THREAD_SPEECH_COOLDOWN_SEC = 2.0

HALF_EXPRESSION_WORDS = {
    "happy": ["嘿嘿~", "嗯~", "哈", "诶嘿", "嘻嘻"],
    "sad": ["唔...", "嗯...", "哈...", "啊..."],
    "excited": ["哦！", "欸！", "哇", "嘿！", "耶~"],
    "shy": ["唔...", "那个...", "嘛...", "诶嘿嘿..."],
    "surprised": ["欸？", "诶！", "哦？", "啊！"],
    "thinking": ["嗯...", "唔...", "这个嘛...", "让我想想..."],
    "confused": ["嗯？", "诶？", "什么...", "啊？"],
    "neutral": ["嗯", "啊", "唔", "哼~", "嘛~"],
    "love": ["嘿嘿~", "呐呐~", "嗯哼~"],
    "empathy": ["嗯...", "唔...", "是呢..."],
}


# ============================================================
# 数据结构
# ============================================================

class ExpressionType:
    THREAD_FULL = "thread_full"     # ★ v3: 线程完整表达（最高优先级）
    FULL = "full"                   # ThoughtItem 完整表达（降级）
    HALF = "half"
    MICRO = "micro_expression"
    ACTION = "action_only"
    SELF_TALK = "self_talk"
    DELAYED = "delayed"
    SILENT = "silent"


@dataclass
class ExpressionDecision:
    type: str = ExpressionType.SILENT
    text: Optional[str] = None
    emotion_tag: str = "neutral"
    expression_leak: Optional[str] = None
    leak_duration: float = 0.8
    action: Optional[str] = None
    volume: float = 1.0
    focus_score: float = 0.0
    from_thread: bool = False       # ★ v3: 标记来自线程

    def has_output(self) -> bool:
        return self.type != ExpressionType.SILENT


# ============================================================
# ExpressionGate 主类
# ============================================================

class ExpressionGate:
    """表达决策器 v3——线程输出优先，ThoughtItem 退回短表达。"""

    def __init__(self):
        self._last_full_speech_time: float = 0.0
        self._last_half_speech_time: float = 0.0
        self._last_any_output_time: float = 0.0
        self._last_thread_speech_time: float = 0.0
        self._decision_count: int = 0

    def decide(self, output: ConsciousnessOutput,
               inner: InnerWorld,
               attention: AttentionFocus) -> ExpressionDecision:
        self._decision_count += 1
        now = time.time()
        att_state = attention.get_state()

        focus_bonus = 0.0
        if att_state.focus_score > HIGH_FOCUS_SCORE_THRESHOLD:
            focus_bonus = 0.15

        # ---- ★ 判断链（v3: 线程输出优先） ----

        # 0. 线程完整表达（最高优先级）
        if output.from_thread and output.thread_utterance:
            if now - self._last_thread_speech_time >= THREAD_SPEECH_COOLDOWN_SEC:
                self._last_thread_speech_time = now
                self._last_full_speech_time = now
                self._last_any_output_time = now
                return ExpressionDecision(
                    type=ExpressionType.THREAD_FULL,
                    text=output.thread_utterance,
                    emotion_tag=output.thread_emotion or "neutral",
                    action=output.thread_action,
                    volume=1.0,
                    focus_score=att_state.focus_score,
                    from_thread=True,
                )

        # 1. ThoughtItem 完整表达（降级：仍可用，但线程优先）
        thought = inner.peek_thought()
        if thought and self._should_full_express(thought, inner, now, focus_bonus):
            consumed = inner.pop_thought()
            self._last_full_speech_time = now
            self._last_any_output_time = now
            return ExpressionDecision(
                type=ExpressionType.FULL,
                text=consumed.text,
                emotion_tag=consumed.emotion_tag,
                action=output.action_impulse,
                volume=1.0,
                focus_score=att_state.focus_score,
            )

        # 2. 自言自语
        if (att_state.mode == AttentionMode.DRIFTING
            and inner.boredom > SELF_TALK_BOREDOM
            and inner.get_silence_seconds() > LONG_SILENCE_SEC
            and now - self._last_full_speech_time > SPEECH_COOLDOWN_SEC
            and not inner.has_active_thread()):  # ★ 有活跃线程时不自言自语

            if thought:
                consumed = inner.pop_thought()
                text = consumed.text
                emotion = consumed.emotion_tag
            else:
                text = output.inner_monologue if output.inner_monologue != "..." else None
                emotion = inner.emotion.get_dominant_tag()

            if text:
                self._last_full_speech_time = now
                self._last_any_output_time = now
                return ExpressionDecision(
                    type=ExpressionType.SELF_TALK,
                    text=text,
                    emotion_tag=emotion,
                    volume=0.4,
                )

        # 3. 半表达
        if (thought and thought.urgency > HALF_EXPRESSION_URGENCY - focus_bonus
            and now - self._last_half_speech_time > HALF_SPEECH_COOLDOWN_SEC):

            emotion = inner.emotion.get_dominant_tag()
            half_words = HALF_EXPRESSION_WORDS.get(emotion, HALF_EXPRESSION_WORDS["neutral"])
            word = random.choice(half_words)

            self._last_half_speech_time = now
            self._last_any_output_time = now
            return ExpressionDecision(
                type=ExpressionType.HALF,
                text=word,
                emotion_tag=emotion,
                expression_leak=output.expression_leak,
                volume=0.5,
            )

        # 4. 微表情
        if output.expression_leak:
            self._last_any_output_time = now
            return ExpressionDecision(
                type=ExpressionType.MICRO,
                expression_leak=output.expression_leak,
                leak_duration=0.8,
                emotion_tag=inner.emotion.get_dominant_tag(),
            )

        # 5. 动作
        if output.action_impulse:
            self._last_any_output_time = now
            return ExpressionDecision(
                type=ExpressionType.ACTION,
                action=output.action_impulse,
                emotion_tag=inner.emotion.get_dominant_tag(),
            )

        # 6. 沉默
        return ExpressionDecision(type=ExpressionType.SILENT)

    def _should_full_express(self, thought: ThoughtItem,
                             inner: InnerWorld, now: float,
                             focus_bonus: float = 0.0) -> bool:
        if now - self._last_full_speech_time < SPEECH_COOLDOWN_SEC:
            return False
        urgency_threshold = FULL_EXPRESSION_URGENCY - focus_bonus
        engagement_threshold = FULL_EXPRESSION_ENGAGEMENT - focus_bonus
        if thought.urgency < urgency_threshold:
            return False
        if inner.engagement < engagement_threshold:
            return False
        return True

    def get_debug_info(self) -> dict:
        now = time.time()
        return {
            "decision_count": self._decision_count,
            "since_full_speech": round(now - self._last_full_speech_time, 1) if self._last_full_speech_time > 0 else -1,
            "since_half_speech": round(now - self._last_half_speech_time, 1) if self._last_half_speech_time > 0 else -1,
            "since_thread_speech": round(now - self._last_thread_speech_time, 1) if self._last_thread_speech_time > 0 else -1,
            "since_any_output": round(now - self._last_any_output_time, 1) if self._last_any_output_time > 0 else -1,
        }
