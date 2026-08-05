# Third-Party Notices

[中文](THIRD_PARTY_NOTICES.md)

Original project code is released under the repository's MIT License. Third-party software, online services, and user-provided assets retain their own terms.

## Live2D Cubism Core Is Not Redistributed

The application requires `live2dcubismcore.min.js`, but this public repository doesn't include it. Live2D's official documentation states that Cubism Core is governed by the Live2D Proprietary Software License Agreement and isn't published on GitHub.

Users must obtain Cubism Core from the official **Cubism SDK for Web**, accept the applicable agreements, and follow `livevtuber/frontend/lib/README.md`. Depending on the publisher, use, and whether the software is an Expandable Application, a Publication License Agreement may also be required. This notice describes the project boundary and isn't legal advice.

## Frontend Packages

- `pixi.js` 7.4.2 — MIT License
- `pixi-live2d-display` 0.5.0-beta — MIT License; only its Cubism 4 entry is used
- Vite 8.2.0 — MIT License; development and build tooling only

Exact resolved versions are recorded in `livevtuber/frontend/package-lock.json`. The repository doesn't retain the unused VAD bundle or the legacy Cubism 2 `live2d.min.js` runtime.

## Python Packages

Top-level Python dependencies are listed in `livevtuber/requirements.txt`. The unchanged Python sources of `blivedm` 1.1.5 are vendored under `livevtuber/_vendor/blivedm/` from commit `5e01cdfa759a2fb5fdbe6db671cd8acd4e796d73`. Its upstream MIT License and provenance are preserved in that directory. The project supplies audited aiohttp, Brotli, pure-protobuf, and yarl runtime versions instead of the upstream package's outdated dependency limits.

`chromadb 1.5.9` currently has an unfixed advisory for a remote server endpoint. This project doesn't start the Chroma HTTP server and uses in-process clients only. See [SECURITY.en.md](SECURITY.en.md) for the complete boundary.

## Services and User Assets

DeepSeek, Xiaomi MiMo, Bilibili interfaces, and user-supplied Live2D models aren't licensed by this repository. Users must follow the current terms of each service and asset provider.
