import os
import shutil
import sys

from PIL import Image as PILImage

from logger import logger


def get_app_dir() -> str:
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def safe_copy_file(src: str, dst: str) -> None:
    if not os.path.exists(src):
        return
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    dst_temp = dst + ".tmp"
    shutil.copy2(src, dst_temp)
    os.replace(dst_temp, dst)


def load_image_for_pyautogui(img_path: str) -> PILImage.Image | None:
    try:
        with PILImage.open(img_path) as img:
            if img.mode in ('RGBA', 'P'):
                return img.convert('RGB')
            return img.copy()
    except Exception as e:
        logger.info(f"读取图片失败 {img_path}: {e}")
        return None


def sanitize_filename(name: str) -> str:
    return "".join(c for c in name if c not in '\\/:*?"<>|')
