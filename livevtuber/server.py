"""
server.py — WebSocket 服务器（Phase 3 + 回应队列）

Phase 3 意识流引擎 + 阶段A 回应队列系统集成。
所有输出（对话回复/意识流/礼物感谢/进场欢迎...）统一经过 ResponseQueue 调度。

核心改动（相对 Phase 3 版本）：
  1. 新增 ResponseQueue，所有输出不再直接 broadcast，而是 enqueue
  2. on_execute 回调：统一的"说一句话"执行流程（TTS+表情+文字）
  3. on_prepare 回调：需要LLM的条目在此生成文本
  4. 前端 audio_ended 消息 → queue.on_speech_done()
  5. 维护 recent_speech_history：角色知道自己说了什么
  6. 微表情/动作冲动不进队列（它们不占嘴巴，直接推送）

运行: conda activate livevtuber && python server.py
前端: cd frontend && npx vite
"""

import asyncio
import json
import math
import sys
import os
import time
import argparse
import websockets


LOCAL_WEB_ORIGINS = (
    "http://127.0.0.1:3000",
    "http://localhost:3000",
    None,  # 允许本机 Python/自动化客户端；浏览器跨站连接始终会携带 Origin。
)
LOCAL_BIND_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
MAX_WS_MESSAGE_SIZE = 64 * 1024

try:
    from dotenv import load_dotenv
    load_dotenv()  # 加载 .env 中的环境变量
except ImportError:
    pass  # python-dotenv 未安装时跳过，依赖手动设置环境变量

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core.models import ArchitectureInput, LLMOutput
from core.character.loader import (
    load_base_personality, load_behavior_params,
    get_phase_behavior, get_all_action_tags, load_md_file
)
from core.trigger_judge import TriggerJudge
from core.assembler import PromptAssembler
from core.llm_session import LLMSessionManager
from memory.stage_memory import StageMemory
from memory.character_memory import CharacterMemory
from memory.user_memory import UserMemoryManager
from memory.stream_consolidator import StreamConsolidator
from core.relationship.phase import RelationshipManager
from action.fsm import BehaviorFSM, BehaviorState
from action.quick_react import quick_react
from action.emotion_mapper import EmotionMapper
from action.expression_trigger import ExpressionTrigger
from action.tts_client import TTSClient
from llm.deepseek import chat as deepseek_chat, parse_character_response

# Phase 3：意识流引擎
from consciousness.inner_world import InnerWorld
from consciousness.perception import PerceptionBuffer, UserTier
from consciousness.attention import AttentionFocus, AttentionMode
from consciousness.stream_engine import ConsciousnessEngine, ConsciousnessOutput
from consciousness.expression_gate import ExpressionGate, ExpressionType, ExpressionDecision
from consciousness.topic_matcher import topic_matcher, init_topic_matcher, TopicMatcherConfig

# ★ 阶段A：回应队列
from response_queue import (
    ResponseQueue, ResponseItem, ResponseType, ResponsePriority,
    make_danmaku_reply, make_gift_thanks, make_super_chat,
    make_guard_buy, make_enter_guard, make_enter_batch,
    make_self_talk, make_consciousness_full, make_violation_warn,
    make_dialogue_reply, make_system_follow,
)

# ★ B站直播间连接
from bilibili_connector import BilibiliConnector
from input_pipeline import InputPipeline, EventCategory, LiveEvent
from mock_live_server import MockEventSource, run_interactive as run_mock_interactive


# ================================================================
# 微表情泄漏 → Live2D 参数映射（不进队列，直接推送）
# ================================================================
MICRO_EXPRESSION_PARAMS = {
    "slight_smile": {"mouth_form": 0.25, "eye_r_smile": 0.2, "eye_l_smile": 0.2},
    "slight_frown": {"brow_r_y": -0.3, "brow_l_y": -0.3, "mouth_form": -0.15},
    "eye_widen": {"eye_r_open": 0.15, "eye_l_open": 0.15, "brow_r_y": 0.3, "brow_l_y": 0.3},
    "lip_press": {"mouth_open": -0.05, "mouth_form": -0.1},
    "brow_raise": {"brow_r_y": 0.4, "brow_l_y": 0.4},
}


