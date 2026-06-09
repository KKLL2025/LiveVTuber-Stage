"""
action/expression_trigger.py — 美术预设表情触发决策器

根据 emotion_tag 的持续强度决定是否触发 .exp3.json 美术预设。
高阈值 + 冷却时间，确保预设表情是"稀有的惊喜"而非常态。

使用方法:
    trigger = ExpressionTrigger()
    result = trigger.check_trigger("excited", action_tag="兴奋")
    if result:
        # result = {"expression": "星星眼", "fade_time": 0.3, "duration": 5.0}
        broadcast({"type": "expression_trigger", ...})
"""

import time


# 预设表情配置
# emotions: 可触发此预设的 emotion_tag 列表
# action_boost: 如果 action_tag 也匹配，额外加强度
# threshold: 触发所需的累计强度值（越高越难触发）
# cooldown: 触发后的冷却时间（秒）
# duration: 预设表情持续时间（秒），到时自动清除回默认
# fade_time: 表情切入/切出的淡入时间
EXPRESSION_PRESETS = {
    "星星眼": {
        "emotions": ["excited", "surprised", "兴奋", "惊喜", "惊讶", "吃惊"],
        "action_boost": ["兴奋", "惊讶", "excited_bounce"],
        "threshold": 2.5,
        "cooldown": 30,
        "duration": 4.0,
        "fade_time": 0.3,
    },
    "爱心眼": {
        "emotions": ["love", "喜欢", "爱"],
        "action_boost": ["爱心", "喜欢"],
        "threshold": 3.0,
        "cooldown": 40,
        "duration": 4.0,
        "fade_time": 0.3,
    },
    "脸红": {
        "emotions": ["shy", "love", "害羞", "脸红", "不好意思", "喜欢", "爱"],
        "action_boost": ["害羞", "脸红"],
        "expression_name": "脸红拉口罩",
        "threshold": 1.0,
        "cooldown": 20,
        "duration": 5.0,
        "fade_time": 0.5,
    },
    "哭哭": {
        "emotions": ["sad", "难过", "伤心", "悲伤"],
        "action_boost": ["哭", "流泪", "叹气"],
        "threshold": 2.0,
        "cooldown": 40,
        "duration": 5.0,
        "fade_time": 0.5,
    },
    "脸黑": {
        "emotions": ["angry", "生气", "烦", "不满"],
        "action_boost": ["生气", "发怒"],
        "threshold": 2.0,
        "cooldown": 40,
        "duration": 4.0,
        "fade_time": 0.3,
    },
    "圈圈眼": {
        "emotions": ["confused", "surprised", "疑惑", "困惑", "惊讶", "吃惊"],
        "action_boost": ["晕", "困惑"],
        "threshold": 2.5,
        "cooldown": 40,
        "duration": 3.0,
        "fade_time": 0.3,
    },
}


