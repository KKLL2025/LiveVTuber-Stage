"""
Step 1.7 验证脚本（v3）
运行方法：在项目根目录执行 python tests/test_step1_7.py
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
    print("Step 1.7 验证：Trigger Judge")
    print("=" * 50)
    
    all_pass = True
    
    # 导入
    print("\n--- 导入检查 ---")
    try:
        from core.trigger_judge import TriggerJudge
        all_pass &= check("TriggerJudge 导入成功", True)
    except ImportError as e:
        all_pass &= check(f"导入（报错: {e}）", False)
        return
    
    # ====== 条件1：会话第一轮必须触发 ======
    print("\n--- 条件1：会话第一轮 ---")
    tj = TriggerJudge()
    result = tj.should_reconstruct("你好", "neutral", 0.5)
    all_pass &= check("第一轮触发重构", result == True)
    all_pass &= check(f"原因含session_start: {tj.get_last_triggers()}", 
                       "session_start" in tj.get_last_triggers())
    
    # ====== 条件2：轮次上限触发 ======
    print("\n--- 条件2：轮次上限（设为3） ---")
    tj2 = TriggerJudge(max_lightweight_turns=3)
    tj2.should_reconstruct("聊聊游戏", "neutral", 0.5)  # 首轮触发
    
    # 接下来用相同词汇确保不被话题检测干扰
    r1 = tj2.should_reconstruct("游戏好好玩", "neutral", 0.5)
    r2 = tj2.should_reconstruct("游戏太好玩了", "neutral", 0.5)
    r3 = tj2.should_reconstruct("玩游戏真开心", "neutral", 0.5)
    all_pass &= check("轻量1", r1 == False)
    all_pass &= check("轻量2", r2 == False)
    all_pass &= check("轻量3", r3 == False)
    
    r4 = tj2.should_reconstruct("继续玩游戏", "neutral", 0.5)
    all_pass &= check("第4轮触发（到达上限）", r4 == True)
    all_pass &= check(f"原因含periodic_refresh: {tj2.get_last_triggers()}", 
                       "periodic_refresh" in tj2.get_last_triggers())
    
    # ====== 条件3：话题切换触发 ======
    print("\n--- 条件3：话题切换 ---")
    tj3 = TriggerJudge()
    tj3.should_reconstruct("我们聊聊动漫", "neutral", 0.5)     # 首轮
    tj3.should_reconstruct("动漫里面角色好多", "neutral", 0.5)  # 轻量（积累历史）
    tj3.should_reconstruct("看动漫看一整天", "neutral", 0.5)    # 轻量（积累历史）
    tj3.should_reconstruct("追番追到停不下来", "neutral", 0.5)  # 轻量（积累历史）
    
    # 话题完全切换到考试（与动漫无任何词汇重叠）
    result_shift = tj3.should_reconstruct("我期末考试挂科了", "neutral", 0.5)
    all_pass &= check("话题突变触发重构", result_shift == True)
    triggers_shift = tj3.get_last_triggers()
    all_pass &= check(f"原因含topic_shift: {triggers_shift}", 
                       any("topic_shift" in t for t in triggers_shift))
    
    # ====== 条件4：情绪剧变触发 ======
    print("\n--- 条件4：情绪剧变 ---")
    tj4 = TriggerJudge()
    tj4.should_reconstruct("你好呀", "happy", 0.3)    # 首轮
    tj4.should_reconstruct("嗯嗯你好", "happy", 0.3)  # 轻量
    
    # 情绪从happy变成sad（非neutral切换）
    result_emo = tj4.should_reconstruct("我好难过", "sad", 0.9)
    all_pass &= check("情绪剧变触发重构", result_emo == True)
    all_pass &= check(f"原因含emotion_shift: {tj4.get_last_triggers()}", 
                       "emotion_shift" in tj4.get_last_triggers())
    
    # ====== 条件5：记忆引用关键词触发 ======
    print("\n--- 条件5：记忆引用关键词 ---")
    tj5 = TriggerJudge()
    tj5.should_reconstruct("你好", "neutral", 0.5)           # 首轮
    tj5.should_reconstruct("今天过得怎么样", "neutral", 0.5)  # 轻量
    
    result_mem = tj5.should_reconstruct("你还记得我之前说的那件事吗", "neutral", 0.5)
    all_pass &= check("记忆引用触发重构", result_mem == True)
    all_pass &= check(f"原因含memory_reference: {tj5.get_last_triggers()}", 
                       "memory_reference" in tj5.get_last_triggers())
    
    # ====== 条件6：角色个人问题触发 ======
    print("\n--- 条件6：角色个人问题 ---")
    tj6 = TriggerJudge()
    tj6.should_reconstruct("你好", "neutral", 0.5)    # 首轮
    tj6.should_reconstruct("天气不错", "neutral", 0.5) # 轻量
    
    result_personal = tj6.should_reconstruct("你喜欢什么类型的音乐", "neutral", 0.5)
    all_pass &= check("角色个人问题触发重构", result_personal == True)
    all_pass &= check(f"原因含personal_question: {tj6.get_last_triggers()}", 
                       "personal_question" in tj6.get_last_triggers())
    
    # ====== 连续轻量轮次（同话题不触发） ======
    print("\n--- 连续轻量续聊（同话题） ---")
    tj7 = TriggerJudge(max_lightweight_turns=10)
    tj7.should_reconstruct("聊聊原神吧", "neutral", 0.5)  # 首轮
    
    # 用高度重叠的词汇确保判定为同话题
    r_a = tj7.should_reconstruct("原神里面胡桃好可爱", "neutral", 0.5)
    r_b = tj7.should_reconstruct("胡桃的技能很厉害", "neutral", 0.5)
    r_c = tj7.should_reconstruct("我最喜欢用胡桃打深渊", "neutral", 0.5)
    all_pass &= check("同话题轮1不触发", r_a == False)
    all_pass &= check("同话题轮2不触发", r_b == False)
    all_pass &= check("同话题轮3不触发", r_c == False)
    all_pass &= check(f"连续轻量计数=3", tj7.lightweight_count == 3)
    
    # ====== get_status ======
    print("\n--- 状态查询 ---")
    status = tj7.get_status()
    all_pass &= check("get_status 返回字典", isinstance(status, dict))
    all_pass &= check(f"lightweight_count={status['lightweight_count']}", 
                       status["lightweight_count"] == 3)
    print(f"  状态: {status}")
    
    # 总结
    print("\n" + "=" * 50)
    if all_pass:
        print("全部通过！Step 1.7 完成，可以进入 Step 1.8")
    else:
        print("有未通过的项目，请检查上面标记为 FAIL 的项")
    print("=" * 50)

if __name__ == "__main__":
    main()
