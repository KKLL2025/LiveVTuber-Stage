"""
Relationship Updater - 每轮关系更新（FB2）

每轮对话后调用，更新关系进度和依赖度，检查阶段转换。
参照 architecture_v3.md 第 4.1 节 FB2。
"""

import os
import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))

from core.models import ArchitectureInput, LLMOutput
from core.relationship.phase import RelationshipManager


# 正向情绪列表（emotion2vec 的标签）
POSITIVE_EMOTIONS = ["happy", "surprised"]
NEGATIVE_EMOTIONS = ["angry", "sad", "frustrated"]
DEEP_EMOTIONS = ["sad", "fearful"]  # 可能引发深度对话的情绪

# 深度对话关键词
DEEP_KEYWORDS = [
    "深度对话", "敞开心扉", "内心", "害怕", "担心",
    "压力", "困惑", "迷茫", "感动", "信任",
]


class RelationshipUpdater:
    """关系更新器：每轮调用，轻量计算，更新进度和依赖度。"""

    def __init__(self, manager: RelationshipManager):
        self.manager = manager

    def update_after_turn(self,
                          user_input: ArchitectureInput,
                          llm_output: LLMOutput) -> None:
        """
        每轮对话后调用。更新关系进度、依赖度，检查阶段转换。

        Args:
            user_input: 用户输入
            llm_output: LLM输出
        """
        # 1. 更新互动计数
        self.manager.total_interactions += 1

        # 2. 根据用户情绪调整进度
        progress_delta = self._calculate_progress_delta(user_input, llm_output)
        self.manager.phase_progress += progress_delta
        # 进度不超过1.0
        self.manager.phase_progress = min(self.manager.phase_progress, 1.0)

        # 3. 更新依赖度（只升不降，缓慢增长）
        self._update_dependency(user_input)

        # 4. 检测深度对话
        if self._is_deep_conversation(user_input, llm_output):
            self.manager.deep_conversations += 1

        # 5. 检查阶段转换
        self.manager.check_and_advance()

        # 6. 持久化
        self.manager.save_state()

    def _calculate_progress_delta(self,
                                  user_input: ArchitectureInput,
                                  llm_output: LLMOutput) -> float:
        """计算本轮的进度增量。"""
        delta = 0.0

        # 基础进度：每轮微量增长
        delta += 0.003

        # 正向情绪加成
        if user_input.voice_emotion in POSITIVE_EMOTIONS:
            delta += 0.005

        # 深度对话额外加成
        if self._is_deep_conversation(user_input, llm_output):
            delta += 0.02

        # 用户主动提问角色个人问题（说明兴趣增长）
        personal_indicators = ["你喜欢", "你觉得", "你会", "你的"]
        if any(kw in user_input.text for kw in personal_indicators):
            delta += 0.005

        # 用户输入较长说明投入度高
        if len(user_input.text) > 50:
            delta += 0.003

        # memory_hints 中有高质量信号
        hints_text = " ".join(llm_output.memory_hints)
        if any(kw in hints_text for kw in DEEP_KEYWORDS):
            delta += 0.01

        return delta

    def _update_dependency(self, user_input: ArchitectureInput) -> None:
        """更新依赖度模型（只升不降）。"""
        dep = self.manager.dependency

        # 每轮微量增长
        dep["习惯依赖"] = min(dep["习惯依赖"] + 0.002, 1.0)

        # 情感类输入增加情感依赖
        if user_input.voice_emotion in POSITIVE_EMOTIONS + DEEP_EMOTIONS:
            dep["情感依赖"] = min(dep["情感依赖"] + 0.003, 1.0)

        # 较长输入可能说明智识交流
        if len(user_input.text) > 30:
            dep["智识依赖"] = min(dep["智识依赖"] + 0.002, 1.0)

        # 综合依赖 = 三者加权平均
        dep["综合依赖"] = (
            dep["情感依赖"] * 0.4 +
            dep["智识依赖"] * 0.3 +
            dep["习惯依赖"] * 0.3
        )

    def _is_deep_conversation(self,
                              user_input: ArchitectureInput,
                              llm_output: LLMOutput) -> bool:
        """判断本轮是否为深度对话。"""
        # 情绪信号
        if user_input.voice_emotion in DEEP_EMOTIONS:
            return True

        # 内容信号
        deep_content_kw = ["害怕", "担心", "压力", "困惑", "迷茫",
                           "难过", "孤独", "失望", "信任你", "只跟你说"]
        if any(kw in user_input.text for kw in deep_content_kw):
            return True

        # LLM memory_hints 中的信号
        hints = " ".join(llm_output.memory_hints)
        if any(kw in hints for kw in DEEP_KEYWORDS):
            return True

        return False
