"""
memory/ — 直播版三层记忆系统

三层结构：
  ① CharacterMemory — 角色自身长期记忆（人设/经历卡/反思）
  ② StageMemory     — 直播现场与当天阶段记忆（全局状态/用户scratch）
  ③ UserMemory      — 付费用户跨场次长期记忆（profile/episodes）

辅助模块：
  StreamConsolidator — 下播后记忆固化器（scratch → UserMemory）
"""

from memory.stage_memory import StageMemory
from memory.character_memory import CharacterMemory
from memory.user_memory import UserMemoryManager, UserProfile, UserEpisode
from memory.stream_consolidator import StreamConsolidator

__all__ = [
    "StageMemory",
    "CharacterMemory",
    "UserMemoryManager",
    "UserProfile",
    "UserEpisode",
    "StreamConsolidator",
]
