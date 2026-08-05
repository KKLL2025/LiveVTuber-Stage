"""
memory/user_memory.py — 付费用户长期记忆（UserMemory）

记忆系统三层之一，负责付费用户（舰长/提督/总督）的跨场次长期记忆。
普通用户不进入此层，只有 StageMemory.user_scratch。

覆盖阶段：
  Phase D — 核心数据结构 + 读写 + 冻结/归档
  Phase F — 轻量检索层 + 过期清理 + 个人版接口预留

内部固定两部分：
  1. profile.json — 用户画像（稳定事实、标签、熟悉度、状态）
  2. episodes/ — 长期事件摘要（一条条时间线记录）

核心设计原则：
  - 仅付费用户持有长期层
  - 直播过程中只读不写（写入由 stream_consolidator 下播后完成）
  - 掉舰后冻结，冻结期间不读不写
  - 冻结 6 个月后标记为 archived
  - v2 不做物理删除
  - 长期记忆必须检索后注入 prompt，不能全量塞
  - JSON 是真相源

使用方式：
    user_mem = UserMemoryManager(data_dir="data/users/paid")
    user_mem.load_all_profiles()

    # 回复付费用户时，获取长期记忆（prompt 注入）
    profile_dict = user_mem.get_profile_for_prompt(user_id)
    episode_strs = user_mem.get_episodes_for_prompt(user_id, query_text="猫")

    # 下播后固化器调用
    user_mem.ensure_profile(user_id, user_name, guard_level)
    user_mem.update_profile(user_id, facts=[...], tags=[...])
    user_mem.add_episode(user_id, summary="...", tags=[...])

    # 掉舰处理
    user_mem.freeze_user(user_id)

    # 开播时检查归档
    user_mem.check_and_archive_frozen()
"""

import json
import os
import re
import time
from dataclasses import dataclass, field, asdict
from datetime import datetime, date
from typing import Optional
from consciousness.topic_matcher import topic_matcher


SAFE_STORAGE_ID = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


def _safe_storage_id(value: str, field_name: str) -> str:
    """验证会进入文件路径的外部 ID，阻止目录穿越和绝对路径注入。"""
    normalized = str(value)
    if not SAFE_STORAGE_ID.fullmatch(normalized):
        raise ValueError(f"{field_name} 包含不安全字符")
    return normalized


# ============================================================
# 可调参数
# ============================================================

# profile 中 known_facts 最大条数
PROFILE_MAX_FACTS = 30

# profile 中 tags 最大条数
PROFILE_MAX_TAGS = 15

# 单用户 episodes 最大保留数（超出后归档最旧的）
MAX_EPISODES_PER_USER = 100

# 检索时默认返回的 top-k
DEFAULT_RETRIEVE_K = 3

# 冻结后归档的天数
FREEZE_ARCHIVE_DAYS = 180

# profile 注入 prompt 时 facts 最大条数
PROMPT_MAX_FACTS = 8

# profile 注入 prompt 时 tags 最大条数
PROMPT_MAX_TAGS = 5

# episodes 注入 prompt 时最大条数
PROMPT_MAX_EPISODES = 3

# 检索：近期 boost 的天数阈值
RECENT_BOOST_7D = 7
RECENT_BOOST_30D = 30

# 检索：各项得分权重
WEIGHT_TAG_MATCH = 3.0          # tag 精确匹配
WEIGHT_KEYWORD_MATCH = 2.0     # summary 关键词匹配
WEIGHT_CHAR_OVERLAP = 0.8      # 字符级重叠（中文兜底）
WEIGHT_RECENT_7D = 1.5         # 7 天内 boost
WEIGHT_RECENT_30D = 0.7        # 30 天内 boost
WEIGHT_CONFIDENCE = 1.0        # 置信度乘数
PENALTY_JOKE = 0.4             # joke_possible 惩罚系数


# ============================================================
# 数据结构：用户画像
# ============================================================

