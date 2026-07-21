"""裝置偵測：列出 USB 連接的 iOS 裝置，並依 iOS 版本判斷 DeviceType。"""
from __future__ import annotations

import asyncio

from ..core.interfaces import IDeviceDetector
from ..core.models import DeviceInfo, DeviceType

# iOS 17 起，simulatelocation 舊服務被移除，需改走 RSD tunnel。
_MODERN_MAJOR_THRESHOLD = 17


def _classify(os_version: str) -> DeviceType:
    """依主版本號決定走 legacy 還是 modern 協定。"""
    try:
        major = int(os_version.split(".", 1)[0])
    except (ValueError, AttributeError):
        return DeviceType.UNKNOWN
    return DeviceType.IOS_MODERN if major >= _MODERN_MAJOR_THRESHOLD else DeviceType.IOS_LEGACY


class UsbmuxDeviceDetector(IDeviceDetector):
    """透過 pymobiledevice3 的 usbmux 列出裝置。"""

    def scan(self) -> list[DeviceInfo]:
        # pymobiledevice3 9.x 為 async；掃描是一次性動作，用 asyncio.run 即可。
        return asyncio.run(self._scan())

    async def _scan(self) -> list[DeviceInfo]:
        # 延遲匯入，讓沒裝 pymobiledevice3 時仍能載入其他模組。
        from pymobiledevice3.lockdown import create_using_usbmux
        from pymobiledevice3.usbmux import list_devices

        results: list[DeviceInfo] = []
        for mux_device in await list_devices():
            # 只處理 USB 連線（排除 Wi-Fi 配對的裝置）。
            if not mux_device.is_usb:
                continue

            udid = mux_device.serial
            lockdown = None
            try:
                lockdown = await create_using_usbmux(serial=udid, autopair=False)
                os_version = lockdown.product_version
                name = lockdown.all_values.get("DeviceName") or "iOS Device"
            except Exception:
                # 裝置未信任 / 未解鎖時仍列出，型別標 UNKNOWN。
                os_version = ""
                name = "iOS Device (未配對?)"
            finally:
                if lockdown is not None:
                    try:
                        await lockdown.close()
                    except Exception:
                        pass

            results.append(
                DeviceInfo(
                    udid=udid,
                    name=str(name),
                    os_version=os_version,
                    device_type=_classify(os_version),
                )
            )
        return results
