"""
角色模型加载器
负责从YAML配置和MD文件中加载角色的完整状态。
"""

import yaml
from core.models import RelationshipPhase


def load_base_personality(path: str = "config/character.yaml") -> dict:
    """读取角色基础人格配置。
    
    Args:
        path: character.yaml 文件路径
    
    Returns:
        完整的角色配置字典
    """
    with open(path, "r", encoding="utf-8") as f:
        config = yaml.safe_load(f)
    return config


def load_behavior_params(path: str = "config/behavior_params.yaml") -> dict:
    """读取各关系阶段的行为参数。
    
    Args:
        path: behavior_params.yaml 文件路径
    
    Returns:
        五个阶段的行为参数字典
    """
    with open(path, "r", encoding="utf-8") as f:
        params = yaml.safe_load(f)
    return params


def load_action_tags(path: str = "config/action_tags.yaml") -> dict:
    """读取动作标签列表。
    
    Args:
        path: action_tags.yaml 文件路径
    
    Returns:
        分类的动作标签字典
    """
    with open(path, "r", encoding="utf-8") as f:
        tags = yaml.safe_load(f)
    return tags


def get_all_action_tags(path: str = "config/action_tags.yaml") -> list[str]:
    """获取所有动作标签的扁平列表（用于在prompt中告诉LLM可选项）。"""
    tags = load_action_tags(path)
    all_tags = []
    for category_tags in tags.values():
        all_tags.extend(category_tags)
    return all_tags


def load_md_file(path: str) -> str:
    """读取一个Markdown文件的全部内容。
    
    用于读取 user_profile.md, relationship_state.md, character_adaptive.md 等。
    如果文件不存在，返回空字符串。
    """
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        return ""


def get_phase_behavior(phase: RelationshipPhase, params: dict) -> dict:
    """根据关系阶段返回对应的行为参数。
    
    Args:
        phase: 当前关系阶段
        params: load_behavior_params() 返回的完整参数字典
    
    Returns:
        当前阶段的行为参数字典（包含 语气、称呼、主动性 等）
    """
    # RelationshipPhase.CURIOSITY -> "curiosity"
    phase_key_map = {
        RelationshipPhase.CURIOSITY: "curiosity",
        RelationshipPhase.FAMILIARITY: "familiarity",
        RelationshipPhase.TRUST: "trust",
        RelationshipPhase.ATTACHMENT: "attachment",
        RelationshipPhase.DEEP_BOND: "deep_bond",
    }
    key = phase_key_map[phase]
    return params[key]
