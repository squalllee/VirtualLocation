"""開發者模式啟用流程：查詢狀態、送出啟用請求、等待裝置重開機後完成第二階段確認。

iOS 16 起 Developer Mode 預設隱藏且停用，`ios_modern.py` 的 RSD tunnel／DVT 通道都
要求它已啟用。啟用分兩階段且中間跨越裝置重開機：

1. `reveal_developer_mode_option_in_ui()` 讓開關在「設定」App 中可見。
2. `enable_developer_mode(enable_post_restart=False)` 送出啟用請求，裝置隨即自動重開機。
3. 使用者重開機解鎖、輸入密碼後，裝置會顯示啟用開發者模式的確認對話框。
4. 偵測裝置重新上線（usbmux 上重新出現且 lockdown 交握成功）後，呼叫
   `enable_developer_mode_post_restart()` 送出「確定」，裝置上仍會跳出對話框待使用者按確定。

`AmfiService.enable_developer_mode(enable_post_restart=True)` 內建把步驟 2~4 包在單一
async call 裡（用 HeartbeatService 阻塞等待斷線/重連）。這裡改成三個獨立函式 + 一個可取消
的 `DeveloperModeSetupController`，讓 UI 能在步驟之間插入提示、輪詢重連進度，並讓使用者
可以取消等待。
"""
from __future__ import annotations

import asyncio
import threading
import time
from typing import Callable, Optional


class DeveloperModeSetupError(Exception):
    """開發者模式啟用流程相關錯誤。"""


def get_developer_mode_status(udid: str) -> bool:
    """查詢裝置目前是否已啟用開發者模式。"""
    return asyncio.run(_get_status(udid))


async def _get_status(udid: str) -> bool:
    from pymobiledevice3.lockdown import create_using_usbmux

    lockdown = await create_using_usbmux(serial=udid, autopair=False)
    try:
        return await lockdown.get_developer_mode_status()
    finally:
        await lockdown.close()


def request_enable_developer_mode(udid: str) -> None:
    """第一階段：揭露開發者模式開關並送出啟用請求。成功送出後裝置會自動重新開機。"""
    asyncio.run(_request_enable(udid))


async def _request_enable(udid: str) -> None:
    from pymobiledevice3.exceptions import AmfiError, DeviceHasPasscodeSetError
    from pymobiledevice3.lockdown import create_using_usbmux
    from pymobiledevice3.services.amfi import AmfiService

    lockdown = await create_using_usbmux(serial=udid, autopair=False)
    try:
        amfi = AmfiService(lockdown)
        await amfi.reveal_developer_mode_option_in_ui()
        try:
            await amfi.enable_developer_mode(enable_post_restart=False)
        except DeviceHasPasscodeSetError as exc:
            raise DeveloperModeSetupError(
                "裝置已設定密碼鎖，請先在裝置上解鎖後再試一次。"
            ) from exc
        except AmfiError as exc:
            raise DeveloperModeSetupError(f"送出啟用開發者模式請求失敗：{exc}") from exc
    finally:
        await lockdown.close()


def confirm_enable_developer_mode_post_restart(udid: str) -> None:
    """第二階段：裝置重開機、解鎖後呼叫，完成啟用（裝置上仍會跳出確認對話框待使用者按確定）。"""
    asyncio.run(_confirm_post_restart(udid))


async def _confirm_post_restart(udid: str) -> None:
    from pymobiledevice3.exceptions import DeveloperModeError
    from pymobiledevice3.lockdown import create_using_usbmux
    from pymobiledevice3.services.amfi import AmfiService

    lockdown = await create_using_usbmux(serial=udid, autopair=False)
    try:
        amfi = AmfiService(lockdown)
        try:
            await amfi.enable_developer_mode_post_restart()
        except DeveloperModeError as exc:
            raise DeveloperModeSetupError(f"完成開發者模式啟用失敗：{exc}") from exc
    finally:
        await lockdown.close()


def _is_device_present(udid: str) -> bool:
    return asyncio.run(_check_present(udid))


