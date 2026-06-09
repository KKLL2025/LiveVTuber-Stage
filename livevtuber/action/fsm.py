"""
action/fsm.py — 行为状态机（FSM）
副大脑核心，管理角色的行为模式和状态转换。

状态流转:
  IDLE → RECEIVING → WAITING → REACTING → SPEAKING → COOLDOWN → IDLE
                                    ↓ (无TTS时跳过SPEAKING)
                                 COOLDOWN → IDLE

每个状态对应不同的 idle 微动调制参数，由前端根据状态调整表现。
"""

import time
from enum import Enum


class BehaviorState(Enum):
    IDLE = "IDLE"              # 安静待机，丰富微动
    RECEIVING = "RECEIVING"    # 刚收到输入，短暂微反应
    WAITING = "WAITING"        # LLM推理中，方向性等待
    REACTING = "REACTING"      # 执行表情+动作表演
    SPEAKING = "SPEAKING"      # TTS播放中（Phase 4 启用）
    COOLDOWN = "COOLDOWN"      # 说完后余韵


# 各状态对 idle 微动的调制参数
STATE_MODULATION = {
    BehaviorState.IDLE: {
        "idle_amplitude_multiplier": 1.0,
        "idle_speed_multiplier": 1.0,
        "random_actions_enabled": True,
        "description": "安静待机，丰富微动",
    },
    BehaviorState.RECEIVING: {
        "idle_amplitude_multiplier": 0.5,
        "idle_speed_multiplier": 1.2,
        "random_actions_enabled": False,
        "description": "刚收到输入，短暂微反应",
    },
    BehaviorState.WAITING: {
        "idle_amplitude_multiplier": 0.7,
        "idle_speed_multiplier": 0.9,
        "random_actions_enabled": False,
        "description": "LLM推理中，方向性等待",
    },
    BehaviorState.REACTING: {
        "idle_amplitude_multiplier": 0.3,
        "idle_speed_multiplier": 0.8,
        "random_actions_enabled": False,
        "description": "执行表情+动作表演",
    },
    BehaviorState.SPEAKING: {
        "idle_amplitude_multiplier": 0.5,
        "idle_speed_multiplier": 0.9,
        "random_actions_enabled": False,
        "description": "TTS播放中",
    },
    BehaviorState.COOLDOWN: {
        "idle_amplitude_multiplier": 0.8,
        "idle_speed_multiplier": 1.0,
        "random_actions_enabled": False,
        "description": "说完后余韵",
    },
}

# COOLDOWN 超时后自动回到 IDLE 的时间（秒）
COOLDOWN_DURATION = 2.5


class BehaviorFSM:
    """行为状态机。

    使用方法:
        fsm = BehaviorFSM()
        fsm.on_state_change = my_callback  # 设置状态变化回调

        # 用户输入到达
        fsm.on_user_input("waiting_curious")

        # LLM 返回
        fsm.on_llm_response("happy", "nod")

        # 动作播放完毕
        fsm.on_action_complete()

        # 定时调用，检查 COOLDOWN 超时
        fsm.check_timeout()
    """

    def __init__(self):
        self.state = BehaviorState.IDLE
        self.state_enter_time = time.time()
        self.waiting_type = "waiting_neutral"
        self.current_emotion = "neutral"
        self.current_action = ""

        # 回调：状态变化时通知外部（server.py 用来推送前端）
        # 签名: callback(old_state, new_state, extra_data)
        self.on_state_change = None

    def transition_to(self, new_state: BehaviorState, **kwargs):
        """执行状态转换。"""
        old_state = self.state
        if old_state == new_state:
            return  # 避免无意义的重复转换

        self.state = new_state
        self.state_enter_time = time.time()

        # 更新内部数据
        if new_state == BehaviorState.WAITING:
            self.waiting_type = kwargs.get("waiting_type", "waiting_neutral")
        elif new_state == BehaviorState.REACTING:
            self.current_emotion = kwargs.get("emotion", self.current_emotion)
            self.current_action = kwargs.get("action", "")

        # 通知外部
        if self.on_state_change:
            self.on_state_change(old_state, new_state, kwargs)

    def on_user_input(self, quick_reaction_type: str):
        """用户输入到达 → RECEIVING → WAITING。

        RECEIVING 是一个极短的过渡状态（概念上 ~50ms），
        实际代码中直接连续转换到 WAITING。
        """
        self.transition_to(BehaviorState.RECEIVING)
        self.transition_to(
            BehaviorState.WAITING,
            waiting_type=quick_reaction_type
        )

    def on_llm_response(self, emotion_tag: str, action_tag: str = ""):
        """LLM 返回结果 → REACTING。"""
        self.current_emotion = emotion_tag
        self.transition_to(
            BehaviorState.REACTING,
            emotion=emotion_tag,
            action=action_tag
        )

    def on_action_complete(self):
        """动作/表情表演完毕 → COOLDOWN（跳过 SPEAKING，Phase 4 再启用）。"""
        self.transition_to(BehaviorState.COOLDOWN)

    def on_speaking_complete(self):
        """TTS 播放完毕 → COOLDOWN。Phase 4 启用 TTS 后使用。"""
        self.transition_to(BehaviorState.COOLDOWN)

    def check_timeout(self):
        """定时检查。COOLDOWN 超时后回到 IDLE。

        应该在主循环中定时调用（如每秒一次）。
        """
        if self.state == BehaviorState.COOLDOWN:
            elapsed = time.time() - self.state_enter_time
            if elapsed > COOLDOWN_DURATION:
                self.transition_to(BehaviorState.IDLE)

    def get_state_modulation(self) -> dict:
        """获取当前状态的 idle 调制参数。"""
        return STATE_MODULATION.get(self.state, STATE_MODULATION[BehaviorState.IDLE])

    def get_time_in_state(self) -> float:
        """获取在当前状态已经待了多久（秒）。"""
        return time.time() - self.state_enter_time

    def get_info(self) -> dict:
        """获取当前状态的完整信息（调试用）。"""
        return {
            "state": self.state.value,
            "time_in_state": round(self.get_time_in_state(), 2),
            "waiting_type": self.waiting_type,
            "current_emotion": self.current_emotion,
            "current_action": self.current_action,
        }