class ExpressionTrigger:
    """美术预设表情触发决策器。"""

    def __init__(self):
        self.presets = EXPRESSION_PRESETS
        self.last_trigger_time = {}       # {预设名: 上次触发时间戳}
        self.emotion_accumulator = {}     # {emotion_tag: 累计强度}
        self.last_emotion = None
        self.consecutive_count = 0
        self.active_expression = None     # 当前激活的预设名
        self.active_expire_time = 0       # 预设到期时间

        print(f"[ExpressionTrigger] 已加载 {len(self.presets)} 个美术预设")

    def check_trigger(self, emotion_tag: str, action_tag: str = "") -> dict | None:
        """检查是否应触发美术预设。

        每轮对话调用一次。内部跟踪连续同一情感的累计强度。

        Args:
            emotion_tag: 当前轮的情感标签
            action_tag: 当前轮的动作标签

        Returns:
            触发时返回 {"expression": "星星眼", "fade_time": 0.3, "duration": 5.0}
            不触发返回 None
        """
        now = time.time()

        # 检查当前预设是否到期
        if self.active_expression and now >= self.active_expire_time:
            expired = self.active_expression
            self.active_expression = None
            self.active_expire_time = 0
            print(f"[ExpressionTrigger] 预设 {expired} 已到期")

        # 更新连续计数和累计强度
        self._update_intensity(emotion_tag, action_tag)

        # 遍历所有预设检查是否触发
        for name, config in self.presets.items():
            # 当前已有激活预设，不触发新的
            if self.active_expression:
                continue

            # emotion_tag 不匹配
            if not self._emotion_matches(emotion_tag, config["emotions"]):
                continue

            # 冷却中
            if self._in_cooldown(name, config["cooldown"], now):
                continue

            # 检查累计强度
            intensity = self._get_intensity(emotion_tag)
            if intensity >= config["threshold"]:
                # 触发！
                self.last_trigger_time[name] = now
                self.active_expression = name
                self.active_expire_time = now + config["duration"]
                # 触发后重置该情感的累计强度
                self.emotion_accumulator[emotion_tag] = 0

                print(f"[ExpressionTrigger] ★ 触发预设: {name} "
                      f"(强度={intensity:.1f}, 阈值={config['threshold']})")

                return {
                    "expression": config.get("expression_name", name),
                    "fade_time": config["fade_time"],
                    "duration": config["duration"],
                }

        return None

    def check_expire(self) -> dict | None:
        """检查当前预设是否到期，到期则返回清除指令。

        可以在每轮对话或定时器中调用。

        Returns:
            到期时返回 {"clear": True, "fade_time": 0.5}
            未到期返回 None
        """
        if not self.active_expression:
            return None

        now = time.time()
        if now >= self.active_expire_time:
            expired = self.active_expression
            self.active_expression = None
            self.active_expire_time = 0
            print(f"[ExpressionTrigger] 预设 {expired} 到期清除")
            return {"clear": True, "fade_time": 0.5}

        return None

    def _update_intensity(self, emotion_tag: str, action_tag: str):
        """更新情感累计强度。

        同一情感连续出现则累加，切换情感则重置旧的、开始新的。
        action_tag 匹配会额外增加强度。
        """
        # 连续计数
        if emotion_tag == self.last_emotion:
            self.consecutive_count += 1
        else:
            self.consecutive_count = 1
            self.last_emotion = emotion_tag

        # 基础强度：每轮 +1.0
        base_increment = 1.0

        # action 匹配加成
        action_bonus = 0.0
        for config in self.presets.values():
            if action_tag in config.get("action_boost", []):
                action_bonus = 0.5
                break

        increment = base_increment + action_bonus

        # 累加到对应情感
        if emotion_tag not in self.emotion_accumulator:
            self.emotion_accumulator[emotion_tag] = 0
        self.emotion_accumulator[emotion_tag] += increment

        # 其他情感衰减（不相关的情感慢慢降）
        for tag in list(self.emotion_accumulator.keys()):
            if tag != emotion_tag:
                self.emotion_accumulator[tag] *= 0.5  # 每轮衰减50%
                if self.emotion_accumulator[tag] < 0.1:
                    del self.emotion_accumulator[tag]

    def _get_intensity(self, emotion_tag: str) -> float:
        """获取指定情感的当前累计强度。"""
        return self.emotion_accumulator.get(emotion_tag, 0)

    def _emotion_matches(self, emotion_tag: str, emotion_list: list) -> bool:
        """检查 emotion_tag 是否匹配预设的情感列表。"""
        return emotion_tag in emotion_list

    def _in_cooldown(self, preset_name: str, cooldown_sec: float, now: float) -> bool:
        """检查预设是否在冷却中。"""
        last = self.last_trigger_time.get(preset_name, 0)
        return (now - last) < cooldown_sec

    def get_active_expression(self) -> str | None:
        """获取当前激活的预设名。"""
        return self.active_expression

    def get_info(self) -> dict:
        """获取当前状态信息（调试用）。"""
        return {
            "active": self.active_expression,
            "accumulator": dict(self.emotion_accumulator),
            "consecutive": self.consecutive_count,
            "last_emotion": self.last_emotion,
        }