async def _check_present(udid: str) -> bool:
    from pymobiledevice3.usbmux import list_devices

    devices = await list_devices()
    return any(d.serial == udid and d.is_usb for d in devices)


def _can_reach_lockdown(udid: str) -> bool:
    try:
        asyncio.run(_probe_lockdown(udid))
        return True
    except Exception:  # noqa: BLE001
        return False


async def _probe_lockdown(udid: str) -> None:
    from pymobiledevice3.lockdown import create_using_usbmux

    lockdown = await create_using_usbmux(serial=udid, autopair=False)
    await lockdown.close()


class DeveloperModeSetupController:
    """在背景執行緒跑完整的開發者模式啟用流程；UI 透過回呼取得進度並可 cancel()。

    回呼可能在背景執行緒被呼叫，UI 端需自行轉回主執行緒（比照 LocationController）。
    """

    def __init__(self, udid: str) -> None:
        self._udid = udid
        self._thread: Optional[threading.Thread] = None
        self._cancel_event = threading.Event()

        self.on_status: Optional[Callable[[str], None]] = None
        self.on_awaiting_restart: Optional[Callable[[], None]] = None
        self.on_already_enabled: Optional[Callable[[], None]] = None
        self.on_done: Optional[Callable[[], None]] = None
        self.on_cancelled: Optional[Callable[[], None]] = None
        self.on_error: Optional[Callable[[Exception], None]] = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            raise RuntimeError("開發者模式啟用流程已在執行中。")
        self._cancel_event.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def cancel(self) -> None:
        self._cancel_event.set()

    def _emit_status(self, text: str) -> None:
        if self.on_status is not None:
            self.on_status(text)

    def _run(self) -> None:
        try:
            self._emit_status("檢查目前開發者模式狀態...")
            if get_developer_mode_status(self._udid):
                self._emit_status("開發者模式已啟用。")
                if self.on_already_enabled is not None:
                    self.on_already_enabled()
                return

            self._emit_status("送出啟用開發者模式請求...")
            request_enable_developer_mode(self._udid)
            if self._cancel_event.is_set():
                self._finish_cancelled()
                return

            if self.on_awaiting_restart is not None:
                self.on_awaiting_restart()

            self._emit_status("等待裝置重新開機...")
            self._wait_for_disconnect()
            if self._cancel_event.is_set():
                self._finish_cancelled()
                return

            self._emit_status("等待裝置重新上線（請於裝置解鎖並輸入密碼）...")
            self._wait_for_reconnect()
            if self._cancel_event.is_set():
                self._finish_cancelled()
                return

            self._emit_status("完成開發者模式啟用（第二階段確認）...")
            confirm_enable_developer_mode_post_restart(self._udid)

            self._emit_status("開發者模式已啟用完成，請在裝置上點擊「確定」。")
            if self.on_done is not None:
                self.on_done()
        except Exception as exc:  # noqa: BLE001
            if self.on_error is not None:
                self.on_error(exc)

    def _finish_cancelled(self) -> None:
        self._emit_status("已取消。")
        if self.on_cancelled is not None:
            self.on_cancelled()

    def _wait_for_disconnect(self, timeout: float = 30.0, poll_interval: float = 1.0) -> None:
        # 重開機通常會讓裝置從 usbmux 消失一小段時間；若逾時仍偵測到裝置在線（重開機
        # 比預期快，或還沒真的斷線），就直接進到下一步靠 lockdown 交握確認狀態。
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self._cancel_event.wait(poll_interval):
                return
            if not _is_device_present(self._udid):
                return

    def _wait_for_reconnect(self, poll_interval: float = 2.0) -> None:
        # 使用者解鎖、輸入密碼所需時間無法預估，因此無逾時，只能靠使用者取消。
        while not self._cancel_event.is_set():
            if _is_device_present(self._udid) and _can_reach_lockdown(self._udid):
                return
            if self._cancel_event.wait(poll_interval):
                return
