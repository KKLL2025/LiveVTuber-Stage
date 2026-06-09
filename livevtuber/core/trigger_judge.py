"""
触发判断器（Trigger Judge）
用纯本地计算（不调API）判断每轮对话应该走"完全重构"还是"轻量续聊"。

判断依据：
1. 会话第一轮 → 触发
2. 轮次计数到达上限 → 触发（周期性刷新）
3. 话题切换 → 触发（词频+字频余弦相似度，需积累3轮以上才启用）
4. 情绪剧变 → 触发（非neutral情绪类别变化，或强度突变）
5. 记忆引用关键词 → 触发（用户提到过去的事）
6. 用户提问角色个人信息 → 触发（需要角色人格上下文）

话题检测原理：
  TF-IDF方案的升级版——同时使用jieba分词结果和单字拆分。
  "游戏好好玩" → ["游戏","好好","玩"] + 单字["游","戏","好","玩"]
  "玩游戏真开心" → ["玩","游戏","开心"] + 单字["玩","游","戏","开","心"]
  这样"好玩"和"玩"通过共享字"玩"产生重叠，同话题不会被误判。
  
  未来优化方向：替换为本地MiniLM embedding模型（语义级别相似度）。
"""

import jieba
import math
from collections import Counter
from consciousness.topic_matcher import topic_matcher


# 中文停用词
STOPWORDS = {
    "的", "了", "在", "是", "我", "你", "他", "她", "它",
    "有", "和", "就", "不", "人", "都", "一", "个", "上",
    "也", "很", "到", "说", "要", "去", "能", "会", "着",
    "没", "那", "这", "还", "把", "被", "让", "给", "从",
    "吗", "呢", "吧", "啊", "呀", "哦", "嗯", "哈",
    "好", "对", "行", "可以", "什么", "怎么", "为什么",
    "真", "太", "最", "更", "比较",
}

# 单字停用词（标点、数字、无意义单字）
SINGLE_CHAR_STOP = set("的了是在有和就不都也很到说要去能会着没那这还把被让给从吗呢吧啊呀哦嗯哈好对行真太最更 ，。！？、；：""''（）【】")


