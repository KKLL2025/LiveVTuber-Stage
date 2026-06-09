"""
Register Live2D expression files in a model3.json file.

Usage:
  python patch_model3.py --model-dir frontend/live2d-models/your-model --model-file your.model3.json
"""

import argparse
import json
from pathlib import Path
import shutil


def build_parser():
    parser = argparse.ArgumentParser(description="Register .exp3.json files in a Live2D model3.json file.")
    parser.add_argument("--model-dir", required=True, help="Directory containing the Live2D model files.")
    parser.add_argument("--model-file", required=True, help="model3.json filename inside --model-dir.")
    parser.add_argument("--expressions-dir", default="expressions", help="Expression folder relative to --model-dir.")
    return parser


def main():
    args = build_parser().parse_args()
    model_dir = Path(args.model_dir)
    model_file = model_dir / args.model_file
    expressions_dir = model_dir / args.expressions_dir

    if not model_file.exists():
        raise FileNotFoundError(f"Model file not found: {model_file}")
    if not expressions_dir.exists():
        raise FileNotFoundError(f"Expressions directory not found: {expressions_dir}")

    with model_file.open("r", encoding="utf-8") as f:
        model = json.load(f)

    backup = model_file.with_suffix(model_file.suffix + ".bak")
    if not backup.exists():
        shutil.copy2(model_file, backup)
        print(f"[backup] {backup}")

    exp_files = sorted(f for f in expressions_dir.iterdir() if f.name.endswith(".exp3.json"))
    print(f"[scan] found {len(exp_files)} expression files")

    expressions = [
        {
            "Name": exp_file.name.replace(".exp3.json", ""),
            "File": f"{args.expressions_dir}/{exp_file.name}",
        }
        for exp_file in exp_files
    ]

    model.setdefault("FileReferences", {})["Expressions"] = expressions

    with model_file.open("w", encoding="utf-8") as f:
        json.dump(model, f, ensure_ascii=False, indent=2)

    print(f"[done] registered {len(expressions)} expressions in {model_file}")


if __name__ == "__main__":
    main()