class LiveVTuberServer:
    """WebSocket 服务器，Phase 3 意识流 + 阶段A 回应队列。"""

    def __init__(self, host="127.0.0.1", port=8765,
                 mock_mode=False, room_id=0):
        if host not in LOCAL_BIND_HOSTS:
            raise ValueError(
                f"Only loopback WebSocket hosts are supported: {sorted(LOCAL_BIND_HOSTS)}"
            )
        self.host = host
        self.port = port
        self.clients = set()
        self._client_roles = {}
        self._audio_owner = None
        self.mock_mode = mock_mode
        self.room_id = room_id or int(os.environ.get("BILI_ROOM_ID", "0"))

        # ---- Phase 1 复用：角色配置 ----
        print("[初始化] 加载角色配置...")
        self.character_config = load_base_personality()
        self.behavior_params = load_behavior_params()
        self.character_name = self.character_config.get("name", "星辰")
        self.action_tags = get_all_action_tags()

        print("[初始化] 启动核心模块...")
        self.trigger = TriggerJudge()
        self.assembler = PromptAssembler()
        self.session = LLMSessionManager()

        # ---- ★ 话题相关度服务（语义模型 + 规则兜底） ----
        print("[初始化] 加载话题相关度模型...")
        init_topic_matcher()  # 用默认配置从本地路径加载

         # ---- 阶段C：StageMemory（替代旧三层记忆） ----
        print("[初始化] 加载阶段记忆...")
        self.stage_memory = StageMemory(data_dir="data/stage_memory")

        # ---- 阶段C：CharacterMemory（角色自身记忆） ----
        print("[初始化] 加载角色记忆...")
        self.character_memory = CharacterMemory(data_dir="data/character_memory")
        self.character_memory.load()

        # ---- Phase D：UserMemory（付费用户长期记忆） ----
        print("[初始化] 加载用户长期记忆...")
        self.user_memory = UserMemoryManager(data_dir="data/users/paid")
        self.user_memory.load_all_profiles()

        # ---- Phase E：记忆固化器 ----
        self.consolidator = StreamConsolidator(user_memory=self.user_memory)

        # 关系引擎（临时保留，用于读取行为参数；Phase D 会用 closeness 替代）
        print("[初始化] 加载关系引擎...")
        self.relationship_manager = RelationshipManager(
            state_path="data/relationship_state.md",
            behavior_params=self.behavior_params
        )

        # 运行时状态
        self.turn_count = 0
        self.force_reconstruct = False

        # 小脑：情感映射
        self.emotion_mapper = EmotionMapper()

        # 副大脑：行为状态机
        self.fsm = BehaviorFSM()
        self.fsm.on_state_change = self._on_fsm_state_change
        self._cooldown_task = None

        # 副大脑：美术预设触发决策器
        self.expression_trigger = ExpressionTrigger()

        # TTS 语音合成
        self.tts = TTSClient()

        # 动作标签中文→英文映射
        self.action_tag_map = {
            "点头": "nod", "摇头": "shake_head", "歪头": "tilt_head",
            "前倾": "lean_forward", "后仰": "lean_back",
            "叹气": "sigh", "撅嘴": "pout", "嘟嘴": "pout",
            "兴奋": "excited_bounce",
        }

        # ---- Phase 3：意识流引擎 ----
        print("[初始化] 启动意识流引擎...")
        self.inner_world = InnerWorld()
        self.perception = PerceptionBuffer()
        self.perception.set_character_name(self.character_name)
        self.attention = AttentionFocus()
        self.attention.set_perception_buffer(self.perception)
        self.expression_gate = ExpressionGate()

        char_brief = self.character_config.get("personality_summary",
                     self.character_config.get("description", "活泼可爱的虚拟主播"))
        char_trait = self.character_config.get("core_traits", "元气满满、有点小迷糊")
        if isinstance(char_trait, list):
            char_trait = "、".join(char_trait)

        self.consciousness_engine = ConsciousnessEngine(
            inner_world=self.inner_world,
            attention=self.attention,
            perception=self.perception,
            llm_call=self._consciousness_llm_call,
            character_name=self.character_name,
            character_brief=char_brief,
            character_trait=char_trait,
        )
        self.consciousness_engine.on_output = self._on_consciousness_output

        # ★ 意识流引擎可以读取最近发言历史
        self.consciousness_engine.get_recent_speech = lambda: self.stage_memory.get_speech_history_for_consciousness(5)

        # ★ v3: 意识流引擎可以读取话题锚点
        self.consciousness_engine.get_topic_anchor = lambda: self.stage_memory.summary.current_topic or ""

        # ★ v3 #3: 意识流引擎更新话题到 StageMemory
        self.consciousness_engine._update_stage_topic = lambda topic: self.stage_memory.update_topic(topic)

        self._consciousness_task = None

        print(f"[初始化] 意识流引擎就绪 ✓")

        # ---- ★ 阶段A：回应队列 ----
        print("[初始化] 启动回应队列...")
        self.response_queue = ResponseQueue(
            on_execute=self._queue_execute,
            on_prepare=self._queue_prepare,
        )

        # ★ TTS播放安全网计时器
        self._speech_safety_timer = None
        self._active_audio_item_id = None

        print(f"[初始化] 回应队列就绪 ✓")

        # ---- ★ 输入管线 + B站连接器 ----
        print("[初始化] 启动输入管线...")
        self.input_pipeline = InputPipeline(
            response_queue=self.response_queue,
            perception=self.perception,
            room_id=self.room_id,
            feed_event_callback=self._push_feed_event,
        )

        self.bili_connector = None
        if not self.mock_mode and self.room_id:
            sessdata = os.environ.get("BILI_SESSDATA", "")
            self.bili_connector = BilibiliConnector(
                room_id=self.room_id,
                input_pipeline=self.input_pipeline,
                sessdata=sessdata,
            )
            print(f"[初始化] B站连接器就绪 (房间: {self.room_id}) ✓")
        elif self.mock_mode:
            print(f"[初始化] 模拟模式 ✓")
        else:
            print(f"[初始化] 未配置房间号，仅个人模式可用")

        self.mock_source = MockEventSource() if self.mock_mode else None

    def _cancel_speech_safety_timer(self):
        if self._speech_safety_timer:
            self._speech_safety_timer.cancel()
            self._speech_safety_timer = None

    def _arm_speech_safety_timer(self, item_id: str, timeout: float, phase: str):
        """为当前音频设置带队列项校验的安全网。"""
        self._cancel_speech_safety_timer()
        self._speech_safety_timer = asyncio.get_running_loop().call_later(
            timeout,
            self._force_speech_done,
            item_id,
            phase,
        )

    def _force_speech_done(self, item_id: str, phase: str):
        """只释放与计时器绑定的当前音频，避免旧计时器释放新任务。"""
        if item_id != self._active_audio_item_id:
            return
        print(f"[安全网] {phase}超时，强制结束音频: {item_id}")
        self._complete_active_audio(item_id, reason=f"timeout:{phase}")

    def _complete_active_audio(self, item_id: str, reason: str) -> bool:
        """完成当前音频并释放队列说话锁。"""
        if not item_id or item_id != self._active_audio_item_id:
            return False

        self._cancel_speech_safety_timer()
        self._active_audio_item_id = None
        if self.response_queue.is_speaking:
            self.response_queue.on_speech_done()
        self.consciousness_engine.resume()
        print(f"[音频] 已完成 {item_id} ({reason})")
        return True

    def _pick_audio_owner(self):
        """选择已注册的 Stage 客户端作为唯一音频出口。"""
        if self._audio_owner in self.clients:
            return self._audio_owner
        self._audio_owner = next(
            (
                client
                for client in self.clients
                if self._client_roles.get(client) == "stage"
            ),
            None,
        )
        return self._audio_owner

    async def _send_audio_to_owner(self, payload: dict) -> bool:
        owner = self._pick_audio_owner()
        if owner is None:
            return False
        await self._send(owner, payload)
        return owner in self.clients

    async def _push_feed_event(self, payload: dict):
        """将直播事件转发给前端消息流。"""
        await self.broadcast({
            "type": "feed_event",
            "variant": payload.get("variant", "normal"),
            "user": payload.get("user", "观众"),
            "text": payload.get("text", ""),
        })

    def _build_simulated_live_event(self, preset: str, payload: dict):
        """Map studio presets onto the real backend event types."""
        preset = (preset or "").strip().lower()
        text = str(payload.get("text", "")).strip()
        if not preset or not text:
            return None

        def _to_int(value, default):
            try:
                return int(value)
            except (TypeError, ValueError):
                return default

        def _to_float(value, default):
            try:
                return float(value)
            except (TypeError, ValueError):
                return default

        fallback_user = str(payload.get("user", "viewer")).strip() or "viewer"
        simulated_user_id = f"studio_{preset}_{int(time.time() * 1000)}"

        if preset in {"normal", "captain", "admiral", "viceroy"}:
            guard_level = {
                "normal": 0,
                "captain": 3,
                "admiral": 2,
                "viceroy": 1,
            }[preset]
            return LiveEvent(
                category=EventCategory.DANMAKU,
                user_id=simulated_user_id,
                user_name=fallback_user,
                text=text,
                guard_level=guard_level,
                fan_badge_level=12 if guard_level else 0,
                is_room_fan_badge=guard_level > 0,
                raw_cmd="STUDIO_SIMULATE",
            )

        if preset == "gift":
            gift_prefix = "\u8d60\u9001"
            gift_name = str(payload.get("gift_name", "")).strip()
            gift_count = _to_int(payload.get("gift_count"), 0)
            if text.startswith(gift_prefix):
                body = text[len(gift_prefix):].strip()
                parsed_name, sep, parsed_count = body.rpartition(" x")
                if sep:
                    if not gift_name:
                        gift_name = parsed_name.strip()
                    if gift_count <= 0:
                        gift_count = _to_int(parsed_count, 0)
            gift_name = gift_name or "Gift"
            gift_count = gift_count or 50
            gift_price = _to_float(payload.get("gift_price"), 1.0)
            return LiveEvent(
                category=EventCategory.GIFT,
                user_id=simulated_user_id,
                user_name=fallback_user,
                gift_name=gift_name,
                gift_count=gift_count,
                gift_price=gift_price,
                gift_total=_to_float(payload.get("gift_total"), gift_count * gift_price),
                raw_cmd="STUDIO_SIMULATE",
            )

        if preset == "system":
            enter_user = text
            if "进入直播间" in enter_user:
                enter_user = (
                    enter_user
                    .replace("观众", "")
                    .replace("进入直播间", "")
                    .strip(" ：:-")
                )
            enter_user = enter_user or fallback_user
            return LiveEvent(
                category=EventCategory.ENTER,
                user_id=simulated_user_id,
                user_name=enter_user,
                text=text,
                raw_cmd="STUDIO_SIMULATE",
            )

        return None

    async def _handle_simulate_live_event(self, data: dict):
        """Run studio preset events through the same input pipeline as live events."""
        event = self._build_simulated_live_event(
            data.get("preset", ""),
            data.get("payload") or {},
        )
        if not event:
            print(f"[WS] Invalid simulate_live_event payload: {data}")
            return
        await self.input_pipeline.process(event)

    # ================================================================
    # ★ 回应队列回调：on_execute
    # ================================================================

    async def _queue_execute(self, item: ResponseItem):
        """队列执行回调：统一的"说一句话"流程。

        所有输出都经过这里，保证：
        1. 情感参数更新
        2. 动作播放
        3. TTS 合成 + 音频推送
        4. 文字显示
        5. 记录到最近发言历史
        6. 同步内心世界情绪

        注意：此函数返回后，队列处于 speaking 状态。
        必须等前端发回 audio_ended 才调 on_speech_done()。
        如果 TTS 失败（无音频），则直接调 on_speech_done()。
        """
        text = item.text
        emotion = item.emotion_tag
        action = item.action_tag

        # 暂停意识流（说话时不要产生新想法）
        self.consciousness_engine.pause()

        # (1) 情感参数更新
        emotion_params = self.emotion_mapper.get_target_params(emotion)
        emotion_modulation = self.emotion_mapper.get_modulation(emotion)
        emotion_transition = self.emotion_mapper.get_transition_time(emotion)
        emotion_flutter = self.emotion_mapper.get_flutter(emotion)
        await self.broadcast({
            "type": "emotion_update",
            "emotion": emotion,
            "params": emotion_params,
            "modulation": emotion_modulation,
            "transition_time": emotion_transition,
            "flutter": emotion_flutter,
        })

        # (2) 动作
        if action:
            action_en = self.action_tag_map.get(action, action)
            if action_en and action_en not in ("无", "none", ""):
                await self.broadcast({
                    "type": "action_play",
                    "action": action_en,
                })

        # (3) 美术预设表情触发
        expire_result = self.expression_trigger.check_expire()
        if expire_result:
            await self.broadcast({
                "type": "expression_clear",
                "fade_time": expire_result["fade_time"],
            })
        exp_result = self.expression_trigger.check_trigger(emotion, action or "")
        if exp_result:
            await self.broadcast({
                "type": "expression_trigger",
                "expression": exp_result["expression"],
                "fade_time": exp_result["fade_time"],
            })

        # (4) TTS 合成
        audio_b64 = await self.tts.synthesize(
            text=text,
            emotion=emotion,
        )

        if audio_b64:
            # Stage 是唯一音频出口；Studio 只接收字幕、动作和状态。
            self._active_audio_item_id = item.item_id
            audio_dispatched = await self._send_audio_to_owner({
                "type": "audio_play",
                "data": audio_b64,
                "format": "wav",
                "queue_item_id": item.item_id,
            })
            if audio_dispatched:
                # 先等前端完成解码并回报真实时长。
                self._arm_speech_safety_timer(
                    item.item_id,
                    timeout=15.0,
                    phase="audio_started",
                )
            else:
                print("[音频] 未连接 Stage，跳过本次音频播放")
                self._complete_active_audio(item.item_id, reason="no_stage")
        else:
            # TTS 失败，没有音频要播，直接释放锁
            asyncio.get_event_loop().call_later(2.0, self.response_queue.on_speech_done)

        # (5) 文字显示
        speaker = "self_talk" if item.response_type in (
            ResponseType.SELF_TALK, ResponseType.CONSCIOUSNESS_HALF,
        ) else "character"

        await self.broadcast({
            "type": "display_text",
            "text": text,
            "speaker": speaker,
            "response_type": item.response_type,
            "target_user": item.user_name or "",
        })

        # (6) ★ 记录到 StageMemory
        speech_type = "dialogue"
        if item.response_type in (ResponseType.SELF_TALK, ResponseType.CONSCIOUSNESS_HALF,
                                   ResponseType.CONSCIOUSNESS_FULL):
            speech_type = "self_talk"
        elif item.response_type in (ResponseType.GIFT_THANKS, ResponseType.GIFT_BIG_THANKS,
                                     ResponseType.GIFT_COMBO, ResponseType.GUARD_BUY,
                                     ResponseType.FAN_BADGE_FIRST, ResponseType.FAN_BADGE_LEVEL,
                                     ResponseType.BLIND_BOX):
            speech_type = "thanks"
        elif item.response_type in (ResponseType.ENTER_GUARD, ResponseType.ENTER_BATCH):
            speech_type = "welcome"
 
        self.stage_memory.record_speech(
            text=text,
            target_user=item.user_name or "",
            speech_type=speech_type,
            emotion=emotion,
        )
 
        # ★ 如果是对话回复，也记录到该用户的 scratch
        if item.user_id and item.response_type in (
            ResponseType.DIALOGUE_REPLY, ResponseType.DANMAKU_REPLY,
            ResponseType.SUPER_CHAT,
        ):
            self.stage_memory.record_reply(
                user_id=item.user_id,
                reply_text=text,
                emotion=emotion,
            )

        # (7) 同步内心世界情绪 + 标记说话完成
        self.inner_world.inject_emotion_from_tag(emotion, intensity=0.6)
        self.inner_world.on_speech_complete()

        # (8) 调试信息
        await self.broadcast({
            "type": "queue_executed",
            "item_id": item.item_id,
            "response_type": item.response_type,
            "priority": item.priority,
            "age": round(item.age, 1),
            "merge_count": item.merge_count,
            "queue_remaining": self.response_queue.size,
        })

        print(f"  [队列执行] {item.response_type} p={item.priority} "
              f"→ {text[:40]}{'...' if len(text) > 40 else ''}")

    # ================================================================
    # ★ 回应队列回调：on_prepare
    # ================================================================

    async def _queue_prepare(self, item: ResponseItem) -> ResponseItem:
        """队列准备回调：为 needs_llm=True 的条目生成文本。

        根据 llm_context["type"] 分派不同的生成逻辑。
        """
        ctx = item.llm_context or {}
        ctx_type = ctx.get("type", "")

        # 暂停意识流（避免 LLM 并发冲突）
        self.consciousness_engine.pause()

        try:
            if ctx_type == "danmaku_reply":
                await self._prepare_danmaku_reply(item, ctx)

            elif ctx_type == "gift_thanks":
                await self._prepare_gift_thanks(item, ctx)

            elif ctx_type == "super_chat":
                await self._prepare_super_chat(item, ctx)

            elif ctx_type == "guard_buy":
                await self._prepare_guard_buy(item, ctx)

            elif ctx_type == "enter_guard":
                await self._prepare_enter_welcome(item, ctx)

            elif ctx_type == "enter_batch":
                await self._prepare_enter_batch(item, ctx)

            elif ctx_type in ("follow", "like", "share"):
                await self._prepare_system_follow(item, ctx)

            elif ctx_type == "violation_warn":
                await self._prepare_violation_warn(item, ctx)

            else:
                # 兜底：简单 LLM 调用
                await self._prepare_generic(item, ctx)

        except Exception as e:
            print(f"[on_prepare] {ctx_type} 生成失败: {e}")
            import traceback
            traceback.print_exc()
            # 失败时给个兜底文本
            if not item.text:
                item.text = self._get_fallback_text(item)

        finally:
            # 恢复意识流
            self.consciousness_engine.resume()

        return item

    # ============================================================
    # prepare 子方法：各类型的 LLM 文本生成
    # ============================================================
    async def _prepare_danmaku_reply(self, item: ResponseItem, ctx: dict):
        """弹幕回复：走直播版对话引擎。
 
        改造后逻辑：
        - 不再走 WorkingMemory / trigger_judge / lightweight_turn
        - 每次都是 full_reconstruct（直播版上下文每次不同）
        - 从 StageMemory 读取上下文
        - 用新版 assembler.assemble_livestream()
        """
        user_text = ctx.get("user_text", "")
        user_id = item.user_id or ""
        user_name = item.user_name or ""
 
        # ★ 记录用户发言到 StageMemory
        self.stage_memory.record_user_message(
            user_id=user_id,
            user_name=user_name,
            text=user_text,
            msg_type="danmaku",
            is_paid=self._is_paid_user(item),
            guard_level=self._get_guard_level_str(item),
        )
 
        # ★ 从 StageMemory 获取 prompt 上下文
        stage_ctx = self.stage_memory.get_prompt_context(user_id)
 
        # ★ Phase D: 如果是付费用户，从 UserMemory 获取长期记忆
        paid_profile = None
        paid_episodes = None
        if stage_ctx.get("is_paid_user") and self.user_memory.is_user_active(user_id):
            paid_profile = self.user_memory.get_profile_for_prompt(user_id)
            paid_episodes = self.user_memory.get_episodes_for_prompt(
                user_id, query_text=user_text
            )
            self.user_memory.mark_seen(user_id)

        # ★ 从 CharacterMemory 获取角色经历 + 经历卡 + 梗防火墙
        self.character_memory.set_turn_count(self.turn_count)
        character_experience = self.character_memory.get_experience_for_prompt()
        backstory_hint = self.character_memory.get_backstory_for_prompt(user_text)
        meme_hint = self.character_memory.get_meme_context_for_prompt(user_text)

        # 合并到 stage_ctx 中（assembler 会读 user_context）
        extra_context_parts = []
        if backstory_hint:
            extra_context_parts.append(backstory_hint)
        if meme_hint:
            extra_context_parts.append(meme_hint)
        if extra_context_parts:
            existing = stage_ctx.get("user_context", "")
            stage_ctx["user_context"] = existing + "\n\n" + "\n".join(extra_context_parts) if existing else "\n".join(extra_context_parts)
 
        # ★ 获取当前行为参数
        current_phase = self.relationship_manager.get_current_phase()
        current_behavior = get_phase_behavior(current_phase, self.behavior_params)
 
        # ★ 用新版 assembler 组装 prompt
        system_prompt = self.assembler.assemble_livestream(
            user_text=user_text,
            character_config=self.character_config,
            stage_context=stage_ctx,
            behavior_params=current_behavior,
            action_tags=self.action_tags,
            paid_user_profile=paid_profile,
            paid_user_episodes=paid_episodes,
            character_experience=character_experience,
            persona_block=self.character_memory.get_persona_for_prompt(),
        )
 
        # ★ 直播版：纯 full_reconstruct，不维护连续对话历史
        raw_response = await deepseek_chat(
            system=system_prompt,
            messages=[{"role": "user", "content": user_text}],
        )
        output = parse_character_response(raw_response)
 
        self.turn_count += 1
 
        # 填充 item
        item.text = output.response_text
        item.emotion_tag = output.emotion_tag
        item.action_tag = output.action_tag
 
        # ★ 提取 memory_hints 写入 scratch 的 temp_facts
        if output.memory_hints:
            scratch = self.stage_memory._user_scratches.get(user_id)
            if scratch:
                for hint in output.memory_hints:
                    if hint and hint not in scratch.temp_facts:
                        scratch.temp_facts.append(hint)
 
        print(f"[Turn {self.turn_count}] {self.character_name}: {output.response_text}")
        print(f"  [情绪:{output.emotion_tag} | 动作:{output.action_tag}]")

    async def _prepare_gift_thanks(self, item: ResponseItem, ctx: dict):
        """礼物感谢：轻量 LLM 调用。"""
        # 合并后的名单
        if item.merged_names and len(item.merged_names) > 1:
            names = "、".join(item.merged_names[:5])
            prompt = (f"你是{self.character_name}，直播间里{names}"
                      f"送了{item.gift_name}（共{item.merge_count}个，"
                      f"总价值{item.gift_amount:.0f}元），"
                      f"请用你的风格简短感谢他们，20字以内，活泼自然。")
        else:
            name = ctx.get("user_name", "朋友")
            gift = ctx.get("gift_name", "礼物")
            amount = ctx.get("amount", 0)
            if amount >= 100:
                prompt = (f"你是{self.character_name}，直播间{name}送了{gift}"
                          f"（价值{amount:.0f}元），很贵重！"
                          f"请认真感谢，30字以内，感动又活泼。")
            else:
                prompt = (f"你是{self.character_name}，直播间{name}送了{gift}，"
                          f"请简短感谢，15字以内，自然开心。")

        text = await self._quick_llm(prompt)
        item.text = text or f"谢谢{ctx.get('user_name', '')}的{ctx.get('gift_name', '礼物')}！"
        item.emotion_tag = "happy"

    async def _prepare_super_chat(self, item: ResponseItem, ctx: dict):
        """SC 回复：走直播版对话引擎（和弹幕回复类似但优先级更高）。"""
        user_name = ctx.get("user_name", "")
        sc_text = ctx.get("sc_text", "")
        amount = ctx.get("amount", 0)
        user_id = item.user_id or ""
 
        # 记录到 StageMemory
        self.stage_memory.record_user_message(
            user_id=user_id,
            user_name=user_name,
            text=f"[SC ¥{amount}] {sc_text}",
            msg_type="super_chat",
            is_paid=True,
        )
        self.stage_memory.record_user_event(
            user_id=user_id,
            user_name=user_name,
            event=f"SC ¥{amount}: {sc_text[:20]}",
            is_paid=True,
            gift_amount=amount,
        )
        self.stage_memory.add_key_event(f"SC ¥{amount} from {user_name}")
 
        # 获取上下文
        stage_ctx = self.stage_memory.get_prompt_context(user_id)
        current_phase = self.relationship_manager.get_current_phase()
        current_behavior = get_phase_behavior(current_phase, self.behavior_params)
 
        # ★ Phase D: SC 发送者一定是重要用户，尝试读取长期记忆
        paid_profile = None
        paid_episodes = None
        if self.user_memory.is_user_active(user_id):
            paid_profile = self.user_memory.get_profile_for_prompt(user_id)
            paid_episodes = self.user_memory.get_episodes_for_prompt(
                user_id, query_text=sc_text
            )
            self.user_memory.mark_seen(user_id)

        system_prompt = self.assembler.assemble_livestream(
            user_text=f"[SC ¥{amount}] {sc_text}",
            character_config=self.character_config,
            stage_context=stage_ctx,
            behavior_params=current_behavior,
            action_tags=self.action_tags,
            paid_user_profile=paid_profile,
            paid_user_episodes=paid_episodes,
            character_experience=self.character_memory.get_experience_for_prompt(),
            persona_block=self.character_memory.get_persona_for_prompt(),
        )
 
        raw_response = await deepseek_chat(
            system=system_prompt,
            messages=[{"role": "user", "content": f"[SC ¥{amount}] {user_name}: {sc_text}"}],
        )
        output = parse_character_response(raw_response)
 
        item.text = output.response_text
        item.emotion_tag = output.emotion_tag
        item.action_tag = output.action_tag

    async def _prepare_guard_buy(self, item: ResponseItem, ctx: dict):
        """上舰感谢：区分首次/续费，走轻量LLM。"""
        name = ctx.get("user_name", "")
        level = ctx.get("guard_level", "captain")
        is_first = ctx.get("is_first", True)

        # ★ Phase D: 上舰时确保 UserMemory profile 存在
        user_id = item.user_id or ""
        if user_id:
            self.user_memory.ensure_profile(user_id, name, level)

        level_cn = {"captain": "舰长", "admiral": "提督", "governor": "总督"}.get(level, "舰长")

        if is_first:
            prompt = (f"你是{self.character_name}，{name}首次成为你的{level_cn}！"
                      f"这是非常重要的时刻，请隆重欢迎和感谢，30-40字，激动感动。")
        else:
            prompt = (f"你是{self.character_name}，{name}续费了{level_cn}！"
                      f"是老朋友了，请温暖地感谢续费，20-30字，亲切开心。")

        text = await self._quick_llm(prompt)
        item.text = text or f"谢谢{name}成为{level_cn}！"
        item.emotion_tag = "excited" if is_first else "happy"

    async def _prepare_enter_welcome(self, item: ResponseItem, ctx: dict):
        """舰长进场独立欢迎。"""
        name = ctx.get("user_name", "")
        level = ctx.get("guard_level", "captain")
        level_cn = {"captain": "舰长", "admiral": "提督", "governor": "总督"}.get(level, "舰长")

        prompt = (f"你是{self.character_name}，你的{level_cn}{name}来了！"
                  f"请亲切地欢迎，15-20字，不要太正式，像朋友来了一样。")

        text = await self._quick_llm(prompt)
        item.text = text or f"{name}来啦！欢迎欢迎~"
        item.emotion_tag = "happy"

    async def _prepare_enter_batch(self, item: ResponseItem, ctx: dict):
        """批量进场欢迎。"""
        names = item.merged_names or ctx.get("user_names", [])
        if not names:
            item.text = "欢迎新朋友们~"
            item.emotion_tag = "happy"
            return

        if len(names) <= 3:
            names_str = "、".join(names)
            prompt = (f"你是{self.character_name}，{names_str}进入了直播间，"
                      f"请简短欢迎，15字以内。")
        else:
            prompt = (f"你是{self.character_name}，有{len(names)}位朋友进来了，"
                      f"请简短欢迎大家，15字以内。")

        text = await self._quick_llm(prompt)
        item.text = text or f"欢迎{'、'.join(names[:3])}~"
        item.emotion_tag = "happy"

    async def _prepare_system_follow(self, item: ResponseItem, ctx: dict):
        """关注/点赞/分享感谢。"""
        names = item.merged_names or ctx.get("user_names", [])
        event = ctx.get("type", "follow")

        if len(names) <= 2:
            names_str = "、".join(names)
        else:
            names_str = f"{names[0]}等{len(names)}位朋友"

        event_cn = {"follow": "关注", "like": "点赞", "share": "分享"}.get(event, "关注")
        item.text = f"谢谢{names_str}的{event_cn}~"
        item.emotion_tag = "happy"
        # 这类消息太简单，不走LLM

    async def _prepare_violation_warn(self, item: ResponseItem, ctx: dict):
        """违规警告反应。"""
        item.text = "啊...大家注意一下直播间规则哦，我们好好聊天~"
        item.emotion_tag = "surprised"

    async def _prepare_generic(self, item: ResponseItem, ctx: dict):
        """兜底：通用 LLM 调用。"""
        prompt = ctx.get("prompt", "")
        if prompt:
            text = await self._quick_llm(prompt)
            if text:
                item.text = text

    def _get_fallback_text(self, item: ResponseItem) -> str:
        """LLM 失败时的兜底文本。"""
        fallbacks = {
            ResponseType.GIFT_THANKS: f"谢谢{item.user_name or ''}的礼物~",
            ResponseType.GIFT_BIG_THANKS: f"谢谢{item.user_name or ''}！太感动了！",
            ResponseType.SUPER_CHAT: f"谢谢{item.user_name or ''}的SC！让我好好回复~",
            ResponseType.GUARD_BUY: f"谢谢{item.user_name or ''}上舰！",
            ResponseType.ENTER_GUARD: f"欢迎{item.user_name or ''}~",
            ResponseType.ENTER_BATCH: "欢迎大家~",
            ResponseType.VIOLATION_WARN: "大家注意直播间规则哦~",
        }
        return fallbacks.get(item.response_type, "嗯~")

    async def _quick_llm(self, prompt: str) -> str | None:
        """快速 LLM 调用（不走 session/assembler，单次请求）。"""
        try:
            return await asyncio.wait_for(
                deepseek_chat(
                    system=f"你是{self.character_name}，一个活泼可爱的虚拟主播。只输出台词，不要任何标记或说明。",
                    messages=[{"role": "user", "content": prompt}],
                    max_retries=2,
                ),
                timeout=10.0,
            )
        except Exception as e:
            print(f"[quick_llm] 失败: {e}")
            return None

    # ================================================================
    # 意识流 LLM 调用
    # ================================================================

    async def _consciousness_llm_call(self, system_prompt: str, user_message: str) -> str:
        """意识流引擎专用的 LLM 调用。"""
        return await deepseek_chat(
            system=system_prompt,
            messages=[{"role": "user", "content": user_message}],
            max_retries=2,
        )

    # ================================================================
    # ★ 意识流输出回调（改造：进队列而非直接推送）
    # ================================================================

    async def _on_consciousness_output(self, output: ConsciousnessOutput):
        """意识流引擎产生输出后的回调。

        v3 改造逻辑：
        - ★ 新增 THREAD_FULL 类型：线程完整表达，走现有语音响应链路
        - 微表情/动作冲动：直接推送（不占嘴巴）
        - 完整表达/自言自语/半表达：进队列
        - 沉默：什么也不做
        - ★ 对话活跃期从"一刀切压制"变为"按类型分流"：
          - blocked: 完全无关的主动岔题
          - allowed: 线程输出且话题相关
          - conditional: 带计划的小分享
        """
        # 表达决策
        decision = self.expression_gate.decide(
            output, self.inner_world, self.attention
        )

        # 推送内心状态（调试用）
        thread_info = None
        if self.inner_world.active_thread:
            t = self.inner_world.active_thread
            thread_info = {
                "thread_id": t.thread_id,
                "mode": t.mode,
                "topic": t.topic_anchor,
                "drive": round(t.drive, 2),
                "turns": t.turns_spoken,
                "paused": t.paused,
            }
        await self.broadcast({
            "type": "inner_state",
            "emotions": self.inner_world.emotion.get_blend(),
            "thought": self.inner_world.current_thought,
            "boredom": round(self.inner_world.boredom, 2),
            "engagement": round(self.inner_world.engagement, 2),
            "attention_mode": self.attention.mode,
            "active_thread": thread_info,
        })

        # ★ v3: 对话活跃期分流（不再一刀切）
        dialogue_active = self.stage_memory.is_dialogue_active(30.0)

        # 根据决策类型处理
        if decision.type == ExpressionType.SILENT:
            return

        if decision.type == ExpressionType.MICRO:
            # 微表情：直接推送（对话活跃期也允许）
            await self._push_micro_expression(decision)

        elif decision.type == ExpressionType.ACTION:
            # 动作冲动：直接推送
            if decision.action:
                await self.broadcast({
                    "type": "action_play",
                    "action": decision.action,
                })

        elif decision.type == ExpressionType.THREAD_FULL:
            # ★ v3: 线程完整表达 — 核心新增
            # 对话活跃期分流：线程话题和当前互动相关 → allowed，否则 → conditional
            if dialogue_active:
                active_class = self._classify_dialogue_active(decision)
                if active_class == "blocked":
                    return  # 完全无关的线程表达，对话活跃期内不说
                # "allowed" 和 "conditional" 都可以说
                # conditional 的情况下，降低优先级

            if decision.text:
                priority = ResponsePriority.SELF_TALK + 5  # 比普通自言自语高
                if dialogue_active:
                    priority = ResponsePriority.SELF_TALK  # 对话活跃期降低

                # ★ #11 修复：直接构造 ResponseItem，使 priority 真正生效
                item = ResponseItem(
                    text=decision.text,
                    emotion_tag=decision.emotion_tag,
                    action_tag=decision.action or "",
                    response_type=ResponseType.CONSCIOUSNESS_FULL,
                    priority=priority,
                    mergeable=False,
                )
                self.response_queue.enqueue(item)

        elif decision.type == ExpressionType.HALF:
            # 半表达：对话活跃期内不说
            if dialogue_active:
                return
            if decision.text:
                item = ResponseItem(
                    text=decision.text,
                    emotion_tag=decision.emotion_tag,
                    volume=decision.volume,
                    response_type=ResponseType.CONSCIOUSNESS_HALF,
                    priority=ResponsePriority.SELF_TALK,
                    mergeable=False,
                )
                self.response_queue.enqueue(item)

                if decision.expression_leak:
                    await self._push_micro_expression(decision)

        elif decision.type == ExpressionType.SELF_TALK:
            # 自言自语：对话活跃期内不说
            if dialogue_active:
                return
            if decision.text:
                self.response_queue.enqueue(
                    make_self_talk(
                        text=decision.text,
                        emotion_tag=decision.emotion_tag,
                        volume=decision.volume,
                    )
                )

        elif decision.type == ExpressionType.FULL:
            # ThoughtItem 完整表达（降级通道）：对话活跃期内不说
            if dialogue_active:
                return
            if decision.text:
                self.response_queue.enqueue(
                    make_consciousness_full(
                        text=decision.text,
                        emotion_tag=decision.emotion_tag,
                        action_tag=decision.action,
                    )
                )

    def _classify_dialogue_active(self, decision: ExpressionDecision) -> str:
        """★ v3: 对话活跃期主动表达分流。
        
        Returns: "blocked" / "allowed" / "conditional"
        
        设计原则：
        - FOCUS_FOLLOW 是直接顺着观众话题，可以 allowed
        - TOPIC_EXTEND 不走相关度提前判断（#2: 防止被误判吞掉），强制进 conditional
        - conditional 的放行条件由 busy 状态控制
        """
        thread = self.inner_world.active_thread
        if not thread:
            return "blocked"

        from consciousness.inner_world import ThreadSource

        # ★ #2 修复：TOPIC_EXTEND 不走相关度判断，强制进 conditional 分支
        # （防止相关度误判导致 conditional 被提前吞成 allowed）
        if thread.source == ThreadSource.TOPIC_EXTEND:
            # ★ #1 修复：busy 判断包含 is_speaking
            if self.response_queue.size > 0 or self.response_queue.is_speaking:
                return "blocked"  # 队列忙或正在播放 → 让位
            return "conditional"

        # 线程来源是焦点跟随（顺着观众话题） → allowed
        if thread.source == ThreadSource.FOCUS_FOLLOW:
            return "allowed"

        # 获取当前互动话题
        current_topic = self.stage_memory.summary.current_topic or ""

        # 其他来源：只有话题相关且不忙时才 allowed
        if current_topic and thread.topic_anchor:
            if topic_matcher.is_related(thread.topic_anchor, current_topic, mode="medium"):
                return "allowed"

        # 其他（空场补位、走神等） → blocked
        return "blocked"

    

    async def _push_micro_expression(self, decision: ExpressionDecision):
        """推送微表情泄漏（不进队列，直接推送）。"""
        leak = decision.expression_leak
        if not leak:
            return
        params = MICRO_EXPRESSION_PARAMS.get(leak, {})
        if params:
            await self.broadcast({
                "type": "micro_expression",
                "params": params,
                "duration": decision.leak_duration,
                "leak_type": leak,
            })

    # ================================================================
    # FSM 回调（Phase 2 保留）
    # ================================================================

    def _on_fsm_state_change(self, old_state, new_state, kwargs):
        """FSM 状态变化回调。"""
        print(f"  [FSM] {old_state.value} → {new_state.value}", end="")
        if new_state == BehaviorState.WAITING:
            print(f" (type={kwargs.get('waiting_type', '')})", end="")
        elif new_state == BehaviorState.REACTING:
            print(f" (emotion={kwargs.get('emotion', '')})", end="")
        print()

    # ================================================================
    # 辅助方法
    # ================================================================

    def _is_paid_user(self, item: ResponseItem) -> bool:
        """判断 ResponseItem 对应的用户是否是付费用户。"""
        if item.guard_level:
            return True
        # 也可以查 perception 的 UserWeight
        return False
 
    def _get_guard_level_str(self, item: ResponseItem) -> str:
        """获取 ResponseItem 的舰长等级字符串。"""
        return item.guard_level or ""

    # ================================================================
    #  WebSocket 服务
    # ================================================================

    async def start(self):
        """启动 WebSocket 服务器 + 意识流引擎 + 回应队列 + B站连接。"""
        mode_str = "模拟模式" if self.mock_mode else (
            f"直播模式 (房间:{self.room_id})" if self.room_id else "个人模式"
        )
        print(f"\n{'='*50}")
        print(f"  {self.character_name} WebSocket 服务器")
        print(f"  地址: ws://{self.host}:{self.port}")
        print(f"  模式: {mode_str}")
        print(f"  意识流引擎: 已启用")
        print(f"  回应队列: 已启用")
        print(f"  等待前端连接...")
        print(f"{'='*50}\n")

        # ★ 启动阶段记忆
        self.stage_memory.start_session()
        self.character_memory.reset_session_usage()
        self.user_memory.cleanup_expired_data()
 
        # ★ 启动定时保存 task（每5分钟）
        self._stage_save_task = asyncio.create_task(self._periodic_stage_save())

        # 启动意识流引擎后台 task
        self._consciousness_task = asyncio.create_task(
            self.consciousness_engine.run()
        )

        # ★ 启动回应队列
        await self.response_queue.start()

        # ★ 启动输入管线
        await self.input_pipeline.start()

        # ★ 启动 B站连接 或 模拟模式
        if self.bili_connector:
            await self.bili_connector.start()
            print(f"[启动] B站直播间 {self.room_id} 已连接")

        if self.mock_mode:
            # 模拟模式：启动后台交互控制台
            self._mock_task = asyncio.create_task(
                run_mock_interactive(self.input_pipeline)
            )
            print("[启动] 模拟直播间控制台已启动（在此窗口输入命令）")

        async with websockets.serve(
            self._handle_client,
            self.host,
            self.port,
            origins=LOCAL_WEB_ORIGINS,
            max_size=MAX_WS_MESSAGE_SIZE,
            max_queue=16,
        ):
            await asyncio.Future()

    async def _periodic_stage_save(self):
        #每5分钟保存 StageMemory 到磁盘（防崩溃）
        while True:
            try:
                await asyncio.sleep(300)  # 5分钟
                self.stage_memory.periodic_save()
                print("[StageMemory] 定时保存完成")
            except asyncio.CancelledError:
                break
            except Exception as e:
                print(f"[StageMemory] 定时保存失败: {e}")

    async def _handle_client(self, websocket):
        """处理单个客户端连接。"""
        self.clients.add(websocket)
        print(f"[WS] 客户端已连接 (当前 {len(self.clients)} 个)")

        try:
            async for raw_message in websocket:
                try:
                    data = json.loads(raw_message)
                    await self._handle_message(data, websocket)
                except json.JSONDecodeError:
                    print(f"[WS] 收到非JSON消息: {raw_message[:100]}")
                except Exception as e:
                    print(f"[WS] 处理消息出错: {e}")
                    import traceback
                    traceback.print_exc()
                    await self._send(websocket, {
                        "type": "error",
                        "message": str(e)
                    })
        except websockets.exceptions.ConnectionClosed:
            pass
        finally:
            was_audio_owner = websocket is self._audio_owner
            self.clients.discard(websocket)
            self._client_roles.pop(websocket, None)
            if was_audio_owner:
                self._audio_owner = None
                if self._active_audio_item_id:
                    self._complete_active_audio(
                        self._active_audio_item_id,
                        reason="audio_owner_disconnected",
                    )
                self._pick_audio_owner()
            print(f"[WS] 客户端断开 (剩余 {len(self.clients)} 个)")

    async def _handle_message(self, data: dict, websocket):
        """路由处理收到的消息。"""
        msg_type = data.get("type", "")

        if msg_type == "client_hello":
            role = str(data.get("role", "")).strip().lower()
            if role not in {"stage", "studio"}:
                await self._send(websocket, {
                    "type": "client_role",
                    "role": "unknown",
                    "audio_owner": False,
                    "error": "role must be stage or studio",
                })
                return

            self._client_roles[websocket] = role
            if role == "stage" and self._audio_owner is None:
                self._audio_owner = websocket
            await self._send(websocket, {
                "type": "client_role",
                "role": role,
                "audio_owner": websocket is self._audio_owner,
            })
            print(
                f"[WS] 客户端角色: {role} "
                f"(audio_owner={websocket is self._audio_owner})"
            )

        elif msg_type == "user_input":
            text = data.get("text", "").strip()
            if text:
                await self._process_turn(text, websocket)

        elif msg_type == "audio_started":
            item_id = str(data.get("queue_item_id", ""))
            if websocket is not self._audio_owner or item_id != self._active_audio_item_id:
                print(f"[WS] 忽略非当前音频的 audio_started: {item_id}")
                return

            try:
                duration = float(data.get("duration", 0))
            except (TypeError, ValueError):
                duration = 0
            if not math.isfinite(duration) or duration <= 0:
                print(f"[WS] 忽略无效音频时长: {duration}")
                return

            timeout = min(max(duration + 5.0, 10.0), 300.0)
            self._arm_speech_safety_timer(
                item_id,
                timeout=timeout,
                phase="audio_ended",
            )

        elif msg_type == "audio_ended":
            item_id = str(data.get("queue_item_id", ""))
            if websocket is not self._audio_owner:
                print("[WS] 忽略非 Stage 音频所有者的 audio_ended")
                return
            if not self._complete_active_audio(item_id, reason="frontend_ended"):
                print(f"[WS] 忽略过期的 audio_ended: {item_id}")

        elif msg_type == "ping":
            await self._send(websocket, {"type": "pong"})

        elif msg_type == "command":
            await self._handle_command(data.get("command", ""), websocket)

        elif msg_type == "simulate_live_event":
            await self._handle_simulate_live_event(data)

        else:
            print(f"[WS] 未知消息类型: {msg_type}")

    # ================================================================
    #  ★ 对话处理（改造：结果进队列）
    # ================================================================

    async def _process_turn(self, user_text: str, websocket):
        """处理一轮对话。

        改造逻辑：
        - 不再在这里直接 broadcast TTS/文字
        - 构造 ResponseItem(needs_llm=True) 投入队列
        - 实际的 LLM 调用在 _queue_prepare -> _prepare_danmaku_reply 中完成
        - 即时反应（waiting状态）仍然直接推送（不是语音，只是表情变化）
        """
        print(f"\n[用户输入] {user_text}")

        # ★ 用户输入进入感知缓冲区
        perception_item = self.perception.push_personal_input(user_text)
        self.inner_world.on_external_input(is_direct=True)

        # ★ 记录到 StageMemory
        self.stage_memory.record_user_message(
            user_id="personal_user",
            user_name="用户",
            text=user_text,
            msg_type="personal_input",
        )

        # === 副大脑：即时反应（表情变化，不进队列） ===
        waiting_type = quick_react(user_text, self.fsm.current_emotion)
        self.fsm.on_user_input(waiting_type)

        waiting_params = self.emotion_mapper.get_waiting_params(waiting_type)
        waiting_transition = self.emotion_mapper.get_waiting_transition_time(waiting_type)
        state_mod = self.fsm.get_state_modulation()
        await self.broadcast({
            "type": "state_change",
            "state": "WAITING",
            "waiting_type": waiting_type,
            "params": waiting_params,
            "transition_time": waiting_transition,
            "modulation": {
                "idle_amplitude": state_mod["idle_amplitude_multiplier"],
                "idle_speed": state_mod.get("idle_speed_multiplier", 1.0),
            }
        })

        # ★ 立即标记为已处理（防止意识流重复回应同一条输入）
        self.perception.mark_processed(perception_item)

        # ★ 投入队列（needs_llm=True，排到时才调LLM）
        item = ResponseItem(
            text="",  # 空，等 on_prepare 填充
            response_type=ResponseType.DIALOGUE_REPLY,
            priority=ResponsePriority.DANMAKU_REPLY + 5,
            user_id="personal_user",
            user_name="用户",
            mergeable=False,
            needs_llm=True,
            llm_context={
                "type": "danmaku_reply",
                "user_text": user_text,
            },
        )
        self.response_queue.enqueue(item)

    # ================================================================
    #  命令处理
    # ================================================================

    async def _handle_command(self, cmd: str, websocket):
        """处理前端发来的命令。"""
        cmd = cmd.strip().lower()

        if cmd == "status":
            rm = self.relationship_manager
            await self._send(websocket, {
                "type": "command_result",
                "command": "status",
                "data": {
                    "phase": rm.get_current_phase().value,
                    "progress": round(rm.get_phase_progress(), 4),
                    "turn_count": self.turn_count,
                    "inner_state": self.inner_world.get_state_summary(),
                    "stage_memory": self.stage_memory.get_stats(),
                    "user_memory": self.user_memory.get_stats(),
                    "input_pipeline": self.input_pipeline.get_stats(),
                    "bili_connector": self.bili_connector.get_stats() if self.bili_connector else None,
                    "attention": self.attention.get_debug_info(),
                    "expression_gate": self.expression_gate.get_debug_info(),
                    "queue": self.response_queue.get_stats(),
                }
            })

        elif cmd == "queue":
            # ★ 新命令：查看队列状态
            await self._send(websocket, {
                "type": "command_result",
                "command": "queue",
                "data": {
                    "stats": self.response_queue.get_stats(),
                    "items": self.response_queue.get_queue_snapshot(),
                    "recent_speech": self.stage_memory.summary.speech_history[-5:],
                }
            })

        elif cmd == "reconstruct":
            self.force_reconstruct = True
            await self._send(websocket, {
                "type": "command_result",
                "command": "reconstruct",
                "data": {"message": "下一轮将强制完全重构"}
            })

        elif cmd == "inner":
            await self._send(websocket, {
                "type": "command_result",
                "command": "inner",
                "data": {
                    "inner_state": self.inner_world.get_state_summary(),
                    "attention": self.attention.get_debug_info(),
                    "consciousness_tick": self.consciousness_engine._tick_count,
                    "consciousness_paused": self.consciousness_engine.is_paused,
                    "recent_speech": self.stage_memory.summary.speech_history[-5:],
                }
            })

        elif cmd == "stage":
            await self._send(websocket, {
                "type": "command_result",
                "command": "stage",
                "data": self.stage_memory.get_stats(),
            })

        else:
            await self._send(websocket, {
                "type": "command_result",
                "command": cmd,
                "data": {"message": f"未知命令: {cmd}"}
            })

    # ================================================================
    #  消息发送
    # ================================================================

    async def broadcast(self, data: dict):
        """向所有已连接的客户端广播消息。"""
        if not self.clients:
            return
        message = json.dumps(data, ensure_ascii=False)
        tasks = [
            self._send_raw(client, message)
            for client in self.clients.copy()
        ]
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _send(self, websocket, data: dict):
        """向单个客户端发送消息。"""
        try:
            await websocket.send(json.dumps(data, ensure_ascii=False))
        except websockets.exceptions.ConnectionClosed:
            self.clients.discard(websocket)

    async def _send_raw(self, websocket, message: str):
        """向单个客户端发送原始字符串。"""
        try:
            await websocket.send(message)
        except websockets.exceptions.ConnectionClosed:
            self.clients.discard(websocket)

    # ================================================================
    #  退出处理
    # ================================================================

    async def shutdown(self):
        """优雅关闭：停止各模块 + StageMemory 结束场次。"""
        # ★ 停止 B站连接器
        if self.bili_connector:
            await self.bili_connector.stop()

        # ★ 停止输入管线
        self.input_pipeline.stop()

        # ★ 停止模拟模式
        if hasattr(self, '_mock_task') and self._mock_task:
            self._mock_task.cancel()
            try:
                await self._mock_task
            except asyncio.CancelledError:
                pass

        # 停止回应队列
        self.response_queue.stop()
 
        # 停止意识流引擎
        self.consciousness_engine.stop()
        if self._consciousness_task:
            self._consciousness_task.cancel()
            try:
                await self._consciousness_task
            except asyncio.CancelledError:
                pass
 
        # 停止定时保存
        if hasattr(self, '_stage_save_task') and self._stage_save_task:
            self._stage_save_task.cancel()
            try:
                await self._stage_save_task
            except asyncio.CancelledError:
                pass
 
        # ★ 结束本场直播，保存所有数据
        result = self.stage_memory.end_session()
 
        # ★ Phase E: 调用固化器，从付费用户 scratch 固化到长期 UserMemory
        paid_users = result.get("active_paid_users", [])
        if paid_users:
            print(f"[下播] 开始固化 {len(paid_users)} 位付费用户的记忆...")
            try:
                consolidation_result = await self.consolidator.consolidate_session(
                    session_result=result,
                    llm_call=self._consciousness_llm_call,
                )
                print(f"[下播] 固化完成: "
                      f"{consolidation_result['users_processed']}人处理 | "
                      f"{consolidation_result['facts_added']}事实 | "
                      f"{consolidation_result['episodes_added']}记忆 | "
                      f"{consolidation_result['conflicts_found']}冲突")
                if consolidation_result['errors']:
                    for err in consolidation_result['errors']:
                        print(f"[下播] 固化错误: {err}")
            except Exception as e:
                print(f"[下播] 固化器执行失败: {e}")
                import traceback
                traceback.print_exc()
        else:
            print("[下播] 本场无付费用户需要固化")
 
        # ★ Phase D: 打印 UserMemory 统计
        um_stats = self.user_memory.get_stats()
        print(f"[下播] UserMemory: {um_stats['active']}活跃 "
              f"{um_stats['frozen']}冻结 {um_stats['archived']}归档")
 
        # ★ 生成角色反思日记
        try:
            print("[下播] 正在生成角色反思日记...")
            await self.character_memory.generate_reflection(
                session_summary=result,
                llm_call=self._consciousness_llm_call,
            )
        except Exception as e:
            print(f"[下播] 反思生成失败: {e}")
 
        # 打印队列统计
        stats = self.response_queue.get_stats()
        print(f"[退出] 队列统计: 入队{stats['total_enqueued']} | "
              f"执行{stats['total_executed']} | "
              f"过期{stats['total_expired']} | "
              f"合并{stats['total_merged']}")
        print(f"[退出] 本次 {self.turn_count} 轮对话，再见！")


# ================================================================
#  入口
# ================================================================

def main():
    parser = argparse.ArgumentParser(description="LiveVTuber Server")
    parser.add_argument("--mock", action="store_true",
                        help="模拟模式（不连接真实B站直播间）")
    parser.add_argument("--room", type=int, default=0,
                        help="B站直播间房间号（也可用 BILI_ROOM_ID 环境变量）")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()

    server = LiveVTuberServer(
        host=args.host,
        port=args.port,
        mock_mode=args.mock,
        room_id=args.room,
    )

    try:
        asyncio.run(server.start())
    except KeyboardInterrupt:
        print("\n[服务器] 正在关闭...")
        asyncio.run(server.shutdown())


if __name__ == "__main__":
    main()
