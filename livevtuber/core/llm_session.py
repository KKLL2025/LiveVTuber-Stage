"""
LLM 会话管理器
管理与 DeepSeek API 的对话上下文，支持双模式切换：
- 完全重构模式：重新组装 system prompt + 截断历史 + 当前输入
- 轻量续聊模式：仅追加用户消息到已有上下文中
"""

import json
import asyncio
from core.models import ArchitectureInput, LLMOutput, Message
from llm.deepseek import chat, chat_sync, parse_character_response


# Token预算配置
TOKEN_BUDGET = {
    "max_conversation_context": 16000,  # 轻量模式下对话上下文token上限（DeepSeek支持64K）
    "response_budget": 500,             # LLM回应token预算
}


class LLMSessionManager:
    """管理LLM对话上下文，支持双模式切换。"""
    
    def __init__(self):
        self.current_system_prompt: str = ""      # 当前生效的 system prompt
        self.conversation_history: list[dict] = [] # LLM格式的对话历史
        self._total_calls: int = 0                 # API调用总次数（统计用）
        self._reconstruct_count: int = 0           # 完全重构次数（统计用）
    
    def _format_assistant_message(self, output: LLMOutput) -> str:
        """将 LLMOutput 格式化为 JSON 字符串，存入 conversation_history。
        
        关键：让 LLM 看到历史中 assistant 也输出 JSON，
        这样它会延续 JSON 输出的模式，大幅降低解析失败率。
        """
        msg = {
            "response_text": output.response_text,
            "emotion_tag": output.emotion_tag,
            "action_tag": output.action_tag,
            "memory_hints": output.memory_hints,
        }
        return json.dumps(msg, ensure_ascii=False)

    async def full_reconstruct(
        self,
        new_system_prompt: str,
        recent_messages: list[Message],
        user_input: ArchitectureInput
    ) -> LLMOutput:
        """完全重构模式：用全新的system prompt开始对话。
        
        Args:
            new_system_prompt: Prompt Assembler 组装好的完整 system prompt
            recent_messages: 最近几轮对话历史（从WorkingMemory截取）
            user_input: 当前用户输入
        
        Returns:
            LLM解析后的结构化输出
        """
        # 1. 替换 system prompt
        self.current_system_prompt = new_system_prompt
        
        # 2. 重建对话历史（只保留最近5轮作为上下文）
        #    将历史消息转为 JSON 格式（assistant 消息需要保持 JSON 格式）
        self.conversation_history = []
        for msg in recent_messages[-10:]:  # 最多10条消息（5轮）
            if msg.role == "assistant":
                # 将 assistant 的纯文本回复包装成 JSON 格式
                # 这样 LLM 看到历史中 assistant 也在输出 JSON
                wrapped = json.dumps({
                    "response_text": msg.content,
                    "emotion_tag": getattr(msg, "emotion", "neutral"),
                    "action_tag": "none",
                    "memory_hints": []
                }, ensure_ascii=False)
                self.conversation_history.append({
                    "role": "assistant",
                    "content": wrapped
                })
            else:
                self.conversation_history.append({
                    "role": msg.role,
                    "content": msg.content
                })
        
        # 3. 追加当前用户输入
        self.conversation_history.append({
            "role": "user",
            "content": user_input.text
        })
        
        # 4. 调用LLM
        raw_response = await chat(
            system=self.current_system_prompt,
            messages=self.conversation_history
        )
        
        # 5. 解析输出
        output = parse_character_response(raw_response)
        
        # 6. 将角色回应追加到历史（保持 JSON 格式）
        self.conversation_history.append({
            "role": "assistant",
            "content": self._format_assistant_message(output)
        })
        
        # 统计
        self._total_calls += 1
        self._reconstruct_count += 1
        
        return output
    
    async def lightweight_turn(self, user_input: ArchitectureInput) -> LLMOutput:
        """轻量续聊模式：只追加用户消息，LLM在已有上下文中续写。
        
        Args:
            user_input: 当前用户输入
        
        Returns:
            LLM解析后的结构化输出
        """
        # 1. 追加用户消息
        self.conversation_history.append({
            "role": "user",
            "content": user_input.text
        })
        
        # 2. 调用LLM（system prompt不变）
        raw_response = await chat(
            system=self.current_system_prompt,
            messages=self.conversation_history
        )
        
        # 3. 解析输出
        output = parse_character_response(raw_response)
        
        # 4. 追加角色回应到历史（保持 JSON 格式）
        self.conversation_history.append({
            "role": "assistant",
            "content": self._format_assistant_message(output)
        })
        
        # 统计
        self._total_calls += 1
        
        return output
    
    def full_reconstruct_sync(
        self,
        new_system_prompt: str,
        recent_messages: list[Message],
        user_input: ArchitectureInput
    ) -> LLMOutput:
        """完全重构模式的同步版本（CLI用）。"""
        return asyncio.run(self.full_reconstruct(
            new_system_prompt, recent_messages, user_input
        ))
    
    def lightweight_turn_sync(self, user_input: ArchitectureInput) -> LLMOutput:
        """轻量续聊模式的同步版本（CLI用）。"""
        return asyncio.run(self.lightweight_turn(user_input))
    
    def get_context_token_estimate(self) -> int:
        """估算当前对话上下文的token数。
        
        中文大约 1 字 ≈ 1.5 token（DeepSeek tokenizer）。
        """
        total_chars = sum(len(m["content"]) for m in self.conversation_history)
        system_chars = len(self.current_system_prompt)
        return int((total_chars + system_chars) * 1.5)
    
    def is_context_overflowing(self) -> bool:
        """判断上下文是否即将溢出。
        
        DeepSeek-V3 支持 64K 上下文，这里设 16K 作为轻量模式的上限。
        超过后触发完全重构，重新裁剪历史。
        """
        return self.get_context_token_estimate() > TOKEN_BUDGET["max_conversation_context"]
    
    def get_stats(self) -> dict:
        """获取会话统计信息。"""
        return {
            "total_api_calls": self._total_calls,
            "reconstruct_count": self._reconstruct_count,
            "lightweight_count": self._total_calls - self._reconstruct_count,
            "context_messages": len(self.conversation_history),
            "context_tokens_estimate": self.get_context_token_estimate(),
            "system_prompt_length": len(self.current_system_prompt),
        }
