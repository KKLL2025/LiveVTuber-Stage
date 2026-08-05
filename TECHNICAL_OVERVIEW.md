# 技术概览

[English](TECHNICAL_OVERVIEW.en.md)

本文档说明 LiveVTuber Stage 的完整技术路径、主要模块职责和运行时数据流。它面向想快速理解项目结构的人，也可以作为简历项目介绍的技术补充。

## 技术栈

- 前端：Vite、原生 HTML/CSS/JavaScript、PixiJS、pixi-live2d-display
- Live2D：用户从 Live2D 官方 SDK 自行准备 Cubism Core，本地加载自备的 `.model3.json`
- 后端：Python、asyncio、WebSocket
- LLM：DeepSeek，使用 OpenAI-compatible API 调用
- TTS：小米 MiMo TTS API
- 直播输入：B 站直播间事件，支持弹幕、礼物、SC、上舰、进场、关注、点赞等事件
- 本地状态：JSON 文件作为运行记忆和用户长期记忆的真相源

## 总体数据流

```mermaid
flowchart LR
    Bili["B 站直播间事件"] --> Connector["BilibiliConnector"]
    Studio["Studio 模拟事件"] --> Pipeline["InputPipeline"]
    Connector --> Pipeline
    Pipeline --> Perception["PerceptionBuffer"]
    Pipeline --> Queue["ResponseQueue"]
    Queue --> Prepare["on_prepare"]
    Prepare --> Memory["StageMemory / CharacterMemory / UserMemory"]
    Memory --> Assembler["PromptAssembler"]
    Assembler --> DeepSeek["DeepSeek LLM"]
    DeepSeek --> Parsed["response_text / emotion_tag / action_tag"]
    Parsed --> Execute["on_execute"]
    Execute --> TTS["MiMo TTS"]
    Execute --> WS["WebSocket Broadcast"]
    TTS --> WS
    WS --> Frontend["Stage / Studio Frontend"]
    Frontend --> Live2D["Live2DManager / ActionPlayer / LipSync"]
```

核心思想是把“直播输入”“是否值得回应”“什么时候说”“说什么”“怎么表现”拆成不同模块。直播间里发生的事件不会直接让角色说话，而是先进入输入管线和回应队列，由队列统一调度，避免多个回复互相打断。

## 后端入口

### `livevtuber/server.py`

后端主入口，负责把所有子系统组装起来：

- 启动 WebSocket 服务，连接前端舞台和控制台
- 加载角色配置、行为参数、情绪映射和动作映射
- 初始化输入管线、回应队列、记忆系统、意识流引擎和 TTS 客户端
- 连接 B 站直播间，或在 mock 模式下接收模拟事件
- 统一执行“说一句话”的流程：情绪参数、动作、预设表情、TTS、字幕、直播流记录

后端对前端广播的主要消息包括：

- `emotion_update`：更新 Live2D 连续表情参数
- `action_play`：播放动作序列
- `expression_trigger`：触发模型自带表情预设
- `audio_play`：播放 MiMo TTS 返回的音频
- `display_text`：显示底部字幕
- `feed_event`：向直播弹幕框追加事件
- `command_result`：Studio 控制台命令返回

## 直播输入管线

### `livevtuber/bilibili_connector.py`

封装 B 站直播间连接，把 B 站 SDK 的回调转成项目内部统一事件。它只负责连接和事件转发，不直接决定角色如何回应。

### `livevtuber/input_pipeline.py`

输入管线负责把原始直播事件变成可调度的回应项。主要模块包括：

- `BilibiliEventAdapter`：把不同 B 站事件转换为统一的 `LiveEvent`
- `ContentFilter`：过滤广告、刷屏、恶意攻击、提示词注入和敏感内容
- `NameSanitizer`：处理过长、乱码或不适合直接念出的用户名
- `EnterDeduplicator`：进场事件去重，避免重复欢迎
- `GiftAggregator`：礼物冷却、连击合并、小礼物合并和权重衰减
- `SystemEventBuffer`：把关注、点赞、分享等低优先级事件短时间聚合
- `FanBadgeTracker`：识别粉丝团首次点亮和等级里程碑
- `InputPipeline`：按事件类型分发到感知层和回应队列

管线会把值得展示的事件同时推给前端弹幕框，因此“显示弹幕”和“决定是否回复”是分开的。

## 回应队列

### `livevtuber/response_queue.py`

`ResponseQueue` 是项目的说话调度中心。它解决的问题是：直播间事件很多，但角色一次只能说一句话。

主要能力：

