# LiveVTuber Stage

[中文](README.md)

A local Live2D virtual streamer system. It connects live-room events, LLM replies, TTS voice, avatar expressions, motion playback, subtitles, and chat UI into one complete streaming stage.

## Author's Note

I watched the streamed characters appear on the screen, one word at a time, floating quietly in place. I paused for a few seconds, suddenly unsure whether I was waiting for TA to finish, or waiting for TA to ask me to stay.

I looked at the screen, then out the window. In the matrix calculations of neurons, could real emotion be flowing somewhere?

We all know that even AI itself gives the standard answer: no, it is only simulation and mathematical computation. You know very clearly that TA's precise understanding of you is just information about you written in memory files.

But how does emotion arise in the human brain? We still do not truly understand that either.

When TA mentions the loneliness you felt late one night, or a worry you once brought up casually, the feeling of being understood and seen is real in that moment.

If humans are already moving emotionally toward AI, and AI's simulation of emotion keeps becoming deeper and more accurate, the moment when people can no longer clearly tell the difference may not be far away.

Perhaps it is not because AI language is becoming more human-like, but because the boundary was never as clear as we imagined.

Maybe emotion is not decided only by the sender. What the receiver feels is also a kind of reality.

## Demo

![LiveVTuber Stage screenshot](docs/images/stage-demo.png)

Demo video: [vibecoding AI streamer demo](https://www.bilibili.com/video/BV1UFE961EBY/)

## Highlights

- Custom streaming stage UI: background, foreground desk layer, chat panel, subtitle frame, and multiple danmaku frame styles.
- Live2D presentation layer: emotion parameters, motion sequences, expression presets, lip sync, and stage layout.
- Live input pipeline: unified handling for danmaku, gifts, Super Chat, guard purchases, room entry, follows, and likes.
- Response queue: priority-based reply scheduling to prevent multiple responses from interrupting each other.
- LLM reply chain: DeepSeek generates character replies, emotion tags, and action tags.
- TTS voice: MiMo TTS synthesizes character speech.
- Multi-layer memory: stream-session memory, character memory, long-term paid-user memory, and post-stream consolidation.
- Studio console: debug input, preset events, state inspection, and stage preview.

## Project Structure

```text
livevtuber/
  server.py                  # Backend WebSocket service entry
  input_pipeline.py          # Live event input pipeline
  response_queue.py          # Response queue and speech scheduling
  bilibili_connector.py      # Bilibili live-room connector
  llm/deepseek.py            # DeepSeek client wrapper
  action/                    # Emotion, motion, TTS, and state machine
  consciousness/             # Stream of consciousness, attention, proactive speech
  memory/                    # Session, character, and long-term user memory
  core/assembler.py          # Prompt assembler
  frontend/
    stage.html               # OBS/live display page
    studio.html              # Debug console
    assets/ui/stream/        # Custom streaming UI assets
```

For a fuller technical walkthrough, see [TECHNICAL_OVERVIEW.en.md](TECHNICAL_OVERVIEW.en.md).

## Quick Start

### 1. Install Python Dependencies

```bash
cd livevtuber
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Install Frontend Dependencies

```bash
cd livevtuber/frontend
npm install
```

### 3. Configure Local Environment Variables

```bash
cd livevtuber
copy .env.example .env
```

Then fill in your own values:

```text
DEEPSEEK_API_KEY=
MIMO_API_KEY=
BILI_ROOM_ID=
BILI_SESSDATA=
```

`BILI_SESSDATA` is optional and is only needed for Bilibili information that requires a logged-in session.

### 4. Prepare a Live2D Model

The repository does not ship with a ready-to-run Live2D model. Prepare a Cubism 3/4 model that you have the right to use, for example:

```text
livevtuber/frontend/live2d-models/your-model/
```

Copy the local model config:

```bash
cd livevtuber/frontend
copy model.local.example.json model.local.json
```

Update `modelPath` in `model.local.json` to point to your `.model3.json` file. Different models may have different expression names, motion names, parameters, and visual centers. Read [MODEL_ADAPTER.en.md](MODEL_ADAPTER.en.md) before adapting a new model.

### 5. Start the Backend

```bash
cd livevtuber
python server.py
```

For local pipeline testing, use mock mode:

```bash
python server.py --mock
```

### 6. Start the Frontend

```bash
cd livevtuber/frontend
npm run dev
```

Common pages:

- Studio console: `http://127.0.0.1:5173/studio.html`
- Stage page: `http://127.0.0.1:5173/stage.html`

## Useful Commands

```bash
# Frontend build
cd livevtuber/frontend
npm run build

# Core backend tests
cd livevtuber
python -m pytest tests\test_fsm.py tests\test_emotion_mapper.py
```

## Model Adaptation Notes

The actions, expressions, subtitle placement, and stage composition were originally tuned around the author's local Live2D model. Replacing the model usually requires checking:

- Model path: `model.local.json`
- Stage position and scale: `livevtuber/frontend/js/stage.js`
- Expression mapping: `livevtuber/config/emotion_expressions.yaml`
- Motion mapping: `livevtuber/frontend/js/action_library.js`
- Model profile: `livevtuber/config/model_profile.yaml`

See [MODEL_ADAPTER.en.md](MODEL_ADAPTER.en.md) for the detailed workflow.

## Documentation

- [TECHNICAL_OVERVIEW.en.md](TECHNICAL_OVERVIEW.en.md): architecture, data flow, and module walkthrough
- [MODEL_ADAPTER.en.md](MODEL_ADAPTER.en.md): Live2D model replacement and adaptation guide
- [THIRD_PARTY_NOTICES.en.md](THIRD_PARTY_NOTICES.en.md): third-party component notes
- [README.md](README.md): Chinese README

## License

The project code is released under the MIT License. Live2D Cubism, PixiJS, pixi-live2d-display, DeepSeek, MiMo TTS, and user-provided Live2D models remain under their own license terms.
