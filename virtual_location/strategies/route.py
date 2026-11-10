"""GPX 路線策略：沿 GPX 檔案中的座標點，以固定速度產生連續座標序列。

底層定位協定只接受單一座標點，沒有「路線」概念；這裡把路線拆成固定時間間隔
（tick_seconds）應該前進的距離，沿 GPX 折線插值出中間點，達成「以指定速度移動」。
另可疊加模擬 GPS 抖動（jitter_m）。
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from math import atan2, degrees, hypot
from typing import Iterator, Optional

from ..core.geo_math import destination_point, haversine_distance, initial_bearing
from ..core.interfaces import IMovementStrategy
from ..core.models import GeoPoint


class _GpsJitter:
    """模擬真實 GPS 的定位抖動。

    真實接收器的誤差在相鄰取樣間高度相關（定位點會緩慢漂移，而不是每秒獨立亂跳），
    因此用一階自迴歸 AR(1) 模型維護南北/東西向的誤差偏移：每個 tick 先衰減舊誤差、
    再疊加新的高斯雜訊。sigma 取 amplitude_m * sqrt(1 - decay^2)，讓長期漂移量的
    標準差恰為 amplitude_m。decay=0.9 在 1 秒 tick 下相關時間約 10 秒，
    對應真實接收器誤差以數十秒尺度緩慢游移的特性。
    """

    _DECAY = 0.9

    def __init__(self, amplitude_m: float, rng: Optional[random.Random] = None) -> None:
        self._amplitude_m = amplitude_m
        self._sigma = amplitude_m * (1.0 - self._DECAY**2) ** 0.5
        self._rng = rng if rng is not None else random.Random()
        self._north_m = 0.0
        self._east_m = 0.0

    def apply(self, point: GeoPoint) -> GeoPoint:
        self._north_m = self._north_m * self._DECAY + self._rng.gauss(0.0, self._sigma)
        self._east_m = self._east_m * self._DECAY + self._rng.gauss(0.0, self._sigma)
        offset_m = hypot(self._north_m, self._east_m)
        limit = self._amplitude_m * 3.0
        if offset_m > limit:  # 極端亂數可能把點甩得太遠，夾回合理範圍
            scale = limit / offset_m
            self._north_m *= scale
            self._east_m *= scale
            offset_m = limit
        if offset_m <= 0.0:
            return point
        bearing = degrees(atan2(self._east_m, self._north_m)) % 360
        return destination_point(point, bearing, offset_m)


def load_gpx_points(path: str) -> list[GeoPoint]:
    """解析 GPX 檔案，取出座標點（優先 track，沒有 track 才用 route），並去除連續重複點。"""
    import gpxpy

    with open(path, "r", encoding="utf-8") as f:
        gpx = gpxpy.parse(f)

    raw: list[GeoPoint] = []
    for track in gpx.tracks:
        for segment in track.segments:
            for p in segment.points:
                raw.append(GeoPoint(p.latitude, p.longitude))

    if not raw:
        for route in gpx.routes:
            for p in route.points:
                raw.append(GeoPoint(p.latitude, p.longitude))

    deduped: list[GeoPoint] = []
    for p in raw:
        if not deduped or (deduped[-1].latitude, deduped[-1].longitude) != (p.latitude, p.longitude):
            deduped.append(p)
    return deduped


@dataclass
class GpxRouteStrategy(IMovementStrategy):
    """依 GPX 路徑與速度產生座標序列。speed_kmh 控制移動速度，tick_seconds 為發送間隔。

    jitter_m > 0 時對每個輸出點疊加模擬 GPS 抖動。
    """

    points: list[GeoPoint]
    speed_kmh: float = 10.0
    tick_seconds: float = 1.0
    loop: bool = False
    jitter_m: float = 0.0

    def __post_init__(self) -> None:
        if len(self.points) < 2:
            raise ValueError(f"路線至少需要 2 個座標點，目前只有 {len(self.points)} 點。")
        if self.speed_kmh <= 0:
            raise ValueError(f"speed_kmh 必須大於 0：{self.speed_kmh}")
        if self.tick_seconds <= 0:
            raise ValueError(f"tick_seconds 必須大於 0：{self.tick_seconds}")
        if self.jitter_m < 0:
            raise ValueError(f"jitter_m 不可為負：{self.jitter_m}")

    @classmethod
    def from_gpx_file(
        cls,
        path: str,
        speed_kmh: float = 10.0,
        tick_seconds: float = 1.0,
        loop: bool = False,
    ) -> "GpxRouteStrategy":
        return cls(points=load_gpx_points(path), speed_kmh=speed_kmh, tick_seconds=tick_seconds, loop=loop)

    def generate(self) -> Iterator[GeoPoint]:
        step_m = (self.speed_kmh * 1000.0 / 3600.0) * self.tick_seconds
        jitter = _GpsJitter(self.jitter_m) if self.jitter_m > 0 else None
        emit = jitter.apply if jitter is not None else (lambda p: p)

        while True:
            yield emit(self.points[0])
            route_distance = 0.0
            next_sample_distance = step_m
            last_sample_distance = 0.0
            for a, b in zip(self.points, self.points[1:]):
                seg_dist = haversine_distance(a, b)
                if seg_dist <= 0:
                    continue
                bearing = initial_bearing(a, b)
                segment_end_distance = route_distance + seg_dist

                # 以整條路線的累積距離取樣，而非每個 OSRM 小線段都至少送一點。
                # 密集頂點可能相距不到一步；逐點送出會讓裝置每秒只前進幾公分，
                # 看起來像在途中停住。跨線段保留剩餘步長，仍沿原折線插值。
                while next_sample_distance <= segment_end_distance:
                    distance_on_segment = next_sample_distance - route_distance
                    if distance_on_segment > 0:
                        yield emit(destination_point(a, bearing, distance_on_segment))
                        last_sample_distance = next_sample_distance
                    next_sample_distance += step_m

                route_distance = segment_end_distance

            # 終點不一定剛好落在固定步長上；確保最後仍會送達路線終點。
            if route_distance - last_sample_distance > 1e-6:
                yield emit(self.points[-1])
            if not self.loop:
                return
