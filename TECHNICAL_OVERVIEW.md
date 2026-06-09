# 技术路径与模块说明

[English](TECHNICAL_OVERVIEW.en.md)

本文说明 LiveVTuber Stage 从直播间事件到虚拟主播表现的完整链路。它不是一个单纯的前端舞台，也不是只包一层 LLM 调用，而是把输入过滤、优先级队列、Prompt 组装、长期记忆、TTS、表情动作和 Live2D 舞台组合在一起。

## 总体数据流

```text
直播间事件 / Studio 预设 / Mock 输入
        ↓
InputPipeline 过滤、去重、分类、结构化
        ↓
ResponseQueue 按优先级调度回应
        ↓
PromptAssembler 组装角色、记忆、上下文和互动信息
        ↓
DeepSeek 生成文本、情绪标签、动作标签
        ↓
TTSClient 合成语音
        ↓
WebSocket 推送文字、音频、表情、动作、弹幕事件
        ↓
Stage 前端播放 Live2D、字幕、口型和弹幕 UI
```

## 后端入口

`server.py` 是主要运行入口。它负责：

- 启动 WebSocket 服务
- 连接 B 站直播间或 mock 输入
- 初始化输入管线、回应队列、记忆系统和意识流模块
- 接收 Studio/Stage 发来的调试命令
- 向前端广播文本、音频、表情、动作和弹幕事件

前端主要通过 `ws://127.0.0.1:8765` 与后端通信。生产意义上的部署不是这个项目的重点，它更适合本地直播、OBS 浏览器源和个人实验。

## 输入管线

`input_pipeline.py` 将直播间原始事件转换成系统内部可处理的 `LiveEvent`。它处理的事件包括：

- 普通弹幕
- 礼物
- Super Chat
- 舰长、提督、总督等上舰事件
- 进场、关注、点赞
- 系统通知和观众数变化

输入管线会进行基础过滤、去重、冷却、质量判断和事件分类。例如普通进场不会立刻打断主播，礼物和上舰会得到更高优先级，低质量或重复内容会被压低权重。

## 回应队列

`response_queue.py` 负责决定“什么时候说”和“先回应谁”。它把不同互动转换成 `ResponseItem`，并按优先级处理：

- 高价值互动：SC、上舰、大额礼物
- 中等互动：普通礼物、粉丝牌、重点弹幕
- 低优先级互动：普通进场、点赞、低信息量弹幕
- 主动表达：意识流、半自言自语、状态反馈

队列会避免 TTS 正在播放时多条回复互相覆盖。前端音频播放结束后会发回 `audio_ended`，后端再释放下一条回复。

## LLM 与 Prompt 组装

`llm/deepseek.py` 封装 DeepSeek API。`core/assembler.py` 负责 Prompt 组装，主要把这些信息组合起来：

- 角色设定和说话风格
- 当前直播阶段和氛围
- 观众输入或礼物上下文
- 用户长期记忆
- 最近对话历史
- 当前情绪和注意力状态
- 需要输出的情绪标签、动作标签和文本格式要求

这样做的目标是让 LLM 不是孤立地回答一句话，而是基于“正在直播”的状态做出更像主播的回应。

## 记忆系统

项目中有多层记忆：

- `memory/stage_memory.py`：记录本场直播的阶段状态、最近发言和互动摘要。
- `memory/character_memory.py`：记录角色自己的偏好、表达习惯和阶段性印象。
- `memory/user_memory.py`：记录重要观众、付费用户或长期互动对象的信息。
- `memory/stream_consolidator.py`：在下播或阶段结束时把短期互动固化为更稳定的摘要。

记忆不是为了简单堆上下文，而是用于让主播“记得谁来过、发生过什么、为什么重要”。

## 意识流与注意力

`consciousness/` 目录实现更主动的状态层：

- `attention.py`：判断当前注意力焦点。
- `perception.py`：维护近期事件和观众输入。
- `inner_world.py`：维护内心状态、当前想法和情绪倾向。
- `stream_engine.py`：在没有强互动时生成主动表达或半自言自语。
- `topic_matcher.py`：辅助判断话题关联和延续性。

这些模块让角色不只是被动回答弹幕，也能在合适的时间延续话题、表达想法或做出轻微情绪反应。

## 情绪、动作与语音

`action/` 目录把后端生成的抽象标签转换成前端能理解的表现：

- `emotion_mapper.py`：把情绪标签映射到 Live2D 参数目标值。
- `expression_trigger.py`：触发模型自带的表情预设。
- `fsm.py`：维护等待、说话、空闲等状态。
- `tts_client.py`：调用 MiMo TTS 合成语音。
- `quick_react.py`：处理一些短反应和低延迟反馈。

后端会向前端发送 `emotion_update`、`action_play`、`display_text`、`audio_play` 等消息。前端收到后更新 Live2D 参数、播放动作、显示字幕并同步口型。

## 前端舞台

前端位于 `livevtuber/frontend/`，核心页面包括：

- `studio.html`：调试控制台，可以手动输入、触发预设事件、查看状态。
- `stage.html`：OBS/录屏用直播画面。
- `js/app.js`：前端主逻辑，处理 WebSocket、弹幕、字幕和页面联动。
- `js/live2d_manager.js`：Live2D 模型加载、布局、参数分层合并和渲染。
- `js/action_player.js`：动作关键帧播放。
- `css/stage.css`：直播舞台布局、弹幕条、字幕框和前景层级。

舞台 UI 使用图片素材作为背景、前景和弹幕框，而不是只用 CSS 临时画框。这样画面更接近真实直播间搭建效果。

## 模型加载策略

前端通过 `live2d_manager.js` 加载模型。加载顺序是：

1. 如果代码显式传入 `live2dModelPath`，优先使用它。
2. 尝试读取 `frontend/model.local.json`。
3. 如果没有本地配置，使用占位路径。

实际使用时推荐创建：

```text
livevtuber/frontend/model.local.json
```

并配置：

```json
{
  "modelPath": "./live2d-models/your-model/your-model.model3.json"
}
```

## 构建与测试

前端构建：

```bash
cd livevtuber/frontend
npm run build
```

后端核心测试：

```bash
cd livevtuber
python -m pytest tests\test_fsm.py tests\test_emotion_mapper.py
```

## 适合继续改进的方向

- 把模型适配进一步抽象成 profile 配置。
- 为不同直播主题增加多套舞台 UI。
- 增加更完整的端到端自动化测试。
- 为长期记忆增加更清晰的管理界面。
- 增加可配置的录屏演示脚本。
