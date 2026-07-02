from __future__ import annotations

import subprocess
import time
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ManagedProcessSpec:
    name: str
    command: list[str]
    cwd: Path
    restart: bool = True


class ProcessBackoff:
    def __init__(self, initial_seconds: int, max_seconds: int) -> None:
        self.initial_seconds = max(1, initial_seconds)
        self.max_seconds = max(self.initial_seconds, max_seconds)
        self._next_delay = self.initial_seconds

    def next_delay(self) -> int:
        current = self._next_delay
        self._next_delay = min(self.max_seconds, self._next_delay * 2)
        return current

    def reset(self) -> None:
        self._next_delay = self.initial_seconds


class ServiceSupervisor:
    def __init__(self, specs: list[ManagedProcessSpec], initial_delay: int, max_delay: int) -> None:
        self.specs = specs
        self.initial_delay = initial_delay
        self.max_delay = max_delay

    def run_forever(self) -> None:
        workers = [
            _ProcessWorker(spec, ProcessBackoff(self.initial_delay, self.max_delay))
            for spec in self.specs
        ]
        try:
            for worker in workers:
                worker.start()
            while True:
                for worker in workers:
                    worker.tick()
                time.sleep(1)
        except KeyboardInterrupt:
            print("\nStopping 24x7 live services...")
        finally:
            for worker in workers:
                worker.stop()


class _ProcessWorker:
    def __init__(self, spec: ManagedProcessSpec, backoff: ProcessBackoff) -> None:
        self.spec = spec
        self.backoff = backoff
        self.process: subprocess.Popen[bytes] | None = None

    def start(self) -> None:
        print(f"[{self.spec.name}] starting: {' '.join(self.spec.command)}")
        self.process = subprocess.Popen(self.spec.command, cwd=self.spec.cwd)

    def tick(self) -> None:
        if self.process is None:
            self.start()
            return
        return_code = self.process.poll()
        if return_code is None:
            self.backoff.reset()
            return
        if not self.spec.restart:
            return
        delay = self.backoff.next_delay()
        print(f"[{self.spec.name}] exited with {return_code}; restarting in {delay}s")
        time.sleep(delay)
        self.start()

    def stop(self) -> None:
        if self.process is None or self.process.poll() is not None:
            return
        print(f"[{self.spec.name}] stopping")
        self.process.terminate()
        try:
            self.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.kill()
