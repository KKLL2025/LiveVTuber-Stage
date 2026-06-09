"""
动态 Prompt 组装器 v2（阶段C 记忆重构）

改造目标：
  - 支持直播版（多用户，StageMemory 上下文）
  - 支持个人版（单用户，旧 WorkingMemory，向后兼容）
  - prompt 知道"自己在直播"，不是在一对一聊天
  - 付费用户注入长期记忆，普通用户只有当天 scratch

改造内容（相对 v1）：
  1. assemble_livestream() — 新增：直播版 prompt 组装入口
  2. assemble() — 保留：个人版/调试版（向后兼容）
  3. 角色设定从 CharacterMemory 读取（预留，当前仍从 config dict 读）
  4. 不再依赖固定的 user_profile.md 和 relationship_state.md
"""

from core.models import ArchitectureInput, Episode, UserTrait, Message
from core.memory.working import WorkingMemory
from typing import Optional


class PromptAssembler:
    """组装完整的 system prompt。"""

    # 情绪标签白名单
    EMOTION_TAGS = [
        "neutral", "happy", "sad", "excited", "shy",
        "angry", "surprised", "thinking", "empathy", "love", "confused"
    ]

    # 动作标签白名单
    ACTION_TAGS = [
        "none", "nod", "shake_head", "tilt_head",
        "lean_forward", "lean_back", "sigh", "pout", "excited_bounce"
    ]

    # ================================================================
    # ★ 新增：直播版 prompt 组装
    # ================================================================

    def assemble_livestream(
        self,
        user_text: str,
        character_config: dict,
        stage_context: dict,
        behavior_params: dict,
        action_tags: list[str],
        paid_user_profile: Optional[dict] = None,
        paid_user_episodes: Optional[list[str]] = None,
        character_experience: str = "",
        persona_block: str = "",
    ) -> str:
        """直播版 prompt 组装。

        Args:
            user_text: 当前要回复的弹幕内容
            character_config: 角色配置 dict（来自 character.yaml，persona_block 为空时使用）
            stage_context: StageMemory.get_prompt_context() 的返回值
            behavior_params: 当前行为参数
            action_tags: 动作标签列表
            paid_user_profile: 付费用户的长期画像（Phase D 接入后使用）
            paid_user_episodes: 付费用户的相关长期记忆片段（Phase F 检索后注入）
            character_experience: 角色经历/反思摘要
            persona_block: CharacterMemory 提供的角色人设文本（优先使用）

        Returns:
            完整的 system prompt 字符串
        """
        sections = []

        # 1. 角色身份 + 说话方式
        if persona_block:
            sections.append(persona_block)
        else:
            sections.append(self._build_character(character_config))
            sections.append(self._build_rules(character_config))

        # 3. ★ 直播场景感知（替代旧的关系状态块）
        sections.append(self._build_livestream_scene(stage_context, behavior_params))

        # 4. ★ 角色经历/最近直播反思（Phase C 接入）
        if character_experience:
            sections.append(f"## 你最近的经历\n{character_experience}")

        # 5. ★ 最近几场直播摘要
        recent_streams = stage_context.get("recent_streams", "")
        if recent_streams:
            sections.append(f"## 最近几场直播\n{recent_streams}")

        # 6. ★ 角色最近发言
        speech = stage_context.get("speech_history", "")
        if speech and speech != "（还没说过话）":
            sections.append(
                f"## 你刚才说过的话\n保持对话连贯，不要重复自己说过的内容：\n{speech}"
            )

        # 7. ★ 当前用户上下文
        user_ctx = stage_context.get("user_context", "")
        if user_ctx:
            sections.append(f"## 这个用户的信息\n{user_ctx}")

        # 8. ★ 付费用户长期记忆（Phase D/F 接入后使用）
        if paid_user_profile:
            sections.append(self._build_paid_user_memory(
                paid_user_profile, paid_user_episodes
            ))

        # 9. 行为指导（直播版）
        sections.append(self._build_livestream_guidance(behavior_params))

        # 10. 输出格式
        sections.append(self._build_output_format(action_tags))

        return "\n\n".join(sections)

    def _build_livestream_scene(self, stage_context: dict, behavior: dict) -> str:
        """构建直播场景块——让角色知道自己在直播。"""
        global_ctx = stage_context.get("global_context", "")

        parts = ["## 当前直播状态"]

        if global_ctx:
            parts.append(global_ctx)

        # 行为要求（简化版，不放完整的五阶段关系引擎）
        parts.append(f"\n语气：{behavior.get('语气', '活泼自然')}")
        parts.append(f"主动性：{behavior.get('主动性', '适度')}")
        parts.append("注意：你在面对很多观众直播，不是在和一个人私聊。"
                     "不要表现出对某个人过度亲密或冷淡。")

        return "\n".join(parts)

    def _build_paid_user_memory(
        self,
        profile: dict,
        episodes: Optional[list[str]] = None,
    ) -> str:
        """构建付费用户的长期记忆块。"""
        parts = ["## 你对这个用户的长期记忆（跨场次）"]

        # profile 中的稳定事实
        facts = profile.get("known_facts", [])
        if facts:
            parts.append("你知道ta的事情：" + "、".join(facts[:8]))

        tags = profile.get("tags", [])
        if tags:
            parts.append("印象标签：" + "、".join(tags[:5]))

        impression = profile.get("impression", "")
        if impression:
            parts.append(f"你对ta的印象：{impression}")

        # 检索到的相关长期记忆片段
        if episodes:
            parts.append("相关的过去互动：")
            for ep in episodes[:3]:
                parts.append(f"- {ep}")

        parts.append("自然引用即可，别刻意提起过去的事。")

        return "\n".join(parts)

    def _build_livestream_guidance(self, behavior: dict) -> str:
        """直播版行为指导。"""
        return """## 行为指导

回复长度：大部分时候1-2句话，简短自然。感兴趣才多说。
语气：像和朋友在直播间闲聊，不要太正式。
注意：
- 你在直播，不是在和某个人私聊
- 对所有人都友好热情，不要厚此薄彼
- 如果认出了老朋友，可以自然地打招呼，但不要过于亲密
- memory_hints只记本轮新信息，没有新信息就留空列表"""

    # ================================================================
    # 保留：个人版 / 调试版 prompt 组装（向后兼容）
    # ================================================================

    def assemble(
        self,
        user_input: ArchitectureInput,
        working_memory: WorkingMemory,
        retrieved_episodes: list[Episode],
        user_profile: str,
        relationship_state: str,
        character_config: dict,
        character_adaptive: str,
        behavior_params: dict,
        action_tags: list[str],
        trait_to_express: Optional[UserTrait] = None,
        recent_speech: str = "",
    ) -> str:
        """个人版 prompt 组装（保持向后兼容）。"""
        sections = []

        sections.append(self._build_character(character_config))
        sections.append(self._build_rules(character_config))
        sections.append(self._build_relationship(relationship_state, behavior_params))

        if user_profile.strip():
            sections.append(f"## 你对ta的了解\n{user_profile}")

        if character_adaptive.strip() and "暂无" not in character_adaptive:
            sections.append(f"## 你的变化\n{character_adaptive}")

        if retrieved_episodes:
            sections.append(self._build_memory(retrieved_episodes))

        if recent_speech:
            sections.append(
                f"## 你刚才说过的话\n保持对话连贯，不要重复自己说过的内容：\n{recent_speech}"
            )

        sections.append(self._build_guidance(behavior_params, retrieved_episodes, trait_to_express))
        sections.append(self._build_output_format(action_tags))

        return "\n\n".join(sections)

    # ============================================================
    # 共用的内部方法
    # ============================================================

    def _build_character(self, config: dict) -> str:
        name = config.get("name", "角色")
        background = config.get("background_story", "").strip()
        patterns = config.get("speech_patterns", [])
        patterns_text = "\n".join(f"- {p}" for p in patterns)
        traits = config.get("unique_traits", [])
        traits_text = "、".join(traits[:5])
        interests = config.get("interests", [])
        interests_text = "、".join(interests[:5])

        return f"""## 你是{name}

{background}

性格：{traits_text}
兴趣：{interests_text}

## 说话方式（严格遵守）

{patterns_text}"""

    def _build_rules(self, config: dict) -> str:
        rules = config.get("core_rules", [])
        rules_text = "\n".join(f"- {r}" for r in rules)
        return f"## 规则\n{rules_text}"

    def _build_relationship(self, state_md: str, behavior: dict) -> str:
        behavior_text = "\n".join(f"- {k}：{v}" for k, v in behavior.items())
        return f"## 关系状态\n{state_md}\n\n### 当前行为要求\n{behavior_text}"

    def _build_memory(self, episodes: list[Episode]) -> str:
        lines = [f"- [{ep.date}] {ep.summary}" for ep in episodes[:3]]
        return f"## 过往记忆\n自然引用即可，别刻意提起：\n" + "\n".join(lines)

    def _build_guidance(self, behavior, episodes, trait) -> str:
        guidance = f"""## 行为指导

语气：{behavior.get('语气', '自然')}
主动性：{behavior.get('主动性', '适度')}
回复长度：大部分时候1-2句话。可以只回几个字。感兴趣才多说。"""

        if trait:
            guidance += f"\n找自然时机提一次对ta「{trait.trait}」的欣赏。别硬夸。"

        guidance += "\nmemory_hints只记本轮新信息，别重复之前已记录的。没有新信息就留空列表。"

        return guidance

    def _build_output_format(self, action_tags: list[str]) -> str:
        emotion_list = ", ".join(self.EMOTION_TAGS)
        action_list = ", ".join(self.ACTION_TAGS)

        return f"""## 输出格式（最重要，必须严格遵守）

你的每次回复必须是且仅是一个JSON对象，不允许有任何JSON以外的文字。
不要加```json标记，不要加任何前缀后缀解释。直接输出JSON。

格式：
{{"response_text":"你说的话","emotion_tag":"情绪","action_tag":"动作","memory_hints":[]}}

### emotion_tag 只能从以下选一个：
{emotion_list}

### action_tag 只能从以下选一个：
{action_list}
大部分情况用none。只在动作真的自然的时候才用别的。

### 几个示例（学习说话风格+JSON格式）：

用户: 你好
{{"response_text":"嗯 你好","emotion_tag":"happy","action_tag":"none","memory_hints":[]}}

用户: 在干嘛
{{"response_text":"刚吃完饭 有点撑","emotion_tag":"neutral","action_tag":"none","memory_hints":[]}}

用户: 今天天气好好
{{"response_text":"是还不错","emotion_tag":"happy","action_tag":"nod","memory_hints":[]}}

用户: 我考试挂了
{{"response_text":"啊...哪门","emotion_tag":"empathy","action_tag":"none","memory_hints":["用户考试挂了"]}}

用户: 哈哈哈哈
{{"response_text":"笑啥","emotion_tag":"confused","action_tag":"tilt_head","memory_hints":[]}}

用户: 无聊
{{"response_text":"我也是","emotion_tag":"neutral","action_tag":"sigh","memory_hints":[]}}

用户: 你觉得我怎么样
{{"response_text":"还行吧 刚认识也说不好","emotion_tag":"thinking","action_tag":"none","memory_hints":[]}}

记住：response_text就是你说的话，像发微信一样写。直接输出JSON，不要有任何其他内容。"""
