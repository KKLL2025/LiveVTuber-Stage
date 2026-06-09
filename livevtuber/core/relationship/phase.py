"""
Relationship Phase Manager - 关系阶段管理

从 relationship_state.md 读写关系状态，管理阶段转换。
参照 architecture_v3.md 第 3.3 节。

阶段转换规则：
    好奇→熟悉:    5次对话,  进度>=0.8
    熟悉→信任:   15次对话 + 2特质, 进度>=0.8
    信任→依恋:   30次对话 + 3特质, 进度>=0.8
    依恋→深层纽带: 50次对话 + 5特质, 进度>=0.8
"""

import os
import re
from typing import Optional

import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
from core.models import RelationshipPhase


# 阶段转换的最低门槛
TRANSITION_REQUIREMENTS = {
    RelationshipPhase.CURIOSITY: {
        "min_interactions": 5,
        "min_traits": 0,
        "next": RelationshipPhase.FAMILIARITY,
    },
    RelationshipPhase.FAMILIARITY: {
        "min_interactions": 15,
        "min_traits": 2,
        "next": RelationshipPhase.TRUST,
    },
    RelationshipPhase.TRUST: {
        "min_interactions": 30,
        "min_traits": 3,
        "next": RelationshipPhase.ATTACHMENT,
    },
    RelationshipPhase.ATTACHMENT: {
        "min_interactions": 50,
        "min_traits": 5,
        "next": RelationshipPhase.DEEP_BOND,
    },
    RelationshipPhase.DEEP_BOND: None,  # 终态，不再转换
}

# 阶段顺序列表
PHASE_ORDER = [
    RelationshipPhase.CURIOSITY,
    RelationshipPhase.FAMILIARITY,
    RelationshipPhase.TRUST,
    RelationshipPhase.ATTACHMENT,
    RelationshipPhase.DEEP_BOND,
]

# 中文名 -> enum 映射
PHASE_NAME_MAP = {phase.value: phase for phase in RelationshipPhase}

# 初始 MD 模板
INITIAL_STATE = """# 关系状态

## 当前阶段
- 阶段: 好奇期
- 阶段进度: 0.0
- 转换阈值: 0.8

## 量化指标
- 总互动次数: 0
- 总互动时长: 0
- 已发现特质数: 0
- 深度对话次数: 0

## 依赖度模型
- 情感依赖: 0.0
- 智识依赖: 0.0
- 习惯依赖: 0.0
- 综合依赖: 0.0

## 行为参数（当前阶段）
- 语气: 礼貌、略带俏皮、保持适当距离
- 称呼: 你
- 主动性: 被动为主，偶尔好奇提问
- 自我暴露: 只分享表面信息和公开设定
- 对用户态度: 友善但克制
- 特殊行为: 偶尔展现让用户意外的特质
"""


