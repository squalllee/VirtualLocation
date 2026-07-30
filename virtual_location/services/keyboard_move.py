"""鍵盤方向鍵即時移動：在背景執行緒上持有裝置連線，依序處理 UI 送來的移動請求。

跟 LocationController 不同的地方在於它消耗的不是既定序列，而是被動等待方向鍵事件；
move() 只保留「最新方向」，避免按鍵重複觸發（OS auto-repeat）或使用者按得比裝置回應快時，
待處理的移動堆積成一長串排隊指令。每次移動的距離與間隔都換算自「速度 (km/hr)」設定
（跟路線播放的 tick 邏輯一致），讓鍵盤移動的速度感跟目前選擇的步行/單車速度相符，
不會因為按鍵頻率或裝置回應快慢而變得忽快忽慢。
"""
from __future__ import annotations

import threading
from typing import Callable, Optional

from ..core.geo_math import destination_point
from ..core.interfaces import ILocationDevice
from ..core.models import GeoPoint

# 方位角：0=正北、90=正東、180=正南、270=正西。
_BEARINGS = {"up": 0.0, "right": 90.0, "down": 180.0, "left": 270.0}


class KeyboardMoveController:
    """UI 呼叫 start()/move()/stop()；裝置的 connect/disconnect 生命週期由這個類別管理。"""

    def __init__(self, device: ILocationDevice, speed_kmh: float, tick_seconds: float = 1.0) -> None:
        self._device = device
        self._tick_seconds = tick_seconds
        # 換算成「每個 tick 前進的距離」，跟 GpxRouteStrategy 依速度插值的算法一致。
        self._step_m = speed_kmh * 1000.0 / 3600.0 * tick_seconds
        self._position: Optional[GeoPoint] = None

        self._lock = threading.Lock()
        self._pending_direction: Optional[str] = None
        self._wake = threading.Event()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

        self.on_point: Optional[Callable[[GeoPoint], None]] = None
        self.on_error: Optional[Callable[[Exception], None]] = None

    def start(self, initial: GeoPoint) -> None:
        self._position = initial
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def move(self, direction: str) -> None:
        """由按鍵事件呼叫；立即回傳，不等待裝置回應。"""
        with self._lock:
            self._pending_direction = direction
        self._wake.set()

    def stop(self, timeout: Optional[float] = 10.0) -> None:
        self._stop_event.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout)

    def _run(self) -> None:
        # 連線刻意不在正常結束 / stop() 時關閉：iOS 的模擬定位通道一旦斷線，裝置就會
        # 立刻恢復真實 GPS，因此連線的生命週期改由呼叫端（UI）跨動作持有，這裡只在
        # 發生例外時才收尾斷線。
        try:
            if not self._device.is_connected:
                self._device.connect()
            while not self._stop_event.is_set():
                self._wake.wait()
                self._wake.clear()
                if self._stop_event.is_set():
                    return
                with self._lock:
                    direction = self._pending_direction
                    self._pending_direction = None
                if direction is None:
                    continue
                new_point = destination_point(self._position, _BEARINGS[direction], self._step_m)
                self._device.set_location(new_point)
                self._position = new_point
                if self.on_point is not None:
                    self.on_point(new_point)
                # 節流到跟路線播放一樣的 tick 間隔：即使按鍵觸發得再快，移動速度也只會等於
                # 目前設定的步行/單車速度，方向仍可在等待期間被下一次 move() 更新成最新的。
                if self._stop_event.wait(self._tick_seconds):
                    return
        except Exception as exc:  # noqa: BLE001
            try:
                self._device.disconnect()
            except Exception:  # noqa: BLE001
                pass
            if self.on_error is not None:
                self.on_error(exc)
