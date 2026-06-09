"""
CLI v2 - 完整情感架构集成（里程碑2）

集成全部模块：
- Working Memory / Episodic Memory / Semantic Memory
- Memory Consolidator（退出时固化）
- Relationship Manager / Trait Discovery / Updater
- Trigger Judge / Prompt Assembler / LLM Session

运行: python cli.py
"""

import asyncio
import sys
import os
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core.models import ArchitectureInput, LLMOutput
from core.character.loader import (
    load_base_personality, load_behavior_params,
    get_phase_behavior, get_all_action_tags, load_md_file
)
from core.trigger_judge import TriggerJudge
from core.assembler import PromptAssembler
from core.llm_session import LLMSessionManager
from core.memory.working import WorkingMemory
from core.memory.episodic import EpisodicMemory
from core.memory.semantic import SemanticMemory
from core.memory.consolidator import MemoryConsolidator
from core.relationship.phase import RelationshipManager
from core.relationship.trait_discovery import TraitDiscovery
from core.relationship.updater import RelationshipUpdater


def read_file(path: str) -> str:
    """读取文本文件，不存在则返回空字符串。"""
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        return ""


class CLIApp:
    """CLI v2：完整情感架构集成。"""

    def __init__(self):
        print("[初始化] 加载角色配置...")
        self.character_config = load_base_personality()
        self.behavior_params = load_behavior_params()
        self.character_name = self.character_config.get("name", "星辰")

        # 加载当前阶段的行为参数和动作标签（v1接口）
        self.action_tags = get_all_action_tags()

        print("[初始化] 启动核心模块...")
        self.trigger = TriggerJudge()
        self.assembler = PromptAssembler()
        self.session = LLMSessionManager()

        # --- 三层记忆 ---
        print("[初始化] 加载记忆系统...")
        self.working_memory = WorkingMemory()

        self.episodic_memory = EpisodicMemory(
            chroma_path="data/chroma",
            memory_dir="data/memory"
        )
        ep_count = self.episodic_memory.collection.count()
        if ep_count > 0:
            print(f"  情景记忆: {ep_count} 条")

        self.semantic_memory = SemanticMemory(
            profile_path="data/user_profile.md"
        )
        hist_count = self.semantic_memory.get_interaction_count()
        if hist_count > 0:
            print(f"  历史对话: {hist_count} 次")

        # --- 关系引擎 ---
        print("[初始化] 加载关系引擎...")
        self.relationship_manager = RelationshipManager(
            state_path="data/relationship_state.md",
            behavior_params=self.behavior_params
        )
        phase = self.relationship_manager.get_current_phase()
        progress = self.relationship_manager.get_phase_progress()
        print(f"  阶段: {phase.value} ({progress:.0%})")

        self.trait_discovery = TraitDiscovery(
            semantic=self.semantic_memory
        )
        confirmed_count = self.trait_discovery.get_confirmed_count()
        if confirmed_count > 0:
            names = [t.trait for t in self.trait_discovery.get_all_confirmed()]
            print(f"  已知特质: {', '.join(names)}")

        self.relationship_updater = RelationshipUpdater(
            manager=self.relationship_manager
        )

        # --- 记忆固化器 ---
        self.consolidator = MemoryConsolidator(
            episodic=self.episodic_memory,
            semantic=self.semantic_memory
        )

        # --- 运行时 ---
        self.force_reconstruct = False
        self.turn_count = 0

    # ================================================================
    #  主循环
    # ================================================================

    async def run(self):
        """主对话循环。"""
        print(f"\n{'='*50}")
        print(f"  {self.character_name} 已上线  (输入 /help 查看命令)")
        print(f"{'='*50}\n")

        try:
            while True:
                try:
                    user_text = input("你: ").strip()
                except (EOFError, KeyboardInterrupt):
                    print()
                    break

                if not user_text:
                    continue

                if user_text.startswith("/"):
                    if not self._handle_command(user_text):
                        break
                    continue

                await self._process_turn(user_text)

        finally:
            await self._on_exit()

    # ================================================================
    #  对话处理
    # ================================================================

    async def _process_turn(self, user_text: str):
        """处理一轮对话。"""
        self.turn_count += 1
        t0 = time.time()

        # 1. 构建输入
        arch_input = ArchitectureInput(
            text=user_text,
            voice_emotion="neutral"  # Phase 2 接入 emotion2vec 后替换
        )

        # 2. 触发判断
        need_reconstruct = self.trigger.should_reconstruct(
            user_text, "neutral", 0.5
        )
        if self.force_reconstruct:
            need_reconstruct = True
            self.force_reconstruct = False
        if self.session.is_context_overflowing():
            need_reconstruct = True

        # 3. 调用 LLM
        if need_reconstruct:
            mode = "完全重构"
            output = await self._full_reconstruct(arch_input)
        else:
            mode = "轻量续聊"
            output = await self.session.lightweight_turn(arch_input)

        elapsed = time.time() - t0

        # 4. 更新工作记忆
        self.working_memory.add_user_message(user_text, "neutral")
        self.working_memory.add_assistant_message(
            output.response_text, output.emotion_tag
        )

        # 5. 关系更新 (FB2)
        old_phase = self.relationship_manager.get_current_phase()
        self.relationship_updater.update_after_turn(arch_input, output)
        new_phase = self.relationship_manager.get_current_phase()

        # 同步特质计数
        self.relationship_manager.discovered_traits = \
            self.trait_discovery.get_confirmed_count()

        # 6. 显示输出
        print(f"\n{self.character_name}: {output.response_text}")

        # 状态行
        info_parts = [mode, f"{elapsed:.1f}s",
                      f"情绪:{output.emotion_tag}", f"动作:{output.action_tag}"]
        print(f"  [{' | '.join(info_parts)}]")

        if output.memory_hints:
            print(f"  [记忆提示: {', '.join(output.memory_hints[:3])}]")

        # 阶段转换提示
        if new_phase != old_phase:
            print(f"  ★ 关系升级: {old_phase.value} → {new_phase.value} ★")

        print()

    async def _full_reconstruct(self, arch_input: ArchitectureInput) -> LLMOutput:
        """完全重构路径：记忆检索 + Prompt组装 + LLM调用。"""

        # 记忆检索
        retrieved_episodes = self.episodic_memory.query(
            arch_input.text, top_k=3
        )
        if retrieved_episodes:
            previews = [ep.summary[:25] + "..." for ep in retrieved_episodes[:2]]
            print(f"  [记忆检索: {'; '.join(previews)}]")

        # 特质表达决定
        trait_to_express = self.trait_discovery.get_trait_to_express()
        if trait_to_express:
            print(f"  [特质表达: {trait_to_express.trait}]")

        # 获取当前阶段的行为参数
        current_phase = self.relationship_manager.get_current_phase()
        current_behavior = get_phase_behavior(current_phase, self.behavior_params)

        # 组装 system prompt
        system_prompt = self.assembler.assemble(
            user_input=arch_input,
            working_memory=self.working_memory,
            retrieved_episodes=retrieved_episodes,
            user_profile=load_md_file("data/user_profile.md"),
            relationship_state=load_md_file("data/relationship_state.md"),
            character_config=self.character_config,
            character_adaptive=load_md_file("data/character_adaptive.md"),
            behavior_params=current_behavior,
            action_tags=self.action_tags,
            trait_to_express=trait_to_express,
        )

        # 调用 LLM（匹配v1的参数名）
        output = await self.session.full_reconstruct(
            new_system_prompt=system_prompt,
            recent_messages=self.working_memory.get_recent(5),
            user_input=arch_input,
        )

        return output

    # ================================================================
    #  退出处理
    # ================================================================

    async def _on_exit(self):
        """退出时：记忆固化 (FB1)。"""
        messages = self.working_memory.get_all()

        if len(messages) < 2:
            print("[退出] 对话太短，跳过记忆固化")
            print(f"[退出] 再见！\n")
            return

        print(f"\n[退出] 正在固化 {len(messages)} 条消息的记忆...")

        try:
            result = await self.consolidator.consolidate(messages)

            # 显示结果
            summary = result.get("conversation_summary", "")
            events = result.get("key_events", [])
            facts = result.get("user_facts", {})
            signals = result.get("trait_signals", [])
            quality = result.get("relationship_quality", 0.0)

            if summary:
                print(f"  总结: {summary}")
            print(f"  关键事件: {len(events)} 条 | 质量评分: {quality:+.2f}")
            if facts:
                print(f"  新发现事实: {facts}")

            # 特质信号传递给 TraitDiscovery
            if signals:
                print(f"  特质信号: {signals}")
                newly = self.trait_discovery.check_signals(signals)
                if newly:
                    print(f"  ★ 新确认特质: {newly}")
                    self.relationship_manager.discovered_traits = \
                        self.trait_discovery.get_confirmed_count()
                    self.relationship_manager.save_state()

            print("[退出] 记忆固化完成")

        except Exception as e:
            print(f"[退出] 记忆固化出错: {e}")
            import traceback
            traceback.print_exc()

        print(f"[退出] 本次 {self.turn_count} 轮对话，再见！\n")

    # ================================================================
    #  命令处理
    # ================================================================

    def _handle_command(self, cmd: str) -> bool:
        """处理命令。返回 False 表示退出。"""
        cmd = cmd.strip().lower()

        handlers = {
            "/quit": None,
            "/exit": None,
            "/help": self._cmd_help,
            "/status": self._cmd_status,
            "/memory": self._cmd_memory,
            "/profile": self._cmd_profile,
            "/traits": self._cmd_traits,
            "/reconstruct": self._cmd_reconstruct,
            "/debug": self._cmd_debug,
        }

        if cmd in ("/quit", "/exit"):
            return False

        handler = handlers.get(cmd)
        if handler:
            handler()
        else:
            print(f"  未知命令: {cmd}，输入 /help 查看\n")

        return True

    def _cmd_help(self):
        print("""
  /status       关系阶段、进度、依赖度
  /memory       最近的情景记忆
  /profile      当前用户画像
  /traits       已发现的特质
  /reconstruct  强制下轮完全重构
  /debug        调试信息
  /quit         退出（触发记忆固化）
""")

    def _cmd_status(self):
        rm = self.relationship_manager
        dep = rm.dependency
        print(f"""
  ── 关系 ──
  阶段: {rm.get_current_phase().value}  进度: {rm.get_phase_progress():.2%}
  互动: {rm.total_interactions}次  深度对话: {rm.deep_conversations}次
  特质: {rm.discovered_traits}个

  ── 依赖度 ──
  情感: {dep['情感依赖']:.3f}  智识: {dep['智识依赖']:.3f}
  习惯: {dep['习惯依赖']:.3f}  综合: {dep['综合依赖']:.3f}

  ── 本次会话 ──
  轮数: {self.turn_count}  消息: {len(self.working_memory.messages)}条
  轻量计数: {self.trigger.lightweight_count}
""")

    def _cmd_memory(self):
        episodes = self.episodic_memory.get_recent_episodes(n=5)
        if not episodes:
            print("  暂无情景记忆\n")
            return
        print(f"\n  ── 最近 {len(episodes)} 条记忆 ──")
        for i, ep in enumerate(episodes, 1):
            tags = "、".join(ep.tags[:3]) if ep.tags else ""
            tag_str = f" [{tags}]" if tags else ""
            print(f"  {i}. [{ep.date}] {ep.summary}{tag_str}")
        print()

    def _cmd_profile(self):
        print(f"\n{self.semantic_memory.load()}")

    def _cmd_traits(self):
        confirmed = self.trait_discovery.get_all_confirmed()
        pending = self.trait_discovery.get_pending_summary()

        print("\n  ── 已确认 ──")
        if confirmed:
            for t in confirmed:
                print(f"  {t.trait} (置信度:{t.confidence:.1f}, "
                      f"证据:{len(t.evidence)}条, 表达:{t.mentioned_count}次)")
        else:
            print("  （暂无）")

        if pending:
            print("  ── 待确认 ──")
            for name, count in pending.items():
                print(f"  {name}: {count}/3")
        print()

    def _cmd_reconstruct(self):
        self.force_reconstruct = True
        print("  下一轮将强制完全重构\n")

    def _cmd_debug(self):
        print(f"""
  ── 调试 ──
  角色: {self.character_name}
  ChromaDB: {self.episodic_memory.collection.count()} 条
  历史对话: {self.semantic_memory.get_interaction_count()} 次
  工作记忆: {len(self.working_memory.messages)} 条 (~{self.working_memory.estimate_tokens()} tokens)
  LLM上下文: ~{self.session.get_stats()['context_tokens_estimate']} tokens
  触发器轻量计数: {self.trigger.lightweight_count}
  关系: {self.relationship_manager.get_current_phase().value} ({self.relationship_manager.get_phase_progress():.4f})
  确认特质: {[t.trait for t in self.trait_discovery.get_all_confirmed()]}
  待确认: {self.trait_discovery.get_pending_summary()}
""")


# ================================================================
#  入口
# ================================================================

def main():
    app = CLIApp()
    asyncio.run(app.run())


if __name__ == "__main__":
    main()
