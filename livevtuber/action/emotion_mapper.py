"""
action/emotion_mapper.py — 情感 → 参数映射器（小脑核心）

读取 config/emotion_expressions.yaml，将 emotion_tag 映射为：
1. Live2D 参数目标值（前端平滑插值）
2. idle 微动调制参数（振幅、速度）
3. 表情微颤参数（消除凝固感）
4. waiting 状态的方向性参数

前端收到后用 ease-in-out 插值过渡到目标值。
"""

import os
import yaml


class EmotionMapper:
    """情感 → 参数映射器。

    使用方法:
        mapper = EmotionMapper()
        params = mapper.get_target_params("happy")
        modulation = mapper.get_modulation("happy")
        flutter = mapper.get_flutter("happy")
        transition = mapper.get_transition_time("happy")
        waiting_params = mapper.get_waiting_params("waiting_curious")
    """

    def __init__(self, config_path="config/emotion_expressions.yaml"):
        self.config_path = config_path
        self.emotions = {}
        self.waiting_types = {}
        self._load_config()

    def _load_config(self):
        """加载配置文件。"""
        if not os.path.exists(self.config_path):
            print(f"[EmotionMapper] 配置文件不存在: {self.config_path}")
            return

        with open(self.config_path, "r", encoding="utf-8") as f:
            config = yaml.safe_load(f)

        self.emotions = config.get("emotions", {})
        self.waiting_types = config.get("waiting_types", {})

        print(f"[EmotionMapper] 已加载 {len(self.emotions)} 种情感, "
              f"{len(self.waiting_types)} 种等待类型")

    def get_target_params(self, emotion_tag: str) -> dict:
        """获取情感对应的 Live2D 参数目标值。"""
        emotion_data = self._find_emotion(emotion_tag)
        return dict(emotion_data.get("params", {}))

    def get_modulation(self, emotion_tag: str) -> dict:
        """获取情感对应的 idle 调制参数。"""
        emotion_data = self._find_emotion(emotion_tag)
        return dict(emotion_data.get("modulation", {
            "idle_amplitude": 1.0,
            "idle_speed": 1.0,
        }))

    def get_flutter(self, emotion_tag: str) -> dict:
        """获取情感对应的表情微颤参数。

        Returns:
            {"amplitude": 0.15, "speed": 0.9}
        """
        emotion_data = self._find_emotion(emotion_tag)
        return dict(emotion_data.get("flutter", {
            "amplitude": 0.1,
            "speed": 0.7,
        }))

    def get_transition_time(self, emotion_tag: str) -> float:
        """获取过渡时间（秒）。"""
        emotion_data = self._find_emotion(emotion_tag)
        return emotion_data.get("transition_time", 0.5)

    def get_waiting_params(self, waiting_type: str) -> dict:
        """获取 WAITING 状态的方向性参数。

        支持带编号的变体 key（如 waiting_curious_2）。
        查找顺序：精确匹配 → 去掉末尾编号再匹配 → 空字典。
        """
        waiting_data = self._find_waiting(waiting_type)
        return dict(waiting_data.get("params", {}))

    def get_waiting_transition_time(self, waiting_type: str) -> float:
        """获取 WAITING 状态的过渡时间。"""
        waiting_data = self._find_waiting(waiting_type)
        return waiting_data.get("transition_time", 0.3)

    def _find_waiting(self, waiting_type: str) -> dict:
        """查找 waiting 配置，支持变体编号 fallback。

        查找顺序：
        1. 精确匹配（如 waiting_curious_2）
        2. 去掉末尾 _数字，用基础类型匹配（如 waiting_curious）
        3. 返回空字典
        """
        # 精确匹配
        if waiting_type in self.waiting_types:
            return self.waiting_types[waiting_type]

        # fallback: 去掉末尾的 _数字
        import re
        base_type = re.sub(r'_\d+$', '', waiting_type)
        if base_type != waiting_type and base_type in self.waiting_types:
            return self.waiting_types[base_type]

        return {}

    def _find_emotion(self, emotion_tag: str) -> dict:
        """查找情感配置，支持模糊匹配。"""
        # 精确匹配
        if emotion_tag in self.emotions:
            return self.emotions[emotion_tag]

        # 中文 → 英文模糊匹配
        cn_to_en = {
            "微笑": "happy",
            "开心": "happy",
            "高兴": "happy",
            "笑": "happy",
            "难过": "sad",
            "伤心": "sad",
            "悲伤": "sad",
            "兴奋": "excited",
            "惊喜": "excited",
            "害羞": "shy",
            "脸红": "shy",
            "不好意思": "shy",
            "生气": "angry",
            "烦": "angry",
            "不满": "angry",
            "惊讶": "surprised",
            "吃惊": "surprised",
            "思考": "thinking",
            "歪头": "thinking",
            "好奇": "thinking",
            "疑惑": "confused",
            "困惑": "confused",
            "同情": "empathy",
            "关心": "empathy",
            "心疼": "empathy",
            "担心": "empathy",
            "温柔": "empathy",
            "喜欢": "love",
            "爱": "love",
            "点头": "happy",
            "摇头": "confused",
            "叹气": "sad",
            "撅嘴": "angry",
            "平静": "neutral",
            "中性": "neutral",
        }

        en_key = cn_to_en.get(emotion_tag)
        if en_key and en_key in self.emotions:
            return self.emotions[en_key]

        return self.emotions.get("neutral", {"params": {}, "modulation": {}, "flutter": {}})

    def get_all_emotion_names(self) -> list:
        """获取所有已配置的情感名称。"""
        return list(self.emotions.keys())
