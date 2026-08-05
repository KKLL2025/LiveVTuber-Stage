# Live2D Cubism Core（本地准备）

本目录不随公开仓库分发 Live2D Cubism Core。Live2D 官方说明该 Core 受专有软件许可约束，不在 GitHub 发布。

请自行从 Live2D 官方网站下载 **Cubism SDK for Web**，阅读并接受对应许可后，将 SDK 包中的：

```text
Core/live2dcubismcore.min.js
```

复制到本目录，最终路径应为：

```text
livevtuber/frontend/lib/live2dcubismcore.min.js
```

项目仅使用 Cubism 3/4/5 所需的 Cubism 4 Core 接口，不需要旧版 `live2d.min.js`。本地构建时，Vite 会把你自行准备的 Core 一并复制到 `dist/lib/`；请根据自己的使用和发布方式确认 Live2D 的现行许可要求。
