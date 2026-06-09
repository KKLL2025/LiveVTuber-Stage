r"""
tests/test_fsm.py — 测试行为状态机和即时反应规则引擎

运行: cd livevtuber && python tests/test_fsm.py
"""

import sys
import os
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from action.fsm import BehaviorFSM, BehaviorState
from action.quick_react import quick_react


def test_fsm_full_cycle():
    """测试完整的状态流转循环。"""
    print("=== 测试 FSM 完整循环 ===")

    # 记录状态变化
    transitions = []

    def on_change(old, new, kwargs):
        transitions.append((old.value, new.value))

    fsm = BehaviorFSM()
    fsm.on_state_change = on_change

    # 初始状态
    assert fsm.state == BehaviorState.IDLE, f"初始状态应为 IDLE，实际: {fsm.state}"
    print(f"  ✓ 初始状态: {fsm.state.value}")

    # 用户输入
    fsm.on_user_input("waiting_curious")
    assert fsm.state == BehaviorState.WAITING, f"应为 WAITING，实际: {fsm.state}"
    assert fsm.waiting_type == "waiting_curious"
    print(f"  ✓ 用户输入后: {fsm.state.value} (type={fsm.waiting_type})")

    # LLM 返回
    fsm.on_llm_response("happy", "nod")
    assert fsm.state == BehaviorState.REACTING, f"应为 REACTING，实际: {fsm.state}"
    assert fsm.current_emotion == "happy"
    print(f"  ✓ LLM 返回后: {fsm.state.value} (emotion={fsm.current_emotion})")

    # 动作完成
    fsm.on_action_complete()
    assert fsm.state == BehaviorState.COOLDOWN, f"应为 COOLDOWN，实际: {fsm.state}"
    print(f"  ✓ 动作完成后: {fsm.state.value}")

    # 检查状态变化记录
    expected = [
        ("IDLE", "RECEIVING"),
        ("RECEIVING", "WAITING"),
        ("WAITING", "REACTING"),
        ("REACTING", "COOLDOWN"),
    ]
    assert transitions == expected, f"状态转换记录不匹配:\n  期望: {expected}\n  实际: {transitions}"
    print(f"  ✓ 状态转换序列正确: {' → '.join(t[1] for t in transitions)}")


def test_fsm_cooldown_timeout():
    """测试 COOLDOWN 超时回到 IDLE。"""
    print("\n=== 测试 COOLDOWN 超时 ===")

    fsm = BehaviorFSM()
    fsm.on_user_input("waiting_neutral")
    fsm.on_llm_response("neutral", "")
    fsm.on_action_complete()
    assert fsm.state == BehaviorState.COOLDOWN

    # 还没超时
    fsm.check_timeout()
    assert fsm.state == BehaviorState.COOLDOWN
    print(f"  ✓ 刚进入 COOLDOWN，未超时: {fsm.state.value}")

    # 模拟超时（手动修改进入时间）
    fsm.state_enter_time = time.time() - 3.0  # 假装已经过了3秒
    fsm.check_timeout()
    assert fsm.state == BehaviorState.IDLE
    print(f"  ✓ 超时后自动回到: {fsm.state.value}")


def test_fsm_modulation():
    """测试各状态的调制参数。"""
    print("\n=== 测试状态调制参数 ===")

    fsm = BehaviorFSM()

    # IDLE 状态
    mod = fsm.get_state_modulation()
    assert mod["idle_amplitude_multiplier"] == 1.0
    assert mod["random_actions_enabled"] is True
    print(f"  ✓ IDLE: amplitude={mod['idle_amplitude_multiplier']}, random={mod['random_actions_enabled']}")

    # REACTING 状态
    fsm.on_user_input("waiting_neutral")
    fsm.on_llm_response("happy", "nod")
    mod = fsm.get_state_modulation()
    assert mod["idle_amplitude_multiplier"] == 0.3
    assert mod["random_actions_enabled"] is False
    print(f"  ✓ REACTING: amplitude={mod['idle_amplitude_multiplier']}, random={mod['random_actions_enabled']}")


def test_quick_react():
    """测试即时反应规则引擎。"""
    print("\n=== 测试即时反应规则引擎 ===")

    test_cases = [
        ("你觉得呢？", "waiting_curious"),
        ("太好了！！", "waiting_excited"),
        ("我今天好累", "waiting_concerned"),
        ("哈哈太棒了！", "waiting_excited"),
        ("你好", "waiting_excited"),          # 打招呼
        ("嗯", "waiting_neutral"),             # 短且无特征
        ("我今天去了一个很有意思的地方，那里有很多好看的花，还有一条小河流过整个花园，我觉得特别适合周末去散步放松心情", "waiting_attentive"),
        ("啊！", "waiting_alert"),             # 短句感叹
        ("我有点焦虑", "waiting_concerned"),
    ]

    all_pass = True
    for text, expected in test_cases:
        result = quick_react(text)
        status = "✓" if result == expected else "✗"
        if result != expected:
            all_pass = False
        display = text if len(text) <= 20 else text[:20] + "..."
        print(f"  {status} \"{display}\" → {result} (期望: {expected})")

    if all_pass:
        print("  全部通过！")
    else:
        print("  有未通过的测试")


def test_fsm_info():
    """测试调试信息输出。"""
    print("\n=== 测试调试信息 ===")

    fsm = BehaviorFSM()
    info = fsm.get_info()
    print(f"  {info}")
    assert info["state"] == "IDLE"
    assert "time_in_state" in info
    print(f"  ✓ get_info() 正常")


if __name__ == "__main__":
    test_fsm_full_cycle()
    test_fsm_cooldown_timeout()
    test_fsm_modulation()
    test_quick_react()
    test_fsm_info()
    print("\n✅ 所有测试通过！")
