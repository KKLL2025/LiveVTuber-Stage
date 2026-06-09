# Technical Overview

[中文](TECHNICAL_OVERVIEW.md)

This document explains the full path from live-room events to virtual streamer presentation. LiveVTuber Stage is not only a frontend scene, and it is not just a thin wrapper around an LLM API. It combines input filtering, priority scheduling, prompt assembly, long-term memory, TTS, avatar expressions, motion playback, and a Live2D stage.

## Overall Data Flow

```text
Live-room events / Studio presets / Mock input
        ↓
InputPipeline filters, deduplicates, classifies, and structures events
        ↓
ResponseQueue schedules replies by priority
        ↓
PromptAssembler combines character, memory, context, and interaction data
        ↓
DeepSeek generates text, emotion tags, and action tags
        ↓
TTSClient synthesizes speech
        ↓
WebSocket broadcasts text, audio, emotions, actions, and feed events
        ↓
Stage frontend renders Live2D, subtitles, lip sync, and danmaku UI
```

## Backend Entry

`server.py` is the main runtime entry. It:

- Starts the WebSocket service
- Connects to a Bilibili live room or mock input
- Initializes the input pipeline, response queue, memory system, and consciousness modules
- Receives debug commands from Studio/Stage
- Broadcasts text, audio, expression, action, and feed events to the frontend

The frontend communicates with the backend through `ws://127.0.0.1:8765`. Production deployment is not the focus of this project; it is designed for local streaming, OBS browser sources, and personal experimentation.

## Input Pipeline

`input_pipeline.py` turns raw live-room events into internal `LiveEvent` objects. Supported event types include:

- Normal danmaku
- Gifts
- Super Chat
- Guard purchases
- Room entry, follows, and likes
- System notices and viewer-count updates

The pipeline applies basic filtering, deduplication, cooldowns, quality checks, and event classification. For example, ordinary room-entry events should not immediately interrupt the streamer, while gifts and guard purchases receive higher priority. Repetitive or low-information messages are down-weighted.

## Response Queue

`response_queue.py` decides when to speak and which interaction to answer first. It converts interactions into `ResponseItem` objects and schedules them by priority:

- High-value interactions: Super Chat, guard purchases, large gifts
- Medium interactions: regular gifts, fan-badge events, meaningful danmaku
- Low-priority interactions: room entry, likes, low-information messages
- Proactive speech: stream-of-consciousness lines, half self-talk, state feedback

The queue prevents multiple replies from overlapping during TTS playback. After frontend audio playback ends, it sends `audio_ended`, allowing the backend to release the next queued response.

## LLM And Prompt Assembly

`llm/deepseek.py` wraps the DeepSeek API. `core/assembler.py` builds prompts by combining:

- Character profile and speaking style
- Current stream phase and atmosphere
- Viewer input or gift context
- Long-term user memory
- Recent conversation history
- Current emotion and attention state
- Required output format for emotion tags, action tags, and reply text

The goal is to make the LLM respond as a streamer inside an ongoing live context, rather than as an isolated chat assistant.

## Memory System

The project uses several memory layers:

- `memory/stage_memory.py`: stream-session state, recent speech, and interaction summaries.
- `memory/character_memory.py`: character preferences, expression habits, and evolving impressions.
- `memory/user_memory.py`: information about important viewers, paid users, and long-term interaction targets.
- `memory/stream_consolidator.py`: consolidates short-term interactions into stable summaries after a stream or phase ends.

Memory is not used merely to stuff more text into the prompt. It helps the character remember who appeared, what happened, and why it mattered.

## Consciousness And Attention

The `consciousness/` directory provides a more proactive state layer:

- `attention.py`: tracks the current attention target.
- `perception.py`: keeps recent events and viewer input.
- `inner_world.py`: maintains inner state, current thoughts, and emotional tendency.
- `stream_engine.py`: creates proactive speech or half self-talk when strong interaction is absent.
- `topic_matcher.py`: helps judge topic relevance and continuity.

These modules make the character more than a passive reply machine. They allow topic continuation, internal thoughts, and small emotional reactions at suitable moments.

## Emotion, Motion, And Voice

The `action/` directory converts abstract backend tags into frontend presentation:

- `emotion_mapper.py`: maps emotion tags to Live2D parameter targets.
- `expression_trigger.py`: triggers expression presets provided by the model.
- `fsm.py`: manages waiting, speaking, idle, and related states.
- `tts_client.py`: calls MiMo TTS.
- `quick_react.py`: handles short reactions and low-latency feedback.

The backend sends messages such as `emotion_update`, `action_play`, `display_text`, and `audio_play`. The frontend then updates Live2D parameters, plays motions, displays subtitles, and syncs mouth movement.

## Frontend Stage

The frontend lives under `livevtuber/frontend/`. Key files:

- `studio.html`: debug console for manual input, preset events, and state inspection.
- `stage.html`: live display page for OBS or screen recording.
- `js/app.js`: main frontend logic for WebSocket messages, feed items, subtitles, and page coordination.
- `js/live2d_manager.js`: Live2D loading, layout, layered parameter merging, and rendering.
- `js/action_player.js`: motion keyframe playback.
- `css/stage.css`: stage layout, danmaku frames, subtitle frame, and foreground layering.

The stage UI uses image assets for the room, desk foreground, panel, and danmaku frames instead of temporary CSS-only boxes. This makes the scene closer to a real streaming room layout.

## Model Loading Strategy

The frontend loads the model through `live2d_manager.js`. Resolution order:

1. Use an explicit `live2dModelPath` if one is passed by code.
2. Try to read `frontend/model.local.json`.
3. Fall back to a placeholder path.

For real local use, create:

```text
livevtuber/frontend/model.local.json
```

with:

```json
{
  "modelPath": "./live2d-models/your-model/your-model.model3.json"
}
```

## Build And Tests

Frontend build:

```bash
cd livevtuber/frontend
npm run build
```

Core backend tests:

```bash
cd livevtuber
python -m pytest tests\test_fsm.py tests\test_emotion_mapper.py
```

## Possible Future Work

- Move more model-specific behavior into profile configuration.
- Add multiple stage themes for different stream formats.
- Add fuller end-to-end automation tests.
- Build a clearer management UI for long-term memory.
- Add a configurable recording demo script.
