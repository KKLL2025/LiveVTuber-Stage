"""
DeepSeek API 封装
处理API调用、JSON解析、错误重试。
DeepSeek API 兼容 OpenAI 格式，所以用 openai 库调用。
"""

import os
import json
import re
import asyncio
from openai import OpenAI
from dotenv import load_dotenv
from core.models import LLMOutput

# 从 .env 文件加载 API Key
load_dotenv()

# ================================================================
# 合法标签白名单（和 assembler.py 保持一致）
# ================================================================
VALID_EMOTIONS = {
    "neutral", "happy", "sad", "excited", "shy",
    "angry", "surprised", "thinking", "empathy", "love", "confused"
}

VALID_ACTIONS = {
    "none", "nod", "shake_head", "tilt_head",
    "lean_forward", "lean_back", "sigh", "pout", "excited_bounce"
}

# 中文 emotion 标签 → 英文（兼容 LLM 偶尔输出中文的情况）
EMOTION_CN_MAP = {
    "微笑": "happy", "开心": "happy", "高兴": "happy",
    "大笑": "excited", "兴奋": "excited",
    "难过": "sad", "伤心": "sad", "失落": "sad",
    "害羞": "shy", "害臊": "shy",
    "生气": "angry", "愤怒": "angry", "不满": "angry",
    "惊讶": "surprised", "吃惊": "surprised",
    "思考": "thinking", "疑惑": "thinking",
    "共情": "empathy", "心疼": "empathy", "担忧": "empathy",
    "喜欢": "love", "爱": "love", "温柔": "love",
    "困惑": "confused", "迷茫": "confused",
    "平静": "neutral", "无": "neutral", "正常": "neutral",
    "无奈": "thinking", "得意": "happy", "偷笑": "happy",
}

# 中文 action 标签 → 英文
ACTION_CN_MAP = {
    "点头": "nod", "摇头": "shake_head", "歪头": "tilt_head",
    "前倾": "lean_forward", "后仰": "lean_back",
    "叹气": "sigh", "撅嘴": "pout", "嘟嘴": "pout",
    "兴奋蹦跶": "excited_bounce", "开心蹦跶": "excited_bounce",
    "挥手": "none", "拍手": "none", "托腮": "none", "伸懒腰": "none",
    "害羞捂脸": "none", "担忧皱眉": "none", "温柔注视": "none",
    "微笑": "none", "大笑": "none", "害羞": "none",
    "难过": "none", "惊讶": "none", "思考": "none",
    "无奈": "none", "得意": "none", "偷笑": "none",
    "无": "none", "无动作": "none",
}


def _get_client() -> OpenAI:
    """创建 DeepSeek API 客户端。"""
    api_key = os.getenv("DEEPSEEK_API_KEY")
    if not api_key:
        raise ValueError("DEEPSEEK_API_KEY 未设置！请检查 .env 文件")
    return OpenAI(
        api_key=api_key,
        base_url="https://api.deepseek.com"  # DeepSeek 的 API 地址
    )


def chat_sync(system: str, messages: list[dict], max_retries: int = 3) -> str:
    """同步调用 DeepSeek API。
    
    Args:
        system: system prompt（角色设定+行为指导）
        messages: 对话历史 [{"role": "user", "content": "..."}, ...]
        max_retries: 最大重试次数
    
    Returns:
        LLM 返回的原始文本
    """
    client = _get_client()
    
    for attempt in range(max_retries):
        try:
            response = client.chat.completions.create(
                model="deepseek-chat",        # DeepSeek-V3
                messages=[
                    {"role": "system", "content": system},
                    *messages
                ],
                max_tokens=1000,
                temperature=0.85,             # 稍高温度让角色更有个性
            )
            return response.choices[0].message.content
        
        except Exception as e:
            print(f"  [API] 第{attempt + 1}次调用失败: {e}")
            if attempt < max_retries - 1:
                wait_time = 2 ** attempt      # 指数退避：1秒、2秒、4秒
                print(f"  [API] {wait_time}秒后重试...")
                import time
                time.sleep(wait_time)
            else:
                print("  [API] 所有重试均失败！")
                raise


async def chat(system: str, messages: list[dict], max_retries: int = 3) -> str:
    """异步调用 DeepSeek API（内部用线程池包装同步调用）。
    
    Args:
        system: system prompt
        messages: 对话历史
        max_retries: 最大重试次数
    
    Returns:
        LLM 返回的原始文本
    """
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(
        None, 
        lambda: chat_sync(system, messages, max_retries)
    )


