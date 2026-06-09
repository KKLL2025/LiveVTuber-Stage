"""
memory/character_memory.py — 角色记忆（CharacterMemory）

记忆系统三层之一，负责角色自身的长期记忆。
不存储任何具体用户的私人信息。

内部两块：
  1. persona_static — 固定人格设定（从 persona_static.json 加载）
     包含：身份、说话风格、经历卡(backstory cards)、偏好、梗防火墙、直播间lore
  2. character_experience — 角色直播经历（反思日记，自动生成）
     包含：每场直播的反思摘要，最近几场的连续印象

核心能力：
  - 经历卡检索：根据话题触发匹配的 backstory card，带冷却/防重复
  - 偏好/禁忌查询：快速查某个话题是否触发角色的 like/dislike/taboo
  - 梗防火墙查询：高风险多义词的回应策略
  - 反思日记生成：下播后 LLM 以角色第一人称写反思
  - prompt 注入：输出压缩后的角色上下文供 assembler 使用

使用方式：
    char_mem = CharacterMemory(data_dir="data/character_memory")
    char_mem.load()

    # 检索相关经历卡
    cards = char_mem.retrieve_backstory("猫", max_cards=1)

    # 获取 prompt 注入内容
    persona_block = char_mem.get_persona_for_prompt()
    experience_block = char_mem.get_experience_for_prompt()

    # 下播后生成反思
    await char_mem.generate_reflection(session_summary, llm_call)
"""

import json
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, date
from typing import Optional, Callable, Awaitable
from consciousness.topic_matcher import topic_matcher


# ============================================================
# 可调参数
# ============================================================

# 最近几场反思保留数（注入 prompt 的）
RECENT_REFLECTIONS_FOR_PROMPT = 3

# 全局经历卡冷却（兜底值，卡片级设置优先）
DEFAULT_CARD_COOLDOWN_TURNS = 15
DEFAULT_CARD_MAX_PER_SESSION = 1

# 同主题冷却
DEFAULT_THEME_COOLDOWN_TURNS = 6
DEFAULT_THEME_MAX_PER_SESSION = 2


# ============================================================
# 数据结构
# ============================================================

@dataclass
class CardUsage:
    """单张经历卡的使用记录。"""
    card_id: str
    last_used_turn: int = -999         # 上次使用时的 turn_count
    session_use_count: int = 0         # 本场使用次数


@dataclass
class Reflection:
    """一场直播的反思日记。"""
    stream_date: str = ""
    session_id: str = ""
    content: str = ""                  # LLM 生成的第一人称反思
    mood_summary: str = ""
    highlights: list[str] = field(default_factory=list)
    created_at: str = ""

    def to_dict(self) -> dict:
        return {
            "stream_date": self.stream_date,
            "session_id": self.session_id,
            "content": self.content,
            "mood_summary": self.mood_summary,
            "highlights": self.highlights,
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, d: dict) -> 'Reflection':
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


# ============================================================
# CharacterMemory 主类
# ============================================================

