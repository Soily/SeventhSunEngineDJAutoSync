"""Shared AutoSync desktop resources."""
from pathlib import Path

from PySide6.QtGui import QIcon


def app_icon():
    return QIcon(str(Path(__file__).resolve().parents[1] / "assets" / "seventh-sun.png"))
