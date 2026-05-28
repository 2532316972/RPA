from __future__ import annotations

import ctypes
from ctypes import wintypes

from PySide6.QtCore import QAbstractNativeEventFilter
from PySide6.QtWidgets import QApplication

from logger import logger

WM_HOTKEY = 0x0312
MOD_NOREPEAT = 0x4000

VK_F8 = 0x77


class _HotkeyFilter(QAbstractNativeEventFilter):
    def __init__(self, callback):
        super().__init__()
        self.callback = callback

    def nativeEventFilter(self, event_type, message):
        if event_type == b"windows_generic_MSG":
            msg = ctypes.wintypes.MSG.from_address(message)
            if msg.message == WM_HOTKEY:
                self.callback()
                return True, 0
        return False, 0


class WindowsHotkey:
    def __init__(self):
        self._registered = False
        self._id: int | None = None
        self._filter: _HotkeyFilter | None = None

    def register_f8(self, callback) -> bool:
        try:
            user32 = ctypes.windll.user32
            self._id = 1
            if not user32.RegisterHotKey(None, self._id, MOD_NOREPEAT, VK_F8):
                raise ctypes.WinError()

            self._filter = _HotkeyFilter(callback)
            app = QApplication.instance()
            if app is None:
                raise RuntimeError("QApplication 未初始化")
            app.installNativeEventFilter(self._filter)
            self._registered = True
            logger.info("F8全局热键已注册 (Win32 API)")
            return True
        except Exception as e:
            logger.info(f"F8热键注册失败: {e}")
            return False

    def unregister(self) -> None:
        if self._registered and self._id is not None:
            try:
                user32 = ctypes.windll.user32
                user32.UnregisterHotKey(None, self._id)
                app = QApplication.instance()
                if app and self._filter:
                    app.removeNativeEventFilter(self._filter)
            except Exception:
                pass
            self._registered = False
            self._filter = None
            self._id = None
