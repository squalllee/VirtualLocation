"""地名 → 經緯度：使用 OpenStreetMap Nominatim 公開服務。

也接受直接輸入「緯度,經度」格式，這種情況不需要網路。
地名可能有歧義（例：「台中捷運公司」第一筆結果是台北捷運公司），
因此提供候選列表讓上層讓使用者確認。
"""
from __future__ import annotations

import re
from dataclasses import dataclass

import requests

from ..core.models import GeoPoint

_NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
# Nominatim 使用條款要求提供可識別的 User-Agent。
_USER_AGENT = "VirtualLocation/0.1 (developer tool)"


class GeocodeError(Exception):
    """查無地點或服務錯誤。"""


@dataclass(frozen=True)
class PlaceCandidate:
    """一筆地名查詢候選結果。"""

    point: GeoPoint
    display_name: str


def resolve_candidates(text: str, limit: int = 5) -> list[PlaceCandidate]:
    """把使用者輸入解析成候選列表：「lat,lon」格式直接回傳單一候選（免網路），
    否則查 Nominatim 回傳最多 limit 筆，交由上層讓使用者挑選。
    """
    text = text.strip()
    if not text:
        raise GeocodeError("輸入為空。")

    parts = text.split(",")
    if len(parts) == 2:
        try:
            point = GeoPoint(float(parts[0]), float(parts[1]))
            return [PlaceCandidate(point=point, display_name=text)]
        except ValueError:
            pass  # 不是座標格式，當地名處理

    return geocode_candidates(text, limit=limit)


# OSM 物件命名常與台灣慣用說法不同（例：火車站在 OSM 叫「松竹」而非「松竹車站」，
# 名叫「松竹車站」的反而是公車站牌與 YouBike 站）。查詢時把常見後綴去掉再查一次，
# 合併兩者的結果，涵蓋率高很多。
_STATION_SUFFIXES = ("火車站", "捷運站", "車站", "站")

# class/type → 顯示給使用者的類型標籤，協助分辨同名的不同物件。
_TYPE_LABELS = {
    ("railway", "station"): "火車站",
    ("railway", "stop"): "鐵路站點",
    ("building", "train_station"): "車站建築",
    ("highway", "bus_stop"): "公車站",
    ("amenity", "bicycle_rental"): "自行車租借",
    ("amenity", "bus_station"): "公車總站",
    ("tourism", "attraction"): "景點",
}


# 台灣地址通常「由大到小連寫」（台中市北屯區松竹路一段1000號），但 Nominatim
# 需要各層級之間以空格分開才解析得出來。偵測到地址格式時自動插入空格。
_ADDRESS_MARKER = re.compile(r"\d+(之\d+)?號")
_ADDRESS_SEGMENTS = re.compile(
    r"(.+?[市縣])?(.+?[區鄉鎮市])?(.+?[村里])?(.+?(?:路|街|大道)(?:[一二三四五六七八九十]段)?)?(\d+巷)?(\d+弄)?(\d+(?:之\d+)?號)(.*)"
)


def _normalize_address(query: str) -> str | None:
    """把連寫的台灣地址轉成 Nominatim 可解析的格式；不是地址格式時回傳 None。

    OSM 的慣例：行政區與路名之間要有空格；巷弄屬於路名的一部分（連寫）；
    門牌只存純數字（「7號」要轉成「7」才匹配得到）。
    """
    if not _ADDRESS_MARKER.search(query) or " " in query:
        return None
    m = _ADDRESS_SEGMENTS.fullmatch(query)
    if m is None:
        return None
    city, district, village, road, lane, alley, number, rest = m.groups()

    street = "".join(p for p in (road, lane, alley) if p)  # 巷弄連在路名後
    bare_number = number.removesuffix("號") if number else None
    parts = [p for p in (city, district, village, street, bare_number) if p and p.strip()]
    if len(parts) < 2:
        return None
    return " ".join(parts)


def _query_variants(query: str) -> list[str]:
    variants = [query]
    normalized = _normalize_address(query)
    if normalized is not None:
        variants.append(normalized)
    for suffix in _STATION_SUFFIXES:
        if query.endswith(suffix) and len(query) > len(suffix):
            variants.append(query[: -len(suffix)])
            break  # 後綴由長到短排列，取最長匹配即可
    return variants


def _search_nominatim(query: str, limit: int) -> list[dict]:
    try:
        resp = requests.get(
            _NOMINATIM_URL,
            params={"q": query, "format": "json", "limit": limit},
            headers={"User-Agent": _USER_AGENT},
            timeout=15,
        )
        resp.raise_for_status()
        return resp.json()
    except requests.RequestException as exc:
        raise GeocodeError(f"地名查詢失敗（網路或服務錯誤）：{exc}") from exc


def geocode_candidates(query: str, limit: int = 5) -> list[PlaceCandidate]:
    """以 Nominatim 查詢地名（含常見後綴變體），合併去重後回傳候選列表。"""
    merged: list[dict] = []
    seen: set[tuple[float, float]] = set()
    for variant in _query_variants(query):
        for r in _search_nominatim(variant, limit):
            key = (round(float(r["lat"]), 5), round(float(r["lon"]), 5))
            if key not in seen:
                seen.add(key)
                merged.append(r)

    if not merged:
        raise GeocodeError(f"查無地點：{query}")

    candidates = []
    for r in merged[: limit * 2]:
        label = _TYPE_LABELS.get((r.get("class"), r.get("type")))
        name = r.get("display_name", query)
        candidates.append(
            PlaceCandidate(
                point=GeoPoint(float(r["lat"]), float(r["lon"])),
                display_name=f"[{label}] {name}" if label else name,
            )
        )
    return candidates


def resolve_location(text: str) -> GeoPoint:
    """單一結果版：取候選第一筆。地名有歧義時建議改用 resolve_candidates。"""
    return resolve_candidates(text, limit=1)[0].point
