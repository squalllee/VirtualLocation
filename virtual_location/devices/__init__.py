"""匯入具體裝置實作，觸發其對工廠的註冊（裝飾器副作用）。"""
from . import ios_legacy  # noqa: F401
from . import ios_modern  # noqa: F401

from . import simulated  # noqa: F401
