from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import sys
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description="Run one EchoMimicV3 generation job.")
    parser.add_argument("--overlay-dir", required=True)
    parser.add_argument("--image", required=True)
    parser.add_argument("--audio", required=True)
    parser.add_argument("--prompt", default="")
    parser.add_argument("--negative-prompt", default="")
    parser.add_argument("--seed", type=int, default=-1)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    overlay_dir = Path(args.overlay_dir).resolve()
    app_path = overlay_dir / "app.py"
    if not app_path.exists():
        raise FileNotFoundError(f"EchoMimic overlay app.py was not found: {app_path}")

    os.chdir(overlay_dir)
    sys.path.insert(0, str(overlay_dir))

    spec = importlib.util.spec_from_file_location("echomimic_v3_app", app_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load EchoMimic app module from {app_path}")

    old_argv = sys.argv[:]
    sys.argv = [str(app_path)]
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    finally:
        sys.argv = old_argv

    video_path, seed = module.generate(
        str(Path(args.image).resolve()),
        str(Path(args.audio).resolve()),
        args.prompt,
        args.negative_prompt,
        args.seed,
    )

    output_path = Path(args.output).resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(Path(video_path), output_path)
    print(json.dumps({"ok": True, "video_path": str(output_path), "seed": seed}, ensure_ascii=False))


if __name__ == "__main__":
    main()