- 按优先级调度：SC、上舰、大额礼物高于普通弹幕
- 支持合并：进场、关注、点赞等可以聚合成批量回应
- 支持过期：低优先级事件超过时间后自动丢弃
- 支持互斥锁：TTS 播放中暂停出队，避免打断当前语音
- 支持延迟生成：`needs_llm=True` 的条目排到队首时才调用 LLM
- 支持 `on_prepare` 和 `on_execute` 两阶段：先生成文本，再统一执行表现

这种设计让后端可以在直播事件密集时保持稳定，不会因为每条弹幕都立即调用 LLM 而失控。

## LLM 与 Prompt 组装

### `livevtuber/llm/deepseek.py`

LLM 调用使用 DeepSeek。DeepSeek 接口兼容 OpenAI 格式，因此项目通过 `openai` Python SDK 调用。

主要函数：

- `chat()`：同步调用 DeepSeek，输入 system prompt 和 user message
- `chat_async()`：异步包装，用于后端事件循环
- `parse_character_response()`：解析模型输出的 JSON，提取 `response_text`、`emotion_tag`、`action_tag` 和 `memory_hints`

### `livevtuber/core/assembler.py`

`PromptAssembler` 负责把当前直播状态组装成 system prompt。直播版入口是 `assemble_livestream()`。

它会拼接这些信息：

- 角色身份和说话规则
- 当前直播状态，例如话题、活跃用户、最近事件
- 角色最近几场直播的经历或反思
- 角色刚才说过的话，避免重复
- 当前用户当天上下文
- 付费用户长期记忆，包括稳定事实、印象标签和相关过去互动
- 行为指导，例如回复长度、直播语气、是否需要自然提到旧记忆
- 输出格式约束，要求 DeepSeek 返回严格 JSON

输出 JSON 大致形态：

```json
{
  "response_text": "角色实际说的话",
  "emotion_tag": "happy",
  "action_tag": "nod",
  "memory_hints": []
}
```

这一步是项目的核心之一：它让角色不是只根据当前一句弹幕回答，而是结合直播现场、自己刚说过的话、角色经历和用户长期记忆来生成回复。

## 记忆系统

项目里有两套记忆相关代码：

- `livevtuber/core/memory/`：早期个人对话版本的工作记忆、情景记忆、语义记忆
- `livevtuber/memory/`：直播多用户版本的阶段记忆、角色记忆、付费用户长期记忆

当前直播链路主要使用 `livevtuber/memory/`。

### `StageMemory`

文件：`livevtuber/memory/stage_memory.py`

直播阶段记忆，记录本场直播内的状态：

- 当前场次 ID、开始时间、持续时间
- 当前话题和关键事件
- 最近角色发言历史
- 观众当天临时 scratch
- 礼物、进场、弹幕、角色回复等本场互动
- 下播时输出需要固化的付费用户 scratch

它的作用是给 PromptAssembler 提供“现在直播间发生了什么”和“这个用户今天说过什么”。

### `CharacterMemory`

文件：`livevtuber/memory/character_memory.py`

角色自身长期记忆，记录角色视角的长期经验：

- 静态人设
- 经历卡和背景信息
- 最近几场直播的反思
- 梗防火墙和不应误用的上下文

它让角色拥有“自己经历过什么”的连续性，而不只是一次性角色设定。

### `UserMemoryManager`

文件：`livevtuber/memory/user_memory.py`

付费用户长期记忆。普通用户只保留当天 scratch，付费用户才会跨场次固化。

主要内容：

- `profile.json`：稳定事实、标签、熟悉度、状态、印象
- `episodes`：过去互动片段
- 冻结和归档机制：掉舰后不立即删除，超过期限再归档
- Prompt 注入控制：只取有限事实、标签和相关 episodes，避免 prompt 过长

### `StreamConsolidator`

文件：`livevtuber/memory/stream_consolidator.py`

下播后的记忆固化器。它从 `StageMemory.end_session()` 拿到付费用户 scratch，然后调用 LLM 提取：

- 新的用户事实候选
- 值得保留的互动片段
- 角色对该用户的新印象
- 冲突或需要确认的信息

固化结果写入 `UserMemoryManager`，用于下一场直播。

## 意识流与主动表达

### `livevtuber/consciousness/`

意识流系统负责让角色不只是被动回答弹幕，也能在合适时机主动表达。

主要模块：

