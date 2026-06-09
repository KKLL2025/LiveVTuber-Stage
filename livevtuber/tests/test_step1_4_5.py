"""
Step 1.4 + 1.5 验证脚本
运行方法：在项目根目录执行 python tests/test_step1_4_5.py

注意：DeepSeek API 测试需要网络连接和有效的 API Key。
如果API测试失败但其他都PASS，可能是网络或Key的问题。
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
    print("Step 1.4 验证：角色加载器")
    print("=" * 50)
    
    all_pass = True
    
    # --- Step 1.4: 角色加载器 ---
    print("\n--- 导入检查 ---")
    try:
        from core.character.loader import (
            load_base_personality, load_behavior_params,
            load_action_tags, get_all_action_tags,
            load_md_file, get_phase_behavior
        )
        from core.models import RelationshipPhase
        all_pass &= check("所有函数都能导入", True)
    except ImportError as e:
        all_pass &= check(f"导入成功（报错: {e}）", False)
        return
    
    # 测试加载角色配置
    print("\n--- 角色配置加载 ---")
    char = load_base_personality()
    all_pass &= check("load_base_personality() 成功", char is not None)
    all_pass &= check(f"角色名: {char.get('name', '??')}", "name" in char)
    all_pass &= check("有 personality", "personality" in char)
    all_pass &= check("有 speech_patterns", "speech_patterns" in char)
    all_pass &= check("有 core_rules", "core_rules" in char)
    
    # 测试加载行为参数
    print("\n--- 行为参数加载 ---")
    params = load_behavior_params()
    all_pass &= check("load_behavior_params() 成功", params is not None)
    
    behavior = get_phase_behavior(RelationshipPhase.CURIOSITY, params)
    all_pass &= check("好奇期行为参数获取成功", behavior is not None)
    all_pass &= check("  包含'语气'", "语气" in behavior)
    all_pass &= check("  包含'称呼'", "称呼" in behavior)
    print(f"  好奇期称呼: {behavior.get('称呼', '??')}")
    
    behavior_trust = get_phase_behavior(RelationshipPhase.TRUST, params)
    all_pass &= check("信任期行为参数获取成功", "称呼" in behavior_trust)
    print(f"  信任期称呼: {behavior_trust.get('称呼', '??')}")
    
    # 测试动作标签
    print("\n--- 动作标签加载 ---")
    all_tags = get_all_action_tags()
    all_pass &= check(f"动作标签总数: {len(all_tags)}", len(all_tags) >= 15)
    all_pass &= check("包含'微笑'", "微笑" in all_tags)
    all_pass &= check("包含'害羞'", "害羞" in all_tags)
    
    # 测试MD文件读取
    print("\n--- MD文件读取 ---")
    profile = load_md_file("data/user_profile.md")
    all_pass &= check("user_profile.md 读取成功", len(profile) > 0)
    all_pass &= check("  包含'用户画像'", "用户画像" in profile)
    
    state = load_md_file("data/relationship_state.md")
    all_pass &= check("relationship_state.md 读取成功", len(state) > 0)
    all_pass &= check("  包含'好奇期'", "好奇期" in state)
    
    adaptive = load_md_file("data/character_adaptive.md")
    all_pass &= check("character_adaptive.md 读取成功", len(adaptive) > 0)
    
    missing = load_md_file("data/不存在的文件.md")
    all_pass &= check("不存在的文件返回空字符串", missing == "")
    
    # --- Step 1.5: DeepSeek API ---
    print("\n" + "=" * 50)
    print("Step 1.5 验证：DeepSeek API")
    print("=" * 50)
    
    print("\n--- 导入检查 ---")
    try:
        from llm.deepseek import chat_sync, parse_character_response
        all_pass &= check("DeepSeek模块导入成功", True)
    except ImportError as e:
        all_pass &= check(f"导入成功（报错: {e}）", False)
        return
    
    # 测试JSON解析（不需要网络）
    print("\n--- JSON解析测试（离线） ---")
    
    # 正常JSON
    out1 = parse_character_response('{"response_text": "你好呀！", "emotion_tag": "微笑", "action_tag": "挥手", "memory_hints": []}')
    all_pass &= check("正常JSON解析", out1.response_text == "你好呀！" and out1.action_tag == "挥手")
    
    # 带代码块的JSON
    out2 = parse_character_response('```json\n{"response_text": "嘿嘿~", "emotion_tag": "大笑", "action_tag": "拍手"}\n```')
    all_pass &= check("代码块JSON解析", out2.response_text == "嘿嘿~" and out2.emotion_tag == "大笑")
    
    # 前面有废话的JSON
    out3 = parse_character_response('好的，我来回应：\n{"response_text": "没问题！", "emotion_tag": "微笑", "action_tag": "点头"}')
    all_pass &= check("前缀废话JSON解析", out3.response_text == "没问题！")
    
    # 完全不是JSON
    out4 = parse_character_response("你好啊，今天天气真不错！")
    all_pass &= check("纯文本兜底", out4.response_text == "你好啊，今天天气真不错！")
    all_pass &= check("兜底时emotion默认微笑", out4.emotion_tag == "微笑")
    
    # API实际调用测试
    print("\n--- API调用测试（需要网络） ---")
    try:
        response = chat_sync(
            system="你是一个友好的助手。请用JSON格式回复：{\"response_text\": \"你的回复\"}",
            messages=[{"role": "user", "content": "你好"}],
            max_retries=2
        )
        all_pass &= check("API调用成功", len(response) > 0)
        print(f"  API返回: {response[:80]}...")
        
        # 解析API返回
        output = parse_character_response(response)
        all_pass &= check("API返回可解析", output.response_text != "")
        print(f"  解析结果: {output.response_text[:50]}")
        
    except Exception as e:
        print(f"  [跳过] API调用失败: {e}")
        print(f"  这可能是网络问题或API Key无效，不影响其他测试")
    
    # 总结
    print("\n" + "=" * 50)
    if all_pass:
        print("全部通过！Step 1.4 + 1.5 完成，可以进入 Step 1.6")
    else:
        print("有未通过的项目，请检查上面标记为 FAIL 的项")
    print("=" * 50)

if __name__ == "__main__":
    main()
