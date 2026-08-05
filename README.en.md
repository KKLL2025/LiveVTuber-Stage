# LiveVTuber Stage

[中文](README.md)

A locally run Live2D virtual-streamer system that connects live-room events, DeepSeek replies, Xiaomi MiMo speech synthesis, avatar expressions and motions, subtitles, and a custom streaming UI.

The application interface is Chinese-only. English files are reading translations and don't imply an English UI.

## Demo

![LiveVTuber Stage screenshot](docs/images/stage-demo.png)

Demo video: [vibecoding AI streamer demo](https://www.bilibili.com/video/BV1UFE961EBY/)

## Highlights

- Custom stage, chat panel, subtitle frame, and multiple event styles
- Live2D expression parameters, motion sequences, presets, and lip sync
- Unified Bilibili event pipeline for danmaku, gifts, Super Chat, guards, entries, follows, and likes
- Priority response queue that prevents overlapping speech
- DeepSeek-based character replies and Xiaomi MiMo TTS
- Session, character, and long-term paid-user memory
- Separate Stage and Studio pages: Stage is the sole audio output; Studio stays silent

## Verified Runtime

- Python 3.11.x (`>=3.11,<3.12`)
- Node.js 24.x LTS

## Quick Start

### 1. Install Python dependencies

```bash
cd livevtuber
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Install frontend dependencies

```bash
cd livevtuber/frontend
npm install
```

### 3. Configure local environment variables

```bash
cd livevtuber
copy .env.example .env
```

Fill in your own `DEEPSEEK_API_KEY`, `MIMO_API_KEY`, and optional Bilibili room/session values. Never commit the real `.env` file.

### 4. Prepare Cubism Core and a model

The repository doesn't redistribute Live2D Cubism Core. Download **Cubism SDK for Web** from Live2D's official website, accept the applicable terms, and copy:

```text
Core/live2dcubismcore.min.js
```

to:

```text
livevtuber/frontend/lib/live2dcubismcore.min.js
```

Then put a Cubism 3/4/5 model you have the right to use under `livevtuber/frontend/live2d-models/`, copy `model.local.example.json` to `model.local.json`, and update `modelPath`. See [MODEL_ADAPTER.en.md](MODEL_ADAPTER.en.md).

### 5. Start the project

```bash
cd livevtuber/frontend
npm run dev
```

```bash
cd livevtuber
python -X utf8 server.py
```

Windows users may also run `HTML.bat` from the repository root.

Pages:

- Stage: `http://127.0.0.1:3000/stage.html`
- Studio: `http://127.0.0.1:3000/studio.html`
- Navigation: `http://127.0.0.1:3000/`

Vite uses strict port 3000 so its URL remains consistent with the local WebSocket origin allowlist.

## Audio Output

Stage is the only formal audio owner. Studio receives the picture, subtitles, and status but doesn't play TTS. Configure the physical output device, monitoring, and stream mix in OBS or the operating system.

## Documentation

- [TECHNICAL_OVERVIEW.en.md](TECHNICAL_OVERVIEW.en.md): architecture and data flow
- [MODEL_ADAPTER.en.md](MODEL_ADAPTER.en.md): model replacement and adaptation
- [THIRD_PARTY_NOTICES.en.md](THIRD_PARTY_NOTICES.en.md): third-party boundaries
- [SECURITY.en.md](SECURITY.en.md): local security boundaries, known upstream risk, and vulnerability reporting
- [README.md](README.md): Chinese README

## Open-Source Boundary

The public repository excludes credentials, Bilibili cookies, licensed Live2D models, Cubism Core, runtime memory and user data, downloaded model caches, personal development notes, logs, dependencies, and build output.

`live2d` is the single development source. Major versions continue in the same public repository and are distinguished with Git tags and GitHub Releases.

## License

Original project code is released under the MIT License. Third-party software, online services, Cubism components, and user-provided model assets retain their own terms.