- `inner_world.py`：维护角色内部状态、情绪、活跃话题线程
- `perception.py`：接收弹幕、礼物、SC、进场等感知事件
- `attention.py`：决定当前注意力焦点，例如跟随观众话题或进入空场补位
- `stream_engine.py`：生成主动表达、半句话、自言自语或话题延展
- `expression_gate.py`：判断意识流输出是否应该变成完整发言、微表情或被阻塞
- `topic_matcher.py`：判断话题相关性，优先使用本地语义模型，缺失时降级到规则模式

主动表达会受到回应队列状态约束。如果队列繁忙或 TTS 正在播放，意识流会让位给观众互动。

## 行为、情绪与动作

### `livevtuber/action/`

这一层负责把 LLM 输出转成角色表现。

- `emotion_mapper.py`：读取 `config/emotion_expressions.yaml`，把 `emotion_tag` 转成 Live2D 参数目标值、过渡时间和 idle 调制
- `expression_trigger.py`：决定是否触发模型自带的 `.exp3.json` 表情预设
- `fsm.py`：行为状态机，管理 IDLE、WAITING、REACTING、SPEAKING、COOLDOWN
- `quick_react.py`：用户刚发消息时先做轻量即时反应，不等 LLM 返回
- `tts_client.py`：调用 MiMo TTS，根据情感标签构造 style 前缀并返回音频

情绪不是直接播放一张表情图，而是连续参数、预设表情、动作、TTS 风格和字幕共同组成。

## 前端舞台

### 页面入口

- `livevtuber/frontend/stage.html`：纯直播舞台，适合 OBS 捕获
- `livevtuber/frontend/studio.html`：控制台和舞台预览，用于调试输入、命令和预设事件
- `livevtuber/frontend/index.html`：入口导航页

### 前端核心模块

- `js/app.js`：前端总协调，连接 WebSocket、渲染弹幕流、字幕和调试命令
- `js/live2d_manager.js`：初始化 Pixi/Live2D，管理模型位置、参数写入、表情、动作和口型同步
- `js/action_player.js`：动作序列播放器
- `js/lipsync.js`：音频播放时驱动口型
- `js/ws_client.js`：WebSocket 客户端
- `css/stage.css`：直播舞台布局、弹幕框、字幕框、前景桌面遮罩
- `assets/ui/stream/`：直播 UI 素材，包括背景、弹幕面板、字幕框、弹幕条和前景桌面

### 音频所有权与队列确认

- Stage 注册为唯一正式音频出口；Studio 默认静音，只接收画面、字幕和状态。
- 后端只向当前 Stage 所有者发送 `audio_play`，不向所有 WebSocket 客户端广播音频。
- Stage 解码后回传 `audio_started + queue_item_id + duration`，播放结束回传 `audio_ended + queue_item_id`。
- 后端只接受当前 Stage 和当前队列项的确认；安全超时使用实际音频时长加容错时间。

### 本地连接安全边界

- WebSocket 默认只监听 `127.0.0.1:8765`，浏览器来源只接受 `http://127.0.0.1:3000` 和 `http://localhost:3000`。
- 单条入站 WebSocket 消息限制为 64 KiB，接收队列保留流量背压。
- 三个前端入口都设置了 Content Security Policy；动态文本使用 `textContent` 或 DOM 节点构造，不把直播内容拼成 HTML。

### 模型加载方式

公开仓库不会内置模型，也不会写死作者的本地模型名。

Cubism Core 同样不进入公开仓库。用户需要从 Live2D 官方 Cubism SDK for Web 获取 `live2dcubismcore.min.js`，并放到 `frontend/lib/`；Vite 构建时只复制用户本地自行准备的文件。

本地使用时，复制：

```bash
cd livevtuber/frontend
copy model.local.example.json model.local.json
```

然后把 `model.local.json` 里的 `modelPath` 改成自己的 `.model3.json` 路径。这个本地配置被 `.gitignore` 忽略，不会进入公开仓库，也不会被 Vite 打包。

## 开源边界

公开仓库包含：

- 项目源码
- 自制直播 UI 素材
- 配置模板
- 模型适配说明
- 技术说明文档

公开仓库不包含：

- 真实 `.env`
- DeepSeek API Key
- MiMo API Key
- B 站 Cookie / SESSDATA
- 付费或第三方授权 Live2D 模型
- Live2D Cubism Core 等专有运行库
- 本地运行记忆和用户数据
- 参考图、开发草稿、AI 对话草稿
- 开发仓库中的私有 Git 历史

`live2d` 作为唯一开发源，经审计后同步到已有正式开源仓库。大版本使用 Git 标签和 GitHub Release 区分，不为每个大版本重新创建仓库。
