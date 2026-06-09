"""
Step 1.1 验证脚本
运行方法：在项目根目录执行 python tests/test_step1_1.py
全部显示 PASS 即表示 Step 1.1 完成
"""
import os
import sys

def check(name, condition):
    status = "PASS" if condition else "FAIL"
    print(f"  [{status}] {name}")
    return condition

def main():
    print("=" * 50)
    print("Step 1.1 验证")
    print("=" * 50)
    
    all_pass = True
    
    # 检查目录结构
    print("\n--- 目录结构检查 ---")
    dirs = [
        "config", "core", "core/memory", "core/relationship", "core/character",
        "llm", "voice", "ser", "action", "render",
        "data", "data/memory", "data/chroma", "tests"
    ]
    for d in dirs:
        all_pass &= check(f"目录 {d}", os.path.isdir(d))
    
    # 检查 __init__.py 文件
    print("\n--- __init__.py 检查 ---")
    init_files = [
        "core/__init__.py", "core/memory/__init__.py",
        "core/relationship/__init__.py", "core/character/__init__.py",
        "llm/__init__.py", "voice/__init__.py", "ser/__init__.py",
        "action/__init__.py", "render/__init__.py"
    ]
    for f in init_files:
        all_pass &= check(f"文件 {f}", os.path.isfile(f))
    
    # 检查配置文件
    print("\n--- 配置文件检查 ---")
    all_pass &= check("文件 .env", os.path.isfile(".env"))
    all_pass &= check("文件 .gitignore", os.path.isfile(".gitignore"))
    all_pass &= check("文件 requirements.txt", os.path.isfile("requirements.txt"))
    
    # 检查 .env 内容
    if os.path.isfile(".env"):
        with open(".env", "r") as f:
            content = f.read()
        all_pass &= check(".env 包含 DEEPSEEK_API_KEY", "DEEPSEEK_API_KEY" in content)
    
    # 检查 Python 包
    print("\n--- Python 包检查 ---")
    packages = ["openai", "yaml", "chromadb", "sklearn", "numpy", "pytest", "dotenv", "jieba"]
    for pkg in packages:
        try:
            __import__(pkg)
            all_pass &= check(f"包 {pkg}", True)
        except ImportError:
            all_pass &= check(f"包 {pkg}", False)
    
    # 总结
    print("\n" + "=" * 50)
    if all_pass:
        print("全部通过！Step 1.1 完成，可以进入 Step 1.2")
    else:
        print("有未通过的项目，请检查上面标记为 FAIL 的项")
    print("=" * 50)

if __name__ == "__main__":
    main()