def parse_character_response(raw_text: str) -> LLMOutput:
    """从 LLM 的原始输出中解析结构化的角色回应。
    
    解析策略（按优先级）：
    1. 直接 JSON 解析
    2. 提取 ```json ``` 代码块
    3. 提取 { ... } 大括号内容
    4. 正则抢救：从文本中提取各字段
    5. 最终兜底：整段文本作为 response_text
    
    Args:
        raw_text: LLM 返回的原始字符串
    
    Returns:
        解析后的 LLMOutput 对象
    """
    if not raw_text or not raw_text.strip():
        return _fallback_output("...")

    raw_text = raw_text.strip()
    
    # === 尝试1：直接解析整段文本为JSON ===
    json_data = _try_parse_json(raw_text)
    if json_data:
        return _json_to_output(json_data)
    
    # === 尝试2：提取 ```json ... ``` 代码块 ===
    code_block = re.search(r'```(?:json)?\s*\n?(.*?)\n?```', raw_text, re.DOTALL)
    if code_block:
        json_data = _try_parse_json(code_block.group(1))
        if json_data:
            return _json_to_output(json_data)
    
    # === 尝试3：找到 { ... } 并尝试修复常见JSON错误 ===
    brace_start = raw_text.find('{')
    brace_end = raw_text.rfind('}')
    if brace_start != -1 and brace_end > brace_start:
        json_str = raw_text[brace_start:brace_end + 1]
        
        # 直接尝试
        json_data = _try_parse_json(json_str)
        if json_data:
            return _json_to_output(json_data)
        
        # 尝试修复常见问题
        json_data = _try_fix_and_parse(json_str)
        if json_data:
            print(f"  [解析] JSON修复成功")
            return _json_to_output(json_data)

    # === 尝试4：正则逐字段提取（JSON格式但有语法错误时能抢救） ===
    extracted = _regex_extract_fields(raw_text)
    if extracted and extracted.get("response_text"):
        print(f"  [解析] 正则抢救成功")
        return _extracted_to_output(extracted)

    # === 尝试5：最终兜底 ===
    # 如果文本以 { 开头，说明 LLM 试图输出 JSON 但格式全坏了
    # 尝试从中提取 response_text 的值
    if raw_text.startswith('{'):
        # 尝试提取 response_text 字段的值
        rt_match = re.search(r'"response_text"\s*:\s*"((?:[^"\\]|\\.)*)"', raw_text)
        if rt_match:
            response = rt_match.group(1)
            print(f"  [解析] 从损坏JSON中提取到response_text")
            return _extracted_to_output({"response_text": response})
    
    print(f"  [解析] JSON解析失败，使用原始文本作为回应")
    return _fallback_output(raw_text)


def _try_parse_json(text: str) -> dict | None:
    """尝试将文本解析为JSON字典，失败返回None。"""
    try:
        data = json.loads(text.strip())
        if isinstance(data, dict):
            return data
    except (json.JSONDecodeError, ValueError):
        pass
    return None


def _try_fix_and_parse(json_str: str) -> dict | None:
    """尝试修复常见的 JSON 格式错误后解析。"""
    fixed = json_str
    
    # 修复1：中文引号替换为英文引号
    fixed = fixed.replace('\u201c', '"').replace('\u201d', '"')  # ""
    fixed = fixed.replace('\u2018', "'").replace('\u2019', "'")  # ''
    
    # 修复2：单引号替换为双引号（简单情况）
    # 注意只替换 key 的引号，value 中可能有合法单引号
    fixed = re.sub(r"'(\w+)'\s*:", r'"\1":', fixed)
    
    # 修复3：移除末尾多余的逗号
    fixed = re.sub(r',\s*}', '}', fixed)
    fixed = re.sub(r',\s*]', ']', fixed)
    
    # 修复4：补全缺失的闭合引号（response_text 值中有换行的情况）
    # 这个比较危险，只在其他修复都失败时尝试
    
    result = _try_parse_json(fixed)
    if result:
        return result
    
    # 修复5：尝试把所有单引号换成双引号（更激进）
    aggressive = json_str.replace("'", '"')
    return _try_parse_json(aggressive)


