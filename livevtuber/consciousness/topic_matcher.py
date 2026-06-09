"""
consciousness/topic_matcher.py — 话题相关度判断（统一入口 v2）

所有模块的话题相关度判断统一走这里，不要各自实现。

架构：hybrid（规则兜底 + 本地语义模型主判）
决策顺序：rule_score → semantic_score → final = max(rule, semantic)
三档阈值：strict / medium / loose

使用方式：
    from consciousness.topic_matcher import topic_matcher

    # 布尔判断（默认 medium）
    related = topic_matcher.is_related("猫不吃饭", "宠物医院检查")
    related = topic_matcher.is_related("猫不吃饭", "宠物医院检查", mode="strict")

    # 数值分数
    score = topic_matcher.similarity_score("游戏好好玩", "最近在玩什么游戏")

配置：
    通过 TopicMatcherConfig 或 YAML 配置文件控制。
"""

import os
import time
import numpy as np
from dataclasses import dataclass
from typing import Optional
from collections import OrderedDict


# ============================================================
# 配置
# ============================================================

@dataclass
class TopicMatcherConfig:
    """话题匹配器配置。"""
    # 后端模式："hybrid" / "rule_only" / "semantic_only"
    backend: str = "hybrid"

    # 本地模型路径（不要用 HuggingFace repo id）
    model_path: str = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "models", "topic_matcher", "BAAI__bge-small-zh-v1.5"
    )

    # 三档阈值（final_score >= threshold 判为相关）
    strict_threshold: float = 0.68
    medium_threshold: float = 0.58
    loose_threshold: float = 0.42

    # LRU 缓存上限
    cache_size: int = 2048


# 默认配置
DEFAULT_CONFIG = TopicMatcherConfig()


# ============================================================
# TopicMatcher 主类
# ============================================================

