"""讀取 csv_to_sqlite.py 產生的點位資料庫（category/name/lat/lon），
供地圖選點視窗（ui/point_picker_dialog.py）查詢類別、名稱與座標。
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from ..core.models import GeoPoint

# VirtualLocation/virtual_location/services/points_db.py -> VirtualLocation/台中皮克敏純點地圖2.0/points.sqlite3
DB_PATH = Path(__file__).resolve().parents[2] / "台中皮克敏純點地圖2.0" / "points.sqlite3"


class PointsDatabaseError(Exception):
    """資料庫不存在或查詢失敗。"""


def _connect() -> sqlite3.Connection:
    if not DB_PATH.exists():
        raise PointsDatabaseError(f"找不到點位資料庫：{DB_PATH}")
    return sqlite3.connect(DB_PATH)


def list_areas() -> list[str]:
    with _connect() as conn:
        rows = conn.execute("SELECT DISTINCT Area FROM points ORDER BY Area").fetchall()
    return [r[0] for r in rows if r[0]]


def _area_aliases(area: str) -> tuple[str, str]:
    if area in ("台中市", "臺中市"):
        return ("台中市", "臺中市")
    return (area, area)


def list_categories(area: str) -> list[str]:
    with _connect() as conn:
        rows = conn.execute(
            "SELECT DISTINCT category FROM points WHERE Area IN (?, ?) ORDER BY category",
            _area_aliases(area),
        ).fetchall()
    return [r[0] for r in rows]


def list_names(area: str, category: str) -> list[str]:
    with _connect() as conn:
        rows = conn.execute(
            "SELECT DISTINCT name FROM points WHERE Area IN (?, ?) AND category = ? ORDER BY name",
            (*_area_aliases(area), category),
        ).fetchall()
    return [r[0] for r in rows if r[0]]


def list_points(area: str, category: str, name: str) -> list[GeoPoint]:
    """同一縣市/類別/名稱下可能有多個點位（例：多個「公車站」），全部回傳供地圖上逐一挑選。"""
    with _connect() as conn:
        rows = conn.execute(
            "SELECT lat, lon FROM points WHERE Area IN (?, ?) AND category = ? AND name = ? ORDER BY id",
            (*_area_aliases(area), category, name),
        ).fetchall()
    return [GeoPoint(latitude=lat, longitude=lon) for lat, lon in rows]