def _regex_extract_fields(raw_text: str) -> dict | None:
    """用正则从文本中逐字段提取 JSON 内容。
    
    即使 JSON 整体解析失败，单个字段的正则匹配仍然可能成功。
    """
    result = {}
    
    # 提取 response_text
    rt_match = re.search(r'"response_text"\s*:\s*"((?:[^"\\]|\\.)*)"', raw_text)
    if rt_match:
        result["response_text"] = rt_match.group(1)
    
    # 提取 emotion_tag
    et_match = re.search(r'"emotion_tag"\s*:\s*"((?:[^"\\]|\\.)*)"', raw_text)
    if et_match:
        result["emotion_tag"] = et_match.group(1)
    
    # 提取 action_tag
    at_match = re.search(r'"action_tag"\s*:\s*"((?:[^"\\]|\\.)*)"', raw_text)
    if at_match:
        result["action_tag"] = at_match.group(1)
    
    # 提取 memory_hints
    mh_match = re.search(r'"memory_hints"\s*:\s*\[(.*?)\]', raw_text, re.DOTALL)
    if mh_match:
        hints_raw = mh_match.group(1).strip()
        if hints_raw:
            hints = re.findall(r'"((?:[^"\\]|\\.)*)"', hints_raw)
            result["memory_hints"] = hints
        else:
            result["memory_hints"] = []
    
    return result if result.get("response_text") else None


def _normalize_emotion(tag: str) -> str:
    """将 emotion_tag 规范化为合法的英文标签。"""
    if not tag:
        return "neutral"
    
    tag = tag.strip()
    
    # 已经是合法英文标签
    if tag in VALID_EMOTIONS:
        return tag
    
    # 中文 → 英文
    if tag in EMOTION_CN_MAP:
        return EMOTION_CN_MAP[tag]
    
    # 模糊匹配：检查是否包含某个关键词
    tag_lower = tag.lower()
    for en_tag in VALID_EMOTIONS:
        if en_tag in tag_lower:
            return en_tag
    
    # 实在匹配不上，返回 neutral
    return "neutral"


def _normalize_action(tag: str) -> str:
    """将 action_tag 规范化为合法的英文标签。"""
    if not tag:
        return "none"
    
    tag = tag.strip()
    
    # 已经是合法英文标签
    if tag in VALID_ACTIONS:
        return tag
    
    # 中文 → 英文
    if tag in ACTION_CN_MAP:
        return ACTION_CN_MAP[tag]
    
    # 实在匹配不上，返回 none
    return "none"


def _json_to_output(data: dict) -> LLMOutput:
    """将解析好的JSON字典转换为LLMOutput对象。
    
    字段名容错：支持中文和英文字段名。
    标签规范化：中文标签自动转英文，非法标签自动降级。
    """
    raw_emotion = data.get("emotion_tag", data.get("情绪", ""))
    raw_action = data.get("action_tag", data.get("动作", ""))
    
    emotion = _normalize_emotion(raw_emotion)
    action = _normalize_action(raw_action)
    
    # memory_hints 容错
    hints = data.get("memory_hints", data.get("记忆要点", []))
    if not isinstance(hints, list):
        hints = []
    
    return LLMOutput(
        response_text=data.get("response_text", data.get("回应", "")),
        emotion_tag=emotion,
        action_tag=action,
        memory_hints=hints,
        internal_thought=data.get("internal_thought", data.get("内心独白", "")),
        raw_json=data
    )


def _extracted_to_output(extracted: dict) -> LLMOutput:
    """从正则提取的字段字典构建 LLMOutput。"""
    emotion = _normalize_emotion(extracted.get("emotion_tag", ""))
    action = _normalize_action(extracted.get("action_tag", ""))
    
    return LLMOutput(
        response_text=extracted.get("response_text", ""),
        emotion_tag=emotion,
        action_tag=action,
        memory_hints=extracted.get("memory_hints", []),
        internal_thought="",
        raw_json=extracted
    )


def _fallback_output(text: str) -> LLMOutput:
    """最终兜底：把原始文本当作回应，用 neutral/none。"""
    # 清理可能的 JSON 残留
    clean = text.strip()
    if clean.startswith('{'):
        # 尝试取第一个引号内的内容作为回应
        first_quote = re.search(r'"((?:[^"\\]|\\.)+)"', clean)
        if first_quote:
            clean = first_quote.group(1)
    
    return LLMOutput(
        response_text=clean,
        emotion_tag="neutral",
        action_tag="none",
        memory_hints=[],
        internal_thought="",
        raw_json={}
    )
