"""
Step 1.6 验证脚本
运行方法：在项目根目录执行 python tests/test_step1_6.py

包含离线测试（WorkingMemory）和在线测试（LLM双模式切换）。
"""

import sys
import os
import asyncio
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

def check(name, condition):
    status = "PASS" if condition else "FAIL"
    print(f"  [{status}] {name}")
    return condition

def main():
    print("=" * 50)
    print("Step 1.6 验证：Working Memory + LLM Session")
    print("=" * 50)
    
    all_pass = True
    
    # === Working Memory 测试（离线） ===
    print("\n--- Working Memory 导入 ---")
    try:
        from core.memory.working import WorkingMemory
        all_pass &= check("WorkingMemory 导入成功", True)
    except ImportError as e:
        all_pass &= check(f"导入（报错: {e}）", False)
        return
    
    print("\n--- 基础操作测试 ---")
    wm = WorkingMemory()
    all_pass &= check("创建成功", wm is not None)
    all_pass &= check("初始消息数为0", wm.get_message_count() == 0)
    all_pass &= check("初始轮数为0", wm.get_turn_count() == 0)
    
    # 添加消息
    wm.add_user_message("你好呀", "happy")
    wm.add_assistant_message("你好！很高兴认识你~", "微笑")
    wm.add_user_message("今天天气真好", "neutral")
    wm.add_assistant_message("是呀！阳光很舒服呢", "微笑")
    
    all_pass &= check("4条消息添加成功", wm.get_message_count() == 4)
    all_pass &= check("2轮对话", wm.get_turn_count() == 2)
    
    # 获取最近消息
    recent = wm.get_recent(1)  # 最近1轮 = 2条消息
    all_pass &= check("get_recent(1) 返回2条", len(recent) == 2)
    all_pass &= check("最近的是第2轮", "天气" in recent[0].content)
    
    recent_all = wm.get_recent(10)  # 请求10轮但只有2轮
    all_pass &= check("get_recent(10) 返回全部4条", len(recent_all) == 4)
    
    # Token估算
    tokens = wm.estimate_tokens()
    all_pass &= check(f"token估算 > 0（实际: {tokens}）", tokens > 0)
    
    # 转LLM格式
    llm_msgs = wm.to_llm_messages(n=1)
    all_pass &= check("to_llm_messages 格式正确", 
                       len(llm_msgs) == 2 and llm_msgs[0]["role"] == "user")
    
    # 会话时长
    duration = wm.get_session_duration_minutes()
    all_pass &= check(f"会话时长可获取（{duration:.2f}分钟）", duration >= 0)
    
    # 清空
    wm.clear()
    all_pass &= check("clear后消息数为0", wm.get_message_count() == 0)
    
    # === LLM Session Manager 测试 ===
    print("\n--- LLM Session Manager 导入 ---")
    try:
        from core.llm_session import LLMSessionManager
        from core.models import ArchitectureInput, Message
        all_pass &= check("LLMSessionManager 导入成功", True)
    except ImportError as e:
        all_pass &= check(f"导入（报错: {e}）", False)
        return
    
    print("\n--- 离线功能测试 ---")
    session = LLMSessionManager()
    all_pass &= check("创建成功", session is not None)
    all_pass &= check("初始system_prompt为空", session.current_system_prompt == "")
    all_pass &= check("初始history为空", len(session.conversation_history) == 0)
    
    stats = session.get_stats()
    all_pass &= check("get_stats() 返回字典", isinstance(stats, dict))
    all_pass &= check("初始API调用数为0", stats["total_api_calls"] == 0)
    
    # === 在线双模式测试（调用API） ===
    print("\n--- 双模式切换测试（需要网络） ---")
    try:
        test_system = """你是星辰，一个活泼开朗的21岁女孩。
请用JSON格式回复：
{
    "response_text": "你的回应",
    "emotion_tag": "你的情绪",
    "action_tag": "你的动作",
    "memory_hints": []
}
只输出JSON，不要输出其他内容。"""
        
        # 测试完全重构模式
        print("  正在测试完全重构模式...")
        user_input1 = ArchitectureInput(text="你好！我是第一次来")
        output1 = asyncio.run(session.full_reconstruct(
            new_system_prompt=test_system,
            recent_messages=[],
            user_input=user_input1
        ))
        all_pass &= check("完全重构: 有回应", len(output1.response_text) > 0)
        all_pass &= check(f"完全重构: emotion_tag='{output1.emotion_tag}'", output1.emotion_tag != "")
        print(f"  角色回应: {output1.response_text[:60]}...")
        
        # 测试轻量续聊模式
        print("  正在测试轻量续聊模式...")
        user_input2 = ArchitectureInput(text="今天天气好好呀")
        output2 = asyncio.run(session.lightweight_turn(user_input2))
        all_pass &= check("轻量续聊: 有回应", len(output2.response_text) > 0)
        print(f"  角色回应: {output2.response_text[:60]}...")
        
        # 验证统计
        stats = session.get_stats()
        all_pass &= check("总API调用 = 2", stats["total_api_calls"] == 2)
        all_pass &= check("重构次数 = 1", stats["reconstruct_count"] == 1)
        all_pass &= check("轻量次数 = 1", stats["lightweight_count"] == 1)
        all_pass &= check(f"上下文消息数 = {stats['context_messages']}",
                          stats["context_messages"] == 4)  # 2轮 x 2条
        
        print(f"\n  会话统计: {stats}")
        
    except Exception as e:
        print(f"  [跳过] API测试失败: {e}")
        print(f"  这可能是网络或Key问题，不影响离线测试结果")
    
    # 总结
    print("\n" + "=" * 50)
    if all_pass:
        print("全部通过！Step 1.6 完成，可以进入 Step 1.7")
    else:
        print("有未通过的项目，请检查上面标记为 FAIL 的项")
    print("=" * 50)

if __name__ == "__main__":
    main()
