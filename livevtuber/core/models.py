"""
核心数据结构定义
这是整个项目的"合同"——所有模块的输入输出都用这些类。
"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Optional


# ============================================================
# 关系阶段枚举
# ============================================================

class RelationshipPhase(Enum):
    """关系发展的五个阶段，对应 behavior_params.yaml 中的五组参数。"""
    CURIOSITY = "好奇期"
    FAMILIARITY = "熟悉期"
    TRUST = "信任期"
    ATTACHMENT = "依恋期"
    DEEP_BOND = "深层纽带"


# ============================================================
# 输入相关
# ============================================================

@dataclass
class ArchitectureInput:
    """情感架构的输入。
    
    Phase 1 中 voice_emotion 由文字模拟（固定为 neutral）。
    Phase 2 接入 emotion2vec+ 后会填入真实的语音情绪。
    """
    text: str                                          # 用户说的话（ASR转写或直接文字输入）
    voice_emotion: str = "neutral"                     # 语音情绪标签（emotion2vec+的9类之一）
    voice_emotion_scores: dict = field(default_factory=dict)  # 各情绪的置信度分数
    timestamp: datetime = field(default_factory=datetime.now)


# ============================================================
# LLM 输出相关
# ============================================================

@dataclass
class LLMOutput:
    """LLM返回的结构化输出。
    
    LLM被要求以JSON格式回复，parse后填入这个结构。
    如果JSON解析失败，response_text会填入原始文本，其他字段用默认值。
    """
    response_text: str                                 # 角色说的话
    emotion_tag: str = "微笑"                          # 角色此刻的情绪（从action_tags.yaml选）
    action_tag: str = "微笑"                           # 角色的动作（从action_tags.yaml选）
    memory_hints: list[str] = field(default_factory=list)    # 值得记住的要点
    internal_thought: str = ""                         # 角色内心独白（debug用，不展示给用户）
    raw_json: dict = field(default_factory=dict)       # 原始JSON（debug用）


# ============================================================
# 对话消息
# ============================================================

@dataclass
class Message:
    """一条对话消息，可以是用户说的也可以是角色说的。"""
    role: str                                          # "user" 或 "assistant"
    content: str                                       # 消息文本内容
    timestamp: datetime = field(default_factory=datetime.now)
    emotion: str = ""                                  # 用户的voice_emotion 或 角色的emotion_tag


# ============================================================
# 记忆相关
# ============================================================

@dataclass
class Episode:
    """情景记忆中的一个条目。
    
    代表一次对话中发生的一件"值得记住的事"。
    存储在 ChromaDB（用于语义检索）和 data/memory/日期.md（人类可读）中。
    """
    id: str                                            # 唯一ID，格式如 "ep_20250325_001"
    date: str                                          # 日期字符串 "2025-03-25"
    summary: str                                       # 事件摘要（一两句话）
    user_emotion: str                                  # 当时用户的情绪
    tags: list[str] = field(default_factory=list)      # 话题标签 ["考试", "压力"]
    relationship_impact: float = 0.0                   # 对关系的影响 -1.0 到 1.0
    trait_signals: list[str] = field(default_factory=list)  # 发现的特质信号


@dataclass
class UserTrait:
    """已发现的用户特质。
    
    由 TraitDiscovery 模块管理。
    同一特质需要积累3个以上的evidence才会被确认。
    确认后角色会在合适时机表达对这个特质的欣赏。
    """
    trait: str                                         # 特质名称，如 "善于倾听"
    evidence: list[str] = field(default_factory=list)  # 支撑证据（事件摘要列表）
    discovery_date: str = ""                           # 发现日期
    confidence: float = 0.0                            # 置信度 0.0-1.0
    mentioned_count: int = 0                           # 角色已表达欣赏的次数