class TriggerJudge:
    """判断每轮对话是否需要完全重构prompt。"""
    
    def __init__(
        self,
        max_lightweight_turns: int = 5,
        topic_similarity_threshold: float = 0.10,
        emotion_shift_threshold: float = 0.4,
        min_history_for_topic: int = 3,
    ):
        self.max_lightweight_turns = max_lightweight_turns
        self.topic_similarity_threshold = topic_similarity_threshold
        self.emotion_shift_threshold = emotion_shift_threshold
        self.min_history_for_topic = min_history_for_topic
        
        self.lightweight_count: int = 0
        self.is_first_turn: bool = True
        self.last_user_emotion: str = ""
        self.last_emotion_intensity: float = 0.0
        self._topic_history: list[str] = []
        self._last_triggers: list[str] = []
    
    MEMORY_KEYWORDS = [
        "之前", "上次", "还记得", "你说过", "以前",
        "第一次", "那天", "那时候", "记不记得", "你提到过",
        "上回", "前几天", "昨天聊的",
    ]
    
    PERSONAL_KEYWORDS = [
        "你喜欢", "你觉得", "你会不会", "你有没有",
        "你想", "你怕", "你平时", "你最", "你是不是",
        "跟我说说你", "介绍一下你",
    ]
    
    def should_reconstruct(
        self,
        user_text: str,
        voice_emotion: str,
        emotion_intensity: float,
    ) -> bool:
        triggers: list[str] = []
        
        # 条件1：会话第一轮
        if self.is_first_turn:
            triggers.append("session_start")
        
        # 条件2：轮次到达上限
        if not self.is_first_turn and self.lightweight_count >= self.max_lightweight_turns:
            triggers.append("periodic_refresh")
        
        # 条件3：话题切换（需积累足够历史）
        if (not self.is_first_turn 
            and len(self._topic_history) >= self.min_history_for_topic):
            context_text = " ".join(self._topic_history[-3:])
            similarity = self._compute_topic_similarity(user_text)
            is_same_topic = topic_matcher.is_related(user_text, context_text, mode="loose")
            if not is_same_topic:
                triggers.append(f"topic_shift(sim={similarity:.2f})")
        
        # 条件4：情绪剧变
        if not self.is_first_turn and self.last_user_emotion != "":
            emotion_changed = (
                voice_emotion != self.last_user_emotion
                and voice_emotion != "neutral"
                and self.last_user_emotion != "neutral"
            )
            intensity_changed = (
                abs(emotion_intensity - self.last_emotion_intensity) 
                > self.emotion_shift_threshold
            )
            if emotion_changed or intensity_changed:
                triggers.append("emotion_shift")
        
        # 条件5：记忆引用关键词
        if any(kw in user_text for kw in self.MEMORY_KEYWORDS):
            triggers.append("memory_reference")
        
        # 条件6：用户提问角色个人信息
        if any(kw in user_text for kw in self.PERSONAL_KEYWORDS):
            triggers.append("personal_question")
        
        # 更新状态
        self.last_user_emotion = voice_emotion
        self.last_emotion_intensity = emotion_intensity
        self._topic_history.append(user_text)
        if len(self._topic_history) > 6:
            self._topic_history = self._topic_history[-6:]
        
        if triggers:
            self.lightweight_count = 0
            self.is_first_turn = False
            self._last_triggers = triggers
            return True
        else:
            self.lightweight_count += 1
            self.is_first_turn = False
            self._last_triggers = []
            return False
    
    def get_last_triggers(self) -> list[str]:
        return self._last_triggers
    
    def get_status(self) -> dict:
        return {
            "lightweight_count": self.lightweight_count,
            "is_first_turn": self.is_first_turn,
            "last_emotion": self.last_user_emotion,
            "topic_history_size": len(self._topic_history),
        }
    
    # ============================================================
    # 话题相似度计算（词频+字频混合）
    # ============================================================
    
    def _compute_topic_similarity(self, new_text: str) -> float:
        """话题相似度（委托统一 topic_matcher）。"""
        context_text = " ".join(self._topic_history[-3:])
        return topic_matcher.similarity_score(new_text, context_text)
    
    @staticmethod
    def _tokenize(text: str) -> list[str]:
        """中文分词 + 单字拆分混合。
        
        同时输出jieba分词结果和有意义的单字，让同义表达产生重叠：
          "游戏好好玩" → 词:["游戏"] + 字:["游","戏","玩"]
          "玩游戏真开心" → 词:["游戏","开心"] + 字:["玩","游","戏","开","心"]
        共享字"游""戏""玩"，相似度 > 0。
        """
        words = jieba.lcut(text)
        tokens = []
        
        for w in words:
            w = w.strip()
            if not w:
                continue
            
            # 添加词级别（过滤停用词）
            if len(w) >= 2 and w not in STOPWORDS:
                tokens.append(w)
            
            # 添加字级别（过滤单字停用词和标点）
            for char in w:
                if char not in SINGLE_CHAR_STOP and char.strip():
                    tokens.append(char)
        
        return tokens
    
    @staticmethod
    def _cosine_similarity(vec_a: Counter, vec_b: Counter) -> float:
        all_words = set(vec_a.keys()) | set(vec_b.keys())
        dot_product = sum(vec_a.get(w, 0) * vec_b.get(w, 0) for w in all_words)
        norm_a = math.sqrt(sum(v ** 2 for v in vec_a.values()))
        norm_b = math.sqrt(sum(v ** 2 for v in vec_b.values()))
        if norm_a == 0 or norm_b == 0:
            return 0.0
        return dot_product / (norm_a * norm_b)
