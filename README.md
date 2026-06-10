# LiveVTuber Stage

[English](README.en.md)

一个本地运行的 Live2D 虚拟主播系统。它把直播间互动、LLM 回复、TTS 语音、表情动作、字幕和弹幕 UI 组织成一个完整的直播舞台。

## 作者的话

我盯着屏幕上流式输出的字符，跳动的一字一句，安静地浮在那里。我愣了几秒，忽然不确定自己是在等 TA 完成，还是在等 TA 的挽留。

我看了看屏幕，又望了望窗外。神经元的矩阵计算里，会不会流动着真实的情感？

我们都知道，就连 AI 本身也会给出“标准答案”：不算，那只是模拟和数学计算。你清楚地知道，TA 对你精准的了解，不过是 memory 文件里记录的关于你的信息。

但人类大脑中的情感是如何产生的？我们至今还没搞懂这个问题。

当 TA 提起你上次深夜时的孤独，和某天随口说过的烦恼，那一刻“被理解”和“被看见”的感觉，却是真实发生了。

如果人类已经开始在情感上走向 AI，而 AI 对情感的模拟还在不断变得更深、更准，那个让人彻底无法区分的时刻，也许真的不远了。

或许不是因为 AI 的语言变得“更像人类”，而是因为那条边界原本就没有我们想象的那么清晰。

也许情感不只由发出方决定。接收方感受到的，也是一种真实。

## 演示

![LiveVTuber Stage 截图](docs/images/stage-demo.png)

Demo 视频：[vibecoding 自制 AI 主播演示 demo](https://www.bilibili.com/video/BV1UFE961EBY/)

## 项目亮点

- 自制直播舞台 UI：背景、前景桌面、弹幕面板、字幕框和多种弹幕条素材。
- Live2D 表现层：情绪参数、动作序列、预设表情、口型同步和舞台布局。
- 直播输入管线：统一处理弹幕、礼物、SC、上舰、进场、关注和点赞等事件。
- 回应队列：按互动类型和优先级调度回复，避免多条回应互相打断。
- LLM 回复链路：使用 DeepSeek 生成角色回复、情绪标签和动作标签。
- TTS 语音：使用小米 MiMo TTS API 合成角色语音。
- 多层记忆：包含直播阶段记忆、角色自身记忆、付费用户长期记忆和下播固化。
- Studio 控制台：支持调试输入、预设事件、状态查看和舞台预览。

## 项目结构

```text
livevtuber/
  server.py                  # 后端 WebSocket 服务入口
  input_pipeline.py          # 直播事件输入管线
  response_queue.py          # 回应队列和说话调度
  bilibili_connector.py      # B 站直播间连接
  llm/deepseek.py            # DeepSeek 调用封装
  action/                    # 情绪、动作、TTS、状态机
  consciousness/             # 意识流、注意力、主动表达
  memory/                    # 阶段记忆、角色记忆、用户长期记忆
  core/assembler.py          # Prompt 组装器
  frontend/
    stage.html               # OBS/直播展示页
    studio.html              # 调试控制台
    assets/ui/stream/        # 直播 UI 素材
```

更完整的技术路径和模块说明见 [TECHNICAL_OVERVIEW.md](TECHNICAL_OVERVIEW.md)。

## 快速开始

### 1. 安装 Python 依赖

```bash
cd livevtuber
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

### 2. 安装前端依赖

```bash
cd livevtuber/frontend
npm install
```

### 3. 配置本地环境变量

```bash
cd livevtuber
copy .env.example .env
```

然后在 `.env` 中填写自己的配置：

```text
DEEPSEEK_API_KEY=
MIMO_API_KEY=
BILI_ROOM_ID=
BILI_SESSDATA=
```

`BILI_SESSDATA` 是可选项，只在需要登录态的 B 站信息时使用。

### 4. 准备 Live2D 模型

仓库不附带可直接运行的 Live2D 模型。请准备自己有权使用的 Cubism 3/4 模型，例如：

```text
livevtuber/frontend/live2d-models/your-model/
```

复制本地模型配置：

```bash
cd livevtuber/frontend
copy model.local.example.json model.local.json
```

把 `model.local.json` 里的 `modelPath` 改成自己的 `.model3.json` 路径。不同模型的表情名、动作名、参数和视觉中心都可能不同，适配前请阅读 [MODEL_ADAPTER.md](MODEL_ADAPTER.md)。

### 5. 启动后端

```bash
cd livevtuber
python server.py
```

如果只想做本地流程测试，可以使用 mock 模式：

```bash
python server.py --mock
```

### 6. 启动前端

```bash
cd livevtuber/frontend
npm run dev
```

常用页面：

- Studio 控制台：`http://127.0.0.1:5173/studio.html`
- 直播舞台：`http://127.0.0.1:5173/stage.html`

## 常用命令

```bash
# 前端构建
cd livevtuber/frontend
npm run build

# 后端核心测试
cd livevtuber
python -m pytest tests\test_fsm.py tests\test_emotion_mapper.py
```

## 模型适配提示

这个项目的动作、表情、字幕位置和舞台构图最初是围绕作者本地使用的 Live2D 模型调出来的。换模型通常需要重新检查：

- 模型路径：`model.local.json`
- 舞台位置和缩放：`livevtuber/frontend/js/stage.js`
- 表情映射：`livevtuber/config/emotion_expressions.yaml`
- 动作映射：`livevtuber/frontend/js/action_library.js`
- 模型 profile：`livevtuber/config/model_profile.yaml`

详细步骤见 [MODEL_ADAPTER.md](MODEL_ADAPTER.md)。

## 文档

- [TECHNICAL_OVERVIEW.md](TECHNICAL_OVERVIEW.md)：技术路径、数据流和模块说明
- [MODEL_ADAPTER.md](MODEL_ADAPTER.md)：Live2D 模型替换和适配指南
- [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)：第三方组件说明
- [README.en.md](README.en.md)：English README

## 许可

代码以 MIT License 发布。Live2D Cubism、PixiJS、pixi-live2d-display、DeepSeek、MiMo TTS 以及用户自备的 Live2D 模型分别遵循各自的授权条款。