class RelationshipManager:
    """关系阶段管理器：从 MD 文件读写状态，管理转换逻辑。"""

    def __init__(self, state_path: str = "data/relationship_state.md",
                 behavior_params: Optional[dict] = None):
        """
        Args:
            state_path: relationship_state.md 文件路径
            behavior_params: behavior_params.yaml 加载后的 dict（可选）
        """
        self.state_path = state_path
        self.behavior_params = behavior_params or {}

        # 内存中的状态缓存
        self.phase: RelationshipPhase = RelationshipPhase.CURIOSITY
        self.phase_progress: float = 0.0
        self.transition_threshold: float = 0.8
        self.total_interactions: int = 0
        self.total_hours: float = 0.0
        self.discovered_traits: int = 0
        self.deep_conversations: int = 0
        self.dependency = {
            "情感依赖": 0.0,
            "智识依赖": 0.0,
            "习惯依赖": 0.0,
            "综合依赖": 0.0,
        }

        # 初始化：如果文件不存在则创建，然后加载
        if not os.path.exists(self.state_path):
            os.makedirs(os.path.dirname(self.state_path) or ".", exist_ok=True)
            self._write_file(INITIAL_STATE.lstrip())

        self.load_state()

    def load_state(self) -> dict:
        """从 MD 文件解析当前状态到内存。"""
        content = self._read_file()

        # 解析当前阶段
        phase_str = self._extract(content, "阶段", default="好奇期")
        # 只取冒号后面的值，不要匹配到"阶段进度"
        self.phase = PHASE_NAME_MAP.get(phase_str, RelationshipPhase.CURIOSITY)

        self.phase_progress = float(self._extract(content, "阶段进度", default="0.0"))
        self.transition_threshold = float(self._extract(content, "转换阈值", default="0.8"))

        self.total_interactions = int(self._extract(content, "总互动次数", default="0"))
        self.total_hours = float(self._extract(content, "总互动时长", default="0"))
        self.discovered_traits = int(self._extract(content, "已发现特质数", default="0"))
        self.deep_conversations = int(self._extract(content, "深度对话次数", default="0"))

        self.dependency["情感依赖"] = float(self._extract(content, "情感依赖", default="0.0"))
        self.dependency["智识依赖"] = float(self._extract(content, "智识依赖", default="0.0"))
        self.dependency["习惯依赖"] = float(self._extract(content, "习惯依赖", default="0.0"))
        self.dependency["综合依赖"] = float(self._extract(content, "综合依赖", default="0.0"))

        return self._to_dict()

    def save_state(self) -> None:
        """将内存中的状态写回 MD 文件。"""
        # 获取当前阶段的行为参数
        phase_key = self._phase_to_config_key(self.phase)
        behavior = self.behavior_params.get(phase_key, {})

        content = f"""# 关系状态

## 当前阶段
- 阶段: {self.phase.value}
- 阶段进度: {self.phase_progress:.4f}
- 转换阈值: {self.transition_threshold}

## 量化指标
- 总互动次数: {self.total_interactions}
- 总互动时长: {self.total_hours:.1f}
- 已发现特质数: {self.discovered_traits}
- 深度对话次数: {self.deep_conversations}

## 依赖度模型
- 情感依赖: {self.dependency['情感依赖']:.4f}
- 智识依赖: {self.dependency['智识依赖']:.4f}
- 习惯依赖: {self.dependency['习惯依赖']:.4f}
- 综合依赖: {self.dependency['综合依赖']:.4f}

## 行为参数（当前阶段）
- 语气: {behavior.get('语气', '友善')}
- 称呼: {behavior.get('称呼', '你')}
- 主动性: {behavior.get('主动性', '适度')}
- 自我暴露: {behavior.get('自我暴露', '适度')}
- 对用户态度: {behavior.get('对用户态度', '友善')}
- 特殊行为: {behavior.get('特殊行为', '无')}
"""
        self._write_file(content)

    def get_current_phase(self) -> RelationshipPhase:
        return self.phase

    def get_phase_progress(self) -> float:
        return self.phase_progress

    def check_and_advance(self) -> bool:
        """
        检查是否满足阶段转换条件。如果满足则自动转换并保存。

        Returns:
            True 如果发生了阶段转换
        """
        req = TRANSITION_REQUIREMENTS.get(self.phase)
        if req is None:
            return False  # 已是终态

        # 检查最低门槛
        if self.total_interactions < req["min_interactions"]:
            return False
        if self.discovered_traits < req["min_traits"]:
            return False

        # 检查进度阈值
        if self.phase_progress < self.transition_threshold:
            return False

        # 满足所有条件，执行转换
        old_phase = self.phase
        self.phase = req["next"]
        self.phase_progress = 0.0  # 新阶段进度重置

        print(f"[关系引擎] 阶段转换: {old_phase.value} → {self.phase.value}")
        self.save_state()
        return True

    def get_behavior_params(self) -> dict:
        """返回当前阶段的行为参数。"""
        phase_key = self._phase_to_config_key(self.phase)
        return self.behavior_params.get(phase_key, {})

    def get_state_text(self) -> str:
        """返回整个 MD 文件内容（用于注入 prompt）。"""
        return self._read_file()

    # ========== 内部方法 ==========

    def _to_dict(self) -> dict:
        return {
            "phase": self.phase.value,
            "progress": self.phase_progress,
            "interactions": self.total_interactions,
            "traits": self.discovered_traits,
            "dependency": dict(self.dependency),
        }

    def _read_file(self) -> str:
        try:
            with open(self.state_path, "r", encoding="utf-8") as f:
                return f.read()
        except FileNotFoundError:
            return ""

    def _write_file(self, content: str) -> None:
        with open(self.state_path, "w", encoding="utf-8") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())

    @staticmethod
    def _extract(content: str, field: str, default: str = "") -> str:
        """提取 '- 字段: 值' 格式的值。"""
        # 精确匹配字段名，避免"阶段"匹配到"阶段进度"
        pattern = rf"-\s*{re.escape(field)}\s*[:：]\s*(.+)"
        match = re.search(pattern, content)
        if match:
            return match.group(1).strip()
        return default

    @staticmethod
    def _phase_to_config_key(phase: RelationshipPhase) -> str:
        """将 enum 转为 behavior_params.yaml 中的 key。"""
        mapping = {
            RelationshipPhase.CURIOSITY: "curiosity",
            RelationshipPhase.FAMILIARITY: "familiarity",
            RelationshipPhase.TRUST: "trust",
            RelationshipPhase.ATTACHMENT: "attachment",
            RelationshipPhase.DEEP_BOND: "deep_bond",
        }
        return mapping.get(phase, "curiosity")
