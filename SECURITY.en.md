# Security

[中文](SECURITY.md)

## Supported scope

The current release supports Python 3.11.x only and pins frontend dependencies through `livevtuber/frontend/package-lock.json`. Security fixes target the currently maintained public release; private models and historical development drafts are outside the public support scope.

## Local-only boundary

- Vite and the backend WebSocket must bind to loopback addresses only.
- Browser WebSocket origins are limited to `http://127.0.0.1:3000` and `http://localhost:3000`.
- The project doesn't provide an unauthenticated LAN or public control interface.
- ChromaDB is used only through in-process `Client`/`PersistentClient` objects. Do not start or expose a Chroma HTTP server.

## Known upstream risk

`chromadb 1.5.9` is currently affected by `CVE-2026-45829 / GHSA-f4j7-r4q5-qw2c`, a pre-authentication code-injection issue in a remote Chroma server API when `trust_remote_code=true`. No fixed upstream version is currently listed.

This project doesn't start the Chroma server or call that remote API, so the current embedded local path doesn't directly expose the vulnerable endpoint. The project will track an upstream fix. Any future remote Chroma integration requires a new threat model and security audit before release.

## Credentials and private data

Never commit a real `.env`, API keys, Bilibili cookies, private room credentials, runtime memories, user data, or model caches. The public repository provides `.env.example` only.

## Live2D boundary

The repository doesn't distribute Live2D Cubism Core or Live2D models. Users must obtain Core from Live2D, and confirm model, streaming, publication, and any applicable Publication License rights themselves.

## Reporting a vulnerability

Prefer the repository's private vulnerability-reporting entry under GitHub Security. If it isn't available, open a minimal Issue without exploit details, credentials, or private data and ask the maintainer to establish a private channel.
