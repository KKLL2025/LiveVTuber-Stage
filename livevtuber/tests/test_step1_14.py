"""
Step 1.14 关系引擎测试脚本
运行: python tests/test_step1_14.py
"""

import os
import sys
import shutil

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

import chromadb
from core.models import (
    RelationshipPhase, ArchitectureInput, LLMOutput, UserTrait
)
from core.relationship.phase import RelationshipManager
from core.relationship.trait_discovery import TraitDiscovery
from core.relationship.updater import RelationshipUpdater
from core.memory.semantic import SemanticMemory

TEST_DIR = os.path.join(os.path.dirname(__file__), "test_rel_tmp")


def cleanup():
    if os.path.exists(TEST_DIR):
        shutil.rmtree(TEST_DIR)


@pytest.fixture(autouse=True, scope="module")
def clean_test_storage():
    """Keep repeated pytest runs independent from prior test artifacts."""
    cleanup()
    yield
    cleanup()


def make_manager(name: str, behavior_params=None) -> RelationshipManager:
    path = os.path.join(TEST_DIR, f"{name}_state.md")
    return RelationshipManager(state_path=path, behavior_params=behavior_params)


def make_semantic(name: str) -> SemanticMemory:
    path = os.path.join(TEST_DIR, f"{name}_profile.md")
    return SemanticMemory(profile_path=path)


# ========== RelationshipManager 测试 ==========


def test_manager_init():
    """初始化应为好奇期"""
    rm = make_manager("init")
    assert rm.get_current_phase() == RelationshipPhase.CURIOSITY
    assert rm.get_phase_progress() == 0.0
    assert rm.total_interactions == 0
    print("  pass test_manager_init")


def test_manager_save_and_load():
    """保存后重新加载，状态一致"""
    rm = make_manager("saveload")
    rm.phase = RelationshipPhase.FAMILIARITY
    rm.phase_progress = 0.35
    rm.total_interactions = 12
    rm.discovered_traits = 2
    rm.dependency["情感依赖"] = 0.15
    rm.save_state()

    # 重新加载
    rm2 = RelationshipManager(state_path=rm.state_path)
    assert rm2.get_current_phase() == RelationshipPhase.FAMILIARITY
    assert abs(rm2.phase_progress - 0.35) < 0.01
    assert rm2.total_interactions == 12
    assert rm2.discovered_traits == 2
    assert abs(rm2.dependency["情感依赖"] - 0.15) < 0.01
    print("  pass test_manager_save_and_load")


def test_manager_no_advance_below_threshold():
    """门槛未达不应转换"""
    rm = make_manager("no_advance")
    rm.total_interactions = 3  # 不够5次
    rm.phase_progress = 0.9   # 进度够了
    assert rm.check_and_advance() == False
    assert rm.get_current_phase() == RelationshipPhase.CURIOSITY
    print("  pass test_manager_no_advance_below_threshold")


def test_manager_no_advance_below_progress():
    """进度不够不应转换"""
    rm = make_manager("no_progress")
    rm.total_interactions = 10  # 互动够了
    rm.phase_progress = 0.5    # 进度不够0.8
    assert rm.check_and_advance() == False
    print("  pass test_manager_no_advance_below_progress")


def test_manager_advance_curiosity_to_familiarity():
    """好奇期 → 熟悉期"""
    rm = make_manager("advance_cf")
    rm.total_interactions = 5
    rm.phase_progress = 0.85
    assert rm.check_and_advance() == True
    assert rm.get_current_phase() == RelationshipPhase.FAMILIARITY
    assert rm.phase_progress == 0.0  # 进度重置
    print("  pass test_manager_advance_curiosity_to_familiarity")


def test_manager_advance_familiarity_to_trust():
    """熟悉期 → 信任期（需要2特质）"""
    rm = make_manager("advance_ft")
    rm.phase = RelationshipPhase.FAMILIARITY
    rm.total_interactions = 15
    rm.discovered_traits = 2
    rm.phase_progress = 0.85
    assert rm.check_and_advance() == True
    assert rm.get_current_phase() == RelationshipPhase.TRUST
    print("  pass test_manager_advance_familiarity_to_trust")


def test_manager_advance_needs_traits():
    """熟悉→信任需要2个特质"""
    rm = make_manager("need_traits")
    rm.phase = RelationshipPhase.FAMILIARITY
    rm.total_interactions = 20
    rm.discovered_traits = 1  # 只有1个，不够2个
    rm.phase_progress = 0.9
    assert rm.check_and_advance() == False
    assert rm.get_current_phase() == RelationshipPhase.FAMILIARITY
    print("  pass test_manager_advance_needs_traits")


