from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from app.realtime import run_server


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the local realtime AI live MVP server.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    try:
        run_server(PROJECT_ROOT, args.host, args.port)
    except KeyboardInterrupt:
        print("\nRealtime server stopped.")


if __name__ == "__main__":
    main()
