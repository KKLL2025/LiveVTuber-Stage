"""
Step 1.13 Memory Consolidator 测试脚本

运行: python tests/test_step1_13.py

分两部分：
- 离线测试：不调用 DeepSeek API，测试解析和写入逻辑
- 在线测试：调用真实 API，测试完整流程（需要 .env 中有 API Key）
"""

import os
import sys
import json
import shutil
import asyncio

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

import chromadb
from core.models import Message, Episode
from core.memory.episodic import EpisodicMemory
from core.memory.semantic import SemanticMemory
from core.memory.consolidator import MemoryConsolidator

TEST_DIR = os.path.join(os.path.dirname(__file__), "test_consol_tmp")


def make_test_env(test_name: str):
    """创建独立的测试环境，返回 (consolidator, episodic, semantic)。"""
    base = os.path.join(TEST_DIR, test_name)
    memory_dir = os.path.join(base, "memory")
    profile_path = os.path.join(base, "profile.md")

    client = chromadb.Client()  # 内存模式
    episodic = EpisodicMemory(
        memory_dir=memory_dir,
        collection_name=f"test_{test_name}",
        chroma_client=client,
    )
    semantic = SemanticMemory(profile_path=profile_path)
    consolidator = MemoryConsolidator(episodic=episodic, semantic=semantic)

    return consolidator, episodic, semantic


def cleanup():
    if os.path.exists(TEST_DIR):
        shutil.rmtree(TEST_DIR)


@pytest.fixture(autouse=True, scope="module")
def clean_test_storage():
    """Keep repeated pytest runs independent from prior test artifacts."""
    cleanup()
    yield
    cleanup()


# ========== 离线测试（不调 API） ==========


def test_empty_conversation():
    """空对话应返回空结果"""
    consol, ep, sm = make_test_env("empty")
    result = asyncio.run(consol.consolidate([]))
    assert result["key_events"] == []
    assert result["user_facts"] == {}
    assert result["conversation_summary"] == ""
    print("  pass test_empty_conversation")


def test_format_conversation():
    """测试对话格式化"""
    consol, _, _ = make_test_env("format")
    messages = [
        Message(role="user", content="你好", emotion="happy"),
        Message(role="assistant", content="你好呀", emotion="微笑"),
        Message(role="user", content="今天天气不错"),
    ]
    text = consol._format_conversation(messages)
    assert "用户 [happy]: 你好" in text
    assert "角色 [微笑]: 你好呀" in text
    assert "用户: 今天天气不错" in text
    print("  pass test_format_conversation")


def test_parse_valid_json():
    """测试解析正常的JSON"""
    consol, _, _ = make_test_env("parse_valid")
    raw = json.dumps({
        "key_events": [{"summary": "用户分享考试压力", "emotion": "sad", "tags": ["考试"]}],
        "user_facts": {"专业": "自动化"},
        "trait_signals": ["有责任心"],
        "conversation_summary": "用户聊了考试压力",
        "relationship_quality": 0.3
    }, ensure_ascii=False)
    result = consol._parse_extraction_result(raw)
    assert len(result["key_events"]) == 1
    assert result["key_events"][0]["summary"] == "用户分享考试压力"
    assert result["user_facts"]["专业"] == "自动化"
    assert "有责任心" in result["trait_signals"]
    assert result["relationship_quality"] == 0.3
    print("  pass test_parse_valid_json")


def test_parse_markdown_wrapped_json():
    """测试解析被 markdown 代码块包裹的 JSON"""
    consol, _, _ = make_test_env("parse_md")
    raw = '```json\n{"key_events": [], "user_facts": {}, "trait_signals": [], "conversation_summary": "闲聊", "relationship_quality": 0.1}\n```'
    result = consol._parse_extraction_result(raw)
    assert result["conversation_summary"] == "闲聊"
    assert result["relationship_quality"] == 0.1
    print("  pass test_parse_markdown_wrapped_json")


def test_parse_with_extra_text():
    """测试LLM在JSON前后加了废话的情况"""
    consol, _, _ = make_test_env("parse_extra")
    raw = '好的，以下是分析结果：\n{"key_events": [{"summary": "test", "emotion": "happy", "tags": []}], "user_facts": {}, "trait_signals": [], "conversation_summary": "test", "relationship_quality": 0.0}\n希望对你有帮助！'
    result = consol._parse_extraction_result(raw)
    assert len(result["key_events"]) == 1
    assert result["key_events"][0]["summary"] == "test"
    print("  pass test_parse_with_extra_text")


def test_parse_malformed_returns_empty():
    """完全无法解析时返回空结果"""
    consol, _, _ = make_test_env("parse_bad")
    result = consol._parse_extraction_result("这根本不是JSON啊")
    assert result["key_events"] == []
    assert result["conversation_summary"] == ""
    print("  pass test_parse_malformed_returns_empty")


def test_validate_missing_fields():
    """缺少字段时自动补全"""
    consol, _, _ = make_test_env("validate")
    # 只有部分字段
    raw = json.dumps({"conversation_summary": "聊了聊天气"})
    result = consol._parse_extraction_result(raw)
    assert result["key_events"] == []
    assert result["user_facts"] == {}
    assert result["trait_signals"] == []
    assert result["conversation_summary"] == "聊了聊天气"
    assert result["relationship_quality"] == 0.0
    print("  pass test_validate_missing_fields")


