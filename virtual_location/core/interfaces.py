"""核心抽象介面。上層（Controller / UI）只依賴這些，不碰具體協定。"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Iterator

from .models import DeviceInfo, GeoPoint


class LocationDeviceError(Exception):
    """裝置操作相關錯誤的基底類別。"""


class ILocationDevice(ABC):
    """所有可被虛擬定位的裝置都實作此介面。工廠只回傳這個型別。"""

    @abstractmethod
    def connect(self) -> None:
        """建立連線（iOS 17+ 在這裡建立 tunnel / 啟動 DVT 服務）。"""

    @abstractmethod
    def set_location(self, point: GeoPoint) -> None:
        """發送單一座標點到裝置。"""

    @abstractmethod
    def reset_location(self) -> None:
        """清除模擬定位，恢復真實 GPS。"""

    @abstractmethod
    def disconnect(self) -> None:
        """關閉連線，釋放底層資源（socket / tunnel）。"""

    @property
    @abstractmethod
    def info(self) -> DeviceInfo:
        """此裝置的描述資訊。"""

    @property
    @abstractmethod
    def is_connected(self) -> bool:
        """是否已 connect() 且連線仍存在，供呼叫端判斷是否可重用既有連線。"""

    def __enter__(self) -> "ILocationDevice":
        self.connect()
        return self

    def __exit__(self, *exc) -> None:
        self.disconnect()


class IMovementStrategy(ABC):
    """產生一連串要發送的座標點（單點 / 路線 / 循環）。"""

    @abstractmethod
    def generate(self) -> Iterator[GeoPoint]:
        """惰性產生座標序列。單點只 yield 一次；路線持續 yield。"""


class IDeviceDetector(ABC):
    """偵測目前透過 USB 連接的裝置。"""

    @abstractmethod
    def scan(self) -> list[DeviceInfo]:
        """列出連接中的裝置與其型別。"""
