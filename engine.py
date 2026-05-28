from __future__ import annotations

import os
import time

import pyautogui
import pyperclip

from logger import logger
from hotkey import WindowsHotkey
from models import (
    CmdType, CMD_TYPE_LABELS,
    CONFIDENCE_THRESHOLD, MIN_RETRY_SLEEP, MAX_RETRY_SLEEP,
    MOUSE_BUTTON_LEFT, MOUSE_BUTTON_RIGHT,
    PASTE_HOTKEY_KEYS,
    DEFAULT_CLICK_INTERVAL, DEFAULT_CLICK_DURATION,
    DEFAULT_MOVE_DURATION, DEFAULT_WAIT_INTERVAL,
)
from utils import load_image_for_pyautogui

from PIL import Image as PILImage


def _parse_coord(value: str) -> tuple[int, int] | None:
    if ',' not in value:
        return None
    try:
        parts = value.split(',')
        return int(parts[0].strip()), int(parts[1].strip())
    except (ValueError, IndexError):
        return None


def _do_click(x: int, y: int, click_times: int, button: str) -> None:
    pyautogui.click(x, y, clicks=click_times, interval=DEFAULT_CLICK_INTERVAL,
                    duration=DEFAULT_CLICK_DURATION, button=button)


def _image_wait_act(pil_img: PILImage.Image, engine: "RPAEngine | None", timeout: float, act) -> bool:
    start = time.time()
    sleep_time = MIN_RETRY_SLEEP
    while True:
        if engine:
            engine._check_stop()
        if timeout and (time.time() - start > timeout):
            return False
        try:
            location = pyautogui.locateCenterOnScreen(
                pil_img, confidence=CONFIDENCE_THRESHOLD)
        except pyautogui.ImageNotFoundException:
            location = None
        if location is not None:
            act(location.x, location.y)
            return True
        time.sleep(sleep_time)
        sleep_time = min(sleep_time * 2, MAX_RETRY_SLEEP)


def _click_coord(x: int, y: int, click_times: int, button: str,
                 max_tries: int, timeout: float,
                 start_time: float, engine: "RPAEngine | None") -> None:
    infinite = max_tries == -1
    tries = 0
    while True:
        if engine:
            engine._check_stop()
        if timeout and (time.time() - start_time > timeout):
            return
        _do_click(x, y, click_times, button)
        tries += 1
        if not infinite and tries >= max_tries:
            return
        time.sleep(DEFAULT_WAIT_INTERVAL)


def _click_image(pil_img, click_times: int, button: str,
                 retry: int, timeout: float,
                 start_time: float, engine: "RPAEngine | None") -> None:
    infinite = retry == -1
    remaining = None if infinite else (retry if retry > 1 else 1)
    sleep_time = MIN_RETRY_SLEEP

    while True:
        if engine:
            engine._check_stop()
        if timeout and (time.time() - start_time > timeout):
            logger.info(f"操作超时 ({timeout}秒)")
            return
        try:
            location = pyautogui.locateCenterOnScreen(
                pil_img, confidence=CONFIDENCE_THRESHOLD)
        except pyautogui.ImageNotFoundException:
            location = None

        if location is not None:
            _do_click(location.x, location.y, click_times, button)
            sleep_time = MIN_RETRY_SLEEP
            if remaining is not None:
                remaining -= 1
                if remaining <= 0:
                    return
        else:
            time.sleep(sleep_time)
            sleep_time = min(sleep_time * 2, MAX_RETRY_SLEEP)


def mouseClick(
    clickTimes: int,
    lOrR: str,
    img: str,
    reTry: int,
    timeout: float = 60,
    engine: "RPAEngine | None" = None,
) -> None:
    start_time = time.time()
    coord = _parse_coord(img) if isinstance(img, str) else None

    if coord:
        x, y = coord
        _click_coord(x, y, clickTimes, lOrR, reTry, timeout, start_time, engine)
        return

    pil_img = load_image_for_pyautogui(img)
    if pil_img is None:
        logger.info(f"无法加载图片: {img}")
        return

    _click_image(pil_img, clickTimes, lOrR, reTry, timeout, start_time, engine)


def mouseMove(
    img: str,
    reTry: int,
    timeout: float = 60,
    engine: "RPAEngine | None" = None,
) -> None:
    coord = _parse_coord(img) if isinstance(img, str) else None
    if coord:
        x, y = coord
        pyautogui.moveTo(x, y, duration=DEFAULT_MOVE_DURATION)
        return

    pil_img = load_image_for_pyautogui(img)
    if pil_img is None:
        logger.info(f"无法加载图片: {img}")
        return

    _image_wait_act(
        pil_img, engine, timeout,
        lambda x, y: pyautogui.moveTo(x, y, duration=DEFAULT_MOVE_DURATION),
    )


