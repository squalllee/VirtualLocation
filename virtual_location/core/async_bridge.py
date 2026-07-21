"""同步 ↔ 非同步橋接。

pymobiledevice3 9.x 的 API 幾乎全為 async，但本專案對外（介面 / UI / controller）
維持同步以保持簡單。此橋接在背景執行緒跑一個常駐的 asyncio event loop，讓同步端能
安全地送出 coroutine 並等待結果。

用常駐 loop（而非每次 asyncio.run）的原因：iOS 裝置連線（lockdown / 未來的 RSD
tunnel）是有狀態的，其內部 socket 綁定在建立它的 loop 上，必須在同一個 loop 重複使用。
"""
from __future__ import annotations

import asyncio
import threading
from typing import Any, Coroutine, TypeVar

T = TypeVar("T")


class AsyncBridge:
    def __init__(self) -> None:
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(
            target=self._loop.run_forever, name="virtual-location-aio", daemon=True
        )
        self._thread.start()

    def run(self, coro: Coroutine[Any, Any, T]) -> T:
        """在背景 loop 執行 coroutine 並同步等待其結果。"""
        return asyncio.run_coroutine_threadsafe(coro, self._loop).result()

    def close(self) -> None:
        """停止背景 loop 並回收執行緒。可重複呼叫。"""
        if not self._loop.is_closed():
            self._loop.call_soon_threadsafe(self._loop.stop)
            self._thread.join()
            self._loop.close()
