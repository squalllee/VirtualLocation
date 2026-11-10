"""值物件與列舉：跨層共用，不依賴任何底層協定。"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto


class DeviceType(Enum):
    """裝置類別。工廠依此決定實例化哪個具體實作。"""

    IOS_MODERN = auto()   # iOS >= 17，需 RSD tunnel
    IOS_LEGACY = auto()   # iOS < 17，直接走 simulatelocation 服務
    SIMULATED = auto()
    UNKNOWN = auto()


@dataclass(frozen=True)
class GeoPoint:
    """WGS-84 經緯度。iOS SimulateLocation 收的順序是 (latitude, longitude)。"""

    latitude: float
    longitude: float

    def __post_init__(self) -> None:
        if not -90.0 <= self.latitude <= 90.0:
            raise ValueError(f"latitude 超出範圍 [-90, 90]: {self.latitude}")
        if not -180.0 <= self.longitude <= 180.0:
            raise ValueError(f"longitude 超出範圍 [-180, 180]: {self.longitude}")


@dataclass(frozen=True)
class DeviceInfo:
    """偵測階段產出的裝置描述。工廠拿它建立 ILocationDevice。"""

    udid: str
    name: str
    os_version: str          # e.g. "16.5" / "17.4.1"
    device_type: DeviceType
