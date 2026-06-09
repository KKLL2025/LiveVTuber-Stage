# Live2D Model Adapter Guide

[中文](MODEL_ADAPTER.md)

The project can load a local Live2D model, but its actions, expressions, stage placement, and subtitle visuals were originally tuned around the author's local model. Replacing the model is possible, but it is usually not a simple copy-and-run operation.

## What You Need

Place a Live2D model that you have the right to use under:

```text
livevtuber/frontend/live2d-models/your-model/
```

A typical Cubism 3/4 model folder includes:

- A `.model3.json` entry file
- A `.moc3` model file
- Texture files
- Optional `.physics3.json`
- Optional expression files
- Optional motion files

## Model Path

The frontend first checks the local config:

```text
livevtuber/frontend/model.local.json
```

Create it from the example file:

```bash
cd livevtuber/frontend
copy model.local.example.json model.local.json
```

Then update `modelPath`, for example:

```json
{
  "modelPath": "./live2d-models/your-model/your-model.model3.json"
}
```

If `model.local.json` does not exist, the frontend falls back to the placeholder path `./live2d-models/local-model/model.model3.json`.

## Stage Position And Scale

The stage model placement is configured in:

```text
livevtuber/frontend/js/stage.js
```

Main values to adjust:

- `x`: horizontal position
- `y`: vertical position
- `scale`: avatar size

Different models have different canvas bounds, visual centers, and body proportions, so the same values may look wrong on another model. Before recording, open `stage.html` and tune the placement visually.

## Expression And Motion Mapping

Expression names, motion names, and parameter names are model-specific. Check these files first:

```text
livevtuber/config/model_profile.yaml
livevtuber/config/emotion_expressions.yaml
livevtuber/action/expression_trigger.py
livevtuber/frontend/js/action_library.js
livevtuber/frontend/js/live2d_manager.js
```

If the new model does not have matching expression or motion names, avoid renaming model files blindly. A safer approach is to update the mapping files so the system's emotion and action tags point to resources that actually exist in the new model.

## Suggested Adaptation Workflow

1. Put the model folder under `livevtuber/frontend/live2d-models/`.
2. Open the `.model3.json` file and confirm expression and motion names.
3. Configure `model.local.json`.
4. Start only the frontend and open `studio.html` to confirm the model loads.
5. Test expressions one by one and update `emotion_expressions.yaml`.
6. Test motions one by one and update the action mapping.
7. Open `stage.html` and adjust `live2dLayout`.
8. Run `npm run build` to verify the frontend build.

## Expression Registration Helper

If the model folder contains `.exp3.json` files but the `.model3.json` file does not register them, run:

```bash
cd livevtuber
python patch_model3.py --model-dir frontend/live2d-models/your-model --model-file your-model.model3.json
```

The script creates a `.bak` backup before writing changes.

## Current Limitation

This repository is closer to a polished personal project than a universal Live2D model abstraction layer. It demonstrates the full path from live events to LLM, TTS, memory, and stage presentation, but replacing the model still requires manual adaptation.

That tradeoff is intentional: it keeps the project structure direct and avoids turning model differences into an overly complex configuration system too early.
