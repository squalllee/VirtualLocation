"""Virtual Location — GUI 入口。

用法：
    python ui_main.py
"""
from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

# 匯入 devices 套件以觸發具體實作對工廠的註冊（裝飾器副作用）。
import virtual_location.devices  # noqa: F401   
from virtual_location.ui.main_window import MainWindow


def main() -> int:
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

