"""
memory/stream_consolidator.py — 直播版记忆固化器（Phase E）

下播后执行，从付费用户的 user_scratch 中提取长期记忆，
写入 UserMemory（profile + episodes）。

与旧版 consolidator.py 的区别：
  - 旧版：单用户会话模型，依赖 EpisodicMemory + SemanticMemory + ChromaDB
  - 新版：直播多用户模型，依赖 StageMemory + UserMemory，JSON 真相源

核心流程：
  1. 从 StageMemory.end_session() 拿到所有付费用户 scratch
  2. 对每个付费用户，用一次 LLM 调用提取：
     - fact_candidates: 用户事实候选
     - episode_candidates: 值得记住的互动摘要
     - impression_update: 角色对该用户的印象更新
     - closeness_delta: 熟悉度变化
     - session_summary: 本场互动一句话总结
  3. 用带冲突检测的方式写入 UserMemory
  4. 普通用户 scratch 不做任何固化

LLM 调用预算：
  - 每个付费用户 1 次 LLM 调用
  - 2小时直播约 5-10 个活跃付费用户 → 5-10 次调用
  - 加上角色反思 1 次 → 总计 ~6-11 次（远低于实时调用）

使用方式：
    consolidator = StreamConsolidator(user_memory=user_mem)
    result = await consolidator.consolidate_session(session_result, llm_call)
"""

import json
import re
from datetime import date
from typing import Callable, Awaitable, Optional


# ============================================================
# LLM 提取 prompt
# ============================================================

CONSOLIDATION_PROMPT = """你是一个对话分析助手，负责从直播互动记录中提取值得长期记住的信息。

## 用户信息
用户名：{user_name}
身份：{guard_level_cn}
今天是第 {day_message_count} 条弹幕

## 本场互动记录
{interaction_log}

## 已知的关于此用户的信息
{existing_facts}

## 提取要求
请严格以JSON格式输出，不要输出任何JSON以外的内容：

{{
    "fact_candidates": [
        {{
            "fact": "事实描述（一句话）",
            "confidence": 0.8,
            "tone_tag": "stable"
        }}
    ],
    "episode_candidates": [
        {{
            "summary": "互动摘要（一句话）",
            "tags": ["关键词1", "关键词2"],
            "category": "interaction",
            "confidence": 0.8,
            "tone_tag": "stable"
        }}
    ],
    "impression_update": "角色对此用户的整体印象更新（一句话，如无变化则为空字符串）",
    "closeness_delta": 0.0,
    "session_summary": "本场互动一句话总结"
}}

## 字段说明
- fact_candidates: 用户暴露的事实信息（名字、年龄、专业、宠物、偏好、经历等）
  - confidence: 0.0-1.0，越确定越高。明显的玩笑/反讽给低分
  - tone_tag: "stable"（不太会变的事实）/ "dynamic"（可能变化的状态）/ "joke_possible"（可能在开玩笑）
  - 注意：只提取用户自己说的信息，不要编造。如果没有新事实，返回空列表

- episode_candidates: 值得跨场次记住的互动片段
  - 只记有意义的互动，日常寒暄不用记
  - category: "interaction"（互动）/ "fact"（事实相关）/ "emotional"（情感交流）/ "gift"（礼物相关）
  - 如果没有值得记住的互动，返回空列表

- impression_update: 角色对用户的新印象。如果没有明显变化，留空字符串""
- closeness_delta: 熟悉度变化量，-0.1 到 +0.1 之间。正常聊天+0.01~0.03，深度交流+0.03~0.05，不愉快为负
- session_summary: 一句话总结本场互动
"""


# ============================================================
# StreamConsolidator 主类
# ============================================================

