"""CoCo 專用 Eel 入口：python eel_main.py [--excel 行程.xlsx] [--demo]。"""
from __future__ import annotations

import argparse
from dataclasses import asdict
from pathlib import Path

from virtual_location.core.factory import DeviceFactory
from virtual_location.core.models import DeviceInfo, DeviceType, GeoPoint
from virtual_location.services.coco_itinerary import COCO_ORIGIN, COCO_ORIGIN_NAME, load_itinerary, load_taipei
from virtual_location.services.coco_tour import CocoTour
from virtual_location.services.detector import UsbmuxDeviceDetector
from virtual_location.services.arrival_mail import ArrivalMailer

ROOT = Path(__file__).resolve().parent
DEFAULT_EXCEL = ROOT / "data" / "coco_itinerary.xlsx"


def main():
    parser = argparse.ArgumentParser(description="CoCo 逐站走訪，可選分店與調整速度")
    parser.add_argument("--excel", type=Path, default=DEFAULT_EXCEL)
    parser.add_argument("--demo", action="store_true", help="使用軟體模擬裝置，不操作 iPhone")
    parser.add_argument("--browser", choices=["chrome", "edge"], default="chrome")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    try:
        import eel
    except ImportError:
        parser.exit(1, "請先安裝：python -m pip install -r requirements-eel.txt\n")
    import virtual_location.devices  # noqa: F401；觸發裝置註冊

    _, stops = load_itinerary(args.excel)
    origin = COCO_ORIGIN
    mailer = ArrivalMailer(demo=args.demo)
    tour = CocoTour(origin, stops, notifier=mailer)
    devices = {}
    taipei = load_taipei(ROOT / 'data' / 'coco_taipei.json')
    catalogs = {'台中市': (origin, COCO_ORIGIN_NAME, stops),
                '台北市': (taipei[0].point, '台北站前店（首次連線出發點）', taipei)}
    selected_city = '台中市'


    @eel.expose
    def get_state():
        return tour.snapshot()

    @eel.expose
    def get_itinerary():
        city_origin, name, city_stops = catalogs[selected_city]
        return dict(city=selected_city, cities=list(catalogs), origin=asdict(city_origin),
                    origin_name=name, demo=args.demo, stops=[asdict(s) for s in city_stops])

    @eel.expose
    def select_city(city):
        nonlocal selected_city
        if city not in catalogs:
            raise ValueError('不支援的縣市')
        if city != selected_city:
            city_origin, _, city_stops = catalogs[city]
            tour.select_itinerary(city_origin, city_stops)
            selected_city = city
        return get_itinerary()

    @eel.expose
    def scan_devices():
        from gevent import get_hub
        try:
            # 在原生背景執行緒掃描，避免 USB 握手阻塞 Eel 的 WebSocket 與狀態更新。
            found = ([DeviceInfo("demo", "軟體模擬裝置（不掃描 USB）", "", DeviceType.SIMULATED)]
                     if args.demo else get_hub().threadpool.apply(UsbmuxDeviceDetector().scan))
        except ModuleNotFoundError as exc:
            return dict(devices=[], message=f"缺少裝置依賴 {exc.name}。請在目前環境執行：python -m pip install -r requirements-eel.txt")
        except Exception as exc:
            return dict(devices=[], message=f"USB 掃描失敗：{exc}。請確認 Apple 裝置驅動與 Apple Mobile Device Service 正常。")
        devices.clear()
        devices.update({d.udid: d for d in found})
        results = [dict(id=d.udid, name=f"{d.name} {d.os_version}" +
                        ("（請解鎖並信任電腦後重掃）" if d.device_type == DeviceType.UNKNOWN else ""),
                        ready=d.device_type != DeviceType.UNKNOWN) for d in found]
        message = ("模擬模式不會掃描 iPhone；要使用 USB 裝置，請關閉後不帶 --demo 重新啟動。" if args.demo
                   else f"找到 {len(found)} 台 USB 裝置。" if found
                   else "未找到 USB 裝置。請確認傳輸線、解鎖 iPhone、信任電腦及 Apple 裝置驅動後重掃。")
        return dict(devices=results, message=message)

    @eel.expose
    def connect_device(udid, latitude=None, longitude=None):
        info = devices.get(udid)
        if info is None:
            raise ValueError("請先掃描並選擇裝置")
        if info.device_type == DeviceType.UNKNOWN:
            raise ValueError("裝置尚未完成信任或解鎖，請在 iPhone 上完成後重新掃描")
        if latitude is None or longitude is None:
            raise ValueError('請輸入出發點緯度與經度')
        point = GeoPoint(float(latitude), float(longitude))
        tour.connect(DeviceFactory.create(info), initial=point)

    @eel.expose
    def next_stop(number=None):
        tour.next_stop(number)

    @eel.expose
    def pause_tour():
        tour.pause()

    @eel.expose
    def set_speed(speed_kmh):
        tour.set_speed(speed_kmh)

    @eel.expose
    def set_email(email):
        tour.set_email(email)

    @eel.expose
    def keyboard_move(direction):
        tour.move(direction)

    @eel.expose
    def reset_and_exit():
        tour.close()

    def on_close(page, sockets):
        if not sockets:
            tour.close()
            # 讓背景執行緒完成 reset 的等待與斷線，避免關閉時丟失清除指令。
            while not tour.wait_closed(timeout=0):
                eel.sleep(0.1)
            raise SystemExit

    eel.init(str(ROOT / "virtual_location" / "eel_ui"))
    try:
        print(f"CoCo 走訪介面：http://127.0.0.1:{args.port}", flush=True)
        eel.start("index.html", host="127.0.0.1", port=args.port, mode=args.browser, size=(1280, 850),
                  close_callback=on_close)
    finally:
        tour.close()
        tour.wait_closed(timeout=30)
        mailer.close()
        mailer.wait_closed(timeout=20)


if __name__ == "__main__":
    main()
