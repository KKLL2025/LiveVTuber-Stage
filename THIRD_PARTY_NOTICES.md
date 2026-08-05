# 第三方组件说明

[English](THIRD_PARTY_NOTICES.en.md)

本项目代码按仓库根目录的 MIT License 发布。第三方软件、在线服务和用户自备素材继续遵守各自的许可与服务条款，仓库许可证不会覆盖它们。

## 不随仓库分发的 Live2D Cubism Core

项目运行需要 `live2dcubismcore.min.js`，但公开仓库不包含该文件。Live2D 官方文档说明 Cubism Core 受 Live2D Proprietary Software License Agreement 约束，不在 GitHub 发布。

使用者应从 Live2D 官方 **Cubism SDK for Web** 自行取得 Core，阅读并接受相关协议，再按 `livevtuber/frontend/lib/README.md` 放到本地。发布或商业使用基于 Cubism SDK 的内容时，还应根据主体规模、用途及是否属于 Expandable Application 确认是否需要 Publication License Agreement。此处仅记录项目边界，不构成法律意见。

## 随依赖管理器安装的前端组件

- `pixi.js` 7.4.2 — MIT License
- `pixi-live2d-display` 0.5.0-beta — MIT License；本项目只使用 Cubism 4 入口
- Vite 8.2.0 — MIT License，仅用于开发和构建

精确版本以 `livevtuber/frontend/package-lock.json` 为准。公开仓库不再保存未使用的 VAD 预编译文件，也不保存旧版 Cubism 2 `live2d.min.js`。

## Python 组件

Python 顶层依赖列在 `livevtuber/requirements.txt`。`blivedm` 1.1.5 的 Python 源码按 MIT License 内置在 `livevtuber/_vendor/blivedm/`，来源固定为：

```text
https://github.com/xfgryujk/blivedm
5e01cdfa759a2fb5fdbe6db671cd8acd4e796d73
```

源码保持上游提交内容不变，原许可证和来源说明保存在同一目录；项目使用 `requirements.txt` 提供已审计的 aiohttp、Brotli、pure-protobuf 和 yarl 运行依赖。其他 Python 包仍按各自许可证发布。

`chromadb 1.5.9` 当前存在一个没有修复版本的远程服务端公告；本项目不启动 Chroma HTTP 服务，只使用进程内客户端。完整边界见 [SECURITY.md](SECURITY.md)。

## 在线服务和用户素材

- DeepSeek API：LLM 回复生成
- Xiaomi MiMo API：语音合成
- Bilibili 直播间接口：直播事件输入
- 用户自备 Live2D 模型：必须由使用者确认拥有相应使用、直播和发布权利

API、平台账号和模型素材均不随本仓库授权；使用者应遵守各服务和素材提供方的现行条款。