class CharacterMemory:
    """角色记忆管理器。"""

    def __init__(self, data_dir: str = "data/character_memory"):
        self.data_dir = data_dir
        self.reflections_dir = os.path.join(data_dir, "reflections")
        self.persona_path = os.path.join(data_dir, "persona_static.json")

        os.makedirs(self.reflections_dir, exist_ok=True)

        # persona_static 全量数据
        self._persona: dict = {}

        # 经历卡使用追踪
        self._card_usage: dict[str, CardUsage] = {}
        # 主题使用追踪
        self._theme_usage: dict[str, CardUsage] = {}

        # 当前 turn_count（由外部注入）
        self._current_turn: int = 0

        # 缓存：反思日记列表
        self._reflections: list[Reflection] = []

        # 检索策略参数（从 persona_static.json 加载）
        self._retrieval_policy: dict = {}

    # ============================================================
    # 加载
    # ============================================================

    def load(self):
        """启动时加载 persona_static.json 和最近反思。"""
        # 加载 persona_static
        if os.path.exists(self.persona_path):
            with open(self.persona_path, "r", encoding="utf-8") as f:
                self._persona = json.load(f)
            print(f"[CharacterMemory] 加载 persona_static.json ✓")

            # 加载检索策略
            self._retrieval_policy = self._persona.get("retrieval_policy", {})

            # 统计
            cards = self._persona.get("backstory", {}).get("cards", [])
            print(f"  经历卡: {len(cards)} 张")
        else:
            print(f"[CharacterMemory] 未找到 {self.persona_path}，角色记忆为空")

        # 加载最近反思
        self._load_reflections()
        if self._reflections:
            print(f"  反思日记: {len(self._reflections)} 篇")

    def set_turn_count(self, turn: int):
        """更新当前 turn 计数（每次对话回复时调用）。"""
        self._current_turn = turn

    def reset_session_usage(self):
        """重置本场使用计数（开播时调用）。"""
        self._card_usage.clear()
        self._theme_usage.clear()

    # ============================================================
    # 经历卡检索
    # ============================================================

    def retrieve_backstory(
        self,
        topic_text: str,
        max_cards: int = 1,
    ) -> list[dict]:
        """根据话题文本检索匹配的经历卡。

        匹配规则：
          1. 扫描所有卡的 trigger_topics，看 topic_text 是否包含任意触发词
          2. 排除冷却中的卡（turn 间隔不够）
          3. 排除本场已达上限的卡
          4. 排除同主题冷却中的
          5. 按匹配度排序，返回 top-k

        Args:
            topic_text: 用户弹幕文本或当前话题
            max_cards: 最多返回几张

        Returns:
            匹配的卡片列表（原始 dict），已按优先级排序
        """
        cards = self._persona.get("backstory", {}).get("cards", [])
        if not cards:
            return []

        prefer_one = self._retrieval_policy.get("prefer_one_card_only", True)
        if prefer_one:
            max_cards = min(max_cards, 1)

        candidates = []

        for card in cards:
            card_id = card.get("id", "")
            theme = card.get("theme", "")
            triggers = card.get("trigger_topics", [])

            # 触发词匹配
            match_score = 0.0
            for trigger in triggers:
                if trigger in topic_text:
                    match_score = max(match_score, 0.8)
                    continue
                semantic = topic_matcher.similarity_score(trigger, topic_text)
                match_score = max(match_score, semantic)

            if match_score == 0:
                continue

            # 冷却检查
            if not self._is_card_available(card):
                continue

            # 主题冷却检查
            if not self._is_theme_available(theme):
                continue

            candidates.append((match_score, card))

        if not candidates:
            return []

        # 按匹配度排序
        candidates.sort(key=lambda x: -x[0])

        results = []
        for _, card in candidates[:max_cards]:
            # 记录使用
            self._mark_card_used(card)
            results.append(card)

        return results

    def _is_card_available(self, card: dict) -> bool:
        """检查卡片是否可用（冷却+上限）。"""
        card_id = card.get("id", "")
        anti = card.get("anti_repeat", {})
        cooldown = anti.get("cooldown_turns", DEFAULT_CARD_COOLDOWN_TURNS)
        max_per = anti.get("max_per_session", DEFAULT_CARD_MAX_PER_SESSION)

        usage = self._card_usage.get(card_id)
        if usage is None:
            return True

        # 本场上限
        if usage.session_use_count >= max_per:
            return False

        # 冷却
        if self._current_turn - usage.last_used_turn < cooldown:
            return False

        return True

    def _is_theme_available(self, theme: str) -> bool:
        """检查主题是否可用。"""
        if not theme:
            return True

        cooldown = self._retrieval_policy.get(
            "same_theme_cooldown_turns", DEFAULT_THEME_COOLDOWN_TURNS
        )
        max_per = self._retrieval_policy.get(
            "same_theme_max_per_session", DEFAULT_THEME_MAX_PER_SESSION
        )

        usage = self._theme_usage.get(theme)
        if usage is None:
            return True

        if usage.session_use_count >= max_per:
            return False

        if self._current_turn - usage.last_used_turn < cooldown:
            return False

        return True

    def _mark_card_used(self, card: dict):
        """标记卡片已使用。"""
        card_id = card.get("id", "")
        theme = card.get("theme", "")

        # 卡片级
        if card_id not in self._card_usage:
            self._card_usage[card_id] = CardUsage(card_id=card_id)
        self._card_usage[card_id].last_used_turn = self._current_turn
        self._card_usage[card_id].session_use_count += 1

        # 主题级
        if theme:
            if theme not in self._theme_usage:
                self._theme_usage[theme] = CardUsage(card_id=theme)
            self._theme_usage[theme].last_used_turn = self._current_turn
            self._theme_usage[theme].session_use_count += 1

    # ============================================================
    # 偏好/禁忌查询
    # ============================================================

    def check_preferences(self, text: str) -> dict:
        """检查文本是否触发角色的偏好/禁忌。

        Returns:
            {
                "likes": [匹配的 like 条目],
                "dislikes": [匹配的 dislike 条目],
                "taboos": [匹配的 taboo 条目],
                "pet_peeves": [匹配的 pet_peeve 条目],
                "comforts": [匹配的 comfort 条目],
            }
        """
        prefs = self._persona.get("preferences", {})
        result = {"likes": [], "dislikes": [], "taboos": [],
                  "pet_peeves": [], "comforts": []}

        for category in result.keys():
            items = prefs.get(category, [])
            for item in items:
                triggers = item.get("trigger_topics", [])
                for trigger in triggers:
                    if trigger in text:
                        result[category].append(item)
                        break

        return result

    # ============================================================
    # 梗防火墙查询
    # ============================================================

    def check_meme_firewall(self, text: str) -> Optional[dict]:
        """检查文本是否命中高风险梗词。

        Returns:
            匹配的 firewall 条目 dict，或 None（没命中 / 交给模型处理）
        """
        firewall = self._persona.get("meme_firewall", {})

        # 高风险词
        for entry in firewall.get("high_risk_terms", []):
            for form in entry.get("literal_forms", []):
                if form in text:
                    return entry

        # 情绪标记
        for entry in firewall.get("emotional_markers", []):
            for form in entry.get("literal_forms", []):
                if form in text:
                    return entry

        # 弹幕模式
        for entry in firewall.get("barrage_patterns", []):
            for form in entry.get("literal_forms", []):
                if form in text:
                    return entry

        return None

    # ============================================================
    # Prompt 注入
    # ============================================================

    def get_persona_for_prompt(self) -> str:
        """获取角色人设摘要（每次 prompt 都注入）。

        压缩版：只提取核心信息，不把整个 JSON 塞进去。
        """
        identity = self._persona.get("identity", {})
        speech = self._persona.get("speech_style", {})
        usage = self._persona.get("usage_contract", {})

        parts = []

        # 身份
        name = identity.get("name", "角色")
        desc = identity.get("description", "")
        summary = identity.get("personality_summary", "")
        parts.append(f"你是{name}。{desc}")
        if summary:
            parts.append(summary)

        # 核心特质
        traits = identity.get("core_traits", [])
        if traits:
            parts.append("性格：" + "；".join(traits))

        # 兴趣
        interests = identity.get("interests", [])
        if interests:
            parts.append("兴趣：" + "、".join(interests))

        # 说话方式
        patterns = speech.get("speech_patterns", [])
        if patterns:
            parts.append("\n说话方式：\n" + "\n".join(f"- {p}" for p in patterns))

        # 核心规则
        rules = speech.get("core_rules", [])
        guardrails = speech.get("runtime_guardrails", [])
        all_rules = rules + guardrails
        if all_rules:
            parts.append("\n规则：\n" + "\n".join(f"- {r}" for r in all_rules))

        # 硬边界（禁止脑补）
        forbidden = usage.get("forbidden_fabrication", [])
        if forbidden:
            parts.append("\n禁止：\n" + "\n".join(f"- {f}" for f in forbidden))

        return "\n".join(parts)

    def get_backstory_for_prompt(self, topic_text: str) -> str:
        """根据话题检索经历卡，格式化为 prompt 注入文本。"""
        cards = self.retrieve_backstory(topic_text, max_cards=1)
        if not cards:
            return ""

        lines = []
        for card in cards:
            one_liner = card.get("one_liner", "")
            style = card.get("mention_style", "light")

            if style == "light":
                lines.append(f"你想起了：{one_liner}")
            elif style == "partial":
                scene = card.get("scene", "")
                lines.append(f"你想起了：{one_liner}")
                if scene:
                    lines.append(f"  （场景：{scene}）")
            else:
                lines.append(f"你想起了：{one_liner}")

        return "\n".join(lines)

    def get_experience_for_prompt(self) -> str:
        """获取最近几场直播反思摘要（注入 prompt）。"""
        if not self._reflections:
            return ""

        recent = self._reflections[-RECENT_REFLECTIONS_FOR_PROMPT:]
        lines = []
        for r in recent:
            # 压缩成一行
            content_short = r.content[:80] + "..." if len(r.content) > 80 else r.content
            lines.append(f"- {r.stream_date}: {content_short}")

        return "你最近几场直播的感受：\n" + "\n".join(lines)

    def get_meme_context_for_prompt(self, text: str) -> str:
        """检查梗防火墙，如果命中则返回回应策略提示。"""
        entry = self.check_meme_firewall(text)
        if not entry:
            return ""

        interpretation = entry.get("default_interpretation", "")
        strategy = entry.get("default_strategy", "")
        avoid = entry.get("avoid_reply_styles", [])

        parts = []
        if interpretation:
            parts.append(f"注意：这条弹幕可能的意思是「{interpretation}」")
        if strategy:
            parts.append(f"建议策略：{strategy}")
        if avoid:
            parts.append("避免：" + "、".join(avoid))

        return "\n".join(parts)

    # ============================================================
    # 反思日记
    # ============================================================

    async def generate_reflection(
        self,
        session_summary: dict,
        llm_call: Callable[[str, str], Awaitable[str]],
    ) -> str:
        """下播后生成角色反思日记。

        Args:
            session_summary: StageMemory.end_session() 返回的摘要
            llm_call: LLM 调用函数，签名 async def(system, user) -> str

        Returns:
            生成的反思文本
        """
        summary = session_summary.get("summary")
        if not summary:
            return ""

        # 从 summary 对象提取信息
        if hasattr(summary, 'to_dict'):
            s = summary.to_dict()
        elif isinstance(summary, dict):
            s = summary
        else:
            return ""

        stream_date = s.get("stream_date", date.today().isoformat())
        duration = s.get("duration_minutes", 0)
        total_msgs = s.get("total_messages", 0)
        total_gifts = s.get("total_gifts_rmb", 0)
        topics = s.get("topics", [])
        key_events = s.get("key_events", [])
        mood = s.get("mood_summary", "")

        # 构造 prompt
        identity = self._persona.get("identity", {})
        name = identity.get("name", "角色")

        system_prompt = (
            f"你是{name}，刚刚结束了一场直播。"
            f"请用第一人称写一段简短的直播反思日记（100-150字）。"
            f"写你今天的感受、印象深刻的事、学到的东西。"
            f"语气自然，像在写给自己看的日记，不要太正式。"
            f"不要列表，用自然段落。"
        )

        topics_str = "、".join(topics[:5]) if topics else "随便聊了聊"
        events_str = "；".join(key_events[-5:]) if key_events else "没什么特别的事"

        user_prompt = (
            f"今天直播了{duration:.0f}分钟，{total_msgs}条弹幕"
            f"{'，收到了¥' + str(int(total_gifts)) + '的礼物' if total_gifts > 0 else ''}。\n"
            f"聊的话题：{topics_str}\n"
            f"发生的事：{events_str}\n"
            f"整体氛围：{mood or '还行'}\n"
            f"请写反思日记。"
        )

        try:
            content = await llm_call(system_prompt, user_prompt)
        except Exception as e:
            print(f"[CharacterMemory] 反思生成失败: {e}")
            content = f"今天直播了{duration:.0f}分钟，聊了{topics_str}。"

        # 保存
        reflection = Reflection(
            stream_date=stream_date,
            session_id=s.get("session_id", ""),
            content=content,
            mood_summary=mood,
            highlights=key_events[-3:],
            created_at=datetime.now().isoformat(),
        )

        self._save_reflection(reflection)
        self._reflections.append(reflection)

        print(f"[CharacterMemory] 反思日记已生成 ({stream_date})")
        return content

    # ============================================================
    # 持久化
    # ============================================================

    def _save_reflection(self, reflection: Reflection):
        """保存反思日记到文件。"""
        fname = f"{reflection.stream_date}_{reflection.session_id}.json"
        path = os.path.join(self.reflections_dir, fname)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(reflection.to_dict(), f, ensure_ascii=False, indent=2)

    def _load_reflections(self):
        """加载最近的反思日记。"""
        self._reflections = []
        if not os.path.exists(self.reflections_dir):
            return

        files = sorted([
            f for f in os.listdir(self.reflections_dir)
            if f.endswith(".json")
        ])

        # 只加载最近N篇
        for fname in files[-(RECENT_REFLECTIONS_FOR_PROMPT + 2):]:
            path = os.path.join(self.reflections_dir, fname)
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                self._reflections.append(Reflection.from_dict(data))
            except Exception as e:
                print(f"[CharacterMemory] 加载反思失败 {fname}: {e}")

    # ============================================================
    # 统计与调试
    # ============================================================

    def get_stats(self) -> dict:
        """获取统计信息。"""
        cards = self._persona.get("backstory", {}).get("cards", [])
        return {
            "total_cards": len(cards),
            "cards_used_this_session": sum(
                1 for u in self._card_usage.values() if u.session_use_count > 0
            ),
            "total_reflections": len(self._reflections),
            "persona_loaded": bool(self._persona),
        }
