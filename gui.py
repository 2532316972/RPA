from __future__ import annotations

import io
import os
import sys
import time
import json
import traceback
from threading import Thread

import keyboard

import pyautogui
from PIL import Image as PILImage
from PIL import ImageGrab
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLabel, QComboBox, QLineEdit, QScrollArea,
    QFileDialog, QTextEdit, QMessageBox, QFrame, QRadioButton, QButtonGroup,
    QCheckBox, QDialog, QInputDialog,
)
from PySide6.QtCore import Qt, QThread, Signal, QMimeData, QTimer, QMetaObject, Q_ARG, QByteArray, QBuffer
from PySide6.QtGui import QIcon, QClipboard, QDrag, QPainter, QColor

from logger import logger
from models import (
    CmdType, CMD_TYPE_LABELS, LABEL_TO_CMD,
    MOUSE_CMD_TYPES, RETRY_CMD_TYPES, IMAGE_EXTENSIONS,
    IMAGE_SAVE_FORMAT,
)
from engine import RPAEngine
from utils import get_app_dir, safe_copy_file, sanitize_filename


##############################
# 辅助校验函数
##############################

def _validate_coord(value: str) -> str | None:
    parts = value.split(',')
    if len(parts) != 2:
        return "坐标格式错误，应为 x,y（如 100,200）"
    try:
        int(parts[0].strip())
        int(parts[1].strip())
    except ValueError:
        return "坐标必须为整数，格式: x,y（如 100,200）"
    return None


def _validate_float(value: str) -> str | None:
    try:
        float(value)
    except ValueError:
        return "请输入有效数字（如 1.5）"
    return None


def _validate_int(value: str) -> str | None:
    try:
        int(value)
    except ValueError:
        return "请输入有效整数"
    return None


##############################
# 工作线程
##############################

class WorkerThread(QThread):
    log_signal = Signal(str)
    finished_signal = Signal()
    error_signal = Signal(str)
    progress_signal = Signal(int, int)

    def __init__(self, engine: RPAEngine, tasks: list[dict], loop_forever: bool):
        super().__init__()
        self.engine = engine
        self.tasks = tasks
        self.loop_forever = loop_forever

    def run(self):
        try:
            self.engine.run_tasks(
                self.tasks, self.loop_forever,
                self.log_callback, self.progress_callback,
            )
        except Exception as e:
            self.error_signal.emit(str(e))
            traceback.print_exc()
        finally:
            self.finished_signal.emit()

    def log_callback(self, msg: str):
        self.log_signal.emit(msg)

    def progress_callback(self, current: int, total: int):
        self.progress_signal.emit(current, total)


##############################
# 单条指令行
##############################

