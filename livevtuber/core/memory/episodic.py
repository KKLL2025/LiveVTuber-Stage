"""
Episodic Memory - ChromaDB + Markdown 双存储

设计原则（来自 architecture_v3.md）：
- ChromaDB 只是向量索引，用于语义检索
- MD 文件才是真相源（人类可读、可编辑、可 Git 管理）
- 如果 ChromaDB 损坏，可以从 MD 文件重建

使用方法：
    from core.memory.episodic import EpisodicMemory
    from core.models import Episode

    em = EpisodicMemory()
    em.add_episode(Episode(id="ep_001", date="2025-03-25",
                           summary="用户分享了考试压力", user_emotion="sad",
                           tags=["考试", "压力"]))
    results = em.query("考试好难", top_k=3)
"""

import os
import re
import uuid
from datetime import datetime, date
from typing import Optional

import chromadb

import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
from core.models import Episode


class EpisodicMemory:
    """情景记忆：ChromaDB向量索引 + Markdown日志双存储。"""

    def __init__(self,
                 chroma_path: str = "data/chroma",
                 memory_dir: str = "data/memory",
                 collection_name: str = "episodic_memory",
                 chroma_client=None):
        """
        Args:
            chroma_path: ChromaDB 持久化目录（chroma_client为None时使用）
            memory_dir: Markdown 日志目录
            collection_name: ChromaDB collection 名称
            chroma_client: 可选，外部传入的ChromaDB client（测试时用内存模式）
        """
        self.memory_dir = memory_dir
        self.collection_name = collection_name

        # 确保MD目录存在
        os.makedirs(memory_dir, exist_ok=True)

        # 初始化 ChromaDB
        if chroma_client is not None:
            self.client = chroma_client
        else:
            os.makedirs(chroma_path, exist_ok=True)
            self.client = chromadb.PersistentClient(path=chroma_path)

        # 获取或创建 collection（默认用 all-MiniLM-L6-v2 embedding）
        self.collection = self.client.get_or_create_collection(
            name=collection_name,
            metadata={"hnsw:space": "cosine"}
        )

    def add_episode(self, episode: Episode) -> None:
        """添加一条情景记忆。同时写入 ChromaDB 和当日 MD 文件。"""
        if not episode.id:
            episode.id = f"ep_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"

        self._add_to_chroma(episode)
        self._append_to_daily_md(episode)

    def query(self, text: str, top_k: int = 3,
              phase_filter: Optional[list[str]] = None) -> list[Episode]:
        """语义检索最相关的情景记忆。"""
        if self.collection.count() == 0:
            return []

        query_params = {
            "query_texts": [text],
            "n_results": min(top_k, self.collection.count()),
        }

        if phase_filter:
            query_params["where"] = {
                "relationship_phase": {"$in": phase_filter}
            }

        try:
            results = self.collection.query(**query_params)
        except Exception as e:
            print(f"[EpisodicMemory] ChromaDB 查询出错: {e}")
            return []

        episodes = []
        if results and results["ids"] and results["ids"][0]:
            for i, doc_id in enumerate(results["ids"][0]):
                metadata = results["metadatas"][0][i] if results["metadatas"] else {}
                summary = results["documents"][0][i] if results["documents"] else ""
                tags_str = metadata.get("tags", "")
                tags = [t.strip() for t in tags_str.split(",") if t.strip()]

                ep = Episode(
                    id=doc_id,
                    date=metadata.get("date", ""),
                    summary=summary,
                    user_emotion=metadata.get("emotion", ""),
                    tags=tags,
                    relationship_impact=float(metadata.get("relationship_impact", 0.0)),
                    trait_signals=[s.strip() for s in metadata.get("trait_signals", "").split(",") if s.strip()],
                )
                episodes.append(ep)

        return episodes

    def get_recent_episodes(self, n: int = 5) -> list[Episode]:
        """获取最近的 n 条记忆（按日期倒序）。"""
        if self.collection.count() == 0:
            return []

        try:
            all_data = self.collection.get(
                limit=min(n * 3, self.collection.count()),
                include=["documents", "metadatas"]
            )
        except Exception as e:
            print(f"[EpisodicMemory] 获取最近记忆出错: {e}")
            return []

        if not all_data["ids"]:
            return []

        episodes = []
        for i, doc_id in enumerate(all_data["ids"]):
            metadata = all_data["metadatas"][i] if all_data["metadatas"] else {}
            summary = all_data["documents"][i] if all_data["documents"] else ""
            tags_str = metadata.get("tags", "")
            tags = [t.strip() for t in tags_str.split(",") if t.strip()]

            ep = Episode(
                id=doc_id,
                date=metadata.get("date", ""),
                summary=summary,
                user_emotion=metadata.get("emotion", ""),
                tags=tags,
                relationship_impact=float(metadata.get("relationship_impact", 0.0)),
                trait_signals=[s.strip() for s in metadata.get("trait_signals", "").split(",") if s.strip()],
            )
            episodes.append(ep)

        episodes.sort(key=lambda e: (e.date, e.id), reverse=True)
        return episodes[:n]

    def rebuild_index_from_md(self) -> int:
        """从所有 MD 文件重建 ChromaDB 索引。"""
        try:
            self.client.delete_collection(self.collection_name)
        except Exception:
            pass

        self.collection = self.client.create_collection(
            name=self.collection_name,
            metadata={"hnsw:space": "cosine"}
        )

        count = 0
        if not os.path.exists(self.memory_dir):
            return 0

        for filename in sorted(os.listdir(self.memory_dir)):
            if not filename.endswith(".md"):
                continue
            filepath = os.path.join(self.memory_dir, filename)
            episodes = self._parse_md_file(filepath)
            for ep in episodes:
                self._add_to_chroma(ep)
                count += 1

        print(f"[EpisodicMemory] 从 MD 文件重建了 {count} 条记忆索引")
        return count

    # ========== 内部方法 ==========

    def _add_to_chroma(self, episode: Episode) -> None:
        metadata = {
            "date": episode.date,
            "emotion": episode.user_emotion,
            "tags": ",".join(episode.tags),
            "relationship_impact": str(episode.relationship_impact),
            "trait_signals": ",".join(episode.trait_signals),
        }
        try:
            self.collection.upsert(
                documents=[episode.summary],
                metadatas=[metadata],
                ids=[episode.id]
            )
        except Exception as e:
            print(f"[EpisodicMemory] ChromaDB 写入出错: {e}")

    def _append_to_daily_md(self, episode: Episode) -> None:
        ep_date = episode.date if episode.date else date.today().isoformat()
        filename = f"{ep_date}.md"
        filepath = os.path.join(self.memory_dir, filename)

        if not os.path.exists(filepath):
            with open(filepath, "w", encoding="utf-8") as f:
                f.write(f"# {ep_date} 对话记录\n\n")

        now_str = datetime.now().strftime("%H:%M")
        tags_str = "、".join(episode.tags) if episode.tags else "无"
        traits_str = "、".join(episode.trait_signals) if episode.trait_signals else "无"

        entry = f"""## 记忆 ({now_str}) [{episode.id}]
- **摘要**: {episode.summary}
- **用户情绪**: {episode.user_emotion}
- **标签**: {tags_str}
- **关系影响**: {episode.relationship_impact:+.3f}
- **特质信号**: {traits_str}

"""
        with open(filepath, "a", encoding="utf-8") as f:
            f.write(entry)

    def _parse_md_file(self, filepath: str) -> list[Episode]:
        episodes = []
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                content = f.read()
        except Exception as e:
            print(f"[EpisodicMemory] 读取 {filepath} 失败: {e}")
            return []

        filename = os.path.basename(filepath)
        date_match = re.match(r"(\d{4}-\d{2}-\d{2})", filename)
        file_date = date_match.group(1) if date_match else ""

        sections = re.split(r"(?=^## )", content, flags=re.MULTILINE)

        for section in sections:
            section = section.strip()
            if not section.startswith("## "):
                continue

            id_match = re.search(r"\[([^\]]+)\]", section.split("\n")[0])
            ep_id = id_match.group(1) if id_match else f"rebuilt_{uuid.uuid4().hex[:8]}"

            summary = self._extract_field(section, "摘要")
            if not summary:
                summary = self._extract_field(section, "话题")
            if not summary:
                continue

            emotion = self._extract_field(section, "用户情绪") or "unknown"
            tags_str = self._extract_field(section, "标签") or ""
            tags = [t.strip() for t in tags_str.replace("、", ",").split(",") if t.strip() and t.strip() != "无"]

            impact_str = self._extract_field(section, "关系影响") or "0"
            try:
                impact = float(re.search(r"[+-]?\d+\.?\d*", impact_str).group())
            except (AttributeError, ValueError):
                impact = 0.0

            traits_str = self._extract_field(section, "特质信号") or ""
            traits = [t.strip() for t in traits_str.replace("、", ",").split(",") if t.strip() and t.strip() != "无"]

            episodes.append(Episode(
                id=ep_id,
                date=file_date,
                summary=summary,
                user_emotion=emotion,
                tags=tags,
                relationship_impact=impact,
                trait_signals=traits,
            ))

        return episodes

    @staticmethod
    def _extract_field(text: str, field_name: str) -> Optional[str]:
        pattern = rf"-\s*\*\*{re.escape(field_name)}\*\*\s*[:：]\s*(.+)"
        match = re.search(pattern, text)
        return match.group(1).strip() if match else None
