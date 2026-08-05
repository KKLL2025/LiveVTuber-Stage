# Technical Overview

[中文](TECHNICAL_OVERVIEW.md)

LiveVTuber Stage separates live input, response decisions, speech scheduling, reply generation, and avatar presentation into distinct modules.

## Runtime Stack

- Frontend: Vite, HTML/CSS/JavaScript, PixiJS, and pixi-live2d-display
- Live2D: user-obtained Cubism Core plus a locally supplied `.model3.json`
- Backend: Python, asyncio, and WebSocket
- LLM: DeepSeek through an OpenAI-compatible API
- TTS: Xiaomi MiMo TTS
- Live input: Bilibili live-room events
- Local state: JSON-backed session, character, and user memory

## Data Flow

```text
Bilibili / Studio presets / mock input
  -> InputPipeline filtering and classification
  -> ResponseQueue priority scheduling
  -> PromptAssembler plus memory and context
  -> DeepSeek reply, emotion, and action tags
  -> MiMo TTS
  -> WebSocket messages
  -> Stage rendering, subtitles, motions, and lip sync
```

`server.py` assembles the connector, input pipeline, response queue, memory system, consciousness engine, and TTS client. `response_queue.py` ensures that the character speaks one item at a time and only calls the LLM when an item reaches the front of the queue.

## Memory and Proactive Behavior

The active live path uses `memory/stage_memory.py`, `memory/character_memory.py`, `memory/user_memory.py`, and `memory/stream_consolidator.py`. The `consciousness/` modules maintain attention, perception, internal state, topic continuity, and bounded proactive speech.

## Frontend

- `stage.html`: OBS/live presentation and the sole formal audio output
- `studio.html`: silent control and debugging console
- `js/app.js`: WebSocket coordination, feed items, subtitles, and commands
- `js/live2d_manager.js`: model loading, layout, parameters, expressions, and motions
- `js/lipsync.js`: audio playback and mouth movement

The Stage client acknowledges `audio_started` and `audio_ended` with the current queue item ID. The backend ignores acknowledgements from other clients or stale items and uses an audio-duration-based safety timeout.

## Local Security Boundary

- WebSocket defaults to `127.0.0.1:8765` and accepts browser origins only from port 3000 on localhost.
- Incoming WebSocket messages are limited to 64 KiB with bounded receive buffering.
- Frontend entry pages define a Content Security Policy.
- Dynamic live text is inserted with `textContent` or explicit DOM nodes rather than HTML interpolation.
- User and episode IDs are validated before becoming filesystem path components.

## Cubism Core and Model Loading

The public repository contains neither the author's model nor Live2D Cubism Core. Users obtain `live2dcubismcore.min.js` from the official Cubism SDK for Web and place it under `frontend/lib/`; they place a licensed model under `frontend/live2d-models/` and configure the ignored `model.local.json` file.

## Build and Tests

```bash
cd livevtuber/frontend
npm run build
```

```bash
cd livevtuber
python -m pytest
```

The public release excludes secrets, model assets, Cubism Core, runtime data, caches, dependencies, build output, and private development history.
