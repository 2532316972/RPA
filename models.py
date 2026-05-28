from enum import IntEnum


class CmdType(IntEnum):
    CLICK_LEFT = 1
    DOUBLE_CLICK_LEFT = 2
    CLICK_RIGHT = 3
    INPUT_TEXT = 4
    WAIT = 5
    SCROLL = 6
    SYSTEM_KEY = 7
    MOUSE_HOVER = 8
    SCREENSHOT = 9


CMD_TYPE_LABELS: dict[CmdType, str] = {
    CmdType.CLICK_LEFT: "左键单击",
    CmdType.DOUBLE_CLICK_LEFT: "左键双击",
    CmdType.CLICK_RIGHT: "右键单击",
    CmdType.INPUT_TEXT: "输入文本",
    CmdType.WAIT: "等待(秒)",
    CmdType.SCROLL: "滚轮滑动",
    CmdType.SYSTEM_KEY: "系统按键",
    CmdType.MOUSE_HOVER: "鼠标悬停",
    CmdType.SCREENSHOT: "截图保存",
}

LABEL_TO_CMD: dict[str, CmdType] = {v: k for k, v in CMD_TYPE_LABELS.items()}

# 鼠标操作（支持坐标/图片模式）
MOUSE_CMD_TYPES = frozenset({
    CmdType.CLICK_LEFT, CmdType.DOUBLE_CLICK_LEFT,
    CmdType.CLICK_RIGHT, CmdType.MOUSE_HOVER,
})

# 需要重试参数的指令
RETRY_CMD_TYPES = frozenset({
    CmdType.CLICK_LEFT, CmdType.DOUBLE_CLICK_LEFT,
    CmdType.CLICK_RIGHT, CmdType.MOUSE_HOVER,
})

IMAGE_EXTENSIONS = frozenset({'.png', '.jpg', '.jpeg', '.bmp', '.gif'})

CONFIDENCE_THRESHOLD = 0.9

MAX_RETRY_SLEEP = 1.0
MIN_RETRY_SLEEP = 0.1

# 鼠标按键
MOUSE_BUTTON_LEFT = "left"
MOUSE_BUTTON_RIGHT = "right"

# 粘贴快捷键
PASTE_HOTKEY_KEYS = ("ctrl", "v")

# 图片格式
IMAGE_SAVE_FORMAT = "PNG"

# 默认行为参数
DEFAULT_CLICK_INTERVAL = 0.2
DEFAULT_CLICK_DURATION = 0.2
DEFAULT_MOVE_DURATION = 0.2
DEFAULT_WAIT_INTERVAL = 0.1


