# Live2D 模型适配指南

[English](MODEL_ADAPTER.en.md)

项目可以加载本地 Live2D 模型，但动作、表情、舞台位置和字幕视觉最初是围绕作者本地模型调试出来的。更换模型是可行的，但通常不是复制文件后就能完全正常。

## 需要准备什么

先按照 [livevtuber/frontend/lib/README.md](livevtuber/frontend/lib/README.md) 从 Live2D 官方 SDK 准备 `live2dcubismcore.min.js`。公开仓库不直接分发该专有运行库。

请把自己有权使用的 Live2D 模型放在：

```text
livevtuber/frontend/live2d-models/your-model/
```

一个常见的 Cubism 3/4/5 模型目录通常包含：

- `.model3.json` 入口文件
- `.moc3` 模型文件
- 贴图文件
- 可选的 `.physics3.json`
- 可选的 expressions 表情文件夹
- 可选的 motions 动作文件夹

## 模型路径

前端会优先读取本地配置：

```text
livevtuber/frontend/model.local.json
```

第一次使用时复制示例文件：

```bash
cd livevtuber/frontend
copy model.local.example.json model.local.json
```

然后把 `modelPath` 改成自己的模型入口，例如：

```json
{
  "modelPath": "./live2d-models/your-model/your-model.model3.json"
}
```

如果没有 `model.local.json`，前端会使用占位路径 `./live2d-models/local-model/model.model3.json`。

## 舞台位置和比例

舞台页的模型位置在 `livevtuber/frontend/js/stage.js`，重点调整：

- `x`：水平位置
- `y`：垂直位置
- `scale`：模型缩放

不同模型的画布边界、视觉重心和身体长度都不一样，所以同一组参数在另一个模型上可能会偏移。录屏前建议打开 `stage.html` 逐步微调。

## 表情和动作映射

表情名、动作名和参数名都是模型相关的。优先检查：

```text
livevtuber/config/model_profile.yaml
livevtuber/config/emotion_expressions.yaml
livevtuber/action/expression_trigger.py
livevtuber/frontend/js/action_library.js
livevtuber/frontend/js/live2d_manager.js
```

如果新模型没有同名表情或动作，不建议随意改模型文件名。更稳妥的做法是更新映射配置，让系统发出的情绪和动作标签对应到新模型真实存在的资源。

## 建议适配流程

1. 从 Live2D 官方 SDK 准备 Cubism Core。
2. 把模型目录放进 `livevtuber/frontend/live2d-models/`。
3. 打开 `.model3.json`，确认表情和动作文件名。
4. 配置 `model.local.json`。
5. 启动前端，打开 `studio.html` 确认模型能加载。
6. 逐个测试表情和动作，更新映射配置。
7. 打开 `stage.html` 调整 `live2dLayout`。
8. 运行 `npm run build` 确认前端构建正常。

## 表情注册辅助脚本

如果模型目录里有 `.exp3.json` 表情文件，但 `.model3.json` 没有注册，可以使用：

```bash
cd livevtuber
python patch_model3.py --model-dir frontend/live2d-models/your-model --model-file your-model.model3.json
```

脚本会先生成 `.bak` 备份，再写入修改。

## 当前限制

这个仓库目前更接近一个完成度较高的个人作品，而不是通用 Live2D 模型抽象层。代码展示了从直播事件到 LLM、TTS、记忆系统和舞台表现的完整链路，但换模型仍然需要手动适配。
