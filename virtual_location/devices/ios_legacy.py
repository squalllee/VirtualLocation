"""iOS < 17 的定位模擬：透過 `com.apple.dt.simulatelocation` 服務（USB / lockdown）。

pymobiledevice3 9.x 提供 DtSimulateLocation 直接封裝此服務。其 API 為 async，本類別
以 AsyncBridge 在背景 loop 上執行，對外維持同步的 ILocationDevice 介面。

底層協定只接受單一座標點；路線模擬由上層策略持續呼叫 set_location 達成。
"""
from __future__ import annotations

from ..core.async_bridge import AsyncBridge
from ..core.factory import DeviceFactory
from ..core.interfaces import ILocationDevice, LocationDeviceError
from ..core.models import DeviceInfo, DeviceType, GeoPoint


@DeviceFactory.register(DeviceType.IOS_LEGACY)
class IOSLegacyDevice(ILocationDevice):
    def __init__(self, info: DeviceInfo) -> None:
        self._info = info
        self._bridge: AsyncBridge | None = None
        self._lockdown = None

    @property
    def info(self) -> DeviceInfo:
        return self._info

    @property
    def is_connected(self) -> bool:
        return self._bridge is not None and self._lockdown is not None

    def connect(self) -> None:
        from pymobiledevice3.lockdown import create_using_usbmux

        self._bridge = AsyncBridge()
        try:
            self._lockdown = self._bridge.run(
                create_using_usbmux(serial=self._info.udid)
            )
        except Exception as exc:  # noqa: BLE001
            self.disconnect()
            raise LocationDeviceError(
                f"無法連接裝置 {self._info.udid}：{exc}。"
                "請確認已解鎖並信任此電腦。"
            ) from exc

    def set_location(self, point: GeoPoint) -> None:
        self._require_connected()
        from pymobiledevice3.services.simulate_location import DtSimulateLocation

        try:
            self._bridge.run(
                DtSimulateLocation(self._lockdown).set(point.latitude, point.longitude)
            )
        except Exception as exc:  # noqa: BLE001
            raise LocationDeviceError(
                f"設定定位失敗：{exc}。"
                "iOS < 17 需已掛載 Developer Disk Image。"
            ) from exc

    def reset_location(self) -> None:
        self._require_connected()

        try:
            self._bridge.run(self._clear_and_flush())
        except Exception as exc:  # noqa: BLE001
            raise LocationDeviceError(f"清除定位失敗：{exc}") from exc

    async def _clear_and_flush(self) -> None:
        # clear 只是單向送出停止指令；稍候片刻再斷線，確保裝置處理完畢。
        import asyncio

        from pymobiledevice3.services.simulate_location import DtSimulateLocation

        await DtSimulateLocation(self._lockdown).clear()
        await asyncio.sleep(1.5)

    def disconnect(self) -> None:
        if self._lockdown is not None and self._bridge is not None:
            try:
                self._bridge.run(self._lockdown.close())
            except Exception:  # noqa: BLE001
                pass
        if self._bridge is not None:
            self._bridge.close()
        self._lockdown = None
        self._bridge = None

    def _require_connected(self) -> None:
        if self._bridge is None or self._lockdown is None:
            raise LocationDeviceError("尚未 connect()，無法操作定位。")
