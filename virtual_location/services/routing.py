"""路線規劃：使用 OSRM 公開服務，把起點與終點轉成沿道路的座標序列。

回傳的座標點可直接餵給 GpxRouteStrategy（等速插值），不需要落地成 GPX 檔。
"""
from __future__ import annotations

import requests

from ..core.geo_math import haversine_distance
from ..core.models import GeoPoint

_OSRM_URL = "https://router.project-osrm.org/route/v1"


class RoutingError(Exception):
    """路線規劃失敗。"""


def plan_route(start: GeoPoint, end: GeoPoint, profile: str = "foot") -> list[GeoPoint]:
    """向 OSRM 查詢 start → end 沿道路的路線，回傳座標點列表。

    profile: foot / bike / driving（公開 demo 伺服器可能一律以 driving 圖資計算）。
    """
    url = (
        f"{_OSRM_URL}/{profile}/"
        f"{start.longitude},{start.latitude};{end.longitude},{end.latitude}"
    )
    try:
        resp = requests.get(
            url,
            params={"overview": "full", "geometries": "geojson"},
            timeout=20,
        )
        resp.raise_for_status()
        data = resp.json()
    except requests.RequestException as exc:
        raise RoutingError(f"OSRM 查詢失敗（網路或服務錯誤）：{exc}") from exc

    if data.get("code") != "Ok" or not data.get("routes"):
        raise RoutingError(f"OSRM 無法規劃路線：{data.get('code')} {data.get('message', '')}")

    route = data["routes"][0]
    # GeoJSON 座標順序是 [lon, lat]
    coords = route["geometry"]["coordinates"]
    points = [GeoPoint(lat, lon) for lon, lat in coords]

    deduped: list[GeoPoint] = []
    for p in points:
        if not deduped or deduped[-1] != p:
            deduped.append(p)
    if len(deduped) < 2:
        raise RoutingError("OSRM 回傳的路線點數不足。")

    return deduped


def route_distance_m(points: list[GeoPoint]) -> float:
    """路線總長（公尺）。"""
    return sum(haversine_distance(a, b) for a, b in zip(points, points[1:]))


def plan_route_segments(waypoints: list[GeoPoint], profile: str = "foot") -> list[list[GeoPoint]]:
    """依序把 waypoints[0]→waypoints[1]→...→waypoints[-1] 拆成多段 OSRM 查詢。

    每一段都是獨立的 plan_route() 呼叫，回傳的段落數 = len(waypoints) - 1；
    段落 i 的路線是 waypoints[i] 到 waypoints[i+1]。段落之間刻意不合併，
    讓呼叫端可以在每個中繼點停下（例如「每個點都停下來詢問」的播放模式）。
    """
    if len(waypoints) < 2:
        raise RoutingError(f"路線至少需要 2 個點，目前只有 {len(waypoints)} 點。")
    return [plan_route(a, b, profile=profile) for a, b in zip(waypoints, waypoints[1:])]
