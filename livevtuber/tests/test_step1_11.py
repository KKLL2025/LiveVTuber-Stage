"""
Step 1.11 Episodic Memory 测试脚本

运行: python tests/test_step1_11.py
"""

import os
import sys
import shutil
import uuid

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

import chromadb
from core.models import Episode
from core.memory.episodic import EpisodicMemory

# 测试用临时目录的基础路径
TEST_BASE = os.path.join(os.path.dirname(__file__), "test_ep_tmp")


def make_test_em(test_name: str) -> EpisodicMemory:
    """为每个测试创建独立的 EpisodicMemory 实例。
    用内存模式 ChromaDB + 独立 MD 目录，彻底隔离。"""
    memory_dir = os.path.join(TEST_BASE, test_name, "memory")
    client = chromadb.Client()  # 纯内存模式，每次都是全新的
    return EpisodicMemory(
        memory_dir=memory_dir,
        collection_name=f"test_{test_name}",
        chroma_client=client,
    )


def cleanup_all():
    if os.path.exists(TEST_BASE):
        shutil.rmtree(TEST_BASE)


@pytest.fixture(autouse=True, scope="module")
def clean_test_storage():
    """Keep repeated pytest runs independent from prior test artifacts."""
    cleanup_all()
    yield
    cleanup_all()


# ========== 测试函数 ==========


def test_init():
    """测试初始化：目录自动创建，空collection"""
    em = make_test_em("init")
    assert em.collection.count() == 0, "初始 collection 应为空"
    assert os.path.exists(em.memory_dir), "Memory 目录应被自动创建"
    print("  pass test_init")


def test_add_episode():
    """测试添加记忆：同时写入ChromaDB和MD"""
    em = make_test_em("add")

    ep = Episode(
        id="test_001",
        date="2025-03-25",
        summary="用户分享了考试压力，角色给予安慰",
        user_emotion="sad",
        tags=["考试", "压力"],
        relationship_impact=0.03,
        trait_signals=["对家人的责任心"],
    )
    em.add_episode(ep)

    assert em.collection.count() == 1, f"ChromaDB 应有1条，实际{em.collection.count()}"

    md_path = os.path.join(em.memory_dir, "2025-03-25.md")
    assert os.path.exists(md_path), "MD 文件应被创建"
    with open(md_path, "r", encoding="utf-8") as f:
        content = f.read()
    assert "考试压力" in content
    assert "test_001" in content
    assert "sad" in content
    print("  pass test_add_episode")


def test_add_multiple_episodes():
    """测试添加多条记忆"""
    em = make_test_em("add_multi")

    episodes = [
        Episode(id="ep_01", date="2025-03-25", summary="用户分享了考试压力",
                user_emotion="sad", tags=["考试", "压力"]),
        Episode(id="ep_02", date="2025-03-25", summary="用户推荐了葬送的芙莉莲",
                user_emotion="happy", tags=["动漫", "推荐"]),
        Episode(id="ep_03", date="2025-03-26", summary="用户说今天心情不错去了公园",
                user_emotion="happy", tags=["日常", "心情"]),
    ]

    for ep in episodes:
        em.add_episode(ep)

    assert em.collection.count() == 3, f"应有3条，实际{em.collection.count()}"

    md_25 = os.path.join(em.memory_dir, "2025-03-25.md")
    with open(md_25, "r", encoding="utf-8") as f:
        content = f.read()
    assert "考试压力" in content
    assert "芙莉莲" in content

    md_26 = os.path.join(em.memory_dir, "2025-03-26.md")
    assert os.path.exists(md_26)
    print("  pass test_add_multiple_episodes")


def test_query_basic():
    """测试语义检索"""
    em = make_test_em("query")

    em.add_episode(Episode(id="ep_01", date="2025-03-25",
                           summary="用户分享了考试压力和挂科焦虑",
                           user_emotion="sad", tags=["考试", "压力"]))
    em.add_episode(Episode(id="ep_02", date="2025-03-25",
                           summary="用户推荐了一部很好看的动漫叫葬送的芙莉莲",
                           user_emotion="happy", tags=["动漫"]))
    em.add_episode(Episode(id="ep_03", date="2025-03-26",
                           summary="用户说今天去吃了一家很好吃的拉面",
                           user_emotion="happy", tags=["美食"]))

    results = em.query("我考试又挂科了怎么办", top_k=2)
    assert len(results) >= 1, "应至少返回1条结果"
    # 最相关的应该是考试相关
    assert "考试" in results[0].summary or "压力" in results[0].summary, \
        f"最相关结果应与考试有关，实际: {results[0].summary}"
    print("  pass test_query_basic")