class RPAEngine:
    def __init__(self) -> None:
        self.is_running = False
        self.stop_requested = False
        self._hotkey = WindowsHotkey()

    def _check_stop(self) -> None:
        if self.stop_requested:
            raise InterruptedError("任务已停止")

    def stop(self) -> None:
        self.stop_requested = True
        self.is_running = False

    def register_f8_hotkey(self, stop_callback) -> bool:
        self._hotkey.unregister()

        def on_f8():
            if self.is_running:
                stop_callback()

        return self._hotkey.register_f8(on_f8)

    def unregister_f8_hotkey(self) -> None:
        self._hotkey.unregister()

    def run_tasks(
        self,
        tasks: list[dict],
        loop_forever: bool = False,
        callback_msg=None,
        callback_progress=None,
    ) -> None:
        self.is_running = True
        self.stop_requested = False
        total = len(tasks)
        log = callback_msg or (lambda msg: None)

        try:
            while True:
                for idx, task in enumerate(tasks):
                    self._check_stop()

                    if not task.get("enabled", True):
                        log(f"跳过步骤 {idx + 1}: 已禁用")
                        if callback_progress:
                            callback_progress(idx + 1, total)
                        continue

                    cmd_type = CmdType(task.get("type"))
                    cmd_value = task.get("value", "")
                    cmd_retry = task.get("retry", 1)

                    log(f"执行步骤 {idx + 1}: "
                        f"类型={CMD_TYPE_LABELS.get(cmd_type, cmd_type)}, "
                        f"内容={cmd_value}")
                    if callback_progress:
                        callback_progress(idx + 1, total)

                    self._execute_step(cmd_type, cmd_value, cmd_retry, log)

                if not loop_forever:
                    break
                log("等待 0.1 秒进入下一轮循环...")
                time.sleep(DEFAULT_WAIT_INTERVAL)

        except InterruptedError:
            log("任务已停止")
        except Exception as e:
            log(f"执行出错: {e}")
            logger.error(f"执行出错: {e}")
        finally:
            self.is_running = False
            log("任务结束")

    def _execute_step(
        self, cmd_type: CmdType, cmd_value: str, retry: int, log
    ) -> None:
        if cmd_type == CmdType.CLICK_LEFT:
            mouseClick(1, MOUSE_BUTTON_LEFT, cmd_value, retry, engine=self)
            log(f"单击左键: {cmd_value}")

        elif cmd_type == CmdType.DOUBLE_CLICK_LEFT:
            mouseClick(2, MOUSE_BUTTON_LEFT, cmd_value, retry, engine=self)
            log(f"双击左键: {cmd_value}")

        elif cmd_type == CmdType.CLICK_RIGHT:
            mouseClick(1, MOUSE_BUTTON_RIGHT, cmd_value, retry, engine=self)
            log(f"右键单击: {cmd_value}")

        elif cmd_type == CmdType.INPUT_TEXT:
            old_clipboard = pyperclip.paste()
            try:
                pyperclip.copy(str(cmd_value))
                pyautogui.hotkey(*PASTE_HOTKEY_KEYS)
                time.sleep(0.5)
                log(f"输入文本: {cmd_value}")
            finally:
                pyperclip.copy(old_clipboard)

        elif cmd_type == CmdType.WAIT:
            sleep_time = float(cmd_value)
            elapsed = 0.0
            while elapsed < sleep_time:
                self._check_stop()
                step = min(DEFAULT_WAIT_INTERVAL, sleep_time - elapsed)
                time.sleep(step)
                elapsed += step
            log(f"等待 {sleep_time} 秒")

        elif cmd_type == CmdType.SCROLL:
            pyautogui.scroll(int(cmd_value))
            log(f"滚轮滑动 {cmd_value}")

        elif cmd_type == CmdType.SYSTEM_KEY:
            keys = [k.strip() for k in str(cmd_value).lower().split('+')]
            pyautogui.hotkey(*keys)
            log(f"按键组合: {cmd_value}")

        elif cmd_type == CmdType.MOUSE_HOVER:
            mouseMove(cmd_value, retry, engine=self)
            log(f"鼠标悬停: {cmd_value}")

        elif cmd_type == CmdType.SCREENSHOT:
            path = str(cmd_value)
            if os.path.isdir(path):
                timestamp = time.strftime("%Y%m%d_%H%M%S")
                filename = os.path.join(path, f"screenshot_{timestamp}.png")
            else:
                filename = path
                if not filename.lower().endswith(('.png', '.jpg', '.bmp')):
                    filename += '.png'
            pyautogui.screenshot(filename)
            log(f"截图已保存: {filename}")
