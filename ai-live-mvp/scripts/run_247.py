from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from app.live247 import build_service_specs
from app.runtime_config import Live247Config, load_env_file
from app.supervisor import ServiceSupervisor


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the unattended 24x7 AI live stack.")
    parser.add_argument("--env", default=str(PROJECT_ROOT / ".env"), help="Path to runtime env file.")
    parser.add_argument("--print-plan", action="store_true", help="Print managed commands without starting them.")
    args = parser.parse_args()

    env_path = Path(args.env)
    load_env_file(env_path)
    config = Live247Config.from_env_file(env_path)
    specs = build_service_specs(config, PROJECT_ROOT)

    print("24x7 AI live stack")
    print(f"Console:       http://{config.live_host}:{config.live_port}/console")
    print(f"OBS program:   http://{config.live_host}:{config.live_port}/obs/program")
    print(f"Avatar source: {config.avatar_source_url or '-'}")
    print(f"RTMP enabled:  {config.rtmp_enabled}")
    print("")
    for spec in specs:
        print(f"[{spec.name}] {' '.join(spec.command)}")

    if args.print_plan:
        return

    supervisor = ServiceSupervisor(
        specs,
        initial_delay=config.restart_delay_seconds,
        max_delay=config.max_restart_delay_seconds,
    )
    supervisor.run_forever()


if __name__ == "__main__":
    main()