@dataclass
class UserProfile:
    """付费用户的长期画像。

    JSON 文件路径: data/users/paid/{user_id}/profile.json
    """
    user_id: str = ""
    user_name: str = ""

    # 付费状态
    guard_level: str = ""                   # "captain"/"admiral"/"governor"
    first_guard_date: str = ""              # 首次上舰日期
    last_paid_seen_at: str = ""             # 最后一次以付费身份出现的时间

    # 用户状态
    status: str = "active"                  # "active" / "frozen" / "archived"
    frozen_at: str = ""                     # 冻结时间
    archived_at: str = ""                   # 归档时间

    # 稳定事实（经过固化确认的信息）
    known_facts: list[str] = field(default_factory=list)
    # ["养了一只猫叫团子", "自动化专业大三", "喜欢看番"]

    # 印象标签
    tags: list[str] = field(default_factory=list)
    # ["猫奴", "大学生", "话多", "容易害羞"]

    # 角色对该用户的整体印象（一句话）
    impression: str = ""
    # "活泼的大学生，经常来聊天，很喜欢猫"

    # 熟悉度分数（0.0 ~ 1.0）
    closeness: float = 0.0

    # 统计
    total_sessions: int = 0                 # 总共来过几场
    total_messages: int = 0                 # 历史总弹幕数
    total_gifts_rmb: float = 0.0            # 历史总礼物金额

    # 最近互动摘要（最近一场的简短回顾）
    last_session_summary: str = ""
    last_session_date: str = ""

    # Phase F 预留：个人版接口
    source_channel: str = "livestream"      # "livestream" / "personal"
    visibility: str = "public"              # "public" / "private"

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> 'UserProfile':
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})

    @property
    def is_active(self) -> bool:
        return self.status == "active"

    @property
    def is_frozen(self) -> bool:
        return self.status == "frozen"

    @property
    def is_archived(self) -> bool:
        return self.status == "archived"

    @property
    def guard_level_cn(self) -> str:
        return {"captain": "舰长", "admiral": "提督", "governor": "总督"}.get(
            self.guard_level, "")


# ============================================================
# 数据结构：长期事件摘要
# ============================================================

@dataclass
class UserEpisode:
    """一条长期事件摘要。

    JSON 文件路径: data/users/paid/{user_id}/episodes/{episode_id}.json
    """
    episode_id: str = ""                    # 唯一ID
    timestamp: str = ""                     # 创建时间 ISO
    stream_date: str = ""                   # 来源直播日期
    session_id: str = ""                    # 来源场次ID

    # 内容
    summary: str = ""                       # 事件摘要（一句话）
    # "聊到了猫的话题，说自己家里养了一只猫叫团子，很开心"

    # 分类与标签
    tags: list[str] = field(default_factory=list)
    # ["猫", "宠物", "个人信息"]

    category: str = "interaction"           # "interaction" / "fact" / "emotional" / "gift"

    # 置信度与状态
    confidence: float = 0.8                 # 0.0 ~ 1.0
    tone_tag: str = "stable"                # "stable" / "dynamic" / "joke_possible" /
                                            # "conflict_candidate" / "public_safe" / "archived"

    # 来源
    source: str = "scratch_consolidation"   # "scratch_consolidation" / "manual" / "sc"

    # Phase F 预留
    source_channel: str = "livestream"      # "livestream" / "personal"
    visibility: str = "public"              # "public" / "private"

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> 'UserEpisode':
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


# ============================================================
# UserMemoryManager 主类
# ============================================================

