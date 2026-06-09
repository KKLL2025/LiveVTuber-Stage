"""
consciousness/stream_engine.py — 意识流主循环（v3 新版意识流系统）

v3 改动（核心重构）：
  - 主循环不再以"单句 wants_to_say"为核心
  - 每 tick 评估线程状态：创建 / 推进 / 暂停 / 收尾 / 放弃
  - 线程推进时按当前 beat 调用 LLM 生成下一句
  - 新增 plan 生成 LLM 调用（一次性生成 2-5 个 beats 的骨架）
  - Arbitration 裁决逻辑内嵌于此（不单独文件）
  - ThoughtItem 退回到瞬时念头/副产物
  
保留：
  - ConsciousnessOutput 结构（扩展，兼容旧表达链路）
  - 微表情/动作冲动/内心独白能力
  - 反重复机制
  - 最近发言历史回调
"""

import asyncio
import json
import re
import time
import random
from dataclasses import dataclass, field
from typing import Optional, Callable, Awaitable

from consciousness.inner_world import (
    InnerWorld, ThoughtItem,
    ActiveSpeechThread, SpeechPlan, Beat,
    ThreadMode, ThreadSource, PlanType, ResumeStrategy,
    ArbitrationResult,
)
from consciousness.attention import AttentionFocus, AttentionMode, AttentionState
from consciousness.perception import PerceptionBuffer, PerceptionSnapshot, PerceptionItem
from consciousness.topic_matcher import topic_matcher


# ============================================================
# 可调参数
# ============================================================

# tick 间隔（秒）
TICK_INTERVAL_IDLE = 8.0
TICK_INTERVAL_ACTIVE = 4.0
TICK_INTERVAL_THREAD_ACTIVE = 1.0   # ★ 有活跃线程时几乎随时可推进（实际节奏由 LLM 延迟 + 冷却控制）
TICK_INTERVAL_PAUSED_THREAD = 1.2   # 暂停线程恢复检查间隔
TICK_INTERVAL_DRIFTING = 6.0

LLM_TIMEOUT_SEC = 15.0
PLAN_LLM_TIMEOUT_SEC = 12.0

# 反重复
RECENT_THOUGHTS_MAX = 8

# 线程创建条件
THREAD_CREATE_BOREDOM_THRESHOLD = 0.35   # 无聊度超过此值才创建空场线程
THREAD_CREATE_SILENCE_SEC = 15.0         # 沉默超过此秒数才创建空场线程
THREAD_CREATE_FOCUS_THRESHOLD = 0.4      # 焦点分超过此值可创建跟随线程

# 线程恢复条件
THREAD_RESUME_PAUSE_MAX_SEC = 60.0       # 暂停超过此时间不再恢复

# Arbitration 阈值
ARBITRATION_PREEMPT_THRESHOLD = 0.7      # 新输入优先级超过此值才考虑打断

# 联想素材（保留，用于空场 plan 的种子提示）
ASSOCIATION_SEEDS = [
    "如果可以去任何地方旅行...", "最近想学点什么新技能", "好想吃...",
    "突然想起一首歌", "如果有超能力的话", "窗外好像在...",
    "今天的心情像...", "好奇大家平时都在做什么", "如果能养一只宠物",
    "最近有没有什么好笑的事", "世界上最...", "如果明天放假",
    "突然好想...", "有没有人和我一样觉得...", "梦到了什么来着",
    "手机里存了好多照片都没整理", "最近的天气让我想到...",
    "小时候最喜欢的...", "如果我是一种动物", "突然想起一个冷知识",
    "今天要不要试试...", "有个问题一直想不通", "好想看星星",
    "如果能和任何人聊天", "最近有什么值得期待的事",
    "听说最近流行...", "好久没有...", "如果世界上只剩下一种颜色",
    "刚才好像听到了什么声音", "指甲好像该剪了",
]


# ============================================================
# ConsciousnessOutput（扩展：支持线程输出）
# ============================================================

@dataclass
class ConsciousnessOutput:
    """意识流引擎一次 tick 的输出。
    
    v3 扩展：
    - thread_utterance: 线程推进产生的完整表达（优先于 wants_to_say）
    - thread_emotion / thread_action: 线程输出附带的情绪和动作
    - from_thread: 标记此输出是否来自线程
    """
    # 原有字段
    inner_monologue: str = ""
    emotion_shift: dict[str, float] = field(default_factory=dict)
    wants_to_say: Optional[str] = None      # ★ 降级：只用于非线程的瞬时想法
    expression_leak: Optional[str] = None
    action_impulse: Optional[str] = None
    say_urgency: float = 0.3

    raw_text: str = ""
    parse_success: bool = False

    # ★ 输出来源标记（用于日志区分系统占位 vs LLM 真实输出）
    # 可选值: llm_thread / llm_idle / system_pause / system_drop / system_finish / system_skip / unknown
    output_source: str = "unknown"

    # ★ v3 新增：线程输出
    thread_utterance: Optional[str] = None   # 线程推进产生的表达
    thread_emotion: str = "neutral"          # 线程输出情绪
    thread_action: Optional[str] = None      # 线程输出动作
    from_thread: bool = False                # 是否来自线程