class TopicMatcher:
    """话题相关度判断器 v2 — hybrid 模式。

    规则兜底 + 本地 bge-small-zh 语义主判。
    final_score = max(rule_score, semantic_score)
    """

    STOP_CHARS = set(
        "的了在是我你他她它们有和就不也都要会可以这那什么怎么吗呢吧啊哦"
        "好很太还又一个人上下说去来到做想看给用没被把让从对以但而"
        "所以然后或者虽然但是已经正在可能觉得知道感觉"
        "有点比较其实现在之前时候"
        "今天直播间里面最近怎样为什哪些如何"
    )
    PUNCTUATION = set("，。！？、,. ?!;；：:\n\r\t 　""''（）()[]【】~～·…—")

    def __init__(self, config: Optional[TopicMatcherConfig] = None):
        self.config = config or DEFAULT_CONFIG
        self._model = None
        self._model_loaded = False
        self._model_load_failed = False
        self._embedding_cache: OrderedDict[str, np.ndarray] = OrderedDict()
        self._try_load_model()

    def _try_load_model(self):
        """尝试加载语义模型。"""
        if self.config.backend == "rule_only":
            print("[TopicMatcher] backend=rule_only, 跳过语义模型加载")
            return

        model_path = self.config.model_path
        if not os.path.exists(model_path):
            print(f"[TopicMatcher] 模型路径不存在: {model_path}")
            print("[TopicMatcher] 降级为 rule_only 模式")
            self._model_load_failed = True
            return

        try:
            t0 = time.time()
            from sentence_transformers import SentenceTransformer
            self._model = SentenceTransformer(model_path)
            self._model_loaded = True
            dt = time.time() - t0
            print(f"[TopicMatcher] 语义模型加载成功 ({dt:.1f}s)")
            print(f"  backend: {self.config.backend}")
            print(f"  model: {model_path}")
            print(f"  cache_size: {self.config.cache_size}")
            print(f"  thresholds: strict={self.config.strict_threshold} "
                  f"medium={self.config.medium_threshold} "
                  f"loose={self.config.loose_threshold}")

            # ★ 快速诊断：验证 encode + 归一化 + cosine 正确性
            try:
                self._run_sanity_check()
            except Exception as diag_e:
                print(f"  [诊断] 异常: {diag_e}")
        except Exception as e:
            print(f"[TopicMatcher] 语义模型加载失败: {e}")
            print("[TopicMatcher] 降级为 rule_only 模式")
            self._model_load_failed = True

    def _run_sanity_check(self):
        """加载后快速诊断：encode 维度、归一化、区分度。"""
        # 两个语义无关的短句
        e1 = self._get_embedding("猫不吃饭")
        e2 = self._get_embedding("显卡驱动更新")
        # 两个语义相关的短句
        e3 = self._get_embedding("猫不吃饭")
        e4 = self._get_embedding("宠物医院检查")

        if e1 is None or e2 is None or e4 is None:
            print("  [诊断] encode 返回 None，模型可能异常")
            return

        dim = e1.shape[0]
        norm1 = float(np.linalg.norm(e1))
        sim_unrelated = float(e1 @ e2)
        sim_related = float(e3 @ e4)

        print(f"  [诊断] dim={dim}, norm={norm1:.4f}")
        print(f"  [诊断] 无关对 cosine={sim_unrelated:.4f} (应 <0.5)")
        print(f"  [诊断] 相关对 cosine={sim_related:.4f} (应 >0.5)")

        if sim_unrelated > 0.85 and sim_related > 0.85:
            print("  [诊断] WARN: 分数塌缩！所有对都接近 1.0，模型输出可能异常")
            print("  [诊断] 可能原因：encode 返回了未正确处理的 tensor / 维度错误")
            # 额外诊断：打印原始 encode 返回类型
            raw = self._model.encode("测试", show_progress_bar=False)
            print(f"  [诊断] encode 返回类型: {type(raw)}, shape: {getattr(raw, 'shape', 'N/A')}")
            if hasattr(raw, 'dtype'):
                print(f"  [诊断] dtype: {raw.dtype}")
        elif sim_unrelated > sim_related:
            print("  [诊断] WARN: 无关对分数高于相关对，模型区分度异常")
        else:
            print("  [诊断] OK: 区分度正常")

    # ============================================================
    # 公开接口
    # ============================================================

    def is_related(self, text_a: str, text_b: str, mode: str = "medium") -> bool:
        """判断两段文本是否话题相关。

        Args:
            text_a, text_b: 文本
            mode: "strict" / "medium" / "loose"
        """
        score = self.similarity_score(text_a, text_b)
        threshold = self._get_threshold(mode)
        return score >= threshold

    def similarity_score(self, text_a: str, text_b: str) -> float:
        """计算话题相似度分数 0~1。

        final = max(rule_score, semantic_score)
        """
        if not text_a or not text_b:
            return 0.0

        norm_a = self._normalize_text(text_a)
        norm_b = self._normalize_text(text_b)
        if not norm_a or not norm_b:
            return 0.0
        if norm_a == norm_b:
            return 1.0

        r_score = self._rule_score(norm_a, norm_b)
        s_score = self._semantic_score(norm_a, norm_b)
        return max(r_score, s_score)

    # ============================================================
    # 内部：文本归一化
    # ============================================================

    def _normalize_text(self, text: str) -> str:
        """去标点、去多余空格、小写。"""
        result = []
        for ch in text:
            if ch in self.PUNCTUATION:
                result.append(" ")
            else:
                result.append(ch)
        normalized = "".join(result).strip()
        while "  " in normalized:
            normalized = normalized.replace("  ", " ")
        return normalized.lower()

    # ============================================================
    # 内部：规则分数
    # ============================================================

    def _rule_score(self, text_a: str, text_b: str) -> float:
        """纯规则相关度分数 0~1（兜底）。"""
        kw_a = self._extract_keywords(text_a)
        kw_b = self._extract_keywords(text_b)

        score = 0.0

        # 1. 关键词 Jaccard
        if kw_a and kw_b:
            overlap = kw_a & kw_b
            union = kw_a | kw_b
            if union:
                jaccard = len(overlap) / len(union)
                score = max(score, jaccard)
                if overlap:
                    score = max(score, 0.5)

        # 2. 关键词在对方原文中出现
        contains_bonus = 0.0
        for kw in kw_a:
            if len(kw) >= 2 and kw in text_b:
                contains_bonus += 0.15
        for kw in kw_b:
            if len(kw) >= 2 and kw in text_a:
                contains_bonus += 0.15
        score = max(score, min(1.0, contains_bonus))

        # 3. 核心字重叠
        core_a = self._extract_core_chars(text_a)
        core_b = self._extract_core_chars(text_b)
        if core_a and core_b:
            shared = core_a & core_b
            min_core = min(len(core_a), len(core_b))
            if min_core > 0:
                core_ratio = len(shared) / min_core
                if core_ratio > 0.4:
                    score = max(score, 0.3 + core_ratio * 0.3)

        return min(1.0, score)

    # ============================================================
    # 内部：语义分数
    # ============================================================

    def _semantic_score(self, text_a: str, text_b: str) -> float:
        """语义模型相关度分数 0~1（cosine similarity）。"""
        if not self._model_loaded:
            return 0.0

        try:
            emb_a = self._get_embedding(text_a)
            emb_b = self._get_embedding(text_b)
            if emb_a is None or emb_b is None:
                return 0.0

            # cosine similarity（向量已手动归一化，直接点积）
            cos_sim = float(emb_a @ emb_b)
            return max(0.0, min(1.0, cos_sim))
        except Exception as e:
            print(f"[TopicMatcher] semantic_score 出错: {e}")
            return 0.0

    def _get_embedding(self, text: str) -> Optional[np.ndarray]:
        """获取 embedding（带 LRU 缓存 + 手动归一化）。"""
        if text in self._embedding_cache:
            self._embedding_cache.move_to_end(text)
            return self._embedding_cache[text]

        try:
            raw = self._model.encode(text, show_progress_bar=False)

            # 确保是 numpy float32
            if not isinstance(raw, np.ndarray):
                raw = np.array(raw, dtype=np.float32)
            else:
                raw = raw.astype(np.float32)

            # 确保是一维
            if raw.ndim > 1:
                raw = raw.squeeze()

            # 手动 L2 归一化（不依赖 normalize_embeddings 参数）
            norm = np.linalg.norm(raw)
            if norm > 0:
                raw = raw / norm

            self._embedding_cache[text] = raw
            while len(self._embedding_cache) > self.config.cache_size:
                self._embedding_cache.popitem(last=False)
            return raw
        except Exception as e:
            print(f"[TopicMatcher] encode 出错: {e}")
            return None

    # ============================================================
    # 内部：规则辅助
    # ============================================================

    def _extract_keywords(self, text: str) -> set[str]:
        """关键词提取（停用词过滤 + n-gram）。"""
        clean = ""
        for ch in text:
            clean += " " if ch in self.PUNCTUATION else ch

        keywords = set()
        for seg in clean.split():
            if not seg:
                continue
            filtered = "".join(ch for ch in seg if ch not in self.STOP_CHARS)
            if len(filtered) >= 2:
                keywords.add(filtered)
            for n in (2, 3):
                for i in range(len(seg) - n + 1):
                    gram = seg[i:i + n]
                    meaningful = sum(1 for ch in gram if ch not in self.STOP_CHARS)
                    if meaningful >= max(1, n - 1):
                        keywords.add(gram)
        return keywords

    def _extract_core_chars(self, text: str) -> set[str]:
        """核心字提取。"""
        return {ch for ch in text if ch not in self.STOP_CHARS and ch not in self.PUNCTUATION}

    def _get_threshold(self, mode: str) -> float:
        if mode == "strict":
            return self.config.strict_threshold
        elif mode == "loose":
            return self.config.loose_threshold
        return self.config.medium_threshold

    # ============================================================
    # 调试
    # ============================================================

    def get_debug_info(self) -> dict:
        return {
            "backend": self.config.backend,
            "model_loaded": self._model_loaded,
            "model_load_failed": self._model_load_failed,
            "cache_size": len(self._embedding_cache),
            "cache_max": self.config.cache_size,
            "thresholds": {
                "strict": self.config.strict_threshold,
                "medium": self.config.medium_threshold,
                "loose": self.config.loose_threshold,
            },
        }

    def debug_compare(self, text_a: str, text_b: str) -> dict:
        """调试用：详细输出比较结果。"""
        norm_a = self._normalize_text(text_a)
        norm_b = self._normalize_text(text_b)
        r_score = self._rule_score(norm_a, norm_b)
        s_score = self._semantic_score(norm_a, norm_b)
        final = max(r_score, s_score)
        return {
            "text_a": text_a, "text_b": text_b,
            "rule_score": round(r_score, 4),
            "semantic_score": round(s_score, 4),
            "final_score": round(final, 4),
            "strict": final >= self.config.strict_threshold,
            "medium": final >= self.config.medium_threshold,
            "loose": final >= self.config.loose_threshold,
        }


# ============================================================
# 全局单例
# ============================================================

_instance: Optional[TopicMatcher] = None


def init_topic_matcher(config: Optional[TopicMatcherConfig] = None) -> TopicMatcher:
    """显式初始化（推荐在 server.py 启动时调用）。"""
    global _instance
    _instance = TopicMatcher(config)
    return _instance


def get_topic_matcher() -> TopicMatcher:
    """获取全局实例。"""
    global _instance
    if _instance is None:
        _instance = TopicMatcher()
    return _instance


class _LazyProxy:
    """延迟代理，首次访问属性时才初始化。"""
    def __getattr__(self, name):
        return getattr(get_topic_matcher(), name)

topic_matcher = _LazyProxy()