class StreamConsolidator:
    """直播版记忆固化器。

    下播后调用 consolidate_session()，从所有付费用户的 scratch 中
    提取长期记忆，写入 UserMemory。
    """

    def __init__(self, user_memory):
        """
        Args:
            user_memory: UserMemoryManager 实例
        """
        self.user_memory = user_memory

    async def consolidate_session(
        self,
        session_result: dict,
        llm_call: Callable[[str, str], Awaitable[str]],
    ) -> dict:
        """下播后执行完整的固化流程。

        Args:
            session_result: StageMemory.end_session() 返回的结果，包含：
                - summary: StreamSessionSummary
                - active_paid_users: [user_id, ...]
                - user_scratches: {user_id: scratch_dict, ...}
            llm_call: LLM 调用函数，签名 async def(system, user) -> str

        Returns:
            固化结果摘要 dict：
            {
                "users_processed": int,
                "facts_added": int,
                "episodes_added": int,
                "conflicts_found": int,
                "errors": [str, ...],
            }
        """
        paid_users = session_result.get("active_paid_users", [])
        scratches = session_result.get("user_scratches", {})
        summary_obj = session_result.get("summary")

        # 提取场次信息
        session_id = ""
        stream_date = date.today().isoformat()
        if summary_obj:
            if hasattr(summary_obj, 'session_id'):
                session_id = summary_obj.session_id
                stream_date = summary_obj.stream_date
            elif isinstance(summary_obj, dict):
                session_id = summary_obj.get("session_id", "")
                stream_date = summary_obj.get("stream_date", stream_date)

        result = {
            "users_processed": 0,
            "facts_added": 0,
            "episodes_added": 0,
            "conflicts_found": 0,
            "errors": [],
        }

        if not paid_users:
            print("[固化器] 本场无需固化的付费用户")
            return result

        print(f"[固化器] 开始固化 {len(paid_users)} 位付费用户的记忆...")

        for user_id in paid_users:
            scratch_dict = scratches.get(user_id)
            if not scratch_dict:
                continue

            try:
                user_result = await self._consolidate_one_user(
                    user_id=user_id,
                    scratch_dict=scratch_dict,
                    llm_call=llm_call,
                    session_id=session_id,
                    stream_date=stream_date,
                )
                result["users_processed"] += 1
                result["facts_added"] += user_result.get("facts_added", 0)
                result["episodes_added"] += user_result.get("episodes_added", 0)
                result["conflicts_found"] += user_result.get("conflicts_found", 0)

            except Exception as e:
                error_msg = f"用户 {user_id} 固化失败: {e}"
                print(f"[固化器] {error_msg}")
                result["errors"].append(error_msg)

        print(f"[固化器] 固化完成: {result['users_processed']}人 | "
              f"{result['facts_added']}事实 | "
              f"{result['episodes_added']}记忆 | "
              f"{result['conflicts_found']}冲突")

        return result

    async def _consolidate_one_user(
        self,
        user_id: str,
        scratch_dict: dict,
        llm_call: Callable[[str, str], Awaitable[str]],
        session_id: str,
        stream_date: str,
    ) -> dict:
        """固化单个付费用户的 scratch。

        Returns:
            {"facts_added": int, "episodes_added": int, "conflicts_found": int}
        """
        user_name = scratch_dict.get("user_name", "未知用户")
        guard_level = scratch_dict.get("guard_level", "captain")
        guard_level_cn = {"captain": "舰长", "admiral": "提督",
                          "governor": "总督"}.get(guard_level, "舰长")

        # 确保 profile 存在
        self.user_memory.ensure_profile(user_id, user_name, guard_level)

        # 构造互动日志
        interaction_log = self._format_scratch_for_llm(scratch_dict)

        # 获取已有事实
        profile = self.user_memory.get_profile(user_id)
        existing_facts = "无" if not profile or not profile.known_facts else \
            "、".join(profile.known_facts[:10])

        # 如果互动太少（只有1条消息且没有事件），跳过 LLM 调用
        msg_count = scratch_dict.get("day_message_count", 0)
        event_count = len(scratch_dict.get("event_marks", []))
        if msg_count <= 1 and event_count == 0:
            # 仅更新统计，不调 LLM
            self.user_memory.update_profile(
                user_id,
                session_summary=f"简短互动，{msg_count}条弹幕",
                session_date=stream_date,
                messages_count=msg_count,
                gifts_rmb=scratch_dict.get("day_gift_total", 0),
            )
            print(f"  [固化] {user_name}: 互动太少，仅更新统计")
            return {"facts_added": 0, "episodes_added": 0, "conflicts_found": 0}

        # 调 LLM 提取
        system_prompt = (
            "你是一个精确的对话分析助手。只输出JSON，不要输出任何其他文字。"
            "不要加```json标记。"
        )
        user_prompt = CONSOLIDATION_PROMPT.format(
            user_name=user_name,
            guard_level_cn=guard_level_cn,
            day_message_count=msg_count,
            interaction_log=interaction_log,
            existing_facts=existing_facts,
        )

        raw_result = await llm_call(system_prompt, user_prompt)
        extracted = self._parse_llm_result(raw_result)

        # 写入 UserMemory
        user_result = {"facts_added": 0, "episodes_added": 0, "conflicts_found": 0}

        # (1) 事实候选 → 带冲突检测写入 profile
        fact_candidates = extracted.get("fact_candidates", [])
        if fact_candidates:
            conflicts = self.user_memory.update_profile_facts_with_conflict_check(
                user_id, fact_candidates
            )
            user_result["facts_added"] = len(fact_candidates) - len(conflicts)
            user_result["conflicts_found"] = len(conflicts)

            if conflicts:
                # 冲突信息作为 episode 记录下来，方便后续自然确认
                for conflict in conflicts:
                    self.user_memory.add_episode(
                        user_id=user_id,
                        summary=f"[冲突待确认] 新信息「{conflict['new']}」"
                                f"与已有信息「{conflict['old']}」矛盾",
                        tags=["conflict"],
                        category="fact",
                        confidence=conflict.get("confidence", 0.5),
                        tone_tag="conflict_candidate",
                        source="scratch_consolidation",
                        stream_date=stream_date,
                        session_id=session_id,
                    )

        # (2) 互动摘要 → 写入 episodes
        for ep_candidate in extracted.get("episode_candidates", []):
            summary = ep_candidate.get("summary", "").strip()
            if not summary:
                continue
            self.user_memory.add_episode(
                user_id=user_id,
                summary=summary,
                tags=ep_candidate.get("tags", []),
                category=ep_candidate.get("category", "interaction"),
                confidence=ep_candidate.get("confidence", 0.8),
                tone_tag=ep_candidate.get("tone_tag", "stable"),
                source="scratch_consolidation",
                stream_date=stream_date,
                session_id=session_id,
            )
            user_result["episodes_added"] += 1

        # (3) 印象更新 + 熟悉度 + 统计
        impression = extracted.get("impression_update", "")
        closeness_delta = extracted.get("closeness_delta", 0.0)
        session_summary = extracted.get("session_summary", "")

        # 提取 tags（从所有 episode_candidates 的 tags 中去重）
        all_tags = []
        for ep in extracted.get("episode_candidates", []):
            all_tags.extend(ep.get("tags", []))
        unique_tags = list(dict.fromkeys(all_tags))  # 去重保序

        self.user_memory.update_profile(
            user_id,
            tags=unique_tags if unique_tags else None,
            impression=impression if impression else None,
            closeness_delta=closeness_delta,
            session_summary=session_summary,
            session_date=stream_date,
            messages_count=msg_count,
            gifts_rmb=scratch_dict.get("day_gift_total", 0),
        )

        print(f"  [固化] {user_name}: "
              f"{user_result['facts_added']}事实 "
              f"{user_result['episodes_added']}记忆 "
              f"{user_result['conflicts_found']}冲突 "
              f"亲密度{closeness_delta:+.2f}")

        return user_result

    # ============================================================
    # 格式化 scratch 为 LLM 可读文本
    # ============================================================

    def _format_scratch_for_llm(self, scratch_dict: dict) -> str:
        """把 user_scratch 格式化为 LLM 可读的互动日志。"""
        parts = []

        # 用户发言
        messages = scratch_dict.get("recent_messages", [])
        if messages:
            parts.append("### 用户发言")
            for msg in messages:
                time_str = msg.get("time", "")
                text = msg.get("text", "")
                msg_type = msg.get("type", "danmaku")
                if msg_type == "super_chat":
                    parts.append(f"  {time_str} [SC] {text}")
                else:
                    parts.append(f"  {time_str} {text}")

        # 角色回复
        replies = scratch_dict.get("reply_history", [])
        if replies:
            parts.append("\n### 角色回复")
            for reply in replies:
                time_str = reply.get("time", "")
                text = reply.get("text", "")
                parts.append(f"  {time_str} {text}")

        # 事件
        events = scratch_dict.get("event_marks", [])
        if events:
            parts.append("\n### 事件")
            for event in events:
                parts.append(f"  {event}")

        # 当天已提取的临时事实
        temp_facts = scratch_dict.get("temp_facts", [])
        if temp_facts:
            parts.append("\n### 当天已记录的临时信息")
            for fact in temp_facts:
                parts.append(f"  - {fact}")

        # 礼物
        gift_total = scratch_dict.get("day_gift_total", 0)
        if gift_total > 0:
            parts.append(f"\n### 礼物：本场共 ¥{gift_total:.0f}")

        return "\n".join(parts) if parts else "（互动记录为空）"

    # ============================================================
    # LLM 结果解析
    # ============================================================

    def _parse_llm_result(self, raw_text: str) -> dict:
        """从 LLM 输出中解析 JSON 结果，带容错。"""
        if not raw_text:
            return self._empty_result()

        # 尝试直接解析
        try:
            result = json.loads(raw_text)
            return self._validate_result(result)
        except (json.JSONDecodeError, TypeError):
            pass

        # 尝试提取 ```json ... ``` 块
        json_match = re.search(r'```(?:json)?\s*\n?(.*?)\n?```', raw_text, re.DOTALL)
        if json_match:
            try:
                result = json.loads(json_match.group(1))
                return self._validate_result(result)
            except (json.JSONDecodeError, TypeError):
                pass

        # 尝试找 { ... }
        brace_match = re.search(r'\{.*\}', raw_text, re.DOTALL)
        if brace_match:
            try:
                result = json.loads(brace_match.group())
                return self._validate_result(result)
            except (json.JSONDecodeError, TypeError):
                pass

        print(f"[固化器] 无法解析LLM输出: {raw_text[:200]}...")
        return self._empty_result()

    def _validate_result(self, result: dict) -> dict:
        """验证并规范化提取结果。"""
        if not isinstance(result, dict):
            return self._empty_result()

        validated = self._empty_result()

        # fact_candidates
        facts = result.get("fact_candidates", [])
        if isinstance(facts, list):
            for f in facts:
                if isinstance(f, dict) and f.get("fact"):
                    validated["fact_candidates"].append({
                        "fact": str(f["fact"]).strip(),
                        "confidence": min(1.0, max(0.0, float(f.get("confidence", 0.5)))),
                        "tone_tag": str(f.get("tone_tag", "stable")),
                    })

        # episode_candidates
        episodes = result.get("episode_candidates", [])
        if isinstance(episodes, list):
            for ep in episodes:
                if isinstance(ep, dict) and ep.get("summary"):
                    validated["episode_candidates"].append({
                        "summary": str(ep["summary"]).strip(),
                        "tags": [str(t) for t in ep.get("tags", []) if t],
                        "category": str(ep.get("category", "interaction")),
                        "confidence": min(1.0, max(0.0, float(ep.get("confidence", 0.8)))),
                        "tone_tag": str(ep.get("tone_tag", "stable")),
                    })

        # impression_update
        impression = result.get("impression_update", "")
        validated["impression_update"] = str(impression).strip() if impression else ""

        # closeness_delta
        try:
            delta = float(result.get("closeness_delta", 0.0))
            validated["closeness_delta"] = max(-0.1, min(0.1, delta))
        except (TypeError, ValueError):
            pass

        # session_summary
        summary = result.get("session_summary", "")
        validated["session_summary"] = str(summary).strip() if summary else ""

        return validated

    @staticmethod
    def _empty_result() -> dict:
        return {
            "fact_candidates": [],
            "episode_candidates": [],
            "impression_update": "",
            "closeness_delta": 0.0,
            "session_summary": "",
        }
