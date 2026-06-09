"""
Memory Consolidator - 记忆固化器

会话结束后调用一次 LLM，从整段对话中提取：
- key_events: 关键事件
- user_facts: 用户新事实
- trait_signals: 特质信号
- conversation_summary: 一句话总结
- relationship_quality: 关系质量评分 (-1 到 1)

然后分别写入 Episodic Memory 和 Semantic Memory。
参照 architecture_v3.md 第 4.1 节 FB1。
"""

import json
import re
import uuid
from datetime import datetime, date
from typing import Optional

import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))

from core.models import Message, Episode
from core.memory.episodic import EpisodicMemory
from core.memory.semantic import SemanticMemory


# 提取prompt模板
CONSOLIDATION_PROMPT = """你是一个对话分析助手。请分析以下对话，提取关键信息。

## 对话记录
{conversation}

## 提取要求
请严格以JSON格式输出以下信息，不要输出任何其他内容：

{{
    "key_events": [
        {{
            "summary": "事件描述（一句话）",
            "emotion": "用户在该事件中的主要情绪",
            "tags": ["关键词1", "关键词2"]
        }}
    ],
    "user_facts": {{
        "发现的键": "对应的值"
    }},
    "trait_signals": ["用户展现的正向特质信号，如善于倾听、有责任心等"],
    "conversation_summary": "用一句话总结本次对话的主题和氛围",
    "relationship_quality": 0.0
}}

## 字段说明
- 注意：提取前判断用户陈述的可信度，明显的开玩笑、反讽不应作为事实记录，或者备注可信度0.0-1.0.
- key_events: 值得长期记住的关键事件。只记重要的，日常寒暄不用记。如果没有关键事件，返回空列表。
- user_facts: 用户暴露的新事实（名字、年龄、专业、偏好、经历等），用中文键名。如果没有新事实，返回空对象。
- trait_signals: 用户展现的正向性格特质（如善于倾听、幽默感、有责任心、温柔、坚韧等）。只记明确展现出来的，不要猜测。如果没有，返回空列表。
- conversation_summary: 一句话总结。
- relationship_quality: 本次对话的关系质量评分，-1到1之间的浮点数。正常闲聊约0.0-0.1，深度交流0.2-0.5，特别亲密或突破性对话0.5-1.0，不愉快的对话为负值。
"""


