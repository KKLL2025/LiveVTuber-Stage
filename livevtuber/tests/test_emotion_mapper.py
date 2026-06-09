r"""
tests/test_emotion_mapper.py — 测试情感映射器

运行: cd livevtuber && python tests/test_emotion_mapper.py
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from action.emotion_mapper import EmotionMapper


def test_basic():
    print("=== 测试基础映射 ===")
    mapper = EmotionMapper()

    # 英文精确匹配
    params = mapper.get_target_params("happy")
    assert params["mouth_form"] == 1.02, f"happy mouth_form 应为 1.02，实际: {params.get('mouth_form')}"
    assert params["eye_r_smile"] == 0.9
    print(f"  ✓ happy: {params}")

    mod = mapper.get_modulation("happy")
    assert mod["idle_amplitude"] == 1.3
    print(f"  ✓ happy modulation: {mod}")

    t = mapper.get_transition_time("happy")
    assert t == 0.2
    print(f"  ✓ happy transition: {t}s")


def test_chinese_mapping():
    print("\n=== 测试中文模糊匹配 ===")
    mapper = EmotionMapper()

    test_cases = [
        ("微笑", "happy"),
        ("思考", "thinking"),
        ("歪头", "thinking"),
        ("害羞", "shy"),
        ("生气", "angry"),
        ("点头", "happy"),
        ("关心", "empathy"),
        ("平静", "neutral"),
    ]

    for cn_tag, expected_en in test_cases:
        params = mapper.get_target_params(cn_tag)
        expected_params = mapper.get_target_params(expected_en)
        match = params == expected_params
        status = "✓" if match else "✗"
        print(f"  {status} \"{cn_tag}\" → 映射到 \"{expected_en}\"")
        if not match:
            print(f"      期望: {expected_params}")
            print(f"      实际: {params}")


def test_unknown_fallback():
    print("\n=== 测试未知情感回退到 neutral ===")
    mapper = EmotionMapper()

    params = mapper.get_target_params("不存在的情感")
    neutral_params = mapper.get_target_params("neutral")
    assert params == neutral_params, "未知情感应回退到 neutral"
    print(f"  ✓ 未知情感回退到 neutral: {params}")


def test_waiting():
    print("\n=== 测试 WAITING 参数 ===")
    mapper = EmotionMapper()

    for wt in ["waiting_curious", "waiting_excited", "waiting_concerned",
               "waiting_attentive", "waiting_alert", "waiting_neutral"]:
        params = mapper.get_waiting_params(wt)
        t = mapper.get_waiting_transition_time(wt)
        print(f"  ✓ {wt}: {params} ({t}s)")

    # 未知类型返回空
    params = mapper.get_waiting_params("waiting_unknown")
    assert params == {}, f"未知 waiting_type 应返回空字典，实际: {params}"
    print(f"  ✓ 未知 waiting_type 返回空")


if __name__ == "__main__":
    test_basic()
    test_chinese_mapping()
    test_unknown_fallback()
    test_waiting()
    print("\n✅ 所有测试通过！")