def test_manager_deep_bond_is_terminal():
    """深层纽带是终态"""
    rm = make_manager("terminal")
    rm.phase = RelationshipPhase.DEEP_BOND
    rm.total_interactions = 100
    rm.phase_progress = 1.0
    assert rm.check_and_advance() == False
    print("  pass test_manager_deep_bond_is_terminal")


def test_manager_with_behavior_params():
    """传入behavior_params后save应包含行为参数"""
    params = {
        "curiosity": {
            "语气": "礼貌、略带俏皮",
            "称呼": "你",
            "主动性": "被动为主",
            "自我暴露": "只分享表面信息",
            "对用户态度": "友善但克制",
            "特殊行为": "偶尔展现意外特质",
        }
    }
    rm = make_manager("behavior", behavior_params=params)
    rm.save_state()
    content = rm._read_file()
    assert "礼貌" in content
    assert "友善但克制" in content
    print("  pass test_manager_with_behavior_params")


# ========== TraitDiscovery 测试 ==========


def test_trait_no_signals():
    """无信号不应确认特质"""
    sm = make_semantic("trait_none")
    td = TraitDiscovery(sm)
    result = td.check_signals([])
    assert result == []
    assert td.get_confirmed_count() == 0
    print("  pass test_trait_no_signals")


def test_trait_accumulate_signals():
    """信号累积但不足3个不确认"""
    sm = make_semantic("trait_accum")
    td = TraitDiscovery(sm)
    td.check_signals(["认真听别人说话"])  # 匹配 善于倾听
    td.check_signals(["耐心听角色倾诉"])  # 匹配 善于倾听
    assert td.get_confirmed_count() == 0
    assert td.get_pending_summary().get("善于倾听", 0) == 2
    print("  pass test_trait_accumulate_signals")


def test_trait_confirm_after_threshold():
    """积累3个信号后确认"""
    sm = make_semantic("trait_confirm")
    td = TraitDiscovery(sm)
    td.check_signals(["认真听别人说话"])
    td.check_signals(["耐心听角色分享"])
    newly = td.check_signals(["善于倾听的表现"])
    assert "善于倾听" in newly
    assert td.get_confirmed_count() == 1
    # 应写入 semantic memory
    content = sm.load()
    assert "善于倾听" in content
    print("  pass test_trait_confirm_after_threshold")


def test_trait_multiple_traits():
    """同时积累多个特质"""
    sm = make_semantic("trait_multi")
    td = TraitDiscovery(sm)
    # 3个倾听信号
    td.check_signals(["认真听", "耐心听", "善于倾听"])
    # 3个责任心信号
    td.check_signals(["有责任心", "负责任", "有担当"])
    assert td.get_confirmed_count() == 2
    traits = [t.trait for t in td.get_all_confirmed()]
    assert "善于倾听" in traits
    assert "有责任心" in traits
    print("  pass test_trait_multiple_traits")


def test_trait_no_duplicate_confirm():
    """已确认的特质不重复确认"""
    sm = make_semantic("trait_nodup")
    td = TraitDiscovery(sm)
    td.check_signals(["善于倾听", "认真听", "耐心听"])  # 确认
    td.check_signals(["善于倾听", "又认真听了"])  # 再次发送
    assert td.get_confirmed_count() == 1
    print("  pass test_trait_no_duplicate_confirm")


def test_trait_unrecognized_signal():
    """无法匹配的信号应被忽略"""
    sm = make_semantic("trait_unknown")
    td = TraitDiscovery(sm)
    td.check_signals(["莫名其妙的信号", "完全看不懂"])
    assert td.get_confirmed_count() == 0
    assert td.get_pending_summary() == {}
    print("  pass test_trait_unrecognized_signal")


def test_trait_express():
    """get_trait_to_express 基本测试"""
    sm = make_semantic("trait_express")
    td = TraitDiscovery(sm)
    td.check_signals(["善于倾听", "认真听", "耐心听"])
    # 由于有30%随机性，多试几次
    expressed = False
    for _ in range(30):
        t = td.get_trait_to_express()
        if t is not None:
            expressed = True
            assert t.trait == "善于倾听"
            break
    # 30次应该至少触发一次（概率极高）
    assert expressed, "30次调用应至少触发一次表达"
    print("  pass test_trait_express")


# ========== RelationshipUpdater 测试 ==========


def test_updater_basic():
    """基本更新：进度和计数应增长"""
    rm = make_manager("updater_basic")
    updater = RelationshipUpdater(rm)

    updater.update_after_turn(
        ArchitectureInput(text="你好呀", voice_emotion="happy"),
        LLMOutput(response_text="你好", emotion_tag="微笑", action_tag="微笑")
    )

    assert rm.total_interactions == 1
    assert rm.get_phase_progress() > 0
    assert rm.dependency["习惯依赖"] > 0
    print("  pass test_updater_basic")


