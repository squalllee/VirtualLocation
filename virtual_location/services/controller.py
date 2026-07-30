"""在背景執行緒依 IMovementStrategy 持續呼叫裝置的 set_location，直到結束或被停止。"""
from __future__ import annotations

import threading
from typing import Callable, Optional

from ..core.interfaces import ILocationDevice, IMovementStrategy
from ..core.models import GeoPoint


class LocationController:
    """UI 與裝置之間的協調者：擁有背景執行緒，UI 只需 start()/stop() 並訂閱回呼。"""

    def __init__(
        self,
        device: ILocationDevice,
        strategy: IMovementStrategy,
        tick_seconds: float = 1.0,
    ) -> None:
        self._device = device
        self._strategy = strategy
        self._tick_seconds = tick_seconds
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

        # UI 透過這些回呼取得進度；可能在背景執行緒被呼叫，UI 端需自行轉回主執行緒。
        self.on_point: Optional[Callable[[GeoPoint], None]] = None
        self.on_error: Optional[Callable[[Exception], None]] = None
        self.on_finished: Optional[Callable[[], None]] = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            raise RuntimeError("controller 已在執行中。")
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self, timeout: Optional[float] = 10.0) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout)

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def _run(self) -> None:
        # 連線刻意不在正常結束 / stop() 時關閉：iOS 的模擬定位通道一旦斷線，裝置就會
        # 立刻恢復真實 GPS，因此連線的生命週期改由呼叫端（UI）跨動作持有，這裡只在
        # 發生例外時才收尾斷線。
        try:
            if not self._device.is_connected:
                self._device.connect()
            for point in self._strategy.generate():
                if self._stop_event.is_set():
                    return
                self._device.set_location(point)
                if self.on_point is not None:
                    self.on_point(point)
                # 可中斷的等待：stop() 呼叫時能立刻醒來，不用等滿一個 tick。
                if self._stop_event.wait(self._tick_seconds):
                    return
            if self.on_finished is not None:
                self.on_finished()
        except Exception as exc:  # noqa: BLE001
            try:
                self._device.disconnect()
            except Exception:  # noqa: BLE001
                pass
            if self.on_error is not None:
                self.on_error(exc)
