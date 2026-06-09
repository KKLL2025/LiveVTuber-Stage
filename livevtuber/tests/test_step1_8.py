"""
Step 1.8 验证脚本
运行方法：在项目根目录执行 python tests/test_step1_8.py
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

def check(name, condition):
    status = "PASS" if condition else "FAIL"
    print(f"  [{status}] {name}")
    return condition

def main():
    print("=" * 50)
    print("Step 1.8 验证：Prompt Assembler")
    print("=" * 50)
    
    all_pass = True
    
    # 导入
    print("\n--- 导入检查 ---")
    try:
        from core.assembler import PromptAssembler
        from core.models import ArchitectureInput, Episode, UserTrait, RelationshipPhase
        from core.memory.working import WorkingMemory
        from core.character.loader import (
            load_base_personality, load_behavior_params,
            get_phase_behavior, get_all_action_tags, load_md_file
        )
        all_pass &= check("所有模块导入成功", True)
    except ImportError as e:
        all_pass &= check(f"导入（报错: {e}）", False)
        return
    
    # 加载配置
    print("\n--- 加载配置 ---")
    char_config = load_base_personality()
    behavior_params = load_behavior_params()
    current_behavior = get_phase_behavior(RelationshipPhase.CURIOSITY, behavior_params)
    action_tags = get_all_action_tags()
    user_profile = load_md_file("data/user_profile.md")
    rel_state = load_md_file("data/relationship_state.md")
    char_adaptive = load_md_file("data/character_adaptive.md")
    all_pass &= check("配置加载成功", char_config is not None and len(user_profile) > 0)
    
    # === 测试1：基础组装（无记忆、无特质） ===
    print("\n--- 测试1：基础组装 ---")
    asm = PromptAssembler()
    wm = WorkingMemory()
    
    prompt = asm.assemble(
        user_input=ArchitectureInput(text="你好呀", voice_emotion="happy"),
        working_memory=wm,
        retrieved_episodes=[],
        user_profile=user_profile,
        relationship_state=rel_state,
        character_config=char_config,
        character_adaptive=char_adaptive,
        behavior_params=current_behavior,
        action_tags=action_tags,
        trait_to_express=None,
    )
    
    all_pass &= check("prompt 生成成功", len(prompt) > 100)
    all_pass &= check(f"prompt 长度: {len(prompt)} 字符", len(prompt) > 500)
    
    # 检查关键部分是否存在
    char_name = char_config.get("name", "")
    all_pass &= check(f"包含角色名'{char_name}'", char_name in prompt)
    all_pass &= check("包含说话方式", "说话方式" in prompt)
    all_pass &= check("包含核心准则", "核心准则" in prompt)
    all_pass &= check("包含关系状态", "关系状态" in prompt)
    all_pass &= check("包含用户画像", "用户画像" in prompt or "对ta的了解" in prompt)
    all_pass &= check("包含行为指导", "行为指导" in prompt)
    all_pass &= check("包含输出格式", "JSON" in prompt)
    all_pass &= check("包含emotion_tag", "emotion_tag" in prompt)
    all_pass &= check("包含action_tag", "action_tag" in prompt)
    all_pass &= check("包含动作标签列表", "微笑" in prompt)
    all_pass &= check("包含用户情绪", "开心" in prompt)  # happy → 开心
    
    # 确认不包含"相关记忆"部分（因为没传入）
    all_pass &= check("无记忆时不包含记忆段落", "过往记忆" not in prompt)
    
    # === 测试2：带记忆的组装 ===
    print("\n--- 测试2：带记忆组装 ---")
    episodes = [
        Episode(id="ep1", date="2025-03-20", summary="用户分享了考试压力",
                user_emotion="sad", tags=["考试"]),
        Episode(id="ep2", date="2025-03-22", summary="一起讨论了最喜欢的动漫",
                user_emotion="happy", tags=["动漫"]),
    ]
    
    prompt_with_mem = asm.assemble(
        user_input=ArchitectureInput(text="最近好累", voice_emotion="sad"),
        working_memory=wm,
        retrieved_episodes=episodes,
        user_profile=user_profile,
        relationship_state=rel_state,
        character_config=char_config,
        character_adaptive=char_adaptive,
        behavior_params=current_behavior,
        action_tags=action_tags,
        trait_to_express=None,
    )
    
    all_pass &= check("带记忆prompt更长", len(prompt_with_mem) > len(prompt))
    all_pass &= check("包含记忆段落", "过往记忆" in prompt_with_mem)
    all_pass &= check("包含记忆内容'考试'", "考试" in prompt_with_mem)
    all_pass &= check("包含记忆内容'动漫'", "动漫" in prompt_with_mem)
    all_pass &= check("用户情绪显示为'难过'", "难过" in prompt_with_mem)
    
    # === 测试3：带特质表达的组装 ===
    print("\n--- 测试3：带特质表达 ---")
    trait = UserTrait(
        trait="善于倾听",
        evidence=["认真听角色分享烘焙失败的故事", "主动追问角色的困惑"],
        confidence=0.8,
        mentioned_count=0,
    )
    
    prompt_with_trait = asm.assemble(
        user_input=ArchitectureInput(text="你今天怎么样"),
        working_memory=wm,
        retrieved_episodes=[],
        user_profile=user_profile,
        relationship_state=rel_state,
        character_config=char_config,
        character_adaptive=char_adaptive,
        behavior_params=current_behavior,
        action_tags=action_tags,
        trait_to_express=trait,
    )
    
    all_pass &= check("包含特质表达任务", "善于倾听" in prompt_with_trait)
    all_pass &= check("包含特质证据", "烘焙" in prompt_with_trait or "追问" in prompt_with_trait)
    
    # === 测试4：不同关系阶段的行为差异 ===
    print("\n--- 测试4：不同阶段行为差异 ---")
    trust_behavior = get_phase_behavior(RelationshipPhase.TRUST, behavior_params)
    
    prompt_trust = asm.assemble(
        user_input=ArchitectureInput(text="你好"),
        working_memory=wm,
        retrieved_episodes=[],
        user_profile=user_profile,
        relationship_state=rel_state,
        character_config=char_config,
        character_adaptive=char_adaptive,
        behavior_params=trust_behavior,
        action_tags=action_tags,
        trait_to_express=None,
    )
    
    # 信任期应该有不同的行为参数
    all_pass &= check("信任期包含专属昵称", "专属昵称" in prompt_trust or "固定" in prompt_trust)
    
    # === 打印prompt预览 ===
    print(f"\n--- Prompt 预览（前500字） ---")
    print(prompt[:500])
    print("...")
    print(f"\n总长度: {len(prompt)} 字符, 约 {int(len(prompt)*1.5)} tokens")
    
    # 总结
    print("\n" + "=" * 50)
    if all_pass:
        print("全部通过！Step 1.8 完成，可以进入 Step 1.9")
        print("\nStep 1.9 就是 CLI v1 —— 第一个能对话的角色！")
    else:
        print("有未通过的项目，请检查上面标记为 FAIL 的项")
    print("=" * 50)

if __name__ == "__main__":
    main()