def test_validate_clamps_quality():
    """relationship_quality 应被限制在 -1 到 1"""
    consol, _, _ = make_test_env("clamp")
    raw = json.dumps({"relationship_quality": 5.0, "key_events": [], "user_facts": {}, "trait_signals": [], "conversation_summary": ""})
    result = consol._parse_extraction_result(raw)
    assert result["relationship_quality"] == 1.0
    raw2 = json.dumps({"relationship_quality": -3.0, "key_events": [], "user_facts": {}, "trait_signals": [], "conversation_summary": ""})
    result2 = consol._parse_extraction_result(raw2)
    assert result2["relationship_quality"] == -1.0
    print("  pass test_validate_clamps_quality")


def test_save_to_episodic():
    """测试写入episodic memory"""
    consol, episodic, _ = make_test_env("save_ep")
    fake_result = {
        "key_events": [
            {"summary": "用户分享了考试压力", "emotion": "sad", "tags": ["考试", "压力"]},
            {"summary": "用户推荐了一部动漫", "emotion": "happy", "tags": ["动漫"]},
        ],
        "user_facts": {},
        "trait_signals": ["有责任心"],
        "conversation_summary": "聊了考试和动漫",
        "relationship_quality": 0.3,
    }
    consol._save_to_episodic(fake_result)
    assert episodic.collection.count() == 2, f"应写入2条，实际{episodic.collection.count()}"
    results = episodic.query("考试", top_k=1)
    assert len(results) >= 1
    print("  pass test_save_to_episodic")


def test_save_to_episodic_no_events():
    """无关键事件但有总结时也应写入一条概要"""
    consol, episodic, _ = make_test_env("save_ep_noevt")
    fake_result = {
        "key_events": [],
        "user_facts": {},
        "trait_signals": [],
        "conversation_summary": "轻松的日常闲聊，聊了天气和午饭",
        "relationship_quality": 0.05,
    }
    consol._save_to_episodic(fake_result)
    assert episodic.collection.count() == 1, "应写入1条概要"
    results = episodic.query("闲聊天气", top_k=1)
    assert "[对话概要]" in results[0].summary
    print("  pass test_save_to_episodic_no_events")


def test_save_to_semantic():
    """测试写入semantic memory"""
    consol, _, semantic = make_test_env("save_sm")
    fake_result = {
        "key_events": [],
        "user_facts": {"称呼": "小杜", "专业": "自动化"},
        "trait_signals": [],
        "conversation_summary": "",
        "relationship_quality": 0.0,
    }
    consol._save_to_semantic(fake_result)
    content = semantic.load()
    assert "小杜" in content, "称呼应被更新"
    assert "自动化" in content, "专业应被添加"
    assert semantic.get_interaction_count() == 1, "对话次数应为1"
    print("  pass test_save_to_semantic")


# ========== 在线测试（调用真实 API） ==========


@pytest.mark.skipif(
    not os.getenv("DEEPSEEK_API_KEY"),
    reason="需要显式配置 DEEPSEEK_API_KEY 才能运行真实 API 测试",
)
def test_full_consolidation_online():
    """完整流程：真实LLM调用 + 写入存储"""
    consol, episodic, semantic = make_test_env("online")

    messages = [
        Message(role="user", content="我最近考试压力好大", emotion="sad"),
        Message(role="assistant", content="听起来你很辛苦呢，想聊聊吗？", emotion="关心"),
        Message(role="user", content="是啊，我学的是自动化专业，这学期课特别多", emotion="sad"),
        Message(role="assistant", content="自动化啊，那确实挺硬核的。你最头疼哪门课？", emotion="好奇"),
        Message(role="user", content="控制理论，我怕挂科让爸妈失望", emotion="sad"),
        Message(role="assistant", content="你这么在意家人的感受，说明你很有责任心呢", emotion="温柔"),
    ]

    result = asyncio.run(consol.consolidate(messages))

    # 验证提取结果
    print(f"    提取结果: {json.dumps(result, ensure_ascii=False, indent=2)}")

    assert result["conversation_summary"] != "", "应有对话总结"
    assert isinstance(result["relationship_quality"], float), "质量评分应为浮点数"

    # 验证写入 episodic
    assert episodic.collection.count() >= 1, "应至少写入1条情景记忆"

    # 验证写入 semantic
    assert semantic.get_interaction_count() == 1, "对话次数应为1"
    content = semantic.load()
    # LLM应该能提取出"自动化"这个事实
    print(f"    Profile 内容:\n{content}")

    print("  pass test_full_consolidation_online")


# ========== 主入口 ==========

if __name__ == "__main__":
    cleanup()

    # 离线测试（不需要API Key）
    offline_tests = [
        test_empty_conversation,
        test_format_conversation,
        test_parse_valid_json,
        test_parse_markdown_wrapped_json,
        test_parse_with_extra_text,
        test_parse_malformed_returns_empty,
        test_validate_missing_fields,
        test_validate_clamps_quality,
        test_save_to_episodic,
        test_save_to_episodic_no_events,
        test_save_to_semantic,
    ]

    print("--- 离线测试 ---")
    passed = 0
    failed = 0
    for test_fn in offline_tests:
        try:
            test_fn()
            passed += 1
        except Exception as e:
            print(f"  FAIL {test_fn.__name__}: {e}")
            import traceback
            traceback.print_exc()
            failed += 1

    # 在线测试（需要API Key）
    print("\n--- 在线测试（调用DeepSeek API） ---")
    online_tests = [test_full_consolidation_online]

    for test_fn in online_tests:
        try:
            test_fn()
            passed += 1
        except Exception as e:
            print(f"  FAIL {test_fn.__name__}: {e}")
            import traceback
            traceback.print_exc()
            failed += 1

    cleanup()

    total = passed + failed
    print(f"\n{'='*40}")
    print(f"结果: {passed} 通过, {failed} 失败 / 共 {total}")
    if failed == 0:
        print("全部通过! Step 1.13 完成")
