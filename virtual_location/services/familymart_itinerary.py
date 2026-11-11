"""全家版本目錄載入：讀取 OSM 抓取的台中市全家 JSON（已依最佳遊覽路線排序）；出發點為敦富路225號。"""
from dataclasses import dataclass
from pathlib import Path
import json
from ..core.models import GeoPoint

FAMILYMART_ORIGIN = GeoPoint(24.1934156, 120.7070817)
FAMILYMART_ORIGIN_NAME = '臺中市北屯區敦富路225號'


@dataclass(frozen=True)
class FamilyMartStop:
    number: int
    name: str
    address: str
    latitude: float
    longitude: float
    note: str = ''
    district: str = ''

    @property
    def point(self): return GeoPoint(self.latitude, self.longitude)


def load_catalog(path: Path):
    rows = [FamilyMartStop(**row) for row in json.loads(path.read_text(encoding='utf-8'))]
    if [s.number for s in rows] != list(range(1, len(rows) + 1)):
        raise ValueError('門市編號不連續')
    for stop in rows:
        stop.point  # 驗證座標範圍
    return rows
