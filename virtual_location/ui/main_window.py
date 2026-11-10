"""主視窗：選裝置後，用「起點/終點 + OSRM 規劃」取得路線，設定速度後沿路線移動。
"""
from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWebEngineCore import QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from ..core.factory import DeviceFactory, UnsupportedDeviceError
from ..core.geo_math import remaining_polyline
from ..core.interfaces import ILocationDevice
from ..core.models import DeviceInfo, GeoPoint
from ..services.controller import LocationController
from ..services.detector import UsbmuxDeviceDetector
from ..services.developer_mode import DeveloperModeSetupController
from ..services.geocoder import GeocodeError, PlaceCandidate, resolve_candidates
from ..services.keyboard_move import KeyboardMoveController
from ..services.routing import RoutingError, plan_route_segments, route_distance_m
from ..strategies.route import GpxRouteStrategy
from .point_picker_dialog import PointPickerDialog
from .signals import AppSignals

_TICK_SECONDS = 1.0  # 發送定位的間隔；縮短只會增加點密度，不影響實際移動所需時間。

_OSRM_PROFILES = [("步行", "foot"), ("單車", "bike")]
_DEFAULT_SPEED_KMH = {"foot": 3.0, "bike": 18.0}
_START_LOCATIONS = [
    ("家", "24.195298513888904,120.70670552296069"),
    ("公司", "24.188839327013103,120.70848751720396"),
]
# 模擬 GPS 抖動幅度（公尺）：此值為長期漂移標準差，極端時最多甩到 3 倍。
# 取自一般人手持手機的實際定位誤差（開闊環境水平誤差約 2–4 m）；
# 單車因速度較快、震動與多路徑變化較大，取值略大於步行。
_GPS_JITTER_M = {"foot": 3.0, "bike": 4.0}

_MAP_HTML_PATH = Path(__file__).parent / "map_view.html"

