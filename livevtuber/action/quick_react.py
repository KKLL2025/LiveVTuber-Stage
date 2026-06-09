"""
action/quick_react.py — 即时反应规则引擎
并行方案的第一次触发：用户输入到达时，< 5ms 快速粗分类。

不需要理解用户说了什么，只做简单的文本特征分析，
决定 WAITING 状态的方向性（角色在等待 LLM 回应时的姿态方向）。

v2 改进：
- 每种 waiting_type 有多个随机变体，避免重复感
- 变体命名规则：waiting_curious_1, waiting_curious_2, waiting_curious_3
  前端/emotion_expressions.yaml 中对应配置每个变体的参数
  若前端找不到带编号的变体，fallback 到不带编号的基础类型
"""

import random


# 情感关键词表
POSITIVE_WORDS = [
    '开心', '高兴', '喜欢', '谢谢', '哈哈', '嘻嘻', '嘿嘿',
    '好', '棒', '赞', '爱', '太好了', '真的吗', '厉害', '可爱',
    '好看', '有趣', '笑', '感谢', '不错', '漂亮', '优秀',
    '甜', '暖', '幸福', '快乐', '期待', '惊喜', '哇',
]

NEGATIVE_WORDS = [
    '难过', '烦', '累', '不想', '讨厌', '生气', '伤心',
    '害怕', '焦虑', '压力', '糟糕', '无聊', '失望', '孤独',
    '担心', '紧张', '痛', '哭', '崩溃', '不好', '差',
    '丧', '抑郁', '迷茫', '困', '头疼', '烦躁', '委屈',
]

GREETING_WORDS = [
    '你好', '嗨', '早', '晚上好', '在吗', '在不在',
    '哈喽', 'hi', 'hello', '早上好', '下午好', '嘿',
]

# 每种 waiting_type 的变体列表
# 每次触发时随机选一个，避免重复感
WAITING_VARIANTS = {
    'waiting_curious':   ['waiting_curious_1', 'waiting_curious_2', 'waiting_curious_3'],
    'waiting_excited':   ['waiting_excited_1', 'waiting_excited_2'],
    'waiting_concerned': ['waiting_concerned_1', 'waiting_concerned_2'],
    'waiting_attentive': ['waiting_attentive_1', 'waiting_attentive_2'],
    'waiting_alert':     ['waiting_alert_1', 'waiting_alert_2'],
    'waiting_neutral':   ['waiting_neutral_1', 'waiting_neutral_2', 'waiting_neutral_3'],
}


def quick_react(user_input: str, last_emotion: str = "neutral") -> str:
    """快速粗分类用户输入，返回 waiting_type（含随机变体编号）。

    Args:
        user_input: 用户输入的文本
        last_emotion: 角色上一轮的情感标签（可用于连续性判断）

    Returns:
        waiting_type 字符串（如 waiting_curious_2），
        前端根据此值调整 WAITING 状态的表现。
        如果前端找不到带编号的变体，应 fallback 到基础类型。
    """
    text = user_input.strip()

    # 文本特征提取
    has_question = '？' in text or '?' in text
    has_exclaim = '！' in text or '!' in text
    is_short = len(text) < 15
    is_long = len(text) > 80

    has_positive = any(w in text for w in POSITIVE_WORDS)
    has_negative = any(w in text for w in NEGATIVE_WORDS)
    has_greeting = any(w in text for w in GREETING_WORDS)

    # 分类规则（优先级从高到低）
    if has_greeting and is_short:
        base_type = 'waiting_excited'        # 打招呼 → 开心迎接

    elif has_question:
        base_type = 'waiting_curious'        # 提问 → 好奇

    elif has_exclaim and has_positive:
        base_type = 'waiting_excited'        # 积极感叹 → 兴奋

    elif has_negative:
        base_type = 'waiting_concerned'      # 负面情绪 → 关心

    elif is_long:
        base_type = 'waiting_attentive'      # 长文本 → 认真倾听

    elif is_short and has_exclaim:
        base_type = 'waiting_alert'          # 短句感叹 → 警觉

    else:
        base_type = 'waiting_neutral'        # 默认 → 普通等待

    # 从变体列表中随机选一个
    variants = WAITING_VARIANTS.get(base_type, [base_type])
    return random.choice(variants)
