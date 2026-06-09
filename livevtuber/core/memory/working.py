"""
工作记忆（Working Memory）
管理当前会话的对话上下文，纯内存操作，不涉及持久化。
会话结束后由 Memory Consolidator 提取关键信息存入长期记忆。
"""

from datetime import datetime
from core.models import Message


class WorkingMemory:
    """当前会话的对话上下文窗口。"""
    
    def __init__(self):
        self.messages: list[Message] = []
        self.session_start: datetime = datetime.now()
        self.reconstruct_count: int = 0  # 本次会话中完全重构的次数
    
    def add_user_message(self, text: str, emotion: str = "") -> None:
        """添加一条用户消息。
        
        Args:
            text: 用户说的话
            emotion: 用户的语音情绪标签（来自emotion2vec+）
        """
        msg = Message(role="user", content=text, emotion=emotion)
        self.messages.append(msg)
    
    def add_assistant_message(self, text: str, emotion: str = "") -> None:
        """添加一条角色消息。
        
        Args:
            text: 角色说的话
            emotion: 角色的emotion_tag
        """
        msg = Message(role="assistant", content=text, emotion=emotion)
        self.messages.append(msg)
    
    def get_recent(self, n: int = 5) -> list[Message]:
        """获取最近n轮对话（一轮 = 一条user + 一条assistant）。
        
        返回最近 n*2 条消息，如果总消息数不够就全部返回。
        """
        count = n * 2  # 每轮2条消息
        return self.messages[-count:] if len(self.messages) > count else self.messages[:]
    
    def get_all(self) -> list[Message]:
        """获取所有消息。"""
        return self.messages[:]
    
    def get_message_count(self) -> int:
        """获取总消息条数。"""
        return len(self.messages)
    
    def get_turn_count(self) -> int:
        """获取对话轮数（一轮 = 用户说一句 + 角色回一句）。"""
        return len(self.messages) // 2
    
    def estimate_tokens(self) -> int:
        """粗略估算当前对话历史的token数。
        
        中文大约 1字 ≈ 1.5 token，英文大约 1词 ≈ 1.3 token。
        这里用简单的字符数估算，不需要精确。
        """
        total_chars = sum(len(msg.content) for msg in self.messages)
        return int(total_chars * 1.5)
    
    def to_llm_messages(self, n: int = None) -> list[dict]:
        """将消息转换为 LLM API 需要的格式。
        
        Args:
            n: 只取最近n轮，None表示全部
        
        Returns:
            [{"role": "user", "content": "..."}, {"role": "assistant", "content": "..."}, ...]
        """
        messages = self.get_recent(n) if n else self.messages
        return [
            {"role": msg.role, "content": msg.content}
            for msg in messages
        ]
    
    def clear(self) -> None:
        """清空所有消息（会话结束时调用）。"""
        self.messages.clear()
        self.reconstruct_count = 0
    
    def get_session_duration_minutes(self) -> float:
        """获取当前会话时长（分钟）。"""
        delta = datetime.now() - self.session_start
        return delta.total_seconds() / 60