# 鍵盤即時移動：方向鍵 → KeyboardMoveController 的方向字串（上=北、右=東、下=南、左=西）。
_ARROW_KEY_DIRECTIONS = {
    Qt.Key.Key_Up: "up",
    Qt.Key.Key_Right: "right",
    Qt.Key.Key_Down: "down",
    Qt.Key.Key_Left: "left",
}


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Virtual Location")

        self._signals = AppSignals()
        self._devices: list[DeviceInfo] = []
        self._route_segments: list[list[GeoPoint]] = []  # 各段路線（點 i → 點 i+1）
        self._route_points: Optional[list[GeoPoint]] = None  # 全程串接後的點（給地圖與「一口氣走完」模式用）
        self._waypoint_labels: list[str] = []  # 各輸入點解析出的顯示名稱，供「抵達中繼點」提示用
        self._waypoint_points: list[GeoPoint] = []  # 各輸入點解析出的座標，供地圖圖釘標示用
        self._current_segment_index = 0
        self._controller: Optional[LocationController] = None
        self._waypoint_rows: list[dict] = []
        self._map_ready = False
        self._map_pending_calls: list[str] = []
        self._dev_mode_controller: Optional[DeveloperModeSetupController] = None
        # 跨「定位到起點」「路線播放」「鍵盤移動」共用的同一條裝置連線：iOS 的模擬定位
        # 通道一旦斷線就會恢復真實 GPS，所以連線要一直維持到使用者按「重設定位」或關閉
        # 程式為止，不能每個動作做完就斷線。
        self._device: Optional[ILocationDevice] = None
        self._keyboard_controller: Optional[KeyboardMoveController] = None
        self._current_position: Optional[GeoPoint] = None  # 裝置目前的模擬定位，供鍵盤移動接續使用
        # 路線播放時最後一次落在路線上的位置；鍵盤移動偏離路線後，用它判斷當時走到哪一段，
        # 才能重新規劃時只經過「尚未走到」的中繼點，而不是全部重走或直接抄捷徑到終點。
        self._last_route_position: Optional[GeoPoint] = None
        self._pending_replan_callback: Optional[
            Callable[[list[list[GeoPoint]]], None]
        ] = None

        self._build_ui()
        self._connect_signals()
        self._refresh_devices()

    # ---------- UI 組裝 ----------
    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)

        device_row = QHBoxLayout()
        device_row.addWidget(QLabel("裝置:"))
        self.device_combo = QComboBox()
        device_row.addWidget(self.device_combo, 1)
        self.refresh_btn = QPushButton("重新掃描")
        device_row.addWidget(self.refresh_btn)
        self.dev_mode_btn = QPushButton("啟用開發者模式")
        self.dev_mode_btn.setToolTip("檢查裝置的開發者模式狀態，未啟用時送出啟用請求並引導完成重開機後的確認")
        device_row.addWidget(self.dev_mode_btn)
        layout.addLayout(device_row)

        # --- 路線規劃（OSRM）---
        plan_group = QGroupBox("路線規劃（OSRM，輸入地名或「緯度,經度」，可新增多個中繼點）")
        plan_layout = QVBoxLayout(plan_group)

        self.waypoints_layout = QVBoxLayout()
        plan_layout.addLayout(self.waypoints_layout)
        self._add_waypoint_row()
        self._add_waypoint_row("例：台北101")

        waypoint_btn_row = QHBoxLayout()
        self.add_waypoint_btn = QPushButton("+ 新增點")
        self.add_waypoint_btn.clicked.connect(lambda: self._add_waypoint_row())
        waypoint_btn_row.addWidget(self.add_waypoint_btn)
        waypoint_btn_row.addStretch(1)
        self.locate_btn = QPushButton("定位到起點")
        self.locate_btn.setToolTip("將裝置的模擬定位直接設到第一個點（起點）")
        waypoint_btn_row.addWidget(self.locate_btn)
        plan_layout.addLayout(waypoint_btn_row)

        plan_btn_row = QHBoxLayout()
        plan_btn_row.addWidget(QLabel("交通方式:"))
        self.profile_combo = QComboBox()
        for label, _profile in _OSRM_PROFILES:
            self.profile_combo.addItem(label)
        self.profile_combo.setCurrentIndex(1)
        plan_btn_row.addWidget(self.profile_combo)
        plan_btn_row.addStretch(1)
        self.plan_btn = QPushButton("規劃路線")
        plan_btn_row.addWidget(self.plan_btn)
        plan_layout.addLayout(plan_btn_row)

        layout.addWidget(plan_group)

        self.route_label = QLabel("尚未取得路線")
        layout.addWidget(self.route_label)

        # --- 地圖顯示（Leaflet + OpenStreetMap，免費、無需 API 金鑰）---
        self.map_view = QWebEngineView()
        self.map_view.setMinimumHeight(200)
        # map_view.html 以 file:// 載入，但需連到 unpkg.com 抓 Leaflet 函式庫、
        # 連到 OSM 抓圖磚；Chromium 預設會擋本機頁面存取遠端資源，需明確開放。
        self.map_view.settings().setAttribute(
            QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True
        )
        self.map_view.loadFinished.connect(self._on_map_load_finished)
        self.map_view.load(QUrl.fromLocalFile(str(_MAP_HTML_PATH)))
        layout.addWidget(self.map_view, 2)

        # --- 播放參數 ---
        opt_row = QHBoxLayout()
        opt_row.addWidget(QLabel("速度 (km/hr):"))
        self.speed_spin = QDoubleSpinBox()
        self.speed_spin.setRange(0.1, 300.0)
        self.speed_spin.setDecimals(1)
        initial_profile = _OSRM_PROFILES[self.profile_combo.currentIndex()][1]
        self.speed_spin.setValue(_DEFAULT_SPEED_KMH[initial_profile])
        opt_row.addWidget(self.speed_spin)
        opt_row.addStretch(1)
        layout.addLayout(opt_row)

        # --- 播放模式：多個點時，選擇一口氣走完還是每個點都停下來詢問 ---
        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("播放模式:"))
        self.mode_all_radio = QRadioButton("一口氣走完全程")
        self.mode_confirm_radio = QRadioButton("每個點都停下來詢問")
        self.mode_all_radio.setChecked(True)
        self._mode_button_group = QButtonGroup(self)
        self._mode_button_group.addButton(self.mode_all_radio)
        self._mode_button_group.addButton(self.mode_confirm_radio)
        mode_row.addWidget(self.mode_all_radio)
        mode_row.addWidget(self.mode_confirm_radio)
        mode_row.addStretch(1)
        layout.addLayout(mode_row)

        # --- 鍵盤即時移動：以「起點」欄位為初始位置，按方向鍵即時移動模擬定位 ---
        # 移動速度沿用上方「速度 (km/hr)」設定（隨「交通方式」步行/單車切換），不再另外設定步幅，
        # 避免鍵盤移動的速度跟路線播放的速度感不一致。
        keyboard_group = QGroupBox("鍵盤即時移動")
        keyboard_layout = QHBoxLayout(keyboard_group)
        keyboard_layout.addWidget(QLabel("以「起點」欄位為初始位置；速度依上方「速度 (km/hr)」；方向鍵：↑北 ↓南 ←西 →東"))
        keyboard_layout.addStretch(1)
        self.keyboard_move_btn = QPushButton("開始鍵盤移動")
        keyboard_layout.addWidget(self.keyboard_move_btn)
        layout.addWidget(keyboard_group)

        ctl_row = QHBoxLayout()
        self.start_btn = QPushButton("開始移動")
        ctl_row.addWidget(self.start_btn)
        self.stop_btn = QPushButton("停止")
        self.stop_btn.setEnabled(False)
        ctl_row.addWidget(self.stop_btn)
        self.reset_btn = QPushButton("重設定位")
        self.reset_btn.setToolTip("清除模擬定位，恢復裝置真實 GPS")
        ctl_row.addWidget(self.reset_btn)
        layout.addLayout(ctl_row)

        status_row = QHBoxLayout()
        self.status_label = QLabel("狀態：閒置")
        status_row.addWidget(self.status_label)
        self.position_label = QLabel("目前座標：--")
        status_row.addWidget(self.position_label)
        status_row.addStretch(1)
        layout.addLayout(status_row)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumHeight(100)
        layout.addWidget(self.log_view)

        self.resize(560, 640)

    # ---------- 多點路線：動態新增/刪除點的輸入列 ----------
    def _add_waypoint_row(self, placeholder: str = "") -> None:
        row_widget = QWidget()
        row_layout = QHBoxLayout(row_widget)
        row_layout.setContentsMargins(0, 0, 0, 0)

        label = QLabel()
        row_layout.addWidget(label)
        is_start = not self._waypoint_rows
        if is_start:
            input_widget = QComboBox()
            input_widget.setEditable(True)
            input_widget.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
            for name, coordinates in _START_LOCATIONS:
                input_widget.addItem(name, coordinates)
            input_widget.setToolTip("可選擇家／公司，或直接輸入「緯度,經度」")
        else:
            input_widget = QLineEdit()
            if placeholder:
                input_widget.setPlaceholderText(placeholder)
        row_layout.addWidget(input_widget, 1)
        picker_btn = QPushButton("選點")
        picker_btn.setToolTip("從點位資料庫（sqlite）選擇類別、名稱後，在地圖上點選一個點位帶回座標")
        if isinstance(input_widget, QLineEdit):
            picker_btn.clicked.connect(lambda: self._open_point_picker(input_widget))
        row_layout.addWidget(picker_btn)
        remove_btn = QPushButton("刪除")
        remove_btn.clicked.connect(lambda: self._remove_waypoint_row(row_widget))
        row_layout.addWidget(remove_btn)

        self.waypoints_layout.addWidget(row_widget)
        self._waypoint_rows.append(
            {
                "widget": row_widget,
                "label": label,
                "input": input_widget,
                "picker_btn": picker_btn,
                "remove_btn": remove_btn,
            }
        )
        self._relabel_waypoint_rows()

    def _remove_waypoint_row(self, row_widget: QWidget) -> None:
        if len(self._waypoint_rows) <= 2:
            QMessageBox.information(self, "無法刪除", "至少需要保留起點與終點兩個點。")
            return
        idx = next(i for i, r in enumerate(self._waypoint_rows) if r["widget"] is row_widget)
        if idx == 0:
            QMessageBox.information(self, "無法刪除", "起點需保留家／公司的下拉選項。")
            return
        row = self._waypoint_rows.pop(idx)
        self.waypoints_layout.removeWidget(row["widget"])
        row["widget"].deleteLater()
        self._relabel_waypoint_rows()

    def _relabel_waypoint_rows(self) -> None:
        n = len(self._waypoint_rows)
        for i, row in enumerate(self._waypoint_rows):
            if i == 0:
                text = "起點:"
            elif i == n - 1:
                text = "終點:"
            else:
                text = f"第 {i + 1} 點:"
            row["label"].setText(text)
            row["remove_btn"].setEnabled(i > 0 and n > 2)
            row["picker_btn"].setVisible(i > 0)

    def _open_point_picker(self, edit: QLineEdit) -> None:
        dialog = PointPickerDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            point = dialog.selected_point()
            if point is not None:
                edit.setText(f"{point.latitude:.6f},{point.longitude:.6f}")

    def _waypoint_texts(self) -> list[str]:
        texts: list[str] = []
        for row in self._waypoint_rows:
            input_widget = row["input"]
            if isinstance(input_widget, QComboBox):
                current_text = input_widget.currentText().strip()
                selected_coordinates = next(
                    (
                        input_widget.itemData(i)
                        for i in range(input_widget.count())
                        if input_widget.itemText(i) == current_text
                    ),
                    None,
                )
                text = (
                    str(selected_coordinates)
                    if selected_coordinates is not None
                    else current_text
                )
                texts.append(text.strip())
            else:
                texts.append(input_widget.text().strip())
        return texts

    @staticmethod
    def _waypoint_prompt_label(index: int, total: int) -> str:
        if index == 0:
            return "起點"
        if index == total - 1:
            return "終點"
        return f"第 {index + 1} 個點"

    def _connect_signals(self) -> None:
        self.refresh_btn.clicked.connect(self._refresh_devices)
        self.plan_btn.clicked.connect(self._plan_route)
        self.start_btn.clicked.connect(self._start)
        self.stop_btn.clicked.connect(self._stop)
        self.reset_btn.clicked.connect(self._reset_location)
        self.locate_btn.clicked.connect(self._locate_to_start)
        self.dev_mode_btn.clicked.connect(self._toggle_developer_mode_setup)
        self.profile_combo.currentIndexChanged.connect(self._on_profile_changed)
        self.keyboard_move_btn.clicked.connect(self._toggle_keyboard_move)

        self._signals.devices_ready.connect(self._on_devices_ready)
        self._signals.waypoint_candidates_ready.connect(self._on_waypoint_candidates)
        self._signals.route_ready.connect(self._on_route_ready)
        self._signals.route_failed.connect(self._on_route_failed)
        self._signals.point_changed.connect(self._on_point_changed)
        self._signals.route_point_changed.connect(self._on_route_point_changed)
        self._signals.reset_done.connect(self._on_reset_done)
        self._signals.start_candidates_ready.connect(self._on_start_candidates)
        self._signals.locate_done.connect(self._on_locate_done)
        self._signals.error.connect(self._on_error)
        self._signals.finished.connect(self._on_finished)
        self._signals.log.connect(self._append_log)

        self._signals.dev_mode_status.connect(self._on_dev_mode_status)
        self._signals.dev_mode_awaiting_restart.connect(self._on_dev_mode_awaiting_restart)
        self._signals.dev_mode_already_enabled.connect(self._on_dev_mode_already_enabled)
        self._signals.dev_mode_done.connect(self._on_dev_mode_done)
        self._signals.dev_mode_cancelled.connect(self._on_dev_mode_cancelled)
        self._signals.dev_mode_error.connect(self._on_dev_mode_error)

        self._signals.keyboard_candidates_ready.connect(self._on_keyboard_candidates)
        self._signals.keyboard_move_error.connect(self._on_keyboard_move_error)
        self._signals.keyboard_controller_error.connect(self._on_keyboard_controller_error)
        self._signals.keyboard_stopped.connect(self._on_keyboard_stopped)

        self._signals.route_replanned.connect(self._on_route_replanned)
        self._signals.route_replan_failed.connect(self._on_route_replan_failed)

    # ---------- 交通方式 ----------
    def _on_profile_changed(self, index: int) -> None:
        if 0 <= index < len(_OSRM_PROFILES):
            self.speed_spin.setValue(_DEFAULT_SPEED_KMH[_OSRM_PROFILES[index][1]])

    # ---------- 地圖（Leaflet，跑在 QWebEngineView 內）----------
    # 頁面載入是非同步的；載入完成前呼叫 JS 會靜默失敗，因此未就緒時先排入佇列，
    # 待 loadFinished 觸發後統一補送，確保路線/標記不會因時序而遺漏。
    def _on_map_load_finished(self, ok: bool) -> None:
        self._map_ready = ok
        if not ok:
            self._append_log("地圖載入失敗（可能是網路無法連到 OpenStreetMap 圖磚）。")
            return
        for script in self._map_pending_calls:
            self.map_view.page().runJavaScript(script)
        self._map_pending_calls.clear()

    def _map_run_js(self, script: str) -> None:
        if self._map_ready:
            self.map_view.page().runJavaScript(script)
        else:
            self._map_pending_calls.append(script)

    def _map_set_route(self, points: list[GeoPoint]) -> None:
        coords = [[p.latitude, p.longitude] for p in points]
        self._map_run_js(f"setRoute({json.dumps(coords)});")

    def _map_update_marker(self, lat: float, lon: float) -> None:
        self._map_run_js(f"updateMarker({lat}, {lon});")

    def _map_clear_marker(self) -> None:
        self._map_run_js("clearMarker();")

    def _map_set_waypoints(self, points: list[GeoPoint], labels: list[str]) -> None:
        coords = [[p.latitude, p.longitude] for p in points]
        self._map_run_js(f"setWaypoints({json.dumps(coords)}, {json.dumps(labels)});")

    # ---------- 裝置掃描 ----------
    def _refresh_devices(self) -> None:
        self._append_log("掃描裝置中...")

        def worker() -> None:
            try:
                devices = UsbmuxDeviceDetector().scan()
            except Exception as exc:  # noqa: BLE001
                detail = str(exc) or type(exc).__name__
                self._signals.log.emit(f"掃描失敗：{detail}")
                return
            self._signals.devices_ready.emit(devices)

        threading.Thread(target=worker, daemon=True).start()

    def _on_devices_ready(self, devices: list[DeviceInfo]) -> None:
        self._devices = devices
        self.device_combo.clear()
        for d in devices:
            self.device_combo.addItem(f"{d.name} [{d.os_version}] ({d.device_type.name})")
        self._append_log(f"偵測到 {len(devices)} 台裝置。")

    # ---------- 開發者模式啟用 ----------
    # 流程橫跨裝置重開機：送出啟用請求後，裝置需使用者手動解鎖並輸入密碼，
    # 因此用 DeveloperModeSetupController 在背景執行緒輪詢，UI 只負責顯示進度與可取消。
    def _toggle_developer_mode_setup(self) -> None:
        if self._dev_mode_controller is not None:
            self._dev_mode_controller.cancel()
            return

        idx = self.device_combo.currentIndex()
        if idx < 0 or idx >= len(self._devices):
            QMessageBox.warning(self, "尚未選擇裝置", "請先選擇裝置。")
            return
        info = self._devices[idx]

        controller = DeveloperModeSetupController(info.udid)
        controller.on_status = lambda text: self._signals.dev_mode_status.emit(text)
        controller.on_awaiting_restart = lambda: self._signals.dev_mode_awaiting_restart.emit()
        controller.on_already_enabled = lambda: self._signals.dev_mode_already_enabled.emit()
        controller.on_done = lambda: self._signals.dev_mode_done.emit()
        controller.on_cancelled = lambda: self._signals.dev_mode_cancelled.emit()
        controller.on_error = lambda e: self._signals.dev_mode_error.emit(str(e))
        self._dev_mode_controller = controller

        self.dev_mode_btn.setText("取消啟用開發者模式")
        self.refresh_btn.setEnabled(False)
        self.device_combo.setEnabled(False)
        controller.start()

    def _reset_dev_mode_ui(self) -> None:
        self._dev_mode_controller = None
        self.dev_mode_btn.setText("啟用開發者模式")
        self.refresh_btn.setEnabled(True)
        self.device_combo.setEnabled(True)

    def _on_dev_mode_status(self, text: str) -> None:
        self._append_log(f"[開發者模式] {text}")

    def _on_dev_mode_awaiting_restart(self) -> None:
        QMessageBox.information(
            self,
            "即將重新開機",
            "裝置即將重新開機，重開機解鎖後請輸入密碼以完成啟用開發者模式。",
        )

    def _on_dev_mode_already_enabled(self) -> None:
        self._append_log("開發者模式已啟用，無需操作。")
        self._reset_dev_mode_ui()

    def _on_dev_mode_done(self) -> None:
        QMessageBox.information(
            self,
            "開發者模式",
            "已送出啟用開發者模式的確認，請在裝置上點擊「確定」以完成最後步驟。",
        )
        self._reset_dev_mode_ui()
        self._refresh_devices()

    def _on_dev_mode_cancelled(self) -> None:
        self._append_log("已取消開發者模式啟用流程。")
        self._reset_dev_mode_ui()

    def _on_dev_mode_error(self, message: str) -> None:
        self._append_log(f"開發者模式啟用失敗：{message}")
        QMessageBox.warning(self, "開發者模式啟用失敗", message)
        self._reset_dev_mode_ui()

    # ---------- OSRM 路線規劃 ----------
    # 兩階段：先在背景依序查每個點的候選地點；地名有歧義時（例：「台中捷運公司」
    # 第一筆其實是台北捷運公司）回到主執行緒讓使用者逐一挑選，確認後才向 OSRM 規劃。
    def _plan_route(self) -> None:
        texts = self._waypoint_texts()
        if any(not t for t in texts):
            QMessageBox.warning(self, "輸入不完整", "請輸入每個點的地名或「緯度,經度」。")
            return
        if len(texts) < 2:
            QMessageBox.warning(self, "點數不足", "至少需要起點與終點兩個點。")
            return

        self.plan_btn.setEnabled(False)
        self._append_log(f"解析 {len(texts)} 個點：{' → '.join(texts)} ...")

        def worker() -> None:
            try:
                all_candidates = [resolve_candidates(t) for t in texts]
                self._signals.waypoint_candidates_ready.emit(all_candidates)
            except GeocodeError as exc:
                self._signals.route_failed.emit(str(exc))
            except Exception as exc:  # noqa: BLE001
                self._signals.route_failed.emit(f"未預期的錯誤：{exc}")

        threading.Thread(target=worker, daemon=True).start()

    def _on_waypoint_candidates(self, all_candidates: list[list[PlaceCandidate]]) -> None:
        chosen: list[PlaceCandidate] = []
        for i, candidates in enumerate(all_candidates):
            label = self._waypoint_prompt_label(i, len(all_candidates))
            picked = self._pick_candidate(label, candidates)
            if picked is None:
                self.plan_btn.setEnabled(True)
                self._append_log("已取消路線規劃。")
                return
            chosen.append(picked)

        self._waypoint_labels = [c.display_name for c in chosen]
        for i, c in enumerate(chosen):
            label = self._waypoint_prompt_label(i, len(chosen))
            self._append_log(f"{label}：{c.display_name}")

        points = [c.point for c in chosen]
        self._waypoint_points = points
        profile = _OSRM_PROFILES[self.profile_combo.currentIndex()][1]

        def worker() -> None:
            try:
                segments = plan_route_segments(points, profile=profile)
                total_points = sum(len(seg) for seg in segments)
                total_km = sum(route_distance_m(seg) for seg in segments) / 1000.0
                desc = (
                    f"OSRM 路線：{len(points)} 個點、{len(segments)} 段、"
                    f"共 {total_points} 個座標點，全長約 {total_km:.2f} km"
                )
                self._signals.route_ready.emit(segments, desc)
            except RoutingError as exc:
                self._signals.route_failed.emit(str(exc))
            except Exception as exc:  # noqa: BLE001
                self._signals.route_failed.emit(f"未預期的錯誤：{exc}")

        threading.Thread(target=worker, daemon=True).start()

    def _pick_candidate(
        self, label: str, candidates: list[PlaceCandidate]
    ) -> Optional[PlaceCandidate]:
        """單一候選直接採用；多筆候選跳出選單讓使用者確認。取消回傳 None。"""
        if len(candidates) == 1:
            return candidates[0]
        names = [c.display_name for c in candidates]
        choice, ok = QInputDialog.getItem(
            self, f"選擇{label}", f"「{label}」有多筆符合的地點，請選擇：", names, 0, False
        )
        if not ok:
            return None
        return candidates[names.index(choice)]

    @staticmethod
    def _concat_segments(segments: list[list[GeoPoint]]) -> list[GeoPoint]:
        """把各段路線串成完整路線；每段的第一點與前一段的最後一點是同一個中繼點，跳過避免重複。"""
        if not segments:
            return []
        points = list(segments[0])
        for seg in segments[1:]:
            points.extend(seg[1:])
        return points

    def _on_route_ready(
        self, segments: list[list[GeoPoint]], desc: str
    ) -> None:
        self._route_segments = segments
        self._route_points = self._concat_segments(segments)
        # 新規劃的路線跟裝置目前位置無關，重設接續狀態，確保這是全新的一趟而不是接續舊路線。
        self._current_position = None
        self._last_route_position = None
        self.route_label.setText(desc)
        self.plan_btn.setEnabled(True)
        self._append_log(desc)
        self._map_set_route(self._route_points)
        self._map_set_waypoints(self._waypoint_points, self._waypoint_labels)

    def _on_route_failed(self, message: str) -> None:
        self.plan_btn.setEnabled(True)
        self._append_log(f"路線規劃失敗：{message}")
        QMessageBox.warning(self, "路線規劃失敗", message)

    # ---------- 開始 / 停止 ----------
    def _start(self) -> None:
        if self._keyboard_controller is not None:
            QMessageBox.warning(self, "鍵盤移動中", "請先按「停止鍵盤移動」再規劃路線移動。")
            return
        if not self._route_segments:
            QMessageBox.warning(self, "尚未取得路線", "請先規劃路線。")
            return
        idx = self.device_combo.currentIndex()
        if idx < 0 or idx >= len(self._devices):
            QMessageBox.warning(self, "尚未選擇裝置", "請先選擇裝置。")
            return

        if self.mode_confirm_radio.isChecked() and len(self._route_segments) > 1:
            if self._current_position is None:
                # 還沒有任何已知位置（例如剛規劃出新路線）：從頭開始。
                self._current_segment_index = 0
                self._run_segment(self._current_segment_index)
                return
            for i, segment in enumerate(self._route_segments):
                remaining = remaining_polyline(segment, self._current_position)
                if remaining is not None and len(remaining) >= 2:
                    self._current_segment_index = i
                    self._run_segment(i, points=remaining, resumed=True)
                    return
            # 目前位置不落在任何一段路線上（例如中途改用鍵盤移動偏離了路線）：
            # 以最後在路線上的位置判斷當時走到哪一段，從目前位置重新規劃前往那一段的終點；
            # 後續各段維持原路線，因此仍會依序經過剩下的中繼點與終點。
            target_index = self._deviated_segment_index()
            destination = self._route_segments[target_index][-1]

            def on_segment_replanned(
                segments: list[list[GeoPoint]],
                idx: int = target_index,
            ) -> None:
                points = self._concat_segments(segments)
                self._route_segments[idx] = points
                self._route_points = self._concat_segments(self._route_segments)
                self._current_segment_index = idx
                self._last_route_position = None
                self._map_set_route(self._route_points)
                self._run_segment(idx, points=points, resumed=True)

            self._replan_and_run(self._current_position, [destination], on_segment_replanned)
            return

        # 一口氣走完：把所有段落串成一條路線，用單一 strategy/controller 播放到底；
        # 若目前位置落在路線上（例如按過「停止」後再按「開始移動」），從那裡接續，不重頭開始。
        if self._current_position is None:
            if not self._launch_strategy(self._route_points):
                return
            self._append_log("開始沿路線移動...")
            return

        remaining = remaining_polyline(self._route_points, self._current_position)
        if remaining is not None and len(remaining) >= 2:
            if not self._launch_strategy(remaining):
                return
            self._append_log("從目前位置接續沿路線移動...")
            return

        # 目前位置不落在路線上（例如中途改用鍵盤移動偏離了路線）：
        # 從目前位置重新規劃，依序經過尚未走到的各中繼點與終點，而不是直接抄捷徑前往終點。
        targets = self._remaining_route_targets()

        def on_route_replanned(segments: list[list[GeoPoint]]) -> None:
            self._route_segments = segments
            self._route_points = self._concat_segments(segments)
            self._current_segment_index = 0
            self._last_route_position = None
            self._map_set_route(self._route_points)
            if self._launch_strategy(self._route_points):
                self._append_log("路線已重新規劃（依序經過剩餘各點），開始沿新路線移動...")

        self._replan_and_run(self._current_position, targets, on_route_replanned)

    def _deviated_segment_index(self) -> int:
        """偏離路線後，判斷接下來應前往哪一段：以最後一次落在路線上的位置找出當時所在的段落。
        從未在這條路線上播放過（例如純鍵盤移動）則視為尚未出發，回傳第 0 段。"""
        if self._last_route_position is not None:
            for i, segment in enumerate(self._route_segments):
                if remaining_polyline(segment, self._last_route_position) is not None:
                    return i
        return 0

    def _remaining_route_targets(self) -> list[GeoPoint]:
        """偏離路線後尚未走到的各段終點（中繼點與終點），作為重新規劃時要依序經過的目標點。"""
        return [seg[-1] for seg in self._route_segments[self._deviated_segment_index():]]

    def _replan_and_run(
        self,
        start: GeoPoint,
        targets: list[GeoPoint],
        on_success: Callable[[list[list[GeoPoint]]], None],
    ) -> None:
        """目前位置偏離原路線時，背景重新呼叫 OSRM 從 start 依序經過 targets 各點規劃路線；
        成功時在主執行緒呼叫 on_success(segments)，失敗則跳警告、還原按鈕狀態。
        """
        self._append_log("目前位置偏離原路線，重新規劃路線中...")
        self.start_btn.setEnabled(False)
        self.locate_btn.setEnabled(False)
        self.reset_btn.setEnabled(False)
        self.keyboard_move_btn.setEnabled(False)
        self._pending_replan_callback = on_success
        profile = _OSRM_PROFILES[self.profile_combo.currentIndex()][1]

        def worker() -> None:
            try:
                segments = plan_route_segments([start, *targets], profile=profile)
                self._signals.route_replanned.emit(segments)
            except RoutingError as exc:
                self._signals.route_replan_failed.emit(str(exc))
            except Exception as exc:  # noqa: BLE001
                self._signals.route_replan_failed.emit(f"未預期的錯誤：{exc}")

        threading.Thread(target=worker, daemon=True).start()

    def _on_route_replanned(self, segments: list[list[GeoPoint]]) -> None:
        self.start_btn.setEnabled(True)
        self.locate_btn.setEnabled(True)
        self.reset_btn.setEnabled(True)
        self.keyboard_move_btn.setEnabled(True)
        callback = self._pending_replan_callback
        self._pending_replan_callback = None
        if callback is not None:
            callback(segments)

    def _on_route_replan_failed(self, message: str) -> None:
        self.start_btn.setEnabled(True)
        self.locate_btn.setEnabled(True)
        self.reset_btn.setEnabled(True)
        self.keyboard_move_btn.setEnabled(True)
        self._pending_replan_callback = None
        self._append_log(f"重新規劃路線失敗：{message}")
        QMessageBox.warning(self, "重新規劃路線失敗", message)

    def _run_segment(
        self, index: int, points: Optional[list[GeoPoint]] = None, resumed: bool = False
    ) -> None:
        segment = points if points is not None else self._route_segments[index]
        if not self._launch_strategy(segment):
            return
        label = self._waypoint_prompt_label(index + 1, len(self._route_segments) + 1)
        prefix = "從目前位置接續前往" if resumed else "開始前往"
        self._append_log(f"{prefix}{label}（第 {index + 1}/{len(self._route_segments)} 段）...")

    def _launch_strategy(self, points: list[GeoPoint]) -> bool:
        """建立 strategy 並用目前選取的裝置啟動 controller；成功回傳 True。

        抖動幅度依交通方式（步行/單車）取對應的模擬 GPS 誤差。
        """
        idx = self.device_combo.currentIndex()
        if idx < 0 or idx >= len(self._devices):
            QMessageBox.warning(self, "尚未選擇裝置", "請先選擇裝置。")
            return False
        info = self._devices[idx]
        profile = _OSRM_PROFILES[self.profile_combo.currentIndex()][1]

        try:
            strategy = GpxRouteStrategy(
                points=points,
                speed_kmh=self.speed_spin.value(),
                tick_seconds=_TICK_SECONDS,
                jitter_m=_GPS_JITTER_M.get(profile, 0.0),
            )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "路線錯誤", str(exc))
            return False

        try:
            device = self._device_for(info)
        except UnsupportedDeviceError as exc:
            QMessageBox.warning(self, "裝置不支援", str(exc))
            return False

        self._controller = LocationController(device, strategy, tick_seconds=_TICK_SECONDS)
        self._controller.on_point = lambda p: self._signals.route_point_changed.emit(p.latitude, p.longitude)
        self._controller.on_error = lambda e: self._signals.error.emit(str(e))
        self._controller.on_finished = lambda: self._signals.finished.emit()
        self._controller.start()

        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self.reset_btn.setEnabled(False)
        self.locate_btn.setEnabled(False)
        self.keyboard_move_btn.setEnabled(False)
        self.status_label.setText(f"狀態：移動中（{self.speed_spin.value():.1f} km/hr）")
        return True

    def _stop(self) -> None:
        if self._controller is not None:
            self._append_log("停止中...")
            controller = self._controller
            threading.Thread(target=controller.stop, daemon=True).start()
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self.reset_btn.setEnabled(True)
        self.locate_btn.setEnabled(True)
        self.keyboard_move_btn.setEnabled(True)
        self.status_label.setText("狀態：已停止")

    # ---------- 裝置連線（跨動作共用，見 self._device 的說明） ----------
    def _device_for(self, info: DeviceInfo) -> ILocationDevice:
        """取得指向 info 的裝置實例；若目前持有的是別台裝置則先斷線捨棄。
        不在此處呼叫 connect()——實際連線這種阻塞 I/O 留給背景執行緒處理。"""
        if self._device is not None and self._device.info.udid != info.udid:
            self._forget_device()
        if self._device is None:
            self._device = DeviceFactory.create(info)
        return self._device

    def _forget_device(self) -> None:
        if self._device is not None:
            try:
                self._device.disconnect()
            except Exception:  # noqa: BLE001
                pass
            self._device = None

    # ---------- 定位到起點 ----------
    # 流程與路線規劃前半相同：背景解析起點候選 → 主執行緒確認歧義 → 背景設定裝置定位。
    def _locate_to_start(self) -> None:
        if self._controller is not None and self._controller.is_running:
            QMessageBox.warning(self, "移動進行中", "請先按「停止」再設定定位。")
            return
        if self._keyboard_controller is not None:
            QMessageBox.warning(self, "鍵盤移動中", "請先按「停止鍵盤移動」再設定定位。")
            return
        start_text = self._waypoint_texts()[0]
        if not start_text:
            QMessageBox.warning(self, "尚未輸入起點", "請先在「起點」輸入地名或「緯度,經度」。")
            return
        idx = self.device_combo.currentIndex()
        if idx < 0 or idx >= len(self._devices):
            QMessageBox.warning(self, "尚未選擇裝置", "請先選擇裝置。")
            return

        self.locate_btn.setEnabled(False)
        self._append_log(f"解析起點「{start_text}」...")

        def worker() -> None:
            try:
                candidates = resolve_candidates(start_text)
                self._signals.start_candidates_ready.emit(candidates)
            except GeocodeError as exc:
                self._signals.locate_done.emit(False, str(exc))
            except Exception as exc:  # noqa: BLE001
                self._signals.locate_done.emit(False, f"未預期的錯誤：{exc}")

        threading.Thread(target=worker, daemon=True).start()

    def _on_start_candidates(self, candidates: list[PlaceCandidate]) -> None:
        chosen = self._pick_candidate("起點", candidates)
        if chosen is None:
            self.locate_btn.setEnabled(True)
            self._append_log("已取消定位。")
            return

        idx = self.device_combo.currentIndex()
        info = self._devices[idx]
        point = chosen.point
        self._append_log(f"定位到：{chosen.display_name}")

        def worker() -> None:
            try:
                device = self._device_for(info)
                if not device.is_connected:
                    device.connect()
                device.set_location(point)
                self._signals.point_changed.emit(point.latitude, point.longitude)
                self._signals.locate_done.emit(
                    True,
                    f"已將 {info.name} 定位設為 ({point.latitude:.6f}, {point.longitude:.6f})。",
                )
            except Exception as exc:  # noqa: BLE001
                self._forget_device()
                self._signals.locate_done.emit(False, f"設定定位失敗：{exc}")

        threading.Thread(target=worker, daemon=True).start()

    def _on_locate_done(self, ok: bool, message: str) -> None:
        self.locate_btn.setEnabled(True)
        self._append_log(message)
        if ok:
            self.status_label.setText("狀態：已定位到起點")
        else:
            QMessageBox.warning(self, "定位失敗", message)

    # ---------- 重設定位 ----------
    def _reset_location(self) -> None:
        if self._controller is not None and self._controller.is_running:
            QMessageBox.warning(self, "移動進行中", "請先按「停止」再重設定位。")
            return
        if self._keyboard_controller is not None:
            QMessageBox.warning(self, "鍵盤移動中", "請先按「停止鍵盤移動」再重設定位。")
            return
        idx = self.device_combo.currentIndex()
        if idx < 0 or idx >= len(self._devices):
            QMessageBox.warning(self, "尚未選擇裝置", "請先選擇裝置。")
            return

        info = self._devices[idx]
        self.reset_btn.setEnabled(False)
        self._append_log(f"重設 {info.name} 的定位中...")

        def worker() -> None:
            try:
                device = self._device_for(info)
                if not device.is_connected:
                    device.connect()
                device.reset_location()
                # 重設定位就是要恢復真實 GPS，因此這裡刻意斷線並捨棄，
                # 跟其他動作「不斷線以維持模擬定位」的處理方式不同。
                self._forget_device()
                self._signals.reset_done.emit(True, f"已重設 {info.name} 的定位，恢復真實 GPS。")
            except Exception as exc:  # noqa: BLE001
                self._forget_device()
                self._signals.reset_done.emit(False, f"重設定位失敗：{exc}")

        threading.Thread(target=worker, daemon=True).start()

    def _on_reset_done(self, ok: bool, message: str) -> None:
        self.reset_btn.setEnabled(True)
        self._append_log(message)
        if ok:
            self._current_position = None
            self._last_route_position = None
            self.position_label.setText("目前座標：--（已恢復真實 GPS）")
            self._map_clear_marker()
        else:
            QMessageBox.warning(self, "重設定位失敗", message)

    # ---------- 回呼 ----------
    def _on_point_changed(self, lat: float, lon: float) -> None:
        self._current_position = GeoPoint(lat, lon)
        self.position_label.setText(f"目前座標：{lat:.6f}, {lon:.6f}")
        self._map_update_marker(lat, lon)

    def _on_route_point_changed(self, lat: float, lon: float) -> None:
        # 只有路線播放會走到這裡（鍵盤移動仍走 point_changed）；這些點必然落在規劃路線上，
        # 記下來作為之後偏離路線時判斷「已走到哪一段」的依據。
        self._last_route_position = GeoPoint(lat, lon)
        self._on_point_changed(lat, lon)

    def _on_error(self, message: str) -> None:
        # 控制器發生例外時已自行斷線（見 LocationController._run），這裡把持有的
        # 裝置實例一併捨棄，下次動作會重新建立連線。
        self._device = None
        self._append_log(f"錯誤：{message}")
        self.status_label.setText("狀態：錯誤")
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self.reset_btn.setEnabled(True)
        self.locate_btn.setEnabled(True)
        self.keyboard_move_btn.setEnabled(True)

    def _on_finished(self) -> None:
        is_confirm_mode = self.mode_confirm_radio.isChecked() and len(self._route_segments) > 1
        is_intermediate = is_confirm_mode and self._current_segment_index < len(self._route_segments) - 1
        if is_intermediate:
            arrived_label = self._waypoint_prompt_label(
                self._current_segment_index + 1, len(self._route_segments) + 1
            )
            self._append_log(f"已抵達{arrived_label}。")
            reply = QMessageBox.question(
                self,
                "抵達中繼點",
                f"已抵達「{arrived_label}」，是否前往下一個點？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if reply == QMessageBox.StandardButton.Yes:
                self._current_segment_index += 1
                self._run_segment(self._current_segment_index)
                return
            self._append_log(f"已在{arrived_label}停止，未繼續前往下一個點。")
            self.status_label.setText(f"狀態：已在{arrived_label}停止")
            self.start_btn.setEnabled(True)
            self.stop_btn.setEnabled(False)
            self.reset_btn.setEnabled(True)
            self.locate_btn.setEnabled(True)
            self.keyboard_move_btn.setEnabled(True)
            return

        self._append_log("路線播放完畢。")
        self.status_label.setText("狀態：完成")
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self.reset_btn.setEnabled(True)
        self.locate_btn.setEnabled(True)
        self.keyboard_move_btn.setEnabled(True)

    # ---------- 鍵盤即時移動 ----------
    # 若裝置已有目前位置（不管是路線播放、定位到起點、或前一段鍵盤移動留下的），接續從那裡開始，
    # 不重新解析「起點」欄位；只有完全沒有已知位置時（例如剛啟動程式、或剛按過「重設定位」）才
    # 用「起點」欄位解析出的地點當初始位置（沿用「定位到起點」的解析流程）。
    # 啟動後在背景執行緒常駐一條裝置連線，全域攔截方向鍵事件即時送出移動指令，直到使用者按「停止鍵盤移動」。
    def _toggle_keyboard_move(self) -> None:
        if self._keyboard_controller is not None:
            self._stop_keyboard_move()
            return

        if self._controller is not None and self._controller.is_running:
            QMessageBox.warning(self, "移動進行中", "請先按「停止」再開始鍵盤移動。")
            return
        idx = self.device_combo.currentIndex()
        if idx < 0 or idx >= len(self._devices):
            QMessageBox.warning(self, "尚未選擇裝置", "請先選擇裝置。")
            return

        if self._current_position is not None:
            self._start_keyboard_move(self._current_position, "目前位置（接續上次的位置）")
            return

        start_text = self._waypoint_texts()[0]
        if not start_text:
            QMessageBox.warning(self, "尚未輸入起點", "請先在「起點」輸入地名或「緯度,經度」。")
            return

        self.keyboard_move_btn.setEnabled(False)
        self._append_log(f"解析起點「{start_text}」，準備開始鍵盤移動...")

        def worker() -> None:
            try:
                candidates = resolve_candidates(start_text)
                self._signals.keyboard_candidates_ready.emit(candidates)
            except GeocodeError as exc:
                self._signals.keyboard_move_error.emit(str(exc))
            except Exception as exc:  # noqa: BLE001
                self._signals.keyboard_move_error.emit(f"未預期的錯誤：{exc}")

        threading.Thread(target=worker, daemon=True).start()

    def _on_keyboard_candidates(self, candidates: list[PlaceCandidate]) -> None:
        chosen = self._pick_candidate("起點", candidates)
        if chosen is None:
            self.keyboard_move_btn.setEnabled(True)
            self._append_log("已取消鍵盤移動。")
            return
        self._start_keyboard_move(chosen.point, chosen.display_name)

    def _start_keyboard_move(self, point: GeoPoint, label: str) -> None:
        idx = self.device_combo.currentIndex()
        info = self._devices[idx]
        try:
            device = self._device_for(info)
        except UnsupportedDeviceError as exc:
            self._on_keyboard_move_error(str(exc))
            return

        controller = KeyboardMoveController(
            device, speed_kmh=self.speed_spin.value(), tick_seconds=_TICK_SECONDS
        )
        controller.on_point = lambda p: self._signals.point_changed.emit(p.latitude, p.longitude)
        controller.on_error = lambda e: self._signals.keyboard_controller_error.emit(controller, str(e))
        self._keyboard_controller = controller
        controller.start(point)

        self._append_log(f"鍵盤移動已啟動，初始位置：{label}。使用方向鍵移動。")
        self._map_update_marker(point.latitude, point.longitude)
        self.position_label.setText(f"目前座標：{point.latitude:.6f}, {point.longitude:.6f}")
        self.status_label.setText("狀態：鍵盤移動中")
        self.keyboard_move_btn.setText("停止鍵盤移動")
        self.keyboard_move_btn.setEnabled(True)
        self.start_btn.setEnabled(False)
        self.locate_btn.setEnabled(False)
        self.reset_btn.setEnabled(False)
        self._install_keyboard_filter()

    def _stop_keyboard_move(self) -> None:
        controller = self._keyboard_controller
        if controller is None:
            return
        self._remove_keyboard_filter()
        self.keyboard_move_btn.setEnabled(False)
        self.keyboard_move_btn.setText("正在停止...")
        self.status_label.setText("狀態：正在停止鍵盤移動")

        def wait_for_stop() -> None:
            controller.stop(timeout=None)
            self._signals.keyboard_stopped.emit(controller)

        threading.Thread(target=wait_for_stop, daemon=True).start()

    def _on_keyboard_stopped(self, controller: KeyboardMoveController) -> None:
        if controller is not self._keyboard_controller:
            return
        self._keyboard_controller = None
        self.keyboard_move_btn.setText("開始鍵盤移動")
        self.keyboard_move_btn.setEnabled(True)
        self.start_btn.setEnabled(True)
        self.locate_btn.setEnabled(True)
        self.reset_btn.setEnabled(True)
        self.status_label.setText("狀態：已停止鍵盤移動")
        self._append_log("鍵盤移動已停止。")

    def _on_keyboard_controller_error(self, controller: KeyboardMoveController, message: str) -> None:
        if controller is self._keyboard_controller:
            self._on_keyboard_move_error(message)

    def _on_keyboard_move_error(self, message: str) -> None:
        # 背景執行緒的 on_error 觸發代表其 _run 已經（或即將）結束，不需要再呼叫 controller.stop()。
        # 控制器發生例外時已自行斷線，這裡把持有的裝置實例一併捨棄。
        self._device = None
        self._keyboard_controller = None
        self._remove_keyboard_filter()
        self.keyboard_move_btn.setText("開始鍵盤移動")
        self.keyboard_move_btn.setEnabled(True)
        self.start_btn.setEnabled(True)
        self.locate_btn.setEnabled(True)
        self.reset_btn.setEnabled(True)
        self._append_log(f"鍵盤移動失敗：{message}")
        QMessageBox.warning(self, "鍵盤移動失敗", message)

    def _install_keyboard_filter(self) -> None:
        # 使用 Qt 原生快捷鍵；全域 Python eventFilter 會包裝 WebEngine 內部
        # QObject，在 macOS 的 PySide wrapper 建立過程可能重入並造成 SIGSEGV。
        self._remove_keyboard_filter()
        self._keyboard_shortcuts = []
        for key, direction in _ARROW_KEY_DIRECTIONS.items():
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
            shortcut.activated.connect(lambda d=direction: self._move_by_shortcut(d))
            self._keyboard_shortcuts.append(shortcut)

    def _move_by_shortcut(self, direction: str) -> None:
        if self._keyboard_controller is not None:
            self._keyboard_controller.move(direction)

    def _remove_keyboard_filter(self) -> None:
        for shortcut in getattr(self, "_keyboard_shortcuts", []):
            shortcut.setEnabled(False)
            shortcut.deleteLater()
        self._keyboard_shortcuts = []

    def _append_log(self, text: str) -> None:
        self.log_view.appendPlainText(text)

    def closeEvent(self, event) -> None:  # noqa: N802 (Qt 覆寫方法命名慣例)
        if self._controller is not None:
            self._controller.stop()
        if self._keyboard_controller is not None:
            self._keyboard_controller.stop()
            self._remove_keyboard_filter()
        if self._dev_mode_controller is not None:
            self._dev_mode_controller.cancel()
        self._forget_device()
        event.accept()
