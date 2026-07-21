"""
爬取 treelazy.com/pikmin 網站的皮克敏純點資料，依縣市、行政區彙整成 CSV。

資料來源：https://treelazy.com/pikmin
每個縣市下的行政區頁面（例如 /pikmin/taipei/zhong-zheng）都有一個表格，
列出該行政區內每個純點的名稱、飾品類別，以及一個內嵌經緯度的 Google Maps
導航連結，本程式解析該表格取得資料。

用法：
    python scrape_pikmin.py                       # 爬取全部縣市，輸出 pikmin_points.csv
    python scrape_pikmin.py -o output.csv          # 指定輸出檔名
    python scrape_pikmin.py --counties taipei new-taipei   # 只爬取指定縣市
    python scrape_pikmin.py --delay 1.0             # 調整每次請求間隔秒數
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
import time
from dataclasses import dataclass
from urllib.parse import urlparse, parse_qs

import requests
from bs4 import BeautifulSoup

BASE_URL = "https://treelazy.com"
SITEMAP_URL = f"{BASE_URL}/pikmin/sitemap.xml"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; PikminPointScraper/1.0)"}

# 台灣縣市頁面路徑前綴（排除 /pikmin/decor/* 與 /pikmin/japan/* 等非縣市頁面）
DISTRICT_URL_RE = re.compile(
    r"^https://treelazy\.com/pikmin/(?!decor/|japan)([a-z-]+)/([a-z-]+)$"
)


@dataclass
class Point:
    county: str
    district: str
    category: str
    name: str
    lat: float
    lon: float


def fetch(url: str) -> str:
    resp = requests.get(url, headers=HEADERS, timeout=15)
    resp.raise_for_status()
    return resp.text


def list_district_urls(counties: list[str] | None) -> list[str]:
    xml = fetch(SITEMAP_URL)
    soup = BeautifulSoup(xml, "xml")
    urls = []
    for loc in soup.find_all("loc"):
        url = loc.get_text(strip=True)
        m = DISTRICT_URL_RE.match(url)
        if not m:
            continue
        county_slug = m.group(1)
        if counties and county_slug not in counties:
            continue
        urls.append(url)
    return urls


def parse_district_page(html: str) -> tuple[str, str, list[Point]]:
    soup = BeautifulSoup(html, "html.parser")

    breadcrumb_items = soup.select('nav[aria-label="breadcrumb"] li span[itemprop="name"]')
    county = breadcrumb_items[2].get_text(strip=True) if len(breadcrumb_items) > 2 else ""
    district = breadcrumb_items[3].get_text(strip=True) if len(breadcrumb_items) > 3 else ""

    points: list[Point] = []
    table = soup.find("table")
    if table is None:
        return county, district, points

    rows = table.select("tbody tr")
    for row in rows:
        cells = row.find_all("td")
        if len(cells) < 3:
            continue

        name = cells[0].get_text(strip=True)
        name = re.sub(r"✓\s*$", "", name).strip()
        category = cells[1].get_text(strip=True)

        link = cells[2].find("a", href=True)
        if link is None:
            continue
        query = parse_qs(urlparse(link["href"]).query).get("query")
        if not query:
            continue
        lat_str, _, lon_str = query[0].partition(",")
        try:
            lat, lon = float(lat_str), float(lon_str)
        except ValueError:
            continue

        points.append(Point(county, district, category, name, lat, lon))

    return county, district, points


def scrape(counties: list[str] | None, delay: float) -> list[Point]:
    urls = list_district_urls(counties)
    if not urls:
        print("找不到符合條件的行政區頁面，請確認 --counties 參數是否正確", file=sys.stderr)
        return []

    all_points: list[Point] = []
    for i, url in enumerate(urls, start=1):
        try:
            html = fetch(url)
        except requests.RequestException as e:
            print(f"[{i}/{len(urls)}] 下載失敗 {url}: {e}", file=sys.stderr)
            continue

        county, district, points = parse_district_page(html)
        print(f"[{i}/{len(urls)}] {county}{district}：{len(points)} 個純點")
        all_points.extend(points)

        if i < len(urls):
            time.sleep(delay)

    return all_points


def write_csv(points: list[Point], output: str) -> None:
    with open(output, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["縣市", "行政區", "類別", "純點名稱", "緯度", "經度"])
        for p in points:
            writer.writerow([p.county, p.district, p.category, p.name, p.lat, p.lon])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("-o", "--output", default="pikmin_points.csv", help="輸出 CSV 檔名")
    parser.add_argument("--counties", nargs="*", default=None, help="只爬取指定縣市代碼（如 taipei new-taipei），預設為全部縣市")
    parser.add_argument("--delay", type=float, default=0.5, help="每次請求間隔秒數，預設 0.5 秒")
    args = parser.parse_args()

    points = scrape(args.counties, args.delay)
    write_csv(points, args.output)
    print(f"完成，共 {len(points)} 筆純點資料，已輸出至 {args.output}")


if __name__ == "__main__":
    main()
