"""
Step 1.12 Semantic Memory 测试脚本
运行: python tests/test_step1_12.py
"""

import os
import sys
import shutil

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from core.models import UserTrait
from core.memory.semantic import SemanticMemory

TEST_DIR = os.path.join(os.path.dirname(__file__), "test_sem_tmp")


def make_test_sm(test_name: str) -> SemanticMemory:
    """每个测试用独立的 profile 文件。"""
    path = os.path.join(TEST_DIR, f"{test_name}_profile.md")
    return SemanticMemory(profile_path=path)


def cleanup():
    if os.path.exists(TEST_DIR):
        shutil.rmtree(TEST_DIR)


@pytest.fixture(autouse=True, scope="module")
def clean_test_storage():
    """Keep repeated pytest runs independent from prior test artifacts."""
    cleanup()
    yield
    cleanup()


# ========== 测试 ==========


def test_init_creates_file():
    """初始化时自动创建文件"""
    sm = make_test_sm("init")
    assert os.path.exists(sm.profile_path), "应自动创建 profile 文件"
    content = sm.load()
    assert "# 用户画像" in content
    assert "## 基本信息" in content
    assert "总对话次数: 0" in content
    print("  pass test_init_creates_file")


def test_load():
    """读取文件内容"""
    sm = make_test_sm("load")
    content = sm.load()
    assert len(content) > 50, "初始文件应有内容"
    assert "[未知]" in content, "初始称呼应为[未知]"
    print("  pass test_load")


def test_update_facts_existing_key():
    """更新已有的基本信息字段"""
    sm = make_test_sm("facts_exist")
    sm.update_facts({"称呼": "小明"})
    content = sm.load()
    assert "小明" in content, "称呼应被更新"
    assert "[未知]" not in content, "旧值应被替换"
    print("  pass test_update_facts_existing_key")


def test_update_facts_new_key():
    """添加新的基本信息字段"""
    sm = make_test_sm("facts_new")
    sm.update_facts({"专业": "自动化", "爱好": "动漫"})
    content = sm.load()
    assert "自动化" in content
    assert "动漫" in content
    # 新字段应在基本信息 section 中
    basic_section = content.split("## 已发现的特质")[0]
    assert "专业" in basic_section, "新字段应在基本信息section中"
    print("  pass test_update_facts_new_key")


def test_update_facts_multiple_calls():
    """多次更新不会破坏格式"""
    sm = make_test_sm("facts_multi")
    sm.update_facts({"称呼": "小明"})
    sm.update_facts({"专业": "自动化"})
    sm.update_facts({"称呼": "阿明"})  # 再次更新称呼
    content = sm.load()
    assert "阿明" in content, "称呼应更新为最新值"
    assert "小明" not in content, "旧称呼应被替换"
    assert "自动化" in content, "专业不应丢失"
    # 验证整体格式未被破坏
    assert "## 基本信息" in content
    assert "## 已发现的特质" in content
    assert "## 角色对用户的整体认知" in content
    assert "## 交互统计" in content
    print("  pass test_update_facts_multiple_calls")


def test_add_trait_first():
    """添加第一个特质（替换暂无占位符）"""
    sm = make_test_sm("trait_first")
    trait = UserTrait(
        trait="善于倾听",
        evidence=["认真听角色分享烘焙故事并安慰"],
        discovery_date="2025-03-20",
        confidence=0.5,
        mentioned_count=0,
    )
    sm.add_trait(trait)
    content = sm.load()
    assert "善于倾听" in content
    assert "（暂无）" not in content, "暂无占位符应被移除"
    assert "0.5" in content, "置信度应写入"
    assert "烘焙" in content, "证据应写入"
    print("  pass test_add_trait_first")


def test_add_trait_multiple():
    """添加多个特质"""
    sm = make_test_sm("trait_multi")
    sm.add_trait(UserTrait(trait="善于倾听", evidence=["证据A"],
                           confidence=0.5, discovery_date="2025-03-20"))
    sm.add_trait(UserTrait(trait="有责任心", evidence=["证据B"],
                           confidence=0.6, discovery_date="2025-03-25"))
    content = sm.load()
    assert "善于倾听" in content
    assert "有责任心" in content
    traits = sm.get_traits()
    assert len(traits) == 2, f"应有2个特质，实际: {traits}"
    print("  pass test_add_trait_multiple")