def test_query_empty_collection():
    """测试空collection查询"""
    em = make_test_em("query_empty")
    results = em.query("任意文本", top_k=3)
    assert results == [], f"空collection应返回空列表，实际: {results}"
    print("  pass test_query_empty_collection")


def test_get_recent_episodes():
    """测试获取最近记忆"""
    em = make_test_em("recent")

    em.add_episode(Episode(id="ep_old", date="2025-03-20",
                           summary="很久以前的对话", user_emotion="neutral"))
    em.add_episode(Episode(id="ep_mid", date="2025-03-25",
                           summary="几天前的对话", user_emotion="happy"))
    em.add_episode(Episode(id="ep_new", date="2025-03-27",
                           summary="最近的对话", user_emotion="sad"))

    results = em.get_recent_episodes(n=2)
    assert len(results) == 2, f"应返回2条，实际{len(results)}"
    assert results[0].date >= results[1].date, "应按日期倒序"
    assert results[0].date == "2025-03-27", f"第一条应是最新日期，实际: {results[0].date}"
    print("  pass test_get_recent_episodes")


def test_rebuild_index():
    """测试从MD文件重建ChromaDB索引"""
    em = make_test_em("rebuild")

    em.add_episode(Episode(id="ep_01", date="2025-03-25",
                           summary="用户分享了考试压力",
                           user_emotion="sad", tags=["考试"]))
    em.add_episode(Episode(id="ep_02", date="2025-03-26",
                           summary="用户推荐了芙莉莲",
                           user_emotion="happy", tags=["动漫"]))

    assert em.collection.count() == 2

    # 重建索引（会先删除再从MD重建）
    count = em.rebuild_index_from_md()
    assert count == 2, f"重建应恢复2条，实际{count}"
    assert em.collection.count() == 2, f"重建后应有2条，实际{em.collection.count()}"

    # 重建后查询仍然工作
    results = em.query("考试压力挂科", top_k=2)
    assert len(results) >= 1
    found = any("考试" in r.summary for r in results)
    assert found, f"重建后应能检索到考试相关记忆，实际结果: {[r.summary for r in results]}"
    print("  pass test_rebuild_index")


def test_auto_generate_id():
    """测试无ID时自动生成"""
    em = make_test_em("autoid")

    ep = Episode(id="", date="2025-03-25",
                 summary="自动ID测试", user_emotion="neutral")
    em.add_episode(ep)

    assert em.collection.count() == 1
    assert ep.id.startswith("ep_"), f"自动ID应以ep_开头，实际: {ep.id}"
    print("  pass test_auto_generate_id")


def test_upsert_same_id():
    """测试相同ID应被覆盖"""
    em = make_test_em("upsert")

    em.add_episode(Episode(id="same_id", date="2025-03-25",
                           summary="旧内容", user_emotion="sad"))
    em.add_episode(Episode(id="same_id", date="2025-03-25",
                           summary="新内容覆盖", user_emotion="happy"))

    assert em.collection.count() == 1, f"upsert后应只有1条，实际{em.collection.count()}"
    results = em.query("新内容", top_k=1)
    assert "新内容" in results[0].summary
    print("  pass test_upsert_same_id")


def test_md_format_integrity():
    """测试MD文件格式完整性"""
    em = make_test_em("format")

    em.add_episode(Episode(
        id="format_test",
        date="2025-03-25",
        summary="测试格式完整性",
        user_emotion="happy",
        tags=["格式", "测试"],
        relationship_impact=0.05,
        trait_signals=["细心"],
    ))

    md_path = os.path.join(em.memory_dir, "2025-03-25.md")
    with open(md_path, "r", encoding="utf-8") as f:
        content = f.read()

    assert content.startswith("# 2025-03-25"), "应以日期标题开头"
    assert "## 记忆" in content
    assert "**摘要**" in content
    assert "**用户情绪**" in content
    assert "**标签**" in content
    assert "格式、测试" in content
    assert "+0.050" in content
    assert "细心" in content
    print("  pass test_md_format_integrity")


# ========== 主入口 ==========

if __name__ == "__main__":
    cleanup_all()

    tests = [
        test_init,
        test_add_episode,
        test_add_multiple_episodes,
        test_query_basic,
        test_query_empty_collection,
        test_get_recent_episodes,
        test_rebuild_index,
        test_auto_generate_id,
        test_upsert_same_id,
        test_md_format_integrity,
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

    cleanup_all()

    print(f"\n{'='*40}")
    print(f"结果: {passed} 通过, {failed} 失败 / 共 {passed + failed}")
    if failed == 0:
        print("全部通过! Step 1.11 完成")