# ============================================================
# Prompt 模板
# ============================================================

# --- Plan 生成 prompt ---
PLAN_SYSTEM_PROMPT = """你是"{character_name}"的思维组织器。你要帮她规划接下来要说的一段话。

【角色】{character_brief}
性格：{character_trait}

【输出格式】严格返回 JSON，不要有其他任何内容：
{{
  "goal": "这段话的目的（10字以内）",
  "plan_type": "share_story/share_opinion/follow_topic/fill_silence/light_tease/emotional_reflection",
  "beats": [
    {{
      "beat_type": "opener/setup/point/extension/wrap",
      "beat_goal": "这一步要做什么（15字以内）",
      "must_cover": "必须提到的内容（15字以内，可空）",
      "optional_color": "情绪着色（5字以内，可空）"
    }}
  ],
  "resume_strategy": "resume_same_beat/resume_next_beat/resume_wrap"
}}

【规则】
1. beats 数量 2-5 个，不要超过 5 个
2. 第一个 beat 通常是 opener，最后一个通常是 wrap
3. 内容要符合角色性格，自然随意，不要像写作文
4. 如果是 fill_silence，话题要和提供的上下文相关
5. 如果是 follow_topic，要顺着观众/直播间的话题走
6. 计划要简洁轻巧，不要太正式"""

PLAN_USER_TEMPLATE = """【当前状态】
{inner_state}

【直播间话题】{current_topic}

【最近说过的话】
{recent_speech}

【触发原因】{trigger_reason}

{extra_context}

请为角色规划接下来要说的一段话。"""

# --- Beat 推进 prompt ---
BEAT_SYSTEM_PROMPT = """你是"{character_name}"。你正在直播，现在要说下一句话。

【你是谁】
{character_brief}
性格：{character_trait}

【输出格式】严格返回 JSON：
{{
  "text": "你要说的话（40字以内，自然口语）",
  "emotion": "emotion_tag",
  "action": "动作 或 null",
  "inner_thought": "你说这句话时脑子里在想什么（20字以内）",
  "emotion_shift": {{"emotion_name": 增减值}}
}}

【emotion 可选】neutral/happy/sad/excited/shy/angry/surprised/thinking/empathy/love/confused
【action 可选】nod/shake_head/tilt_head/lean_forward/lean_back/sigh/pout/excited_bounce/null

【规则】
1. 说话要自然口语化，像真人主播
2. 不要重复之前说过的话
3. 要符合当前这一步的表达目标
4. 情绪要连贯，不要突然跳变"""

BEAT_USER_TEMPLATE = """【你的内心状态】
{inner_state}

【你正在说的一段话】
主题：{topic}
目的：{goal}
已经说了：{previous_utterances}

【当前这一步】
类型：{beat_type}
目标：{beat_goal}
{must_cover_line}
{color_line}

【最近你说过的话（不要重复）】
{recent_speech}

{extra_context}

现在，说出这一步的话。"""

# --- 意识流内心独白 prompt（非线程 tick 时用，简化版）---
IDLE_CONSCIOUSNESS_SYSTEM_PROMPT = """你是"{character_name}"的内心意识流。你不是在和别人说话，你是在自己脑子里想事情。

【你是谁】
{character_brief}
性格：{character_trait}

【输出格式】严格返回 JSON：
{{
  "inner_monologue": "你脑子里此刻在想什么（第一人称，30字以内）",
  "emotion_shift": {{"emotion_name": 增减值}},
  "expression_leak": "微表情 或 null",
  "action_impulse": "小动作 或 null"
}}

【关键规则】
1. inner_monologue 必须每次不同！
2. emotion_shift 值范围 -0.3 ~ +0.3
3. expression_leak: slight_smile/slight_frown/eye_widen/lip_press/brow_raise/null
4. action_impulse: nod/shake_head/tilt_head/lean_forward/lean_back/sigh/pout/excited_bounce/null"""

IDLE_CONSCIOUSNESS_USER_TEMPLATE = """【内心状态】
{inner_state}

【注意力】
{attention_state}

【周围环境】
{peripheral}

【最近说过的话】
{recent_speech}

【距离上次说话】{silence_seconds}秒

【最近想过的事（不许重复！）】
{recent_thoughts}

现在，你脑子里冒出了什么？"""


# ============================================================
# ConsciousnessEngine 主类（v3 重构）
# ============================================================