def test_updater_multiple_turns():
    """多轮更新后进度持续增长"""
    rm = make_manager("updater_multi")
    updater = RelationshipUpdater(rm)

    for i in range(10):
        updater.update_after_turn(
            ArchitectureInput(text="你好", voice_emotion="happy"),
            LLMOutput(response_text="...", emotion_tag="微笑", action_tag="微笑")
        )

    assert rm.total_interactions == 10
    assert rm.get_phase_progress() > 0.05  # 10轮应该有明显进度
    print("  pass test_updater_multiple_turns")


def test_updater_deep_conversation():
    """深度对话应额外加进度"""
    rm1 = make_manager("updater_shallow")
    rm2 = make_manager("updater_deep")
    up1 = RelationshipUpdater(rm1)
    up2 = RelationshipUpdater(rm2)

    # 普通对话
    up1.update_after_turn(
        ArchitectureInput(text="今天天气不错", voice_emotion="neutral"),
        LLMOutput(response_text="是啊", emotion_tag="微笑", action_tag="微笑")
    )
    # 深度对话
    up2.update_after_turn(
        ArchitectureInput(text="我害怕让爸妈失望", voice_emotion="sad"),
        LLMOutput(response_text="你很有责任心", emotion_tag="关心", action_tag="安慰",
                  memory_hints=["深度对话", "用户敞开心扉"])
    )

    assert rm2.get_phase_progress() > rm1.get_phase_progress(), \
        "深度对话进度应高于普通对话"
    assert rm2.deep_conversations == 1
    assert rm1.deep_conversations == 0
    print("  pass test_updater_deep_conversation")


def test_updater_triggers_advance():
    """updater 应在条件满足时触发阶段转换"""
    rm = make_manager("updater_advance")
    updater = RelationshipUpdater(rm)

    # 手动设置接近转换的状态
    rm.total_interactions = 4
    rm.phase_progress = 0.79

    # 一轮深度+正向对话，应足够推过0.8
    updater.update_after_turn(
        ArchitectureInput(text="我害怕考试挂科让爸妈失望", voice_emotion="happy"),
        LLMOutput(response_text="...", emotion_tag="关心", action_tag="安慰",
                  memory_hints=["深度对话"])
    )

    # 总互动次数到5，进度应超过0.8 → 触发转换
    assert rm.get_current_phase() == RelationshipPhase.FAMILIARITY, \
        f"应已转换到熟悉期，实际: {rm.get_current_phase().value}"
    print("  pass test_updater_triggers_advance")


def test_updater_state_persists():
    """更新后的状态应持久化到文件"""
    path = os.path.join(TEST_DIR, "persist_state.md")
    rm = RelationshipManager(state_path=path)
    updater = RelationshipUpdater(rm)

    updater.update_after_turn(
        ArchitectureInput(text="你好", voice_emotion="neutral"),
        LLMOutput(response_text="hi", emotion_tag="微笑", action_tag="微笑")
    )

    # 重新从文件加载
    rm2 = RelationshipManager(state_path=path)
    assert rm2.total_interactions == 1
    assert rm2.get_phase_progress() > 0
    print("  pass test_updater_state_persists")


# ========== 主入口 ==========

if __name__ == "__main__":
    cleanup()

    tests = [
        # RelationshipManager
        test_manager_init,
        test_manager_save_and_load,
        test_manager_no_advance_below_threshold,
        test_manager_no_advance_below_progress,
        test_manager_advance_curiosity_to_familiarity,
        test_manager_advance_familiarity_to_trust,
        test_manager_advance_needs_traits,
        test_manager_deep_bond_is_terminal,
        test_manager_with_behavior_params,
        # TraitDiscovery
        test_trait_no_signals,
        test_trait_accumulate_signals,
        test_trait_confirm_after_threshold,
        test_trait_multiple_traits,
        test_trait_no_duplicate_confirm,
        test_trait_unrecognized_signal,
        test_trait_express,
        # RelationshipUpdater
        test_updater_basic,
        test_updater_multiple_turns,
        test_updater_deep_conversation,
        test_updater_triggers_advance,
        test_updater_state_persists,
    ]

    passed = 0
    failed = 0
    for test_fn in tests:
        try:
            test_fn()
            passed += 1
        except Exception as e:
            print(f"  FAIL {test_fn.__name__}: {e}")
            import traceback
            traceback.print_exc()
            failed += 1

    cleanup()

    print(f"\n{'='*40}")
    print(f"结果: {passed} 通过, {failed} 失败 / 共 {passed + failed}")
    if failed == 0:
        print("全部通过! Step 1.14 完成")
