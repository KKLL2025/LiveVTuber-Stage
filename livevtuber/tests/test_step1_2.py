"""
Step 1.2 验证脚本
运行方法：在项目根目录执行 python tests/test_step1_2.py
"""
import yaml
import os

def check(name, condition):
    status = "PASS" if condition else "FAIL"
    print(f"  [{status}] {name}")
    return condition

def main():
    print("=" * 50)
    print("Step 1.2 验证：配置文件")
    print("=" * 50)
    
    all_pass = True
    
    # === character.yaml ===
    print("\n--- character.yaml 检查 ---")
    try:
        with open("config/character.yaml", "r", encoding="utf-8") as f:
            char = yaml.safe_load(f)
        all_pass &= check("文件可解析", True)
        all_pass &= check("有 name 字段", "name" in char and char["name"] != "")
        all_pass &= check("有 background_story", "background_story" in char and len(char["background_story"]) > 20)
        all_pass &= check("有 personality (5维)", "personality" in char and len(char["personality"]) == 5)
        all_pass &= check("人格值在0-1范围", all(0 <= v <= 1 for v in char["personality"].values()))
        all_pass &= check("有 unique_traits (3+条)", "unique_traits" in char and len(char["unique_traits"]) >= 3)
        all_pass &= check("有 speech_patterns (3+条)", "speech_patterns" in char and len(char["speech_patterns"]) >= 3)
        all_pass &= check("有 interests (3+条)", "interests" in char and len(char["interests"]) >= 3)
        all_pass &= check("有 vulnerabilities", "vulnerabilities" in char and len(char["vulnerabilities"]) >= 2)
        all_pass &= check("有 secret_wishes", "secret_wishes" in char and len(char["secret_wishes"]) >= 2)
        all_pass &= check("有 core_rules", "core_rules" in char and len(char["core_rules"]) >= 3)
        print(f"  角色名: {char['name']}")
    except FileNotFoundError:
        all_pass &= check("文件存在", False)
    except Exception as e:
        all_pass &= check(f"解析成功（报错: {e}）", False)
    
    # === behavior_params.yaml ===
    print("\n--- behavior_params.yaml 检查 ---")
    try:
        with open("config/behavior_params.yaml", "r", encoding="utf-8") as f:
            params = yaml.safe_load(f)
        all_pass &= check("文件可解析", True)
        required_phases = ["curiosity", "familiarity", "trust", "attachment", "deep_bond"]
        for phase in required_phases:
            exists = phase in params
            all_pass &= check(f"阶段 {phase} 存在", exists)
            if exists:
                has_keys = all(k in params[phase] for k in ["语气", "称呼", "主动性", "自我暴露"])
                all_pass &= check(f"  {phase} 有完整参数", has_keys)
    except FileNotFoundError:
        all_pass &= check("文件存在", False)
    except Exception as e:
        all_pass &= check(f"解析成功（报错: {e}）", False)
    
    # === action_tags.yaml ===
    print("\n--- action_tags.yaml 检查 ---")
    try:
        with open("config/action_tags.yaml", "r", encoding="utf-8") as f:
            tags = yaml.safe_load(f)
        all_pass &= check("文件可解析", True)
        all_pass &= check("有 basic_emotions", "basic_emotions" in tags and len(tags["basic_emotions"]) >= 5)
        all_pass &= check("有 body_actions", "body_actions" in tags and len(tags["body_actions"]) >= 3)
        all_pass &= check("有 emotional_actions", "emotional_actions" in tags and len(tags["emotional_actions"]) >= 3)
        all_pass &= check("有 idle", "idle" in tags and len(tags["idle"]) >= 3)
        total = sum(len(v) for v in tags.values())
        print(f"  动作标签总数: {total}")
    except FileNotFoundError:
        all_pass &= check("文件存在", False)
    except Exception as e:
        all_pass &= check(f"解析成功（报错: {e}）", False)
    
    # === data文件 ===
    print("\n--- data 文件检查 ---")
    data_files = [
        ("data/relationship_state.md", "好奇期"),
        ("data/user_profile.md", "用户画像"),
        ("data/character_adaptive.md", "角色适应层"),
    ]
    for path, keyword in data_files:
        if os.path.isfile(path):
            with open(path, "r", encoding="utf-8") as f:
                content = f.read()
            all_pass &= check(f"{path} 存在且包含'{keyword}'", keyword in content)
        else:
            all_pass &= check(f"{path} 存在", False)
    
    # === 总结 ===
    print("\n" + "=" * 50)
    if all_pass:
        print("全部通过！Step 1.2 完成，可以进入 Step 1.3")
    else:
        print("有未通过的项目，请检查上面标记为 FAIL 的项")
    print("=" * 50)

if __name__ == "__main__":
    main()
