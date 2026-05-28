from __future__ import annotations

import sys
import threading
import time
from typing import Callable


class Logger:
    def __init__(self):
        self._gui_callbacks: list[Callable[[str], None]] = []
        self._lock = threading.Lock()

    def add_gui_callback(self, callback: Callable[[str], None]) -> None:
        with self._lock:
            self._gui_callbacks.append(callback)

    def remove_gui_callback(self, callback: Callable[[str], None]) -> None:
        with self._lock:
            self._gui_callbacks.remove(callback)

    def _log(self, level: str, msg: str) -> None:
        timestamp = time.strftime("%H:%M:%S")
        line = f"[{timestamp}] [{level}] {msg}"
        print(line, file=sys.stderr if level == "ERROR" else sys.stdout)
        with self._lock:
            for cb in self._gui_callbacks:
                try:
                    cb(line)
                except Exception:
                    pass

    def info(self, msg: str) -> None:
        self._log("INFO", msg)

    def error(self, msg: str) -> None:
        self._log("ERROR", msg)

    def debug(self, msg: str) -> None:
        self._log("DEBUG", msg)


logger = Logger()