class TaskRow(QFrame):
    def __init__(
        self,
        parent_layout: QVBoxLayout,
        delete_callback,
        reorder_callback=None,
        row_id: str | None = None,
        project_dir: str | None = None,
        row_number: int = 1,
        dirty_callback=None,
    ):
        super().__init__()
        self.setFrameShape(QFrame.StyledPanel)

        self.main_layout = QVBoxLayout(self)
        self.main_layout.setContentsMargins(5, 5, 5, 5)
        self.main_layout.setSpacing(5)

        self.layout = QHBoxLayout()
        self.layout.setSpacing(5)
        self.main_layout.addLayout(self.layout)

        self.setAcceptDrops(True)
        self.drag_start_position = None

        self.row_id = row_id or str(id(self))
        self.current_image_path: str | None = None
        self.project_dir = project_dir
        self.row_number = row_number
        self.reorder_callback = reorder_callback
        self.dirty_callback = dirty_callback or (lambda: None)

        self.number_label = QLabel(f"{row_number}.")
        self.number_label.setFixedWidth(30)
        self.number_label.setStyleSheet("font-weight: bold; color: #666;")
        self.layout.addWidget(self.number_label)

        self.enabled_checkbox = QCheckBox()
        self.enabled_checkbox.setChecked(True)
        self.enabled_checkbox.setToolTip("启用/禁用此步骤")
        self.enabled_checkbox.toggled.connect(self.dirty_callback)
        self.layout.addWidget(self.enabled_checkbox)

        self.type_combo = QComboBox()
        self.type_combo.addItems(list(CMD_TYPE_LABELS.values()))
        self.type_combo.currentTextChanged.connect(self.on_type_changed)
        self.type_combo.currentTextChanged.connect(self.dirty_callback)
        self.type_combo.setFocusPolicy(Qt.StrongFocus)
        self.type_combo.wheelEvent = lambda event: event.ignore()
        self.layout.addWidget(self.type_combo)

        self.value_input = QLineEdit()
        self.value_input.setPlaceholderText("参数值 (如图片路径、文本、时间)")
        self.value_input.textChanged.connect(self.dirty_callback)
        self.layout.addWidget(self.value_input)

        self.value_input.installEventFilter(self)

        self.note_input = QTextEdit()
        self.note_input.setPlaceholderText("双击添加备注...")
        self.note_input.setMaximumHeight(60)
        self.note_input.setVisible(False)
        self.note_input.textChanged.connect(self.dirty_callback)
        self.main_layout.addWidget(self.note_input)

        self.setMouseTracking(True)
        self.double_click_timer = None
        self.click_count = 0

        self.mode_group = QButtonGroup(self)
        self.coord_radio = QRadioButton("坐标")
        self.img_radio = QRadioButton("图片")
        self.img_radio.setChecked(True)
        self.mode_group.addButton(self.coord_radio, 1)
        self.mode_group.addButton(self.img_radio, 2)
        self.mode_group.idToggled.connect(self.on_mode_changed)
        self.mode_group.idToggled.connect(self.dirty_callback)
        self.layout.addWidget(self.coord_radio)
        self.layout.addWidget(self.img_radio)
        self.coord_radio.setVisible(False)
        self.img_radio.setVisible(False)

        self.pick_coord_btn = QPushButton("拾取坐标")
        self.pick_coord_btn.clicked.connect(self.pick_coordinate)
        self.pick_coord_btn.setVisible(False)
        self.layout.addWidget(self.pick_coord_btn)

        self.file_btn = QPushButton("选择图片")
        self.file_btn.clicked.connect(self.select_file)
        self.file_btn.setVisible(False)
        self.layout.addWidget(self.file_btn)

        self.paste_btn = QPushButton("粘贴图片")
        self.paste_btn.clicked.connect(self.paste_image)
        self.paste_btn.setVisible(False)
        self.paste_btn.setToolTip("从剪贴板粘贴图片 (Ctrl+V)")
        self.layout.addWidget(self.paste_btn)

        self.key_mode_group = QButtonGroup(self)
        self.single_key_radio = QRadioButton("单键")
        self.multi_key_radio = QRadioButton("组合键")
        self.single_key_radio.setChecked(True)
        self.key_mode_group.addButton(self.single_key_radio, 1)
        self.key_mode_group.addButton(self.multi_key_radio, 2)
        self.key_mode_group.idToggled.connect(self.on_key_mode_changed)
        self.key_mode_group.idToggled.connect(self.dirty_callback)
        self.layout.addWidget(self.single_key_radio)
        self.layout.addWidget(self.multi_key_radio)
        self.single_key_radio.setVisible(False)
        self.multi_key_radio.setVisible(False)

        self.record_key_btn = QPushButton("记录按键")
        self.record_key_btn.clicked.connect(self.record_key)
        self.record_key_btn.setVisible(False)
        self.record_key_btn.setToolTip("点击后按下要记录的按键")
        self.layout.addWidget(self.record_key_btn)

        self.retry_input = QLineEdit()
        self.retry_input.setPlaceholderText("重试次数 (1=一次, -1=无限)")
        self.retry_input.setText("1")
        self.retry_input.setFixedWidth(100)
        self.retry_input.setVisible(False)
        self.retry_input.textChanged.connect(self.dirty_callback)
        self.layout.addWidget(self.retry_input)

        self.del_btn = QPushButton("X")
        self.del_btn.setStyleSheet("color: red; font-weight: bold;")
        self.del_btn.setFixedWidth(30)
        self.del_btn.clicked.connect(lambda: delete_callback(self))
        self.layout.addWidget(self.del_btn)

        parent_layout.addWidget(self)

        self.on_type_changed("左键单击")

    def on_type_changed(self, text: str) -> None:
        cmd_type = LABEL_TO_CMD[text]

        is_mouse = cmd_type in MOUSE_CMD_TYPES
        self.coord_radio.setVisible(is_mouse)
        self.img_radio.setVisible(is_mouse)
        self.retry_input.setVisible(cmd_type in RETRY_CMD_TYPES)

        self.pick_coord_btn.setVisible(False)
        self.file_btn.setVisible(False)
        self.paste_btn.setVisible(False)
        self.single_key_radio.setVisible(False)
        self.multi_key_radio.setVisible(False)
        self.record_key_btn.setVisible(False)

        if is_mouse:
            if self.coord_radio.isChecked():
                self.pick_coord_btn.setVisible(True)
                self.value_input.setPlaceholderText("坐标 (格式: x,y，如: 100,200)")
            else:
                self.file_btn.setVisible(True)
                self.paste_btn.setVisible(True)
                self.file_btn.setText("选择图片")
                self.value_input.setPlaceholderText("图片路径")

        elif cmd_type == CmdType.INPUT_TEXT:
            self.value_input.setPlaceholderText("请输入要发送的文本")

        elif cmd_type == CmdType.WAIT:
            self.value_input.setPlaceholderText("等待秒数 (如 1.5)")

        elif cmd_type == CmdType.SCROLL:
            self.value_input.setPlaceholderText("滚动距离 (正数向上，负数向下)")

        elif cmd_type == CmdType.SYSTEM_KEY:
            self.single_key_radio.setVisible(True)
            self.multi_key_radio.setVisible(True)
            self.record_key_btn.setVisible(True)
            if self.single_key_radio.isChecked():
                self.value_input.setPlaceholderText("单键 (如 f5, esc, enter)")
            else:
                self.value_input.setPlaceholderText("组合键 (如 ctrl+s, alt+tab)")

        elif cmd_type == CmdType.SCREENSHOT:
            self.file_btn.setVisible(True)
            self.file_btn.setText("选择保存文件夹")
            self.value_input.setPlaceholderText("保存目录 (如 D:\\Screenshots)")

    def on_mode_changed(self, btn_id: int, checked: bool) -> None:
        if not checked:
            return
        if btn_id == 1:
            self.pick_coord_btn.setVisible(True)
            self.file_btn.setVisible(False)
            self.paste_btn.setVisible(False)
            self.value_input.setPlaceholderText("坐标 (格式: x,y，如: 100,200)")
        elif btn_id == 2:
            self.pick_coord_btn.setVisible(False)
            self.file_btn.setVisible(True)
            self.paste_btn.setVisible(True)
            self.file_btn.setText("选择图片")
            self.value_input.setPlaceholderText("图片路径")

    def set_data(self, data: dict) -> None:
        cmd_type = data.get("type")
        value = data.get("value", "")
        retry = data.get("retry", 1)
        enabled = data.get("enabled", True)
        note = data.get("note", "")

        if cmd_type in CMD_TYPE_LABELS:
            self.type_combo.setCurrentText(CMD_TYPE_LABELS[CmdType(cmd_type)])

        self.value_input.setText(str(value))
        self.retry_input.setText(str(retry))
        self.enabled_checkbox.setChecked(enabled)

        if note:
            self.note_input.setPlainText(note)
            self.note_input.setVisible(True)

        if cmd_type in MOUSE_CMD_TYPES and isinstance(value, str) and ',' in value:
            try:
                int(value.split(',')[0]), int(value.split(',')[1])
                self.coord_radio.setChecked(True)
            except ValueError:
                self.img_radio.setChecked(True)

    def pick_coordinate(self) -> None:
        self.window().showMinimized()
        time.sleep(0.3)
        x, y = pyautogui.position()
        self.value_input.setText(f"{x},{y}")
        self.window().showNormal()
        self.window().activateWindow()

    def on_key_mode_changed(self, btn_id: int, checked: bool) -> None:
        if not checked:
            return
        if btn_id == 1:
            self.value_input.setPlaceholderText("单键 (如 f5, esc, enter)")
        elif btn_id == 2:
            self.value_input.setPlaceholderText("组合键 (如 ctrl+s, alt+tab)")

    def record_key(self) -> None:
        if self.single_key_radio.isChecked():
            self._record_single_key()
        else:
            self._record_multi_key()

    def _record_single_key(self) -> None:
        self.record_key_btn.setText("请按任意键...")
        self.record_key_btn.setEnabled(False)

        def listen_key():
            recorded_key = [None]

            def on_key_press(event):
                recorded_key[0] = event.name
                return False

            hook = keyboard.on_press(on_key_press)
            while recorded_key[0] is None:
                time.sleep(0.1)
            keyboard.unhook(hook)

            QMetaObject.invokeMethod(
                self.value_input, "setText", Qt.QueuedConnection,
                Q_ARG(str, recorded_key[0]),
            )
            QMetaObject.invokeMethod(
                self.record_key_btn, "setText", Qt.QueuedConnection,
                Q_ARG(str, "记录按键"),
            )
            QMetaObject.invokeMethod(
                self.record_key_btn, "setEnabled", Qt.QueuedConnection,
                Q_ARG(bool, True),
            )

        Thread(target=listen_key, daemon=True).start()

    def _record_multi_key(self) -> None:
        self.record_key_btn.setText("请按组合键...")
        self.record_key_btn.setEnabled(False)

        def listen_keys():
            recorded_keys: list[str] = []
            last_key_time = [0.0]

            def on_key_press(event):
                current_time = time.time()
                if current_time - last_key_time[0] > 2 and recorded_keys:
                    recorded_keys.clear()
                if event.name not in recorded_keys:
                    recorded_keys.append(event.name)
                last_key_time[0] = current_time

            def on_key_release(event):
                if len(recorded_keys) >= 1:
                    time.sleep(0.1)
                    return False
                return True

            press_hook = keyboard.on_press(on_key_press)
            release_hook = keyboard.on_release(on_key_release)

            while True:
                time.sleep(0.1)
                if not recorded_keys:
                    continue
                if time.time() - last_key_time[0] > 1:
                    break

            keyboard.unhook(press_hook)
            keyboard.unhook(release_hook)

            if recorded_keys:
                key_combo = '+'.join(recorded_keys)
                QMetaObject.invokeMethod(
                    self.value_input, "setText", Qt.QueuedConnection,
                    Q_ARG(str, key_combo),
                )
            QMetaObject.invokeMethod(
                self.record_key_btn, "setText", Qt.QueuedConnection,
                Q_ARG(str, "记录按键"),
            )
            QMetaObject.invokeMethod(
                self.record_key_btn, "setEnabled", Qt.QueuedConnection,
                Q_ARG(bool, True),
            )

        Thread(target=listen_keys, daemon=True).start()

    def select_file(self) -> None:
        cmd_type = LABEL_TO_CMD[self.type_combo.currentText()]

        images_dir = os.path.join(self.project_dir, "images") if self.project_dir else os.getcwd()
        os.makedirs(images_dir, exist_ok=True)

        if cmd_type == CmdType.SCREENSHOT:
            folder = QFileDialog.getExistingDirectory(self, "选择保存文件夹", images_dir)
            if folder:
                self.value_input.setText(folder)
        else:
            filename, _ = QFileDialog.getOpenFileName(
                self, "选择图片", images_dir, "Image Files (*.png *.jpg *.bmp)")
            if filename:
                self.value_input.setText(filename)

    def paste_image(self) -> None:
        try:
            clipboard = QApplication.clipboard()
            mime_data = clipboard.mimeData()

            image = None

            if mime_data.hasImage():
                qimage = clipboard.image()
                if not qimage.isNull():
                    byte_array = QByteArray()
                    buffer = QBuffer(byte_array)
                    buffer.open(QBuffer.WriteOnly)
                    qimage.save(buffer, IMAGE_SAVE_FORMAT)
                    buffer.close()
                    image = PILImage.open(io.BytesIO(byte_array.data()))

            if image is None:
                try:
                    image = ImageGrab.grabclipboard()
                except Exception:
                    pass

            if image is None:
                QMessageBox.warning(
                    self, "粘贴失败",
                    "剪贴板中没有图片！\n\n请先复制或截图后再粘贴。")
                return

            if isinstance(image, list):
                QMessageBox.warning(
                    self, "粘贴失败",
                    "剪贴板中是文件列表，不是图片数据。\n请直接复制图片内容。")
                return

            if self.project_dir and os.path.exists(self.project_dir):
                images_dir = os.path.join(self.project_dir, "images")
            else:
                images_dir = os.path.join(get_app_dir(), "images")

            os.makedirs(images_dir, exist_ok=True)

            timestamp = time.strftime("%H%M%S")
            filename = f"step_{self.row_id}_{timestamp}.png"
            filepath = os.path.join(images_dir, filename)

            image.save(filepath, IMAGE_SAVE_FORMAT)
            self.current_image_path = filepath

            if self.project_dir:
                self.value_input.setText(os.path.join("images", filename))
            else:
                self.value_input.setText(filepath)

        except Exception as e:
            QMessageBox.critical(self, "粘贴失败", f"粘贴图片时出错:\n{str(e)}")
            traceback.print_exc()

    def eventFilter(self, obj, event) -> bool:
        if obj == self.value_input and event.type() == event.Type.KeyPress:
            if event.key() == Qt.Key_V and event.modifiers() == Qt.ControlModifier:
                if self.paste_btn.isVisible():
                    self.paste_image()
                    return True
                return False
        return super().eventFilter(obj, event)

    def get_data(self) -> dict:
        cmd_type = LABEL_TO_CMD[self.type_combo.currentText()]
        value = self.value_input.text()

        retry = 1
        if self.retry_input.isVisible():
            retry_text = self.retry_input.text()
            if retry_text:
                try:
                    retry = int(retry_text)
                except ValueError:
                    pass

        return {
            "type": cmd_type,
            "value": value,
            "retry": retry,
            "enabled": self.enabled_checkbox.isChecked(),
            "note": self.note_input.toPlainText(),
        }

    def update_row_number(self, number: int) -> None:
        self.row_number = number
        self.number_label.setText(f"{number}.")

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.drag_start_position = event.pos()

            self.click_count += 1
            if self.click_count == 1:
                self.double_click_timer = QTimer(self)
                self.double_click_timer.setSingleShot(True)
                self.double_click_timer.timeout.connect(self.reset_click_count)
                self.double_click_timer.start(500)
            elif self.click_count == 2:
                if self.double_click_timer:
                    self.double_click_timer.stop()
                self.click_count = 0
                self.toggle_note()
                return
        super().mousePressEvent(event)

    def reset_click_count(self) -> None:
        self.click_count = 0

    def toggle_note(self) -> None:
        is_visible = self.note_input.isVisible()
        self.note_input.setVisible(not is_visible)
        if not is_visible:
            self.note_input.setFocus()

    def mouseMoveEvent(self, event) -> None:
        if not (event.buttons() & Qt.LeftButton):
            return
        if self.drag_start_position is None:
            return
        if (event.pos() - self.drag_start_position).manhattanLength() < QApplication.startDragDistance():
            return

        drag = QDrag(self)
        mime_data = QMimeData()
        mime_data.setText(str(self.row_number))
        drag.setMimeData(mime_data)

        pixmap = self.grab()
        painter = QPainter(pixmap)
        painter.fillRect(pixmap.rect(), QColor(128, 128, 128, 128))
        painter.end()
        drag.setPixmap(pixmap)
        drag.setHotSpot(event.pos())

        self.setStyleSheet("QFrame { background-color: #e0e0e0; border: 2px dashed #666; }")

        result = drag.exec(Qt.MoveAction)
        self.setStyleSheet("")

    def dragEnterEvent(self, event) -> None:
        if event.source() != self:
            event.acceptProposedAction()
            self.setStyleSheet("QFrame { background-color: #c8e6c9; border: 2px solid #4caf50; }")

    def dragLeaveEvent(self, event) -> None:
        self.setStyleSheet("")

    def dragMoveEvent(self, event) -> None:
        if event.source() != self:
            event.acceptProposedAction()

    def wheelEvent(self, event) -> None:
        scroll_area = None
        parent = self.parent()
        while parent:
            if isinstance(parent, QScrollArea):
                scroll_area = parent
                break
            parent = parent.parent()

        if scroll_area:
            scroll_bar = scroll_area.verticalScrollBar()
            delta = event.angleDelta().y()
            step = max(20, scroll_bar.pageStep() // 4)
            if delta > 0:
                scroll_bar.setValue(scroll_bar.value() - step)
            elif delta < 0:
                scroll_bar.setValue(scroll_bar.value() + step)
            event.accept()
        else:
            super().wheelEvent(event)

    def dropEvent(self, event) -> None:
        self.setStyleSheet("")
        source = event.source()
        if source and source != self and self.reorder_callback:
            self.reorder_callback(source.row_number - 1, self.row_number - 1)
            event.acceptProposedAction()


##############################
# 主窗口
##############################

class RPAWindow(QMainWindow):
    WINDOW_TITLE = "RPA自动化工具 (支持坐标和图片模式)"

    def __init__(self):
        super().__init__()
        self.setWindowTitle(self.WINDOW_TITLE)
        self.resize(900, 600)

        self.set_app_icon()

        self.engine = RPAEngine()
        self.worker: WorkerThread | None = None
        self.rows: list[TaskRow] = []

        self.current_project_dir: str | None = None
        self.last_selected_dir: str | None = None

        self.is_dirty = False
        self._loading = False

        logger.add_gui_callback(self.log)

        self.load_last_project()

        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QVBoxLayout(central_widget)

        top_bar = QHBoxLayout()

        self.add_btn = QPushButton("+ 新增指令")
        self.add_btn.clicked.connect(self.add_row)
        top_bar.addWidget(self.add_btn)

        self.save_btn = QPushButton("保存工程")
        self.save_btn.clicked.connect(self.save_config)
        top_bar.addWidget(self.save_btn)

        self.load_btn = QPushButton("导入工程")
        self.load_btn.clicked.connect(self.load_config)
        top_bar.addWidget(self.load_btn)

        top_bar.addStretch()

        f8_label = QLabel("提示：运行时按F8可停止任务")
        f8_label.setStyleSheet("color: #666; font-style: italic;")
        top_bar.addWidget(f8_label)

        self.loop_check = QComboBox()
        self.loop_check.addItems(["执行一次", "循环执行"])
        top_bar.addWidget(self.loop_check)

        self.start_btn = QPushButton("开始运行")
        self.start_btn.setStyleSheet("background-color: #4CAF50; color: white;")
        self.start_btn.clicked.connect(self.start_task)
        top_bar.addWidget(self.start_btn)

        self.stop_btn = QPushButton("停止(f8)")
        self.stop_btn.setStyleSheet("background-color: #f44336; color: white;")
        self.stop_btn.clicked.connect(self.stop_task)
        self.stop_btn.setEnabled(False)
        top_bar.addWidget(self.stop_btn)

        main_layout.addLayout(top_bar)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.task_container = QWidget()
        self.task_layout = QVBoxLayout(self.task_container)
        self.task_layout.setSpacing(5)
        self.task_layout.addStretch()
        scroll.setWidget(self.task_container)
        main_layout.addWidget(scroll)

        self.log_area = QTextEdit()
        self.log_area.setReadOnly(True)
        self.log_area.setMaximumHeight(150)
        main_layout.addWidget(QLabel("运行日志:"))
        main_layout.addWidget(self.log_area)

        self.setFocusPolicy(Qt.StrongFocus)
        self.installEventFilter(self)

    def eventFilter(self, obj, event) -> bool:
        if event.type() == event.Type.KeyPress:
            if event.key() == Qt.Key_V and event.modifiers() == Qt.ControlModifier:
                self.handle_global_paste()
                return True
        elif event.type() == event.Type.Wheel:
            if isinstance(obj, TaskRow):
                scroll = self.findChild(QScrollArea)
                if scroll:
                    scroll_bar = scroll.verticalScrollBar()
                    delta = event.angleDelta().y()
                    step = max(30, scroll_bar.pageStep() // 3)
                    if delta > 0:
                        scroll_bar.setValue(scroll_bar.value() - step)
                    elif delta < 0:
                        scroll_bar.setValue(scroll_bar.value() + step)
                    return True
        return super().eventFilter(obj, event)

    def handle_global_paste(self) -> None:
        if not self.rows:
            return
        focused_widget = QApplication.focusWidget()
        if focused_widget:
            for row in self.rows:
                if row.value_input == focused_widget or row.isAncestorOf(focused_widget):
                    if row.paste_btn.isVisible():
                        row.paste_image()
                        return
                    return

    def mark_dirty(self) -> None:
        if not self._loading:
            self.is_dirty = True

    def add_row(self, data: dict | None = None) -> None:
        self.task_layout.takeAt(self.task_layout.count() - 1)

        row_number = len(self.rows) + 1
        row = TaskRow(
            self.task_layout, self.delete_row, self.reorder_rows,
            project_dir=self.current_project_dir, row_number=row_number,
            dirty_callback=self.mark_dirty,
        )
        if data:
            row.set_data(data)
            if "enabled" in data:
                row.enabled_checkbox.setChecked(data["enabled"])

        row.installEventFilter(self)
        self.rows.append(row)
        self.task_layout.addStretch()
        self.mark_dirty()

    def delete_row(self, row_widget: TaskRow) -> None:
        if row_widget in self.rows:
            self.rows.remove(row_widget)
            row_widget.deleteLater()
            self.update_row_numbers()
            self.mark_dirty()

    def update_row_numbers(self) -> None:
        for i, row in enumerate(self.rows):
            row.update_row_number(i + 1)

    def reorder_rows(self, from_index: int, to_index: int) -> None:
        n = len(self.rows)
        if not (0 <= from_index < n and 0 <= to_index < n) or from_index == to_index:
            return

        row_to_move = self.rows.pop(from_index)
        self.rows.insert(to_index, row_to_move)

        self.task_layout.removeWidget(row_to_move)
        self.task_layout.insertWidget(to_index, row_to_move)

        self.update_row_numbers()
        self.mark_dirty()

    def save_config(self) -> None:
        tasks = [row.get_data() for row in self.rows]
        if not tasks:
            QMessageBox.warning(self, "警告", "没有可保存的配置")
            return

        project_dir = self._resolve_project_dir()
        if not project_dir:
            return

        self._save_project_files(project_dir, tasks)
        self._update_project_state(project_dir, tasks)
        self.is_dirty = False

    def _resolve_project_dir(self) -> str | None:
        base_dir = os.path.join(get_app_dir(), "projects")
        os.makedirs(base_dir, exist_ok=True)

        existing_dir = None
        existing_name = None
        if self.current_project_dir:
            config_path = os.path.join(self.current_project_dir, "project.json")
            if os.path.exists(config_path):
                existing_dir = self.current_project_dir
                existing_name = os.path.basename(existing_dir)

        if existing_dir:
            dialog = QDialog(self)
            dialog.setWindowTitle("保存工程")
            dialog_layout = QVBoxLayout(dialog)
            dialog_layout.addWidget(QLabel(f"当前工程: {existing_name}"))
            dialog_layout.addWidget(QLabel("请选择保存方式:"))

            btn_layout = QHBoxLayout()
            overwrite_btn = QPushButton("覆盖原工程")
            save_as_btn = QPushButton("另存为新工程")
            cancel_btn = QPushButton("取消")
            btn_layout.addWidget(overwrite_btn)
            btn_layout.addWidget(save_as_btn)
            btn_layout.addWidget(cancel_btn)
            dialog_layout.addLayout(btn_layout)

            result = {"action": None}

            overwrite_btn.clicked.connect(lambda: [result.update(action="overwrite"), dialog.accept()])
            save_as_btn.clicked.connect(lambda: [result.update(action="save_as"), dialog.accept()])
            cancel_btn.clicked.connect(lambda: [result.update(action="cancel"), dialog.reject()])

            if dialog.exec() != QDialog.Accepted or result["action"] == "cancel":
                return None

            if result["action"] == "overwrite":
                return existing_dir

            default_name = existing_name + "_副本"
            new_name, ok = QInputDialog.getText(self, "另存为新工程", "请输入工程名称:", text=default_name)
            if not ok or not new_name:
                return None
            new_name = sanitize_filename(new_name) or default_name
            return os.path.join(base_dir, new_name)

        default_name = "RPA_Project_" + time.strftime("%Y%m%d_%H%M%S")
        project_name, ok = QInputDialog.getText(self, "保存工程", "请输入工程名称:", text=default_name)
        if not ok or not project_name:
            return None
        project_name = sanitize_filename(project_name) or default_name
        result_dir = os.path.join(base_dir, project_name)

        if os.path.exists(result_dir) and result_dir != self.current_project_dir:
            reply = QMessageBox.question(
                self, "确认覆盖",
                f"工程 '{project_name}' 已存在，是否覆盖？",
                QMessageBox.Yes | QMessageBox.No,
            )
            if reply == QMessageBox.No:
                return None

        return result_dir

    def _save_project_files(self, project_dir: str, tasks: list[dict]) -> None:
        images_dir = os.path.join(project_dir, "images")
        os.makedirs(images_dir, exist_ok=True)

        app_dir = get_app_dir()

        for task in tasks:
            value = task.get("value", "")
            if not value or not isinstance(value, str):
                continue
            ext = os.path.splitext(value)[1].lower()
            if ext not in IMAGE_EXTENSIONS:
                continue

            if os.path.isabs(value):
                abs_img_path = value
            elif self.current_project_dir:
                abs_img_path = os.path.normpath(os.path.join(self.current_project_dir, value))
            else:
                abs_img_path = os.path.normpath(os.path.join(app_dir, value))

            img_filename = os.path.basename(value) or f"step_{task}.png"
            new_rel = os.path.join("images", img_filename)
            dest = os.path.join(project_dir, new_rel)

            if os.path.exists(abs_img_path):
                safe_copy_file(abs_img_path, dest)

            task["value"] = new_rel

        config_path = os.path.join(project_dir, "project.json")
        project_data = {
            "name": os.path.basename(project_dir),
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "tasks": tasks,
        }

        temp_path = config_path + ".tmp"
        with open(temp_path, 'w', encoding='utf-8') as f:
            json.dump(project_data, f, indent=4, ensure_ascii=False)
        os.replace(temp_path, config_path)

    def _update_project_state(self, project_dir: str, tasks: list[dict]) -> None:
        self.current_project_dir = project_dir
        for row in self.rows:
            row.project_dir = project_dir
            value = row.value_input.text()
            if self._is_image_path(value) and os.path.isabs(value):
                try:
                    rel = os.path.relpath(value, project_dir)
                    if not rel.startswith('..'):
                        row.value_input.setText(rel)
                except ValueError:
                    pass

        QMessageBox.information(self, "成功", f"工程已保存到:\n{project_dir}")

    @staticmethod
    def _is_image_path(value: str) -> bool:
        return bool(value) and isinstance(value, str) and os.path.splitext(value)[1].lower() in IMAGE_EXTENSIONS

    def load_config(self) -> None:
        projects_dir = os.path.join(get_app_dir(), "projects")
        default_dir = self.last_selected_dir or projects_dir
        project_dir = QFileDialog.getExistingDirectory(self, "选择工程文件夹", default_dir)
        if not project_dir:
            return
        self.last_selected_dir = project_dir
        self._load_project_internal(project_dir, show_msg=True)

    def _load_project_internal(self, project_dir: str, show_msg: bool = False) -> None:
        self._loading = True
        try:
            config_path = os.path.join(project_dir, "project.json")
            if not os.path.exists(config_path):
                json_files = [f for f in os.listdir(project_dir) if f.endswith('.json')]
                if json_files:
                    config_path = os.path.join(project_dir, json_files[0])
                else:
                    raise ValueError("未找到工程配置文件 (project.json)")

            with open(config_path, 'r', encoding='utf-8') as f:
                project_data = json.load(f)

            if isinstance(project_data, list):
                tasks = project_data
            else:
                tasks = project_data.get("tasks", [])

            if not isinstance(tasks, list):
                raise ValueError("工程文件格式不正确")

            self.current_project_dir = project_dir

            while self.task_layout.count():
                item = self.task_layout.takeAt(0)
                if item.widget():
                    item.widget().deleteLater()
            self.rows.clear()

            images_dir = os.path.normpath(os.path.join(project_dir, "images"))
            for task in tasks:
                value = task.get("value", "")
                if value and isinstance(value, str) and os.path.splitext(value)[1].lower() in IMAGE_EXTENSIONS:
                    if value.lower().startswith("images"):
                        abs_path = os.path.normpath(os.path.join(images_dir, os.path.basename(value)))
                        if os.path.exists(abs_path):
                            task["value"] = abs_path
                    elif not os.path.exists(value):
                        abs_path = os.path.normpath(os.path.join(images_dir, os.path.basename(value)))
                        if os.path.exists(abs_path):
                            task["value"] = abs_path

            for task in tasks:
                self.add_row(task)

            project_name = (
                project_data.get("name", os.path.basename(project_dir))
                if isinstance(project_data, dict) else os.path.basename(project_dir)
            )
            if show_msg:
                QMessageBox.information(self, "成功", f"成功加载工程 '{project_name}'\n共 {len(tasks)} 条指令！")
            else:
                self.log(f"已加载工程 '{project_name}'，共 {len(tasks)} 条指令")

            self.is_dirty = False

        except Exception as e:
            if show_msg:
                QMessageBox.critical(self, "错误", f"加载工程失败: {e}")
            traceback.print_exc()
        finally:
            self._loading = False

    def start_task(self) -> None:
        tasks = []
        for i, row in enumerate(self.rows):
            data = row.get_data()
            value = data['value']
            if not value:
                QMessageBox.warning(self, "警告", f"步骤 {i+1} 参数为空，请检查！")
                return

            cmd_type = CmdType(data['type'])
            if cmd_type in MOUSE_CMD_TYPES:
                if row.coord_radio.isVisible() and row.coord_radio.isChecked():
                    err = _validate_coord(value)
                    if err:
                        QMessageBox.warning(self, "参数错误", f"步骤 {i+1}: {err}")
                        return
                elif row.img_radio.isVisible() and row.img_radio.isChecked():
                    if not os.path.exists(value):
                        reply = QMessageBox.question(
                            self, "图片不存在",
                            f"步骤 {i+1} 图片文件不存在:\n{value}\n\n是否仍继续？",
                            QMessageBox.Yes | QMessageBox.No,
                        )
                        if reply == QMessageBox.No:
                            return

            elif cmd_type == CmdType.WAIT:
                err = _validate_float(value)
                if err:
                    QMessageBox.warning(self, "参数错误", f"步骤 {i+1}: {err}")
                    return

            elif cmd_type == CmdType.SCROLL:
                err = _validate_int(value)
                if err:
                    QMessageBox.warning(self, "参数错误", f"步骤 {i+1}: {err}")
                    return

            tasks.append(data)

        if not tasks:
            QMessageBox.warning(self, "警告", "请至少添加一条指令！")
            return

        self.log_area.clear()
        self.log("任务开始...")
        self.log("按 F8 键可快速停止任务")

        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self.add_btn.setEnabled(False)

        if self.engine.register_f8_hotkey(self.stop_task):
            self.log("F8热键已启用")

        loop = self.loop_check.currentText() == "循环执行"

        self.worker = WorkerThread(self.engine, tasks, loop)
        self.worker.log_signal.connect(self.log)
        self.worker.progress_signal.connect(self.on_progress)
        self.worker.error_signal.connect(self.on_worker_error)
        self.worker.finished_signal.connect(self.on_finished)
        self.worker.start()
        self.showMinimized()

    def on_progress(self, current: int, total: int) -> None:
        self.setWindowTitle(f"{self.WINDOW_TITLE} - [{current}/{total}]")

    def on_worker_error(self, error_msg: str) -> None:
        self.log(f"线程错误: {error_msg}")
        logger.error(f"工作线程异常: {error_msg}")

    def stop_task(self) -> None:
        self.engine.stop()
        self.log("正在停止...")

    def on_finished(self) -> None:
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self.add_btn.setEnabled(True)
        self.engine.unregister_f8_hotkey()
        self.setWindowTitle(self.WINDOW_TITLE)
        self.log("任务已结束")
        self.showNormal()
        self.activateWindow()

    def log(self, msg: str) -> None:
        self.log_area.append(msg)

    def set_app_icon(self) -> None:
        app_dir = get_app_dir()
        icon_paths = [
            os.path.join(app_dir, "app_icon.ico"),
            "app_icon.ico",
            os.path.join(app_dir, "assets", "app_icon.ico"),
            getattr(sys, '_MEIPASS', None) and os.path.join(getattr(sys, '_MEIPASS'), "app_icon.ico"),
        ]

        for icon_path in icon_paths:
            if icon_path and os.path.exists(icon_path):
                try:
                    self.setWindowIcon(QIcon(icon_path))
                    return
                except Exception:
                    continue

    def load_last_project(self) -> None:
        try:
            config_file = os.path.join(get_app_dir(), "last_project.json")
            if os.path.exists(config_file):
                with open(config_file, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                last_project = data.get("last_project_dir", "")
                if last_project and os.path.exists(last_project):
                    QTimer.singleShot(100, lambda: self._do_load_last_project(last_project))
        except Exception:
            pass

    def _do_load_last_project(self, project_dir: str) -> None:
        try:
            config_path = os.path.join(project_dir, "project.json")
            if os.path.exists(config_path):
                self.last_selected_dir = project_dir
                self._load_project_internal(project_dir, show_msg=False)
        except Exception:
            pass

    def save_last_project(self) -> None:
        try:
            config_file = os.path.join(get_app_dir(), "last_project.json")
            data = {"last_project_dir": self.current_project_dir or ""}
            with open(config_file, 'w', encoding='utf-8') as f:
                json.dump(data, f, indent=4, ensure_ascii=False)
        except Exception:
            pass

    def closeEvent(self, event) -> None:
        if self.is_dirty:
            reply = QMessageBox.question(
                self, "未保存的更改",
                "当前工程有未保存的修改。\n是否在关闭前保存？",
                QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
                QMessageBox.Save,
            )
            if reply == QMessageBox.Save:
                self.save_config()
                if self.is_dirty:
                    reply = QMessageBox.warning(
                        self, "保存失败",
                        "保存失败或已取消，是否仍要关闭？",
                        QMessageBox.Yes | QMessageBox.No,
                    )
                    if reply == QMessageBox.No:
                        event.ignore()
                        return
            elif reply == QMessageBox.Cancel:
                event.ignore()
                return

        if self.worker and self.worker.isRunning():
            self.engine.stop()
            self.worker.quit()
            self.worker.wait()

        self.engine.unregister_f8_hotkey()
        logger.remove_gui_callback(self.log)
        self.save_last_project()
        event.accept()