def test_update_existing_trait():
    """更新已有特质的置信度和证据"""
    sm = make_test_sm("trait_update")
    sm.add_trait(UserTrait(trait="善于倾听", evidence=["证据A"],
                           confidence=0.5, discovery_date="2025-03-20"))
    # 更新：提高置信度，添加新证据
    sm.add_trait(UserTrait(trait="善于倾听", evidence=["证据A", "证据B"],
                           confidence=0.8, discovery_date="2025-03-20",
                           mentioned_count=2))
    content = sm.load()
    assert "0.8" in content, "置信度应更新为0.8"
    assert "证据B" in content, "新证据应被添加"
    assert "2次" in content, "已表达欣赏应更新"
    # 应只有一个"善于倾听"标题
    assert content.count("### 善于倾听") == 1, "不应重复添加"
    print("  pass test_update_existing_trait")


def test_update_perception():
    """更新角色对用户的整体认知"""
    sm = make_test_sm("perception")
    new_text = "ta是一个温暖而认真的人，虽然有时候会焦虑。"
    sm.update_perception(new_text)
    content = sm.load()
    assert "温暖而认真" in content
    assert "新认识的朋友" not in content, "旧认知应被替换"
    # 其他 section 不受影响
    assert "## 基本信息" in content
    assert "## 交互统计" in content
    print("  pass test_update_perception")


def test_increment_interaction_count():
    """对话次数递增"""
    sm = make_test_sm("count")
    assert sm.get_interaction_count() == 0
    sm.increment_interaction_count()
    assert sm.get_interaction_count() == 1
    sm.increment_interaction_count()
    sm.increment_interaction_count()
    assert sm.get_interaction_count() == 3
    content = sm.load()
    assert "总对话次数: 3" in content
    # 最近活跃应被更新
    assert "最近活跃: " in content
    assert "无" not in content.split("最近活跃")[-1], "最近活跃不应为无"
    print("  pass test_increment_interaction_count")


def test_get_traits():
    """获取特质列表"""
    sm = make_test_sm("get_traits")
    assert sm.get_traits() == [], "初始应无特质"
    sm.add_trait(UserTrait(trait="善于倾听", evidence=["x"], confidence=0.5))
    sm.add_trait(UserTrait(trait="幽默感", evidence=["y"], confidence=0.4))
    traits = sm.get_traits()
    assert "善于倾听" in traits
    assert "幽默感" in traits
    print("  pass test_get_traits")


def test_full_workflow():
    """完整工作流：模拟多次对话后的 profile 状态"""
    sm = make_test_sm("workflow")

    # 第1次对话后
    sm.update_facts({"称呼": "小杜"})
    sm.increment_interaction_count()

    # 第3次对话后发现特质
    sm.increment_interaction_count()
    sm.increment_interaction_count()
    sm.add_trait(UserTrait(trait="善于倾听", evidence=["认真听故事"],
                           confidence=0.4, discovery_date="2025-03-20"))

    # 第5次对话后更新认知
    sm.increment_interaction_count()
    sm.increment_interaction_count()
    sm.update_perception("ta是一个认真但容易焦虑的人。")
    sm.update_facts({"身份": "大学生", "专业": "自动化"})

    # 验证最终状态
    content = sm.load()
    assert sm.get_interaction_count() == 5
    assert "小杜" in content
    assert "大学生" in content
    assert "善于倾听" in content
    assert "认真但容易焦虑" in content
    # 整体格式完整
    sections = ["用户画像", "基本信息", "已发现的特质",
                "角色对用户的整体认知", "交互统计"]
    for s in sections:
        assert s in content, f"应包含 section: {s}"

    print("  pass test_full_workflow")


# ========== 主入口 ==========

if __name__ == "__main__":
    cleanup()

    tests = [
        test_init_creates_file,
        test_load,
        test_update_facts_existing_key,
        test_update_facts_new_key,
        test_update_facts_multiple_calls,
        test_add_trait_first,
        test_add_trait_multiple,
        test_update_existing_trait,
        test_update_perception,
        test_increment_interaction_count,
        test_get_traits,
        test_full_workflow,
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
        print("全部通过! Step 1.12 完成")