class UserMemoryManager:
    """付费用户长期记忆管理器。

    管理所有付费用户的 profile 和 episodes。
    提供读取、写入、检索、冻结、归档等功能。
    """

    def __init__(self, data_dir: str = "data/users/paid"):
        self.data_dir = data_dir
        os.makedirs(data_dir, exist_ok=True)

        # 内存缓存：{user_id: UserProfile}
        self._profiles: dict[str, UserProfile] = {}

        # 内存缓存：{user_id: [UserEpisode, ...]}（按时间正序）
        self._episodes: dict[str, list[UserEpisode]] = {}

    # ============================================================
    # 加载
    # ============================================================

    def load_all_profiles(self):
        """启动时加载所有用户的 profile（episodes 按需懒加载）。"""
        if not os.path.exists(self.data_dir):
            return

        loaded = 0
        frozen = 0
        archived = 0

        for user_dir in os.listdir(self.data_dir):
            user_path = os.path.join(self.data_dir, user_dir)
            if not os.path.isdir(user_path):
                continue

            profile_path = os.path.join(user_path, "profile.json")
            if not os.path.exists(profile_path):
                continue

            try:
                with open(profile_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                profile = UserProfile.from_dict(data)
                self._profiles[profile.user_id] = profile
                loaded += 1

                if profile.is_frozen:
                    frozen += 1
                elif profile.is_archived:
                    archived += 1
            except Exception as e:
                print(f"[UserMemory] 加载 profile 失败 {user_dir}: {e}")

        print(f"[UserMemory] 加载了 {loaded} 个用户 "
              f"(活跃:{loaded - frozen - archived} 冻结:{frozen} 归档:{archived})")

    def _ensure_episodes_loaded(self, user_id: str):
        """确保某用户的 episodes 已懒加载到内存。"""
        user_id = _safe_storage_id(user_id, "user_id")
        if user_id in self._episodes:
            return

        episodes_dir = os.path.join(self.data_dir, user_id, "episodes")
        if not os.path.exists(episodes_dir):
            self._episodes[user_id] = []
            return

        episodes = []
        for fname in sorted(os.listdir(episodes_dir)):
            if not fname.endswith(".json"):
                continue
            path = os.path.join(episodes_dir, fname)
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                episodes.append(UserEpisode.from_dict(data))
            except Exception as e:
                print(f"[UserMemory] 加载 episode 失败 {fname}: {e}")

        self._episodes[user_id] = episodes

    # ============================================================
    # 读取：profile
    # ============================================================

    def get_profile(self, user_id: str) -> Optional[UserProfile]:
        """获取用户画像（仅活跃用户）。"""
        profile = self._profiles.get(user_id)
        if profile and profile.is_active:
            return profile
        return None

    def has_profile(self, user_id: str) -> bool:
        """是否有该用户的长期记忆（任意状态）。"""
        return user_id in self._profiles

    def is_user_active(self, user_id: str) -> bool:
        """该用户是否处于活跃状态（未冻结/未归档）。"""
        profile = self._profiles.get(user_id)
        return profile.is_active if profile else False

    # ============================================================
    # Phase F：轻量检索层
    # ============================================================

    def retrieve_episodes(
        self,
        user_id: str,
        query_text: str = "",
        max_results: int = DEFAULT_RETRIEVE_K,
    ) -> list[UserEpisode]:
        """检索用户的相关长期记忆。

        检索策略（v2 轻量版，不依赖向量库）：
          1. tag 精确匹配（权重最高）
          2. 关键词匹配（jieba 分词级，但 v2 用简单策略）
          3. 字符级重叠（中文兜底）
          4. 时间衰减（7天/30天 recent boost）
          5. 置信度加权
          6. joke_possible 降权

        Args:
            user_id: 用户ID
            query_text: 查询文本（用户当前弹幕或话题）
            max_results: 最多返回几条

        Returns:
            按相关性排序的 episode 列表
        """
        profile = self._profiles.get(user_id)
        if not profile or not profile.is_active:
            return []

        self._ensure_episodes_loaded(user_id)
        episodes = self._episodes.get(user_id, [])
        if not episodes:
            return []

        # 没有查询文本时，返回最近的几条
        if not query_text:
            return episodes[-max_results:]

        # 提取查询关键词（简单中文分词：2-gram + 单字兜底）
        query_keywords = self._extract_keywords(query_text)
        query_chars = set(c for c in query_text if c.strip() and not c.isascii())

        now_ts = time.time()
        scored: list[tuple[float, UserEpisode]] = []

        for ep in episodes:
            score = 0.0

            # (1) tag 精确匹配
            for tag in ep.tags:
                if tag in query_text:
                    score += WEIGHT_TAG_MATCH

            # (2) 关键词匹配（query 的关键词出现在 summary 中）
            summary = ep.summary
            for kw in query_keywords:
                if kw in summary:
                    score += WEIGHT_KEYWORD_MATCH

            # (3) 字符级重叠（中文兜底）
            if query_chars:
                summary_chars = set(c for c in summary if c.strip() and not c.isascii())
                if summary_chars:
                    overlap = len(query_chars & summary_chars)
                    ratio = overlap / max(len(query_chars), 1)
                    score += ratio * WEIGHT_CHAR_OVERLAP

            # (4) 时间衰减 recent boost
            try:
                ep_ts = datetime.fromisoformat(ep.timestamp).timestamp()
                days_ago = (now_ts - ep_ts) / 86400
                if days_ago < RECENT_BOOST_7D:
                    score += WEIGHT_RECENT_7D
                elif days_ago < RECENT_BOOST_30D:
                    score += WEIGHT_RECENT_30D
            except (ValueError, TypeError, OSError):
                pass

            # (4.5) 语义 boost
            if query_text and ep.summary:
                semantic = topic_matcher.similarity_score(query_text, ep.summary)
                score += semantic * 0.4

            # (5) 置信度加权
            score *= max(ep.confidence, 0.1) * WEIGHT_CONFIDENCE

            # (6) joke_possible 降权
            if ep.tone_tag == "joke_possible":
                score *= PENALTY_JOKE

            # conflict_candidate 也轻微降权
            if ep.tone_tag == "conflict_candidate":
                score *= 0.7

            if score > 0.05:
                scored.append((score, ep))

        scored.sort(key=lambda x: -x[0])
        return [ep for _, ep in scored[:max_results]]

    def _extract_keywords(self, text: str) -> list[str]:
        """从文本中提取关键词（简单中文 2-gram + 完整标点过滤）。

        v2 不依赖 jieba，用简单策略：
        - 过滤标点和空白
        - 提取所有 2-gram（连续两个中文字符）
        - 如果文本很短（<=3字），也把整个文本当关键词
        """
        # 过滤标点
        clean = re.sub(r'[^\u4e00-\u9fff\w]', '', text)
        if not clean:
            return []

        keywords = []

        # 2-gram
        for i in range(len(clean) - 1):
            bigram = clean[i:i+2]
            if len(bigram) == 2:
                keywords.append(bigram)

        # 短文本整体也算一个关键词
        if len(clean) <= 4 and clean:
            keywords.append(clean)

        return keywords

    # ============================================================
    # 读取：为 prompt 组装提供数据
    # ============================================================

    def get_profile_for_prompt(self, user_id: str) -> Optional[dict]:
        """获取 prompt 注入用的 profile 数据。

        返回 dict 格式，直接传给 assembler._build_paid_user_memory()。
        压缩版：只取核心字段，控制 prompt 长度。
        """
        profile = self.get_profile(user_id)
        if not profile:
            return None

        return {
            "user_name": profile.user_name,
            "guard_level": profile.guard_level,
            "guard_level_cn": profile.guard_level_cn,
            "known_facts": profile.known_facts[:PROMPT_MAX_FACTS],
            "tags": profile.tags[:PROMPT_MAX_TAGS],
            "impression": profile.impression,
            "closeness": profile.closeness,
            "total_sessions": profile.total_sessions,
            "last_session_summary": profile.last_session_summary,
            "last_session_date": profile.last_session_date,
        }

    def get_episodes_for_prompt(
        self,
        user_id: str,
        query_text: str = "",
        max_results: int = PROMPT_MAX_EPISODES,
    ) -> Optional[list[str]]:
        """获取 prompt 注入用的 episodes 文本列表。

        经过检索排序，只注入 top-k 最相关的片段。
        返回字符串列表（每条是一句话摘要），或 None。
        """
        episodes = self.retrieve_episodes(user_id, query_text, max_results)
        if not episodes:
            return None

        lines = []
        for ep in episodes:
            date_str = ep.stream_date or (ep.timestamp[:10] if ep.timestamp else "")
            line = f"[{date_str}] {ep.summary}"
            lines.append(line)

        return lines

    # ============================================================
    # Phase F 预留：统一读写接口（个人版扩展用）
    # ============================================================

    def write_memory(
        self,
        user_id: str,
        content: str,
        memory_type: str = "episode",
        source_channel: str = "livestream",
        **kwargs,
    ):
        """统一写入接口（预留个人版）。

        当前只支持 livestream，个人版扩展时增加 source_channel="personal"。
        """
        if memory_type == "episode":
            self.add_episode(
                user_id=user_id,
                summary=content,
                source_channel=source_channel,
                **kwargs,
            )
        elif memory_type == "fact":
            self.update_profile(user_id, facts=[content])

    def get_context_for_prompt(
        self,
        user_id: str,
        query_text: str = "",
        source_channel: str = "livestream",
    ) -> dict:
        """统一读取接口（预留个人版）。

        返回 {"profile": dict|None, "episodes": list[str]|None}
        """
        return {
            "profile": self.get_profile_for_prompt(user_id),
            "episodes": self.get_episodes_for_prompt(user_id, query_text),
        }

    # ============================================================
    # 写入：profile 操作（下播固化器调用）
    # ============================================================

    def create_profile(
        self,
        user_id: str,
        user_name: str,
        guard_level: str = "captain",
    ) -> UserProfile:
        """为新付费用户创建 profile。"""
        profile = UserProfile(
            user_id=user_id,
            user_name=user_name,
            guard_level=guard_level,
            first_guard_date=date.today().isoformat(),
            last_paid_seen_at=datetime.now().isoformat(),
            status="active",
        )
        self._profiles[user_id] = profile
        self._save_profile(profile)
        print(f"[UserMemory] 新建用户: {user_name} ({guard_level})")
        return profile

    def ensure_profile(
        self,
        user_id: str,
        user_name: str,
        guard_level: str = "captain",
    ) -> UserProfile:
        """确保用户有 profile，没有则创建。

        如果用户之前掉舰被冻结又重新上舰，自动解冻。
        """
        profile = self._profiles.get(user_id)
        if profile:
            # 已存在：检查状态
            if profile.is_frozen:
                profile.status = "active"
                profile.frozen_at = ""
                print(f"[UserMemory] 用户 {user_name} 重新上舰，已解冻")
            elif profile.is_archived:
                profile.status = "active"
                profile.archived_at = ""
                print(f"[UserMemory] 用户 {user_name} 归档后重新上舰，已恢复")

            # 更新可能变化的字段
            if user_name:
                profile.user_name = user_name
            if guard_level:
                profile.guard_level = guard_level
            profile.last_paid_seen_at = datetime.now().isoformat()
            self._save_profile(profile)
            return profile
        else:
            return self.create_profile(user_id, user_name, guard_level)

    def update_profile(
        self,
        user_id: str,
        facts: Optional[list[str]] = None,
        tags: Optional[list[str]] = None,
        impression: Optional[str] = None,
        closeness_delta: float = 0.0,
        session_summary: str = "",
        session_date: str = "",
        messages_count: int = 0,
        gifts_rmb: float = 0.0,
    ):
        """更新用户画像（下播后固化器调用）。"""
        profile = self._profiles.get(user_id)
        if not profile or not profile.is_active:
            return

        # 追加事实（去重）
        if facts:
            for fact in facts:
                if fact and fact not in profile.known_facts:
                    profile.known_facts.append(fact)
            if len(profile.known_facts) > PROFILE_MAX_FACTS:
                profile.known_facts = profile.known_facts[-PROFILE_MAX_FACTS:]

        # 追加标签（去重）
        if tags:
            for tag in tags:
                if tag and tag not in profile.tags:
                    profile.tags.append(tag)
            if len(profile.tags) > PROFILE_MAX_TAGS:
                profile.tags = profile.tags[-PROFILE_MAX_TAGS:]

        # 更新印象
        if impression is not None:
            profile.impression = impression

        # 更新熟悉度
        if closeness_delta != 0.0:
            profile.closeness = max(0.0, min(1.0, profile.closeness + closeness_delta))

        # 更新统计
        profile.total_sessions += 1
        profile.total_messages += messages_count
        profile.total_gifts_rmb += gifts_rmb

        # 更新最近互动
        if session_summary:
            profile.last_session_summary = session_summary
        if session_date:
            profile.last_session_date = session_date

        self._save_profile(profile)

    def update_profile_facts_with_conflict_check(
        self,
        user_id: str,
        fact_candidates: list[dict],
    ) -> list[dict]:
        """带冲突检测的事实更新（Phase E 固化器调用）。

        Args:
            fact_candidates: [{"fact": "...", "confidence": 0.8,
                               "tone_tag": "stable"}]

        Returns:
            冲突列表 [{"new": "...", "old": "...", "type": "conflict"}]
        """
        profile = self._profiles.get(user_id)
        if not profile or not profile.is_active:
            return []

        conflicts = []

        for candidate in fact_candidates:
            fact = candidate.get("fact", "").strip()
            confidence = candidate.get("confidence", 0.5)
            tone_tag = candidate.get("tone_tag", "stable")

            if not fact:
                continue

            # 低置信度跳过
            if confidence < 0.4:
                continue

            # joke_possible 不进稳定事实
            if tone_tag == "joke_possible":
                continue

            # 冲突检测：检查是否与已有事实矛盾
            # 简单策略：如果新旧事实的关键词高度重叠但内容不同，标记冲突
            conflict_found = False
            for old_fact in profile.known_facts:
                if self._facts_conflict(fact, old_fact):
                    conflicts.append({
                        "new": fact,
                        "old": old_fact,
                        "type": "conflict_candidate",
                        "confidence": confidence,
                    })
                    conflict_found = True
                    break

            if not conflict_found:
                # 无冲突，直接加入（去重）
                if fact not in profile.known_facts:
                    profile.known_facts.append(fact)

        # 限制条数
        if len(profile.known_facts) > PROFILE_MAX_FACTS:
            profile.known_facts = profile.known_facts[-PROFILE_MAX_FACTS:]

        self._save_profile(profile)
        return conflicts

    def _facts_conflict(self, new_fact: str, old_fact: str) -> bool:
        """冲突检测：先判是否同主题，再看是否存在明显对立内容。"""
        if new_fact == old_fact:
            return False  # 完全相同不是冲突

        # 第一步：是否在说同一件事（语义模型判断）
        same_topic = topic_matcher.is_related(new_fact, old_fact, mode="strict")
        if not same_topic:
            return False

        # 第二步：同一主题内是否有明显对立（保留原有 2-gram 规则）
        return self._has_contradicting_content(new_fact, old_fact)

    def _has_contradicting_content(self, new_fact: str, old_fact: str) -> bool:
        """同主题下的轻量对立检测。"""
        if new_fact == old_fact:
            return False

        new_kw = set(self._extract_keywords(new_fact))
        old_kw = set(self._extract_keywords(old_fact))

        if not new_kw or not old_kw:
            return False

        overlap = len(new_kw & old_kw)
        smaller = min(len(new_kw), len(old_kw))

        # 关键词重叠超过50%，但整句不同 → 可能冲突
        return smaller > 0 and overlap / smaller > 0.5

    # ============================================================
    # 写入：episode 操作（下播固化器调用）
    # ============================================================

    def add_episode(
        self,
        user_id: str,
        summary: str,
        tags: Optional[list[str]] = None,
        category: str = "interaction",
        confidence: float = 0.8,
        tone_tag: str = "stable",
        source: str = "scratch_consolidation",
        stream_date: str = "",
        session_id: str = "",
        source_channel: str = "livestream",
        visibility: str = "public",
    ) -> Optional[UserEpisode]:
        """添加一条长期事件摘要。"""
        profile = self._profiles.get(user_id)
        if not profile or not profile.is_active:
            return None

        now = datetime.now()
        episode = UserEpisode(
            episode_id=f"{user_id}_{now.strftime('%Y%m%d_%H%M%S')}_{int(now.timestamp()*1000)%1000:03d}",
            timestamp=now.isoformat(),
            stream_date=stream_date or date.today().isoformat(),
            session_id=session_id,
            summary=summary,
            tags=tags or [],
            category=category,
            confidence=confidence,
            tone_tag=tone_tag,
            source=source,
            source_channel=source_channel,
            visibility=visibility,
        )

        # 保存到磁盘
        self._save_episode(user_id, episode)

        # 更新内存缓存
        self._ensure_episodes_loaded(user_id)
        self._episodes[user_id].append(episode)

        # 超出上限时移除最旧的
        if len(self._episodes[user_id]) > MAX_EPISODES_PER_USER:
            removed = self._episodes[user_id].pop(0)
            self._delete_episode_file(user_id, removed)

        return episode

    # ============================================================
    # 状态管理：冻结 / 归档
    # ============================================================

    def freeze_user(self, user_id: str):
        """冻结用户（掉舰时调用）。"""
        profile = self._profiles.get(user_id)
        if not profile or not profile.is_active:
            return

        profile.status = "frozen"
        profile.frozen_at = datetime.now().isoformat()
        self._save_profile(profile)
        print(f"[UserMemory] 用户 {profile.user_name} 已冻结（掉舰）")

    def check_and_archive_frozen(self):
        """检查所有冻结用户，超过期限的标记为归档。

        建议在开播时调用一次。
        """
        now = time.time()
        archived_count = 0

        for profile in self._profiles.values():
            if not profile.is_frozen or not profile.frozen_at:
                continue

            try:
                frozen_time = datetime.fromisoformat(profile.frozen_at).timestamp()
                days_frozen = (now - frozen_time) / 86400
                if days_frozen >= FREEZE_ARCHIVE_DAYS:
                    profile.status = "archived"
                    profile.archived_at = datetime.now().isoformat()
                    self._save_profile(profile)
                    archived_count += 1
            except (ValueError, TypeError):
                pass

        if archived_count:
            print(f"[UserMemory] 归档了 {archived_count} 个过期冻结用户")

    # ============================================================
    # Phase F：过期清理
    # ============================================================

    def cleanup_expired_data(self):
        """综合清理：归档过期冻结用户 + 清理空目录。

        建议在开播时调用一次。
        """
        self.check_and_archive_frozen()

        # 清理空的用户目录（防止残留）
        if not os.path.exists(self.data_dir):
            return

        for user_dir_name in os.listdir(self.data_dir):
            user_path = os.path.join(self.data_dir, user_dir_name)
            if not os.path.isdir(user_path):
                continue
            profile_path = os.path.join(user_path, "profile.json")
            if not os.path.exists(profile_path):
                # 没有 profile 的空目录，检查是否也没有 episodes
                episodes_path = os.path.join(user_path, "episodes")
                if not os.path.exists(episodes_path) or not os.listdir(episodes_path):
                    try:
                        if os.path.exists(episodes_path):
                            os.rmdir(episodes_path)
                        os.rmdir(user_path)
                    except OSError:
                        pass

    # ============================================================
    # 批量操作（给固化器用）
    # ============================================================

    def get_all_active_user_ids(self) -> list[str]:
        """获取所有活跃用户ID。"""
        return [uid for uid, p in self._profiles.items() if p.is_active]

    def mark_seen(self, user_id: str):
        """标记用户本场出现过（更新 last_paid_seen_at）。"""
        profile = self._profiles.get(user_id)
        if profile and profile.is_active:
            profile.last_paid_seen_at = datetime.now().isoformat()

    # ============================================================
    # 持久化
    # ============================================================

    def _get_user_dir(self, user_id: str) -> str:
        user_id = _safe_storage_id(user_id, "user_id")
        path = os.path.join(self.data_dir, user_id)
        os.makedirs(path, exist_ok=True)
        return path

    def _get_episodes_dir(self, user_id: str) -> str:
        path = os.path.join(self._get_user_dir(user_id), "episodes")
        os.makedirs(path, exist_ok=True)
        return path

    def _save_profile(self, profile: UserProfile):
        user_dir = self._get_user_dir(profile.user_id)
        path = os.path.join(user_dir, "profile.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(profile.to_dict(), f, ensure_ascii=False, indent=2)

    def _save_episode(self, user_id: str, episode: UserEpisode):
        episodes_dir = self._get_episodes_dir(user_id)
        episode_id = _safe_storage_id(episode.episode_id, "episode_id")
        path = os.path.join(episodes_dir, f"{episode_id}.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(episode.to_dict(), f, ensure_ascii=False, indent=2)

    def _delete_episode_file(self, user_id: str, episode: UserEpisode):
        user_id = _safe_storage_id(user_id, "user_id")
        episode_id = _safe_storage_id(episode.episode_id, "episode_id")
        episodes_dir = os.path.join(self.data_dir, user_id, "episodes")
        path = os.path.join(episodes_dir, f"{episode_id}.json")
        try:
            if os.path.exists(path):
                os.remove(path)
        except Exception:
            pass

    # ============================================================
    # 统计与调试
    # ============================================================

    def get_stats(self) -> dict:
        active = sum(1 for p in self._profiles.values() if p.is_active)
        frozen = sum(1 for p in self._profiles.values() if p.is_frozen)
        archived = sum(1 for p in self._profiles.values() if p.is_archived)
        return {
            "total_profiles": len(self._profiles),
            "active": active,
            "frozen": frozen,
            "archived": archived,
            "episodes_loaded": sum(len(eps) for eps in self._episodes.values()),
        }
