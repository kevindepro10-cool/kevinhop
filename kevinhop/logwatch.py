"""Tail the newest OpenCode log and fire on limit signatures."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Callable, Iterable

from . import config


def newest_log(dirs: Iterable[str]) -> Path | None:
    best: Path | None = None
    best_mtime = 0.0
    for entry in dirs:
        root = Path(config.expand(entry))
        if not root.exists():
            continue
        for candidate in root.rglob("*.log"):
            try:
                mtime = candidate.stat().st_mtime
            except OSError:
                continue
            if mtime > best_mtime:
                best, best_mtime = candidate, mtime
    return best


class Tailer:
    def __init__(
        self,
        on_match: Callable[[str], None],
        on_line: Callable[[str], None],
        patterns: Iterable[str],
        dirs: Iterable[str],
        poll: float = 0.5,
    ):
        self.on_match = on_match
        self.on_line = on_line
        self.patterns = [p.lower() for p in patterns if p]
        self.dirs = list(dirs)
        self.poll = max(0.1, float(poll))
        self.path: Path | None = None
        self._fh = None
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def current(self) -> Path | None:
        return self.path

    def _open(self) -> None:
        found = newest_log(self.dirs)
        self.path = found
        if self._fh:
            try:
                self._fh.close()
            except OSError:
                pass
            self._fh = None
        if not found:
            return
        try:
            self._fh = open(found, "rb")
            self._fh.seek(0, 2)
        except OSError:
            self._fh = None
            self.path = None

    def run(self) -> None:
        while not self._stop.is_set():
            if self._fh is None:
                self._open()
            if self._fh is None:
                time.sleep(max(2.0, self.poll * 4))
                continue
            try:
                size = self.path.stat().st_size if self.path else 0
                pos = self._fh.tell()
                if size < pos:
                    self._fh.seek(0)
                chunk = self._fh.read()
            except (OSError, ValueError):
                self._open()
                time.sleep(self.poll)
                continue
            if chunk:
                text = chunk.decode("utf-8", "replace")
                for line in text.splitlines():
                    if not line.strip():
                        continue
                    self.on_line(line)
                    low = line.lower()
                    if any(p in low for p in self.patterns):
                        self.on_match(line)
            time.sleep(self.poll)
        if self._fh:
            try:
                self._fh.close()
            except OSError:
                pass
            self._fh = None
