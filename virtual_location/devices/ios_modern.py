"""iOS >= 17 的定位模擬：透過 RSD tunnel + DVT LocationSimulation。

iOS 17 起 `com.apple.dt.simulatelocation` 舊服務被移除，需先建立 RemoteXPC / RSD
tunnel，再走 DVT 的 LocationSimulation 通道。

本實作採 pymobiledevice3 的 **userspace tunnel**（純 Python PyTCP stack，免 root），
因此不需要另外以 sudo 執行 `remote tunneld` 常駐程序。連線（tunnel + DVT 通道）具狀態，
以 AsyncBridge 常駐在單一 event loop 上維持，對外維持同步的 ILocationDevice 介面。
"""
from __future__ import annotations

from contextlib import AsyncExitStack

from ..core.async_bridge import AsyncBridge
from ..core.factory import DeviceFactory
from ..core.interfaces import ILocationDevice, LocationDeviceError
from ..core.models import DeviceInfo, DeviceType, GeoPoint


@DeviceFactory.register(DeviceType.IOS_MODERN)
class IOSModernDevice(ILocationDevice):
    def __init__(self, info: DeviceInfo) -> None:
        self._info = info
        self._bridge: AsyncBridge | None = None
        self._stack: AsyncExitStack | None = None
        self._location = None  # LocationSimulation（DVT 通道已開啟）

    @property
    def info(self) -> DeviceInfo:
        return self._info

    @property
    def is_connected(self) -> bool:
        return self._bridge is not None and self._location is not None

    def connect(self) -> None:
        self._bridge = AsyncBridge()
        try:
            self._location = self._bridge.run(self._open())
        except Exception as exc:  # noqa: BLE001
            self.disconnect()
            raise LocationDeviceError(
                f"無法建立 iOS {self._info.os_version} 的 RSD tunnel：{exc}。"
                "請確認裝置已解鎖、已信任此電腦，且已啟用開發者模式 (Developer Mode)。"
            ) from exc

    async def _open(self):
        # 延遲匯入，避免在未安裝 pymobiledevice3 時載入失敗。
        from pymobiledevice3.remote.userspace_tunnel import UserspaceRsdTunnel
        from pymobiledevice3.services.dvt.instruments.dvt_provider import DvtProvider
        from pymobiledevice3.services.dvt.instruments.location_simulation import (
            LocationSimulation,
        )

        stack = AsyncExitStack()
        rsd = await stack.enter_async_context(UserspaceRsdTunnel(serial=self._info.udid))
        dvt = await stack.enter_async_context(DvtProvider(rsd))
        location = await stack.enter_async_context(LocationSimulation(dvt))
        self._stack = stack
        return location

    def set_location(self, point: GeoPoint) -> None:
        self._require_connected()
        try:
            self._bridge.run(self._location.set(point.latitude, point.longitude))
        except Exception as exc:  # noqa: BLE001
            raise LocationDeviceError(f"設定定位失敗：{exc}") from exc

    def reset_location(self) -> None:
        self._require_connected()
        try:
            self._bridge.run(self._clear_and_flush())
        except Exception as exc:  # noqa: BLE001
            raise LocationDeviceError(f"清除定位失敗：{exc}") from exc

    async def _clear_and_flush(self) -> None:
        # stopLocationSimulation 是 expects_reply=False 的 DTX 訊息：clear() 送出後
        # 立即返回、不等裝置處理。若馬上拆 DVT 通道與 tunnel，訊息可能在途中遺失，
        # 造成「重設無效」。等待片刻確保裝置收到並處理完畢。
        import asyncio

        await self._location.clear()
        await asyncio.sleep(1.5)

    def disconnect(self) -> None:
        if self._stack is not None and self._bridge is not None:
            try:
                self._bridge.run(self._stack.aclose())
            except Exception:  # noqa: BLE001
                pass
        if self._bridge is not None:
            self._bridge.close()
        self._stack = None
        self._location = None
        self._bridge = None

    def _require_connected(self) -> None:
        if self._bridge is None or self._location is None:
            raise LocationDeviceError("尚未 connect()，無法操作定位。")
