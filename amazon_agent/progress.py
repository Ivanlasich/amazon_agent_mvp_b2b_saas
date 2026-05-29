from __future__ import annotations

import sys
import time
from typing import Optional, TextIO


class ProgressLogger:
    def __init__(
        self,
        total_stages: int,
        enabled: bool = True,
        stream: Optional[TextIO] = None,
        width: int = 24,
    ) -> None:
        self.total_stages = max(total_stages, 1)
        self.enabled = enabled
        self.stream = stream or sys.stderr
        self.width = width
        self.current_stage = 0
        self.started_at = time.time()

    def stage(self, name: str, detail: str = "") -> None:
        if not self.enabled:
            return
        self.current_stage = min(self.current_stage + 1, self.total_stages)
        self._write(f"{self._prefix()} {name}{self._detail(detail)}")

    def info(self, message: str) -> None:
        if not self.enabled:
            return
        self._write(f"      {message}")

    def done(self, message: str = "Done") -> None:
        if not self.enabled:
            return
        elapsed = time.time() - self.started_at
        self._write(f"      {message} in {elapsed:.1f}s")

    def _prefix(self) -> str:
        ratio = self.current_stage / self.total_stages
        filled = int(round(self.width * ratio))
        bar = "#" * filled + "-" * (self.width - filled)
        percent = int(round(ratio * 100))
        return f"[{self.current_stage:02d}/{self.total_stages:02d}] [{bar}] {percent:3d}%"

    @staticmethod
    def _detail(detail: str) -> str:
        return f" - {detail}" if detail else ""

    def _write(self, message: str) -> None:
        print(message, file=self.stream, flush=True)
