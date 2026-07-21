"""工廠模式核心：依 DeviceType 建立對應的 ILocationDevice 具體實作。

使用註冊表（registry）取代 if/else，新增平台只需在具體類別上加裝飾器，
其餘程式碼不用動（開放封閉原則）。
"""
from __future__ import annotations

from .interfaces import ILocationDevice
from .models import DeviceInfo, DeviceType


class UnsupportedDeviceError(Exception):
    """沒有註冊對應 DeviceType 的實作時拋出。"""

    def __init__(self, device_type: DeviceType) -> None:
        super().__init__(f"沒有支援的裝置實作：{device_type.name}")
        self.device_type = device_type


class DeviceFactory:
    _registry: dict[DeviceType, type[ILocationDevice]] = {}

    @classmethod
    def register(cls, device_type: DeviceType):
        """類別裝飾器：把具體實作掛到指定 DeviceType。"""

        def decorator(impl: type[ILocationDevice]) -> type[ILocationDevice]:
            cls._registry[device_type] = impl
            return impl

        return decorator

    @classmethod
    def create(cls, info: DeviceInfo) -> ILocationDevice:
        impl = cls._registry.get(info.device_type)
        if impl is None:
            raise UnsupportedDeviceError(info.device_type)
        return impl(info)

    @classmethod
    def supported_types(cls) -> list[DeviceType]:
        return list(cls._registry.keys())