class MemoryConsolidator:
    """记忆固化器：会话结束后从对话中提取信息并持久化。"""

    def __init__(self,
                 episodic: EpisodicMemory,
                 semantic: SemanticMemory):
        self.episodic = episodic
        self.semantic = semantic

    async def consolidate(self, conversation: list[Message]) -> dict:
        """
        会话结束后调用。用一次LLM调用提取所有信息，然后写入存储。

        Args:
            conversation: 本次会话的所有消息列表

        Returns:
            提取结果dict，包含 key_events, user_facts, trait_signals,
            conversation_summary, relationship_quality
        """
        if not conversation:
            return self._empty_result()

        # 过滤掉太短的对话（少于2轮没什么好提取的）
        user_messages = [m for m in conversation if m.role == "user"]
        if len(user_messages) < 1:
            return self._empty_result()

        # 1. 格式化对话记录
        conv_text = self._format_conversation(conversation)

        # 2. 调用LLM提取
        prompt = CONSOLIDATION_PROMPT.format(conversation=conv_text)
        result = await self._call_llm_extract(prompt)

        # 3. 写入各个存储
        self._save_to_episodic(result)
        self._save_to_semantic(result)

        return result

    # ========== 存储写入 ==========

    def _save_to_episodic(self, result: dict) -> None:
        """将关键事件写入情景记忆。"""
        today = date.today().isoformat()
        for i, event in enumerate(result.get("key_events", [])):
            if not isinstance(event, dict):
                continue

            summary = event.get("summary", "")
            if not summary:
                continue

            ep = Episode(
                id=f"ep_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:4]}",
                date=today,
                summary=summary,
                user_emotion=event.get("emotion", "unknown"),
                tags=event.get("tags", []),
                relationship_impact=result.get("relationship_quality", 0.0),
                trait_signals=result.get("trait_signals", []),
            )
            self.episodic.add_episode(ep)

        # 如果没有关键事件但有有意义的总结，也存一条概要
        if not result.get("key_events") and result.get("conversation_summary"):
            summary = result["conversation_summary"]
            if len(summary) > 5:  # 排除太短的无意义总结
                ep = Episode(
                    id=f"ep_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:4]}",
                    date=today,
                    summary=f"[对话概要] {summary}",
                    user_emotion="neutral",
                    tags=[],
                    relationship_impact=result.get("relationship_quality", 0.0),
                )
                self.episodic.add_episode(ep)

    def _save_to_semantic(self, result: dict) -> None:
        """将用户事实写入语义记忆，并更新对话计数。"""
        # 更新用户事实
        user_facts = result.get("user_facts", {})
        if isinstance(user_facts, dict) and user_facts:
            self.semantic.update_facts(user_facts)

        # 递增对话计数
        self.semantic.increment_interaction_count()

    # ========== LLM调用 ==========

    async def _call_llm_extract(self, prompt: str) -> dict:
        """调用LLM提取信息，返回解析后的dict。"""
        try:
            from llm.deepseek import chat
            raw_result = await chat(
                system="你是一个精确的对话分析助手。只输出JSON，不要输出任何其他文字。",
                messages=[{"role": "user", "content": prompt}]
            )

            # raw_result 可能是 dict 或 str
            if isinstance(raw_result, dict):
                # chat() 已经返回了解析后的dict
                raw_text = raw_result.get("content", str(raw_result))
            else:
                raw_text = str(raw_result)

            return self._parse_extraction_result(raw_text)

        except Exception as e:
            print(f"[Consolidator] LLM调用失败: {e}")
            return self._empty_result()

    def _parse_extraction_result(self, raw_text: str) -> dict:
        """从LLM输出中解析JSON结果，带容错。"""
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

        # 尝试找到第一个 { 到最后一个 } 之间的内容
        brace_match = re.search(r'\{.*\}', raw_text, re.DOTALL)
        if brace_match:
            try:
                result = json.loads(brace_match.group())
                return self._validate_result(result)
            except (json.JSONDecodeError, TypeError):
                pass

        print(f"[Consolidator] 无法解析LLM输出: {raw_text[:200]}...")
        return self._empty_result()

    def _validate_result(self, result: dict) -> dict:
        """验证并规范化提取结果，补全缺失字段。"""
        validated = {
            "key_events": [],
            "user_facts": {},
            "trait_signals": [],
            "conversation_summary": "",
            "relationship_quality": 0.0,
        }

        if not isinstance(result, dict):
            return validated

        # key_events
        events = result.get("key_events", [])
        if isinstance(events, list):
            for event in events:
                if isinstance(event, dict) and event.get("summary"):
                    validated["key_events"].append({
                        "summary": str(event["summary"]),
                        "emotion": str(event.get("emotion", "unknown")),
                        "tags": [str(t) for t in event.get("tags", []) if t],
                    })
                elif isinstance(event, str) and event:
                    # LLM可能返回纯字符串列表
                    validated["key_events"].append({
                        "summary": event,
                        "emotion": "unknown",
                        "tags": [],
                    })

        # user_facts
        facts = result.get("user_facts", {})
        if isinstance(facts, dict):
            validated["user_facts"] = {
                str(k): str(v) for k, v in facts.items() if k and v
            }

        # trait_signals
        signals = result.get("trait_signals", [])
        if isinstance(signals, list):
            validated["trait_signals"] = [str(s) for s in signals if s]

        # conversation_summary
        summary = result.get("conversation_summary", "")
        validated["conversation_summary"] = str(summary) if summary else ""

        # relationship_quality
        try:
            quality = float(result.get("relationship_quality", 0.0))
            validated["relationship_quality"] = max(-1.0, min(1.0, quality))
        except (TypeError, ValueError):
            validated["relationship_quality"] = 0.0

        return validated

    # ========== 工具方法 ==========

    def _format_conversation(self, messages: list[Message]) -> str:
        """格式化对话记录为文本。"""
        lines = []
        for msg in messages:
            role_label = "用户" if msg.role == "user" else "角色"
            emotion_suffix = f" [{msg.emotion}]" if msg.emotion else ""
            lines.append(f"{role_label}{emotion_suffix}: {msg.content}")
        return "\n".join(lines)

    @staticmethod
    def _empty_result() -> dict:
        return {
            "key_events": [],
            "user_facts": {},
            "trait_signals": [],
            "conversation_summary": "",
            "relationship_quality": 0.0,
        }
