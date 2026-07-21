"""中繼點「從點位資料庫選取」視窗：選類別→名稱後，在地圖上點擊其中一個點位即回填座標。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QObject, QUrl, Signal, Slot
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from ..core.models import GeoPoint
from ..services.points_db import (
    PointsDatabaseError,
    list_areas,
    list_categories,
    list_names,
    list_points,
)

_MAP_HTML_PATH = Path(__file__).parent / "point_picker_map.html"


class _PickerBridge(QObject):
    """QWebChannel 暴露給 JS 呼叫的物件；收到點擊後轉成 Qt signal 送回 dialog 所在執行緒處理。"""

    point_selected = Signal(float, float)

    @Slot(float, float)
    def pointSelected(self, lat: float, lon: float) -> None:  # noqa: N802 (JS 呼叫端命名)
        self.point_selected.emit(lat, lon)


class PointPickerDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("從點位資料庫選取")
        self.resize(640, 560)

        self._selected_point: Optional[GeoPoint] = None
        self._selected_name: Optional[str] = None
        self._map_ready = False
        self._pending_js: list[str] = []

        layout = QVBoxLayout(self)

        combo_row = QHBoxLayout()
        combo_row.addWidget(QLabel("縣市:"))
        self.area_combo = QComboBox()
        combo_row.addWidget(self.area_combo, 1)
        combo_row.addWidget(QLabel("類別:"))
        self.category_combo = QComboBox()
        combo_row.addWidget(self.category_combo, 1)
        combo_row.addWidget(QLabel("名稱:"))
        self.name_combo = QComboBox()
        combo_row.addWidget(self.name_combo, 1)
        layout.addLayout(combo_row)

        self.hint_label = QLabel("請選擇縣市、類別與名稱，再點擊地圖上的點位以選取。")
        layout.addWidget(self.hint_label)

        self.map_view = QWebEngineView()
        self.map_view.settings().setAttribute(
            QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True
        )
        self._channel = QWebChannel()
        self._bridge = _PickerBridge()
        self._bridge.point_selected.connect(self._on_point_selected)
        self._channel.registerObject("bridge", self._bridge)
        self.map_view.page().setWebChannel(self._channel)
        self.map_view.loadFinished.connect(self._on_map_load_finished)
        self.map_view.load(QUrl.fromLocalFile(str(_MAP_HTML_PATH)))
        layout.addWidget(self.map_view, 1)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.cancel_btn = QPushButton("取消")
        self.cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(self.cancel_btn)
        layout.addLayout(btn_row)

        self.area_combo.currentTextChanged.connect(self._on_area_changed)
        self.category_combo.currentTextChanged.connect(self._on_category_changed)
        self.name_combo.currentTextChanged.connect(self._on_name_changed)

        try:
            areas = list_areas()
        except PointsDatabaseError as exc:
            QMessageBox.warning(self, "資料庫錯誤", str(exc))
            areas = []
        self.area_combo.addItems(areas)
        if areas:
            self._on_area_changed(self.area_combo.currentText())

    # ---------- 地圖 JS 橋接 ----------
    def _on_map_load_finished(self, ok: bool) -> None:
        self._map_ready = ok
        if not ok:
            self._append_hint("地圖載入失敗（可能是網路無法連到 OpenStreetMap 圖磚）。")
            return
        for script in self._pending_js:
            self.map_view.page().runJavaScript(script)
        self._pending_js.clear()
        self._refresh_points()

    def _run_js(self, script: str) -> None:
        if self._map_ready:
            self.map_view.page().runJavaScript(script)
        else:
            self._pending_js.append(script)

    def _append_hint(self, text: str) -> None:
        self.hint_label.setText(text)

    # ---------- 縣市/類別/名稱下拉 ----------
    def _on_area_changed(self, area: str) -> None:
        self.category_combo.blockSignals(True)
        self.category_combo.clear()
        if area:
            try:
                self.category_combo.addItems(list_categories(area))
            except PointsDatabaseError as exc:
                QMessageBox.warning(self, "資料庫錯誤", str(exc))
        self.category_combo.blockSignals(False)
        self._on_category_changed(self.category_combo.currentText())

    def _on_category_changed(self, category: str) -> None:
        self.name_combo.blockSignals(True)
        self.name_combo.clear()
        area = self.area_combo.currentText()
        if area and category:
            try:
                self.name_combo.addItems(list_names(area, category))
            except PointsDatabaseError as exc:
                QMessageBox.warning(self, "資料庫錯誤", str(exc))
        self.name_combo.blockSignals(False)
        self._refresh_points()

    def _on_name_changed(self, _name: str) -> None:
        self._refresh_points()

    def _refresh_points(self) -> None:
        area = self.area_combo.currentText()
        category = self.category_combo.currentText()
        name = self.name_combo.currentText()
        if not area or not category or not name:
            self._run_js("setPoints([]);")
            return
        try:
            points = list_points(area, category, name)
        except PointsDatabaseError as exc:
            QMessageBox.warning(self, "資料庫錯誤", str(exc))
            return
        payload = [{"lat": p.latitude, "lon": p.longitude, "name": name} for p in points]
        self._run_js(f"setPoints({json.dumps(payload)});")
        self._append_hint(f"「{category}」/「{name}」共 {len(points)} 個點位，點擊地圖上的點位以選取。")

    # ---------- 選取結果 ----------
    def _on_point_selected(self, lat: float, lon: float) -> None:
        self._selected_point = GeoPoint(lat, lon)
        self._selected_name = self.name_combo.currentText()
        self.accept()

    def selected_point(self) -> Optional[GeoPoint]:
        return self._selected_point

    def selected_name(self) -> Optional[str]:
        return self._selected_name
