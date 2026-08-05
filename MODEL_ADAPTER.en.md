# Live2D Model Adapter Guide

[中文](MODEL_ADAPTER.md)

The project can load a local Live2D model, but its motions, expressions, stage placement, and subtitle visuals were originally tuned around the author's local model. Replacing the model is possible, but it is usually not a drop-in operation.

## Prerequisites

First follow [livevtuber/frontend/lib/README.md](livevtuber/frontend/lib/README.md) and obtain `live2dcubismcore.min.js` from the official Live2D SDK. The public repository doesn't redistribute this proprietary runtime.

Place a Live2D model that you have the right to use under:

```text
livevtuber/frontend/live2d-models/your-model/
```

A typical Cubism 3/4/5 model folder contains a `.model3.json` entry file, a `.moc3` file, textures, and optional physics, expression, and motion files.

## Model Path

Copy the local configuration template and update `modelPath`:

```bash
cd livevtuber/frontend
copy model.local.example.json model.local.json
```

```json
{
  "modelPath": "./live2d-models/your-model/your-model.model3.json"
}
```

Without `model.local.json`, the frontend uses the placeholder path `./live2d-models/local-model/model.model3.json`.

## Stage Placement

Adjust `x`, `y`, and `scale` in `livevtuber/frontend/js/stage.js`. Models have different canvas bounds, visual centers, and body proportions, so verify the result in `stage.html` before streaming or recording.

## Expression and Motion Mapping

Review these files because expression names, motion names, and parameters are model-specific:

```text
livevtuber/config/model_profile.yaml
livevtuber/config/emotion_expressions.yaml
livevtuber/action/expression_trigger.py
livevtuber/frontend/js/action_library.js
livevtuber/frontend/js/live2d_manager.js
```

Prefer updating the mappings over renaming model files blindly.

## Suggested Workflow

1. Obtain Cubism Core from the official Live2D SDK.
2. Put the model under `livevtuber/frontend/live2d-models/`.
3. Inspect its `.model3.json` and confirm expression and motion names.
4. Configure `model.local.json`.
5. Open `studio.html` and confirm the model loads.
6. Test expressions and motions, then update the mappings.
7. Tune the stage layout in `stage.html`.
8. Run `npm run build`.

## Expression Registration Helper

If `.exp3.json` files exist but aren't registered by `.model3.json`, run:

```bash
cd livevtuber
python patch_model3.py --model-dir frontend/live2d-models/your-model --model-file your-model.model3.json
```

The script creates a `.bak` backup before writing changes.

## Current Limitation

This repository is a polished personal project rather than a universal Live2D abstraction layer. It demonstrates the full path from live events to LLM, TTS, memory, and stage presentation, but replacing a model still requires manual adaptation.
