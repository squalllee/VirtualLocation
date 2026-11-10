"""Qt 訊號集中定義：LocationController 的回呼在背景執行緒被呼叫，
必須透過訊號送回主執行緒才能安全更新畫面元件（Qt 跨執行緒訊號預設走 QueuedConnection）。
"""
from __future__ import annotations

from PySide6.QtCore import QObject, Signal


class AppSignals(QObject):
    devices_ready = Signal(object)     # list[DeviceInfo]
    route_ready = Signal(object, str)  # (list[list[GeoPoint]] 各段路線, 描述文字)
    waypoint_candidates_ready = Signal(object)  # list[list[PlaceCandidate]]，依輸入點順序排列
    start_candidates_ready = Signal(object)    # 「定位到起點」流程的候選 list[PlaceCandidate]
    locate_done = Signal(bool, str)            # (成功與否, 訊息)
    route_failed = Signal(str)
    point_changed = Signal(float, float)
    route_point_changed = Signal(float, float)  # 路線播放發出的定位點；與鍵盤移動分流，用於記錄最後在路線上的位置
    reset_done = Signal(bool, str)         # (成功與否, 訊息)
    error = Signal(str)
    finished = Signal()
    log = Signal(str)

    dev_mode_status = Signal(str)          # 開發者模式啟用流程的階段訊息
    dev_mode_awaiting_restart = Signal()   # 已送出啟用請求，裝置即將重新開機
    dev_mode_already_enabled = Signal()
    dev_mode_done = Signal()
    dev_mode_cancelled = Signal()
    dev_mode_error = Signal(str)

    keyboard_candidates_ready = Signal(object)  # 鍵盤移動起點解析完成的候選 list[PlaceCandidate]
    keyboard_move_error = Signal(str)           # 鍵盤移動專用錯誤，跟路線播放的 error 分開避免互相干擾
    keyboard_controller_error = Signal(object, str)
    keyboard_stopped = Signal(object)

    route_replanned = Signal(object)  # 偏離路線重新規劃完成的各段路線 list[list[GeoPoint]]
    route_replan_failed = Signal(str)
