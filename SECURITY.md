# 安全说明

[English](SECURITY.en.md)

## 支持范围

当前版本只支持 Python 3.11.x，并按 `livevtuber/frontend/package-lock.json` 固定前端依赖。安全修复只会合入当前维护的公开版本；历史开发草稿和私人模型不属于公开支持范围。

## 本地运行边界

- Vite 和后端 WebSocket 必须只绑定 loopback 地址。
- WebSocket 浏览器来源只允许 `http://127.0.0.1:3000` 和 `http://localhost:3000`。
- 项目不提供未经认证的局域网或公网控制接口。
- ChromaDB 仅作为进程内 `Client`/`PersistentClient` 使用；不要启动或向网络暴露 Chroma HTTP 服务。

## 已知上游风险

`chromadb 1.5.9` 当前存在 `CVE-2026-45829 / GHSA-f4j7-r4q5-qw2c`，漏洞路径涉及远程 Chroma 服务 API 在 `trust_remote_code=true` 时的预认证代码注入。当前上游没有给出修复版本。

本项目不启动 Chroma 服务端，也没有调用该远程 API，因此当前本地嵌入式路径不能直接触发该漏洞。项目仍会跟踪上游修复；如果未来引入远程 Chroma 服务，必须在发布前重新进行威胁建模和安全审计。

## 凭据与私人数据

不要提交真实 `.env`、API Key、Bilibili Cookie、直播间私人凭据、运行记忆、用户数据或模型缓存。公开仓库只提供 `.env.example`。

## Live2D 边界

仓库不分发 Live2D Cubism Core 或 Live2D 模型。使用者必须自行从官方渠道取得 Core，并确认模型、直播、发布和可能适用的 Publication License 权利。

## 报告问题

优先使用 GitHub 仓库 Security 页面提供的私密漏洞报告入口。若入口不可用，可创建不包含利用细节、凭据或私人数据的最小 Issue，请求维护者建立私密沟通渠道。
