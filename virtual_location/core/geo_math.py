"""球面座標運算：距離、方位角、依方位角推算目標點。

用於將 GPX 路徑上的頂點，以固定速度插值成連續座標序列。
"""
from __future__ import annotations

from math import asin, atan2, cos, degrees, radians, sin, sqrt
from typing import Optional

from .models import GeoPoint

_EARTH_RADIUS_M = 6_371_000.0


def haversine_distance(a: GeoPoint, b: GeoPoint) -> float:
    """兩點間的大圓距離（公尺）。"""
    lat1, lat2 = radians(a.latitude), radians(b.latitude)
    dlat = lat2 - lat1
    dlon = radians(b.longitude - a.longitude)
    h = sin(dlat / 2) ** 2 + cos(lat1) * cos(lat2) * sin(dlon / 2) ** 2
    return 2 * _EARTH_RADIUS_M * asin(sqrt(h))


def initial_bearing(a: GeoPoint, b: GeoPoint) -> float:
    """從 a 望向 b 的初始方位角（度，0=正北，順時針）。"""
    lat1, lat2 = radians(a.latitude), radians(b.latitude)
    dlon = radians(b.longitude - a.longitude)
    y = sin(dlon) * cos(lat2)
    x = cos(lat1) * sin(lat2) - sin(lat1) * cos(lat2) * cos(dlon)
    return degrees(atan2(y, x)) % 360


def destination_point(start: GeoPoint, bearing_deg: float, distance_m: float) -> GeoPoint:
    """從 start 沿 bearing_deg 方向前進 distance_m 公尺後的座標。"""
    lat1 = radians(start.latitude)
    lon1 = radians(start.longitude)
    brng = radians(bearing_deg)
    d_r = distance_m / _EARTH_RADIUS_M

    lat2 = asin(sin(lat1) * cos(d_r) + cos(lat1) * sin(d_r) * cos(brng))
    lon2 = lon1 + atan2(
        sin(brng) * sin(d_r) * cos(lat1),
        cos(d_r) - sin(lat1) * sin(lat2),
    )
    return GeoPoint(degrees(lat2), degrees(lon2))


def _point_on_segment(a: GeoPoint, b: GeoPoint, point: GeoPoint, tolerance_m: float) -> bool:
    """判斷 point 是否（在容許誤差內）落在 a→b 這條線段上。"""
    seg_dist = haversine_distance(a, b)
    if seg_dist <= 0:
        return haversine_distance(a, point) <= tolerance_m
    return abs(haversine_distance(a, point) + haversine_distance(point, b) - seg_dist) <= tolerance_m


def remaining_polyline(
    points: list[GeoPoint], current: GeoPoint, tolerance_m: float = 1.0
) -> Optional[list[GeoPoint]]:
    """在多點折線 points 中找出 current 目前所在的線段，回傳從 current 接續到終點的剩餘路線
    （current 開頭，後面接上原折線中尚未走到的頂點）。用於「停止後再開始」時接續移動，
    而不是每次都從頭開始。current 不落在任何線段上時（例如路線已改變）回傳 None。
    """
    for i in range(len(points) - 1):
        if _point_on_segment(points[i], points[i + 1], current, tolerance_m):
            return [current, *points[i + 1 :]]
    return None
