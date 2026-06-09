"""
Step 1.3 验证脚本
运行方法：在项目根目录执行 python tests/test_step1_3.py
"""
import sys
import os

# 把项目根目录加入Python搜索路径（修复从tests目录运行时找不到core的问题）
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

def check(name, condition):
    status = "PASS" if condition else "FAIL"
    print(f"  [{status}] {name}")
    return condition

def main():
    print("=" * 50)
    print("Step 1.3 验证：核心数据结构")
    print("=" * 50)
    
    all_pass = True
    
    # 检查文件存在
    print("\n--- 文件检查 ---")
    all_pass &= check("core/models.py 存在", os.path.isfile("core/models.py"))
    
    # 尝试导入
    print("\n--- 导入检查 ---")
    try:
        from core.models import (
            RelationshipPhase, ArchitectureInput, LLMOutput,
            Message, Episode, UserTrait
        )
        all_pass &= check("所有类都能导入", True)
    except ImportError as e:
        all_pass &= check(f"导入成功（报错: {e}）", False)
        print("\n" + "=" * 50)
        print("导入失败，请检查 core/models.py 和 core/__init__.py 是否存在")
        print("=" * 50)
        return
    
    # 测试 RelationshipPhase
    print("\n--- RelationshipPhase 测试 ---")
    all_pass &= check("有5个阶段", len(list(RelationshipPhase)) == 5)
    all_pass &= check("CURIOSITY = '好奇期'", RelationshipPhase.CURIOSITY.value == "好奇期")
    all_pass &= check("DEEP_BOND = '深层纽带'", RelationshipPhase.DEEP_BOND.value == "深层纽带")
    
    # 测试 ArchitectureInput
    print("\n--- ArchitectureInput 测试 ---")
    inp = ArchitectureInput(text="你好呀")
    all_pass &= check("创建成功", inp is not None)
    all_pass &= check("text = '你好呀'", inp.text == "你好呀")
    all_pass &= check("默认 voice_emotion = 'neutral'", inp.voice_emotion == "neutral")
    all_pass &= check("timestamp 自动生成", inp.timestamp is not None)
    
    inp2 = ArchitectureInput(text="开心", voice_emotion="happy", voice_emotion_scores={"happy": 0.9})
    all_pass &= check("可指定 voice_emotion", inp2.voice_emotion == "happy")
    all_pass &= check("可指定 scores", inp2.voice_emotion_scores["happy"] == 0.9)
    
    # 测试 LLMOutput
    print("\n--- LLMOutput 测试 ---")
    out = LLMOutput(response_text="你好！很高兴认识你~")
    all_pass &= check("创建成功", out is not None)
    all_pass &= check("response_text 正确", "你好" in out.response_text)
    all_pass &= check("默认 emotion_tag = '微笑'", out.emotion_tag == "微笑")
    all_pass &= check("默认 memory_hints 为空列表", out.memory_hints == [])
    
    out2 = LLMOutput(
        response_text="没关系的，考试只是一时的~",
        emotion_tag="温柔注视",
        action_tag="托腮",
        memory_hints=["用户提到考试压力"]
    )
    all_pass &= check("可指定所有字段", out2.emotion_tag == "温柔注视" and len(out2.memory_hints) == 1)
    
    # 测试 Message
    print("\n--- Message 测试 ---")
    msg_user = Message(role="user", content="今天好累", emotion="sad")
    msg_bot = Message(role="assistant", content="辛苦啦~", emotion="担忧皱眉")
    all_pass &= check("用户消息创建成功", msg_user.role == "user")
    all_pass &= check("角色消息创建成功", msg_bot.role == "assistant")
    all_pass &= check("emotion 字段正确", msg_user.emotion == "sad")
    
    # 测试 Episode
    print("\n--- Episode 测试 ---")
    ep = Episode(
        id="ep_20250326_001",
        date="2025-03-26",
        summary="用户分享了考试压力，角色给予了温暖的安慰",
        user_emotion="sad",
        tags=["考试", "压力", "安慰"],
        relationship_impact=0.03,
        trait_signals=["对学业的责任心"]
    )
    all_pass &= check("创建成功", ep is not None)
    all_pass &= check("id 格式正确", ep.id.startswith("ep_"))
    all_pass &= check("tags 有3个", len(ep.tags) == 3)
    all_pass &= check("trait_signals 有1个", len(ep.trait_signals) == 1)
    
    # 测试 UserTrait
    print("\n--- UserTrait 测试 ---")
    trait = UserTrait(
        trait="善于倾听",
        evidence=["认真听角色分享", "主动追问细节"],
        discovery_date="2025-03-26",
        confidence=0.7,
        mentioned_count=1
    )
    all_pass &= check("创建成功", trait is not None)
    all_pass &= check("trait 名称正确", trait.trait == "善于倾听")
    all_pass &= check("evidence 有2条", len(trait.evidence) == 2)
    all_pass &= check("confidence 在合理范围", 0 <= trait.confidence <= 1)
    
    # 总结
    print("\n" + "=" * 50)
    if all_pass:
        print("全部通过！Step 1.3 完成，可以进入 Step 1.4")
    else:
        print("有未通过的项目，请检查上面标记为 FAIL 的项")
    print("=" * 50)

if __name__ == "__main__":
    main()