class ConsciousnessEngine:
    """意识流引擎 v3——基于线程模型的主动表达组织系统。"""

    def __init__(
        self,
        inner_world: InnerWorld,
        attention: AttentionFocus,
        perception: PerceptionBuffer,
        llm_call: Callable[[str, str], Awaitable[str]],
        character_name: str = "小莓",
        character_brief: str = "活泼可爱的虚拟主播",
        character_trait: str = "元气满满、有点小迷糊",
    ):
        self.inner = inner_world
        self.attention = attention
        self.perception = perception
        self._llm_call = llm_call

        self.character_name = character_name
        self.character_brief = character_brief
        self.character_trait = character_trait

        self._running = False
        self._paused = False
        self._tick_count = 0

        # 反重复
        self._recent_thoughts: list[str] = []

        # 回调
        self.on_output: Optional[Callable[[ConsciousnessOutput], Awaitable[None]]] = None
        self.get_recent_speech: Optional[Callable[[], str]] = None

        # ★ v3: StageMemory 话题锚点回调（由 server 设置）
        self.get_topic_anchor: Optional[Callable[[], str]] = None

        # ★ v3: StageMemory 话题更新回调（由 server 设置）
        self._update_stage_topic: Optional[Callable[[str], None]] = None

    # ============================================================
    # 生命周期
    # ============================================================

    async def run(self):
        self._running = True
        print("[ConsciousnessEngine] 意识流引擎启动 (v3 — 线程模型)")

        while self._running:
            try:
                interval = self._calc_tick_interval()
                # ★ #4: 线程活跃时不加下限保护，让节奏紧凑
                if self.inner.has_active_thread():
                    jitter = random.uniform(0.0, 0.5)
                    await asyncio.sleep(max(0.3, interval + jitter))
                elif self.inner.has_resumable_paused_thread():
                    # ★ 问题2修复：暂停线程恢复检查走快通道
                    jitter = random.uniform(0.0, 0.3)
                    await asyncio.sleep(max(0.5, interval + jitter))
                else:
                    jitter = random.uniform(-1.0, 1.0)
                    await asyncio.sleep(max(2.0, interval + jitter))

                if not self._running:
                    break

                if self._paused:
                    self.inner.tick()
                    continue

                await self._tick()

            except asyncio.CancelledError:
                break
            except Exception as e:
                print(f"[ConsciousnessEngine] tick 出错: {e}")
                import traceback
                traceback.print_exc()
                await asyncio.sleep(3.0)

        print("[ConsciousnessEngine] 意识流引擎停止")

    def stop(self):
        self._running = False

    def pause(self):
        self._paused = True

    def resume(self):
        self._paused = False

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def is_paused(self) -> bool:
        return self._paused

    # ============================================================
    # 核心 tick（v3 重构）
    # ============================================================

    async def _tick(self):
        self._tick_count += 1

        # 1. 感知 + 注意力 + 内心状态更新
        snapshot = self.perception.get_snapshot()
        self.attention.tick(snapshot, self.inner)
        self.inner.tick(has_focus=self.attention.has_focus())

        att_state = self.attention.get_state()
        thread = self.inner.active_thread

        # 2. 如果有活跃线程 → 裁决 + 推进
        if thread and thread.is_active:
            output = await self._tick_with_thread(thread, snapshot, att_state)
        else:
            # 3. 没有线程 → 评估是否创建新线程 / 生成内心独白
            output = await self._tick_without_thread(snapshot, att_state)

        if output is None:
            return

        # 反重复记录
        if output.inner_monologue and output.inner_monologue != "...":
            self._add_recent_thought(output.inner_monologue)

        # 应用情绪变化
        if output.emotion_shift:
            self.inner.apply_emotion_shift(output.emotion_shift)

        # 更新内心独白
        if output.inner_monologue:
            self.inner.current_thought = output.inner_monologue

        # 回调
        if self.on_output:
            try:
                await self.on_output(output)
            except Exception as e:
                print(f"[ConsciousnessEngine] on_output 回调出错: {e}")

        self._log_tick(output)

    # ============================================================
    # 有线程时的 tick 逻辑
    # ============================================================

    async def _tick_with_thread(
        self,
        thread: ActiveSpeechThread,
        snapshot: PerceptionSnapshot,
        att_state: AttentionState,
    ) -> Optional[ConsciousnessOutput]:
        """有活跃线程时：裁决 → 推进或暂停。"""

        # --- Arbitration：新输入 vs 当前线程 ---
        if snapshot.has_high_priority and att_state.focus_item:
            focus_item = att_state.focus_item
            # ★ #2 修复：跳过导致当前 pause 的同一事件，防止反复打断
            event_id = self._make_event_id(focus_item)
            if event_id and event_id == thread.interrupt_event_id:
                # 同一事件，跳过裁决，直接进入恢复/推进
                pass
            else:
                verdict = self._arbitrate(thread, att_state)

                if verdict == ArbitrationResult.PAUSE:
                    # ★ #1 修复：pause 后立即消费焦点事件
                    self.attention.consume_focus()
                    thread.pause_thread(
                        reason=f"被 {focus_item.item_type} 打断",
                        event_id=event_id,
                    )
                    print(f"  [线程] 暂停: {thread.topic_anchor} (原因: {thread.pause_reason})")
                    return ConsciousnessOutput(
                        inner_monologue="被打断了...",
                        from_thread=False,
                        output_source="system_pause",
                    )

                elif verdict == ArbitrationResult.DROP:
                    # ★ #1 修复：drop 后消费焦点事件
                    self.attention.consume_focus()
                    print(f"  [线程] 放弃: {thread.topic_anchor}")
                    self.inner.clear_thread()
                    return ConsciousnessOutput(
                        inner_monologue="算了不说了",
                        from_thread=False,
                        output_source="system_drop",
                    )

                elif verdict == ArbitrationResult.PIVOT:
                    # ★ #1 修复：pivot 后消费焦点事件
                    self.attention.consume_focus()
                    if focus_item.text:
                        thread.topic_anchor = focus_item.text[:20]
                        thread.topic_summary = f"从原话题转到了新方向"
                        print(f"  [线程] 转向: {thread.topic_anchor}")
                    # pivot 后继续推进

        # --- 线程暂停中 → 尝试恢复 ---
        if thread.paused:
            return await self._try_resume_thread(thread)

        # --- 计划推进 ---
        if thread.plan and not thread.plan.is_finished:
            return await self._advance_beat(thread)

        # --- 计划完成 → 清理线程 ---
        if thread.plan and thread.plan.is_finished:
            # ★ #3 修复：线程完成时，把话题写入 StageMemory
            if thread.topic_anchor and self._update_stage_topic:
                self._update_stage_topic(thread.topic_anchor)
            print(f"  [线程] 完成: {thread.topic_anchor} ({thread.turns_spoken}句)")
            self.inner.clear_thread()
            return ConsciousnessOutput(
                inner_monologue="这段说完了",
                from_thread=False,
                output_source="system_finish",
            )

        # --- 有线程但没计划 → 生成计划 ---
        return await self._generate_plan_for_thread(thread)

    # ============================================================
    # 没有线程时的 tick 逻辑
    # ============================================================

    async def _tick_without_thread(
        self,
        snapshot: PerceptionSnapshot,
        att_state: AttentionState,
    ) -> Optional[ConsciousnessOutput]:
        """没有线程时：评估是否创建新线程，否则生成内心独白。"""

        # --- 尝试恢复暂停的线程 ---
        thread = self.inner.active_thread
        if thread and thread.paused and thread.is_active:
            return await self._try_resume_thread(thread)

        # --- 评估是否创建新线程 ---
        should_create, source, seed_topic = self._evaluate_thread_creation(
            snapshot, att_state
        )

        if should_create:
            return await self._create_new_thread(source, seed_topic)

        # --- 不创建线程 → 纯内心独白 ---
        return await self._generate_idle_consciousness()

    # ============================================================
    # 线程创建
    # ============================================================

    def _evaluate_thread_creation(
        self,
        snapshot: PerceptionSnapshot,
        att_state: AttentionState,
    ) -> tuple[bool, str, str]:
        """评估是否应该创建新的主动表达线程。
        
        Returns: (should_create, source, seed_topic)
        """
        # 1. 焦点跟随：有高分焦点且没有正在进行的对话
        if (att_state.focus_item
            and att_state.focus_score > THREAD_CREATE_FOCUS_THRESHOLD
            and att_state.focus_item.item_type in ("danmaku", "question")):
            return (True, ThreadSource.FOCUS_FOLLOW, att_state.focus_item.text or "")

        # 2. 空场补位：够无聊且够安静
        if (self.inner.boredom > THREAD_CREATE_BOREDOM_THRESHOLD
            and self.inner.get_silence_seconds() > THREAD_CREATE_SILENCE_SEC):
            
            # 优先用话题锚点
            topic_anchor = ""
            if self.get_topic_anchor:
                topic_anchor = self.get_topic_anchor() or ""
            
            if topic_anchor:
                return (True, ThreadSource.TOPIC_EXTEND, topic_anchor)
            
            # 走神联想
            return (True, ThreadSource.DRIFT, random.choice(ASSOCIATION_SEEDS))

        # 3. 走神但不够无聊 → 不创建
        return (False, "", "")

    async def _create_new_thread(
        self, source: str, seed_topic: str
    ) -> Optional[ConsciousnessOutput]:
        """创建新线程并生成计划。"""
        thread = ActiveSpeechThread(
            source=source,
            topic_anchor=seed_topic[:30] if seed_topic else "",
            mode=ThreadMode.TOPIC_SEEK,
            drive=0.6 if source == ThreadSource.IDLE_FILL else 0.7,
            interrupt_threshold=0.5,
            dropability=0.6 if source in (ThreadSource.IDLE_FILL, ThreadSource.DRIFT) else 0.4,
        )

        self.inner.set_thread(thread)

        # ★ #1 修复：focus_follow 创建线程后，立即消费焦点事件
        if source == ThreadSource.FOCUS_FOLLOW:
            self.attention.consume_focus()

        print(f"  [线程] 创建: source={source}, topic={seed_topic[:20]}")

        # 立即生成计划
        return await self._generate_plan_for_thread(thread)

    # ============================================================
    # Plan 生成
    # ============================================================

    async def _generate_plan_for_thread(
        self, thread: ActiveSpeechThread
    ) -> Optional[ConsciousnessOutput]:
        """为线程生成 SpeechPlan。"""
        
        # 确定触发原因
        trigger_reasons = {
            ThreadSource.FOCUS_FOLLOW: f"有人说了：{thread.topic_anchor}",
            ThreadSource.IDLE_FILL: "直播间安静了一会儿，想找个话题聊",
            ThreadSource.CHARACTER_TRIGGER: "想起了自己的一段经历",
            ThreadSource.TOPIC_EXTEND: f"直播间在聊：{thread.topic_anchor}，想接着聊",
            ThreadSource.DRIFT: f"走神想到了：{thread.topic_anchor}",
        }
        trigger = trigger_reasons.get(thread.source, "想说点什么")

        recent_speech = self._get_recent_speech_text()
        topic_anchor = ""
        if self.get_topic_anchor:
            topic_anchor = self.get_topic_anchor() or ""

        system_prompt = PLAN_SYSTEM_PROMPT.format(
            character_name=self.character_name,
            character_brief=self.character_brief,
            character_trait=self.character_trait,
        )

        extra = ""
        if thread.source in (ThreadSource.IDLE_FILL, ThreadSource.DRIFT):
            seed = random.choice(ASSOCIATION_SEEDS)
            extra = f"【联想提示】可以从这个方向想：{seed}"

        user_message = PLAN_USER_TEMPLATE.format(
            inner_state=self.inner.get_context_for_llm(),
            current_topic=topic_anchor or thread.topic_anchor or "没有特定话题",
            recent_speech=recent_speech,
            trigger_reason=trigger,
            extra_context=extra,
        )

        try:
            raw = await asyncio.wait_for(
                self._llm_call(system_prompt, user_message),
                timeout=PLAN_LLM_TIMEOUT_SEC,
            )
            plan = self._parse_plan(raw)
            if plan and plan.beats:
                thread.plan = plan
                thread.mode = ThreadMode.STORYTELLING if plan.plan_type == PlanType.SHARE_STORY else ThreadMode.TOPIC_EXPAND
                thread.topic_summary = plan.goal
                print(f"  [计划] 生成: {plan.goal} ({len(plan.beats)} beats, type={plan.plan_type})")

                # 立即推进第一个 beat
                return await self._advance_beat(thread)
            else:
                print(f"  [计划] 生成失败（解析为空），放弃线程")
                self.inner.clear_thread()
                return ConsciousnessOutput(inner_monologue="想说什么来着...", from_thread=False, output_source="system_skip")

        except asyncio.TimeoutError:
            print(f"  [计划] LLM 超时")
            self.inner.clear_thread()
            return None
        except Exception as e:
            print(f"  [计划] 生成出错: {e}")
            self.inner.clear_thread()
            return None

    def _parse_plan(self, raw: str) -> Optional[SpeechPlan]:
        """解析 LLM 返回的 plan JSON。"""
        try:
            cleaned = raw.strip()
            cleaned = re.sub(r'^```json\s*', '', cleaned)
            cleaned = re.sub(r'\s*```$', '', cleaned)
            data = json.loads(cleaned)

            beats = []
            for b in data.get("beats", []):
                beats.append(Beat(
                    beat_type=str(b.get("beat_type", "point")),
                    beat_goal=str(b.get("beat_goal", "")),
                    must_cover=str(b.get("must_cover", "")),
                    optional_color=str(b.get("optional_color", "")),
                ))

            if not beats:
                return None

            # 限制 beat 数量
            beats = beats[:5]

            plan = SpeechPlan(
                goal=str(data.get("goal", "")),
                plan_type=str(data.get("plan_type", PlanType.FILL_SILENCE)),
                beats=beats,
                resume_strategy=str(data.get("resume_strategy", ResumeStrategy.RESUME_NEXT_BEAT)),
            )
            return plan

        except (json.JSONDecodeError, KeyError, TypeError) as e:
            print(f"  [计划] JSON 解析失败: {e}")
            return None

    # ============================================================
    # Beat 推进
    # ============================================================

    async def _advance_beat(self, thread: ActiveSpeechThread) -> Optional[ConsciousnessOutput]:
        """推进当前 beat：调用 LLM 生成这一句。"""
        if not thread.plan or thread.plan.is_finished:
            return None

        beat = thread.plan.current_beat
        if not beat:
            return None

        recent_speech = self._get_recent_speech_text()
        prev_utterances = " → ".join(f"「{u}」" for u in thread.last_utterances[-3:]) if thread.last_utterances else "（还没说）"

        must_cover_line = f"必须提到：{beat.must_cover}" if beat.must_cover else ""
        color_line = f"情绪着色：{beat.optional_color}" if beat.optional_color else ""

        system_prompt = BEAT_SYSTEM_PROMPT.format(
            character_name=self.character_name,
            character_brief=self.character_brief,
            character_trait=self.character_trait,
        )

        extra = ""
        if thread.source == ThreadSource.FOCUS_FOLLOW:
            extra = f"【背景】这段话是顺着观众说的「{thread.topic_anchor}」展开的"

        user_message = BEAT_USER_TEMPLATE.format(
            inner_state=self.inner.get_context_for_llm(),
            topic=thread.topic_anchor,
            goal=thread.plan.goal,
            previous_utterances=prev_utterances,
            beat_type=beat.beat_type,
            beat_goal=beat.beat_goal,
            must_cover_line=must_cover_line,
            color_line=color_line,
            recent_speech=recent_speech,
            extra_context=extra,
        )

        try:
            raw = await asyncio.wait_for(
                self._llm_call(system_prompt, user_message),
                timeout=LLM_TIMEOUT_SEC,
            )
            result = self._parse_beat_output(raw)

            if result:
                text, emotion, action, inner_thought, emotion_shift = result

                # 更新 beat 状态
                beat.generated_text = text
                beat.generated_emotion = emotion
                beat.generated_action = action or ""

                # 推进计划
                thread.plan.advance()
                thread.record_utterance(text)

                # ★ #3 修复：首句成功输出时，更新话题锚点
                if thread.turns_spoken == 1 and thread.topic_anchor and self._update_stage_topic:
                    self._update_stage_topic(thread.topic_anchor)

                # 更新线程模式
                if thread.plan.is_finished:
                    thread.mode = ThreadMode.WRAP_UP

                return ConsciousnessOutput(
                    inner_monologue=inner_thought or f"在说{beat.beat_type}...",
                    emotion_shift=emotion_shift or {},
                    thread_utterance=text,
                    thread_emotion=emotion,
                    thread_action=action,
                    from_thread=True,
                    parse_success=True,
                    raw_text=raw,
                    output_source="llm_thread",
                )
            else:
                print(f"  [Beat] 解析失败，跳过此 beat")
                thread.plan.advance()  # 跳过
                return ConsciousnessOutput(
                    inner_monologue="没想好怎么说...",
                    from_thread=False,
                    output_source="system_skip",
                )

        except asyncio.TimeoutError:
            print(f"  [Beat] LLM 超时")
            return None
        except Exception as e:
            print(f"  [Beat] 推进出错: {e}")
            return None

    def _parse_beat_output(self, raw: str) -> Optional[tuple]:
        """解析 beat LLM 输出。
        
        Returns: (text, emotion, action, inner_thought, emotion_shift) or None
        """
        try:
            cleaned = raw.strip()
            cleaned = re.sub(r'^```json\s*', '', cleaned)
            cleaned = re.sub(r'\s*```$', '', cleaned)
            data = json.loads(cleaned)

            text = str(data.get("text", "")).strip()
            if not text:
                return None

            emotion = str(data.get("emotion", "neutral")).lower().strip()
            action = data.get("action")
            if action and str(action).lower() in ("null", "none", ""):
                action = None
            elif action:
                action = self._normalize_action(str(action))

            inner_thought = str(data.get("inner_thought", ""))
            emotion_shift = self._normalize_emotion_shift(data.get("emotion_shift", {}))

            return (text, emotion, action, inner_thought, emotion_shift)

        except (json.JSONDecodeError, KeyError, TypeError):
            # regex fallback
            try:
                m = re.search(r'"text"\s*:\s*"((?:[^"\\]|\\.)*)"', raw)
                if m:
                    text = m.group(1)
                    m2 = re.search(r'"emotion"\s*:\s*"((?:[^"\\]|\\.)*)"', raw)
                    emotion = m2.group(1) if m2 else "neutral"
                    return (text, emotion, None, "", {})
            except Exception:
                pass
            return None

    # ============================================================
    # Arbitration 裁决
    # ============================================================

    def _arbitrate(
        self,
        thread: ActiveSpeechThread,
        att_state: AttentionState,
    ) -> str:
        """裁决：当前线程 vs 新输入。
        
        Returns: ArbitrationResult (continue/pause/pivot/drop)
        """
        if not att_state.focus_item:
            return ArbitrationResult.CONTINUE

        input_value = att_state.focus_score
        focus_item = att_state.focus_item

        # 线程保留价值
        thread_value = thread.drive * 0.4 + (1.0 - thread.dropability) * 0.3
        if thread.plan:
            # 计划越接近完成越不值得打断
            thread_value += thread.plan.completion_ratio * 0.3

        # SC / 大礼物 / 上舰 → 必须暂停
        if focus_item.item_type in ("super_chat", "super_gift", "subscribe"):
            return ArbitrationResult.PAUSE

        # 点名 → 暂停
        if focus_item.item_type == "mention":
            return ArbitrationResult.PAUSE

        # 普通高优先级 → 比较数值
        if input_value > thread_value + 0.2:
            # 新输入明显更重要
            if thread.dropability > 0.6:
                return ArbitrationResult.DROP
            elif self._is_topic_related(focus_item.text or "", thread.topic_anchor, mode="strict"):
                return ArbitrationResult.PIVOT
            else:
                return ArbitrationResult.PAUSE
        
        # 新输入和当前话题相关 → pivot
        if (input_value > 0.3 
            and self._is_topic_related(focus_item.text or "", thread.topic_anchor, mode="strict")):
            return ArbitrationResult.PIVOT

        return ArbitrationResult.CONTINUE

    def _is_topic_related(self, text: str, topic: str, mode: str = "medium") -> bool:
        """话题相关性判断（统一走 topic_matcher）。"""
        return topic_matcher.is_related(text, topic, mode=mode)

    def _make_event_id(self, item: PerceptionItem) -> str:
        """为感知事件生成唯一标识（用于防止同一事件反复触发裁决）。"""
        # 用 timestamp + user_id + type 组合作为 ID
        parts = [
            str(int(item.timestamp * 1000)),
            item.user_id or "",
            item.item_type,
        ]
        return "|".join(parts)

    # ============================================================
    # 线程恢复
    # ============================================================

    async def _try_resume_thread(
        self, thread: ActiveSpeechThread
    ) -> Optional[ConsciousnessOutput]:
        """尝试恢复暂停的线程。"""
        # 暂停太久 → 放弃
        if thread.stale_seconds > THREAD_RESUME_PAUSE_MAX_SEC:
            print(f"  [线程] 暂停超时，放弃: {thread.topic_anchor}")
            self.inner.clear_thread()
            return ConsciousnessOutput(
                inner_monologue="刚才想说什么来着...算了",
                from_thread=False,
                output_source="system_drop",
            )

        # 不允许恢复 → 放弃
        if not thread.resume_after_interrupt:
            self.inner.clear_thread()
            return None

        # 恢复线程
        thread.resume_thread()

        if thread.plan:
            strategy = thread.plan.resume_strategy

            if strategy == ResumeStrategy.RESUME_SAME_BEAT:
                thread.mode = ThreadMode.STORYTELLING
                print(f"  [线程] 恢复(same_beat): {thread.topic_anchor}")
                return await self._advance_beat(thread)

            elif strategy == ResumeStrategy.RESUME_NEXT_BEAT:
                # 跳过当前 beat，推进到下一个
                if thread.plan.current_beat and not thread.plan.current_beat.completed:
                    thread.plan.advance()
                thread.mode = ThreadMode.STORYTELLING
                print(f"  [线程] 恢复(next_beat): {thread.topic_anchor}")
                if not thread.plan.is_finished:
                    return await self._advance_beat(thread)
                else:
                    self.inner.clear_thread()
                    return ConsciousnessOutput(
                        inner_monologue="反正重点说完了",
                        from_thread=False,
                        output_source="system_finish",
                    )

            elif strategy == ResumeStrategy.RESUME_WRAP:
                thread.plan.skip_to_wrap()
                thread.mode = ThreadMode.WRAP_UP
                print(f"  [线程] 恢复(wrap): {thread.topic_anchor}")
                if not thread.plan.is_finished:
                    return await self._advance_beat(thread)
                else:
                    self.inner.clear_thread()
                    return None

        # 没有计划 → 放弃
        self.inner.clear_thread()
        return None

    # ============================================================
    # 空闲内心独白（无线程时）
    # ============================================================

    async def _generate_idle_consciousness(self) -> Optional[ConsciousnessOutput]:
        """无线程时的纯内心独白（简化版，不产生 wants_to_say）。"""
        silence = int(self.inner.get_silence_seconds())
        recent_speech = self._get_recent_speech_text()

        recent_str = "\n".join(f"- {t}" for t in self._recent_thoughts[-6:]) if self._recent_thoughts else "（第一次，还没想过什么）"

        system_prompt = IDLE_CONSCIOUSNESS_SYSTEM_PROMPT.format(
            character_name=self.character_name,
            character_brief=self.character_brief,
            character_trait=self.character_trait,
        )

        user_message = IDLE_CONSCIOUSNESS_USER_TEMPLATE.format(
            inner_state=self.inner.get_context_for_llm(),
            attention_state=self.attention.get_context_for_llm(),
            peripheral=self.attention.peripheral_summary or "安静",
            recent_speech=recent_speech,
            silence_seconds=silence,
            recent_thoughts=recent_str,
        )

        try:
            raw = await asyncio.wait_for(
                self._llm_call(system_prompt, user_message),
                timeout=LLM_TIMEOUT_SEC,
            )
            return self._parse_idle_output(raw)
        except asyncio.TimeoutError:
            return None
        except Exception as e:
            print(f"[ConsciousnessEngine] idle LLM 出错: {e}")
            return None

    def _parse_idle_output(self, raw: str) -> ConsciousnessOutput:
        """解析空闲内心独白输出。"""
        output = ConsciousnessOutput(raw_text=raw, from_thread=False, output_source="llm_idle")

        try:
            cleaned = raw.strip()
            cleaned = re.sub(r'^```json\s*', '', cleaned)
            cleaned = re.sub(r'\s*```$', '', cleaned)
            data = json.loads(cleaned)

            output.inner_monologue = str(data.get("inner_monologue", "..."))
            output.emotion_shift = self._normalize_emotion_shift(data.get("emotion_shift", {}))
            output.expression_leak = self._normalize_expression_leak(data.get("expression_leak"))
            output.action_impulse = self._normalize_action(data.get("action_impulse"))
            output.parse_success = True

        except (json.JSONDecodeError, KeyError, TypeError):
            # regex fallback
            try:
                m = re.search(r'"inner_monologue"\s*:\s*"((?:[^"\\]|\\.)*)"', raw)
                if m:
                    output.inner_monologue = m.group(1)
                    output.parse_success = True
                m = re.search(r'"expression_leak"\s*:\s*"((?:[^"\\]|\\.)*)"', raw)
                if m:
                    output.expression_leak = self._normalize_expression_leak(m.group(1))
                m = re.search(r'"emotion_shift"\s*:\s*\{([^}]*)\}', raw)
                if m:
                    pairs = re.findall(r'"(\w+)"\s*:\s*(-?[\d.]+)', m.group(1))
                    output.emotion_shift = {k: max(-0.3, min(0.3, float(v))) for k, v in pairs}
            except Exception:
                pass

        if not output.inner_monologue:
            output.inner_monologue = "..."

        return output

    # ============================================================
    # 工具方法
    # ============================================================

    def _get_recent_speech_text(self) -> str:
        if self.get_recent_speech:
            text = self.get_recent_speech()
            if text:
                return text
        return "（还没说过话）"

    def _add_recent_thought(self, thought: str):
        self._recent_thoughts.append(thought)
        if len(self._recent_thoughts) > RECENT_THOUGHTS_MAX:
            self._recent_thoughts.pop(0)

    def _calc_tick_interval(self) -> float:
        # 有活跃线程时更快
        if self.inner.has_active_thread():
            return TICK_INTERVAL_THREAD_ACTIVE
        # ★ 问题2修复：有可恢复的暂停线程时，保持快检查
        if self.inner.has_resumable_paused_thread():
            return TICK_INTERVAL_PAUSED_THREAD
        if self.attention.has_focus():
            return TICK_INTERVAL_ACTIVE
        if self.attention.mode == AttentionMode.DRIFTING:
            return TICK_INTERVAL_DRIFTING
        return TICK_INTERVAL_IDLE

    def _normalize_emotion_shift(self, shift) -> dict[str, float]:
        if not isinstance(shift, dict):
            return {}
        valid = {"neutral", "happy", "sad", "excited", "shy", "angry",
                 "surprised", "thinking", "empathy", "love", "confused"}
        result = {}
        for k, v in shift.items():
            k = str(k).lower().strip()
            if k in valid:
                try:
                    result[k] = max(-0.3, min(0.3, float(v)))
                except (ValueError, TypeError):
                    pass
        return result

    def _normalize_expression_leak(self, leak) -> Optional[str]:
        if not leak or str(leak).lower() in ("null", "none", ""):
            return None
        valid = {"slight_smile", "slight_frown", "eye_widen", "lip_press", "brow_raise"}
        leak = str(leak).lower().strip()
        return leak if leak in valid else None

    def _normalize_action(self, impulse) -> Optional[str]:
        if not impulse or str(impulse).lower() in ("null", "none", ""):
            return None
        valid = {"nod", "shake_head", "tilt_head", "lean_forward",
                 "lean_back", "sigh", "pout", "excited_bounce"}
        impulse = str(impulse).lower().strip()
        return impulse if impulse in valid else None

    def _log_tick(self, output: ConsciousnessOutput):
        emotion_str = self.inner.emotion.get_dominant_tag()
        parts = [f"[意识流 #{self._tick_count}]"]

        if output.from_thread and output.thread_utterance:
            thread = self.inner.active_thread
            beat_info = ""
            if thread and thread.plan:
                beat_info = f" beat={thread.plan.current_beat_index}/{len(thread.plan.beats)}"
            parts.append(f"  ★ 线程输出{beat_info}: {output.thread_utterance}")
            parts.append(f"  情绪: {output.thread_emotion} | 动作: {output.thread_action}")
        else:
            parts.append(f"  {output.inner_monologue}")

        if output.emotion_shift:
            shift_str = " ".join(f"{k}:{v:+.2f}" for k, v in output.emotion_shift.items())
            parts.append(f"  情绪变化: {shift_str} → 主导: {emotion_str}")

        if output.expression_leak:
            parts.append(f"  微表情: {output.expression_leak}")
        if output.action_impulse:
            parts.append(f"  动作冲动: {output.action_impulse}")
        # ★ 只有真正来自 LLM 的输出解析失败才报告，系统占位输出不报
        if not output.parse_success and output.output_source in ("llm_thread", "llm_idle"):
            parts.append(f"  JSON解析失败")

        print("\n".join(parts))
