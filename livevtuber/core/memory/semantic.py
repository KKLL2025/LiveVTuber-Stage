"""
Semantic Memory - user_profile.md 读写

管理用户画像的持久化存储。通过解析和修改 Markdown 文件来更新各个 section。
所有写操作后立即 flush 到磁盘。

MD 文件格式（初始状态）：
    # 用户画像
    ## 基本信息
    - 称呼: [未知]
    ## 已发现的特质
    （暂无）
    ## 角色对用户的整体认知
    这是一位新认识的朋友，我对ta充满好奇。
    ## 交互统计
    - 总对话次数: 0
    - 最近活跃: 无
"""

import os
import re
from datetime import date
from typing import Optional

import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
from core.models import UserTrait


# 初始模板，用于创建新文件
INITIAL_PROFILE = """# 用户画像

## 基本信息
- 称呼: [未知]

## 已发现的特质
（暂无）

## 角色对用户的整体认知
这是一位新认识的朋友，我对ta充满好奇。

## 交互统计
- 总对话次数: 0
- 最近活跃: 无
"""


class SemanticMemory:
    """语义记忆：管理 user_profile.md 的读写。"""

    def __init__(self, profile_path: str = "data/user_profile.md"):
        self.profile_path = profile_path
        # 如果文件不存在，创建初始模板
        if not os.path.exists(self.profile_path):
            os.makedirs(os.path.dirname(self.profile_path) or ".", exist_ok=True)
            self._write_file(INITIAL_PROFILE.lstrip())

    def load(self) -> str:
        """读取整个 user_profile.md 内容。"""
        try:
            with open(self.profile_path, "r", encoding="utf-8") as f:
                return f.read()
        except FileNotFoundError:
            return ""

    def update_facts(self, new_facts: dict) -> None:
        """
        更新基本信息部分。

        Args:
            new_facts: 键值对，如 {"称呼": "小明", "专业": "自动化"}
                       - 已有的键：更新值
                       - 没有的键：新增一行
        """
        content = self.load()

        for key, value in new_facts.items():
            # 尝试匹配已有的 "- key: xxx" 行
            pattern = rf"(- {re.escape(key)}\s*[:：]\s*).+"
            if re.search(pattern, content):
                # 已有此键，替换值
                content = re.sub(pattern, rf"\g<1>{value}", content)
            else:
                # 没有此键，在"## 基本信息"section 末尾添加
                content = self._append_to_section(content, "基本信息",
                                                  f"- {key}: {value}")

        self._write_file(content)

    def add_trait(self, trait: UserTrait) -> None:
        """
        添加新发现的特质到 MD 文件。

        Args:
            trait: UserTrait 对象
        """
        content = self.load()

        # 检查是否已存在此特质（通过特质名匹配三级标题）
        trait_header_pattern = rf"### {re.escape(trait.trait)}\s*\("
        if re.search(trait_header_pattern, content):
            # 已存在，更新证据和置信度
            content = self._update_existing_trait(content, trait)
        else:
            # 新特质，在"## 已发现的特质"section 中追加
            # 先移除"（暂无）"占位符
            content = content.replace("## 已发现的特质\n（暂无）",
                                      "## 已发现的特质")

            trait_block = self._format_trait_block(trait)
            content = self._append_to_section(content, "已发现的特质",
                                              trait_block)

        self._write_file(content)

    def update_perception(self, new_perception: str) -> None:
        """
        更新角色对用户的整体认知。替换整个 section 内容。

        Args:
            new_perception: 新的认知文本
        """
        content = self.load()
        content = self._replace_section_content(content, "角色对用户的整体认知",
                                                new_perception.strip())
        self._write_file(content)

    def increment_interaction_count(self) -> None:
        """对话次数 +1，同时更新最近活跃日期。"""
        content = self.load()

        # 提取当前对话次数
        count_match = re.search(r"- 总对话次数\s*[:：]\s*(\d+)", content)
        current_count = int(count_match.group(1)) if count_match else 0
        new_count = current_count + 1

        # 更新对话次数
        if count_match:
            content = re.sub(r"(- 总对话次数\s*[:：]\s*)\d+",
                             rf"\g<1>{new_count}", content)
        else:
            content = self._append_to_section(content, "交互统计",
                                              f"- 总对话次数: {new_count}")

        # 更新最近活跃
        today = date.today().isoformat()
        if re.search(r"- 最近活跃\s*[:：]", content):
            content = re.sub(r"(- 最近活跃\s*[:：]\s*).+",
                             rf"\g<1>{today}", content)
        else:
            content = self._append_to_section(content, "交互统计",
                                              f"- 最近活跃: {today}")

        self._write_file(content)

    def get_interaction_count(self) -> int:
        """获取当前对话次数。"""
        content = self.load()
        match = re.search(r"- 总对话次数\s*[:：]\s*(\d+)", content)
        return int(match.group(1)) if match else 0

    def get_traits(self) -> list[str]:
        """获取所有已发现的特质名称列表。"""
        content = self.load()
        return re.findall(r"### (.+?)\s*\(", content)

    # ========== 内部方法 ==========

    def _write_file(self, content: str) -> None:
        """写入文件，确保 flush 到磁盘。"""
        with open(self.profile_path, "w", encoding="utf-8") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())

    def _append_to_section(self, content: str, section_name: str,
                           new_text: str) -> str:
        """
        在指定 section（## 标题）的末尾追加内容。
        追加位置：在下一个 ## 标题之前，或文件末尾。
        """
        # 找到 section 标题的位置
        header_pattern = rf"^## {re.escape(section_name)}"
        header_match = re.search(header_pattern, content, re.MULTILINE)
        if not header_match:
            # section 不存在，在文件末尾添加
            content = content.rstrip() + f"\n\n## {section_name}\n{new_text}\n"
            return content

        # 找到下一个 ## 标题的位置（作为插入点之前的边界）
        start_pos = header_match.end()
        next_header = re.search(r"^## ", content[start_pos:], re.MULTILINE)

        if next_header:
            insert_pos = start_pos + next_header.start()
            # 在下一个 section 之前插入，确保有空行分隔
            content = (content[:insert_pos].rstrip() + "\n"
                       + new_text + "\n\n"
                       + content[insert_pos:])
        else:
            # 没有下一个 section，追加到文件末尾
            content = content.rstrip() + "\n" + new_text + "\n"

        return content

    def _replace_section_content(self, content: str, section_name: str,
                                 new_content: str) -> str:
        """
        替换指定 section 的内容（保留 ## 标题行）。
        """
        header_pattern = rf"^(## {re.escape(section_name)})\s*\n"
        header_match = re.search(header_pattern, content, re.MULTILINE)
        if not header_match:
            # section 不存在，在末尾新建
            content = content.rstrip() + f"\n\n## {section_name}\n{new_content}\n"
            return content

        header_end = header_match.end()
        # 找到下一个 ## 标题
        next_header = re.search(r"^## ", content[header_end:], re.MULTILINE)

        if next_header:
            section_end = header_end + next_header.start()
            content = (content[:header_end]
                       + new_content + "\n\n"
                       + content[section_end:])
        else:
            content = content[:header_end] + new_content + "\n"

        return content

    def _format_trait_block(self, trait: UserTrait) -> str:
        """格式化一个特质为 MD 块。"""
        discovery = trait.discovery_date or date.today().isoformat()
        lines = [f"### {trait.trait} (置信度: {trait.confidence:.1f}, 发现于: {discovery})"]
        for i, evidence in enumerate(trait.evidence, 1):
            lines.append(f"- 证据{i}: {evidence}")
        if not trait.evidence:
            lines.append("- 证据1: [待积累]")
        lines.append(f"- 已表达欣赏: {trait.mentioned_count}次")
        return "\n".join(lines)

    def _update_existing_trait(self, content: str, trait: UserTrait) -> str:
        """更新已存在的特质（更新置信度、添加新证据）。"""
        # 找到特质标题行并更新置信度
        discovery = trait.discovery_date or date.today().isoformat()
        old_header = re.search(
            rf"### {re.escape(trait.trait)}\s*\(置信度:\s*[\d.]+.*?\)",
            content
        )
        if old_header:
            new_header = f"### {trait.trait} (置信度: {trait.confidence:.1f}, 发现于: {discovery})"
            content = content[:old_header.start()] + new_header + content[old_header.end():]

        # 添加新证据（找到最后一个 "- 证据N:" 行，在其后追加）
        for evidence in trait.evidence:
            if evidence in content:
                continue  # 已有此证据，跳过
            # 找到该特质下最后一个证据行的位置
            # 简单策略：找"- 已表达欣赏"行，在它之前插入
            pattern = rf"(### {re.escape(trait.trait)}.*?)(- 已表达欣赏)"
            match = re.search(pattern, content, re.DOTALL)
            if match:
                # 计算已有证据数量
                existing = re.findall(r"- 证据\d+:", match.group(1))
                next_num = len(existing) + 1
                insert_line = f"- 证据{next_num}: {evidence}\n"
                insert_pos = match.start(2)
                content = content[:insert_pos] + insert_line + content[insert_pos:]

        # 更新已表达欣赏次数
        content = re.sub(
            rf"(### {re.escape(trait.trait)}.*?- 已表达欣赏\s*[:：]\s*)\d+",
            rf"\g<1>{trait.mentioned_count}",
            content,
            flags=re.DOTALL
        )

        return content
