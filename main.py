"""Virtual Location — 最小可跑 CLI（第一階段：偵測 + 單點定位）。

用法：
    python main.py list                    # 列出連接的 iOS 裝置
    python main.py set 25.0339 121.5645    # 設定定位（台北 101 附近）
    python main.py reset                    # 清除模擬定位
    python main.py set --udid <UDID> 25.0 121.5   # 指定裝置

第一階段僅支援 iOS < 17（legacy 協定）。
"""
from __future__ import annotations

import argparse
import sys
from typing import Optional

from virtual_location.core.factory import DeviceFactory, UnsupportedDeviceError
from virtual_location.core.interfaces import LocationDeviceError
from virtual_location.core.models import DeviceInfo, GeoPoint
from virtual_location.services.detector import UsbmuxDeviceDetector

# 匯入 devices 套件以觸發具體實作對工廠的註冊。
import virtual_location.devices  # noqa: F401


def _pick_device(udid: Optional[str]) -> DeviceInfo:
    devices = UsbmuxDeviceDetector().scan()
    if not devices:
        raise SystemExit("找不到任何 USB 連接的 iOS 裝置。")

    if udid is not None:
        for d in devices:
            if d.udid == udid:
                return d
        raise SystemExit(f"找不到 UDID = {udid} 的裝置。")

    if len(devices) > 1:
        print("偵測到多台裝置，請用 --udid 指定其一：")
        _print_devices(devices)
        raise SystemExit(1)
    return devices[0]


def _print_devices(devices: list[DeviceInfo]) -> None:
    for d in devices:
        print(f"  • {d.name}  [{d.os_version or '未知版本'}]  "
              f"型別={d.device_type.name}  UDID={d.udid}")


def cmd_list(_args: argparse.Namespace) -> int:
    devices = UsbmuxDeviceDetector().scan()
    if not devices:
        print("找不到任何 USB 連接的 iOS 裝置。")
        return 1
    print(f"偵測到 {len(devices)} 台裝置：")
    _print_devices(devices)
    return 0


def cmd_set(args: argparse.Namespace) -> int:
    info = _pick_device(args.udid)
    point = GeoPoint(latitude=args.latitude, longitude=args.longitude)
    try:
        device = DeviceFactory.create(info)
    except UnsupportedDeviceError as exc:
        print(f"錯誤：{exc}")
        return 2

    try:
        with device:
            device.set_location(point)
        print(f"已將 {info.name} 定位設為 ({point.latitude}, {point.longitude})。")
        return 0
    except LocationDeviceError as exc:
        print(f"設定失敗：{exc}")
        return 3


def cmd_reset(args: argparse.Namespace) -> int:
    info = _pick_device(args.udid)
    try:
        device = DeviceFactory.create(info)
        with device:
            device.reset_location()
        print(f"已清除 {info.name} 的模擬定位。")
        return 0
    except (UnsupportedDeviceError, LocationDeviceError) as exc:
        print(f"清除失敗：{exc}")
        return 3


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="virtual-location", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_list = sub.add_parser("list", help="列出連接的 iOS 裝置")
    p_list.set_defaults(func=cmd_list)

    p_set = sub.add_parser("set", help="設定單點定位")
    p_set.add_argument("latitude", type=float, help="緯度 (-90 ~ 90)")
    p_set.add_argument("longitude", type=float, help="經度 (-180 ~ 180)")
    p_set.add_argument("--udid", help="指定裝置 UDID（多台時必填）")
    p_set.set_defaults(func=cmd_set)

    p_reset = sub.add_parser("reset", help="清除模擬定位")
    p_reset.add_argument("--udid", help="指定裝置 UDID")
    p_reset.set_defaults(func=cmd_reset)

    return parser


def main(argv: Optional[list[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        print(f"未預期的錯誤：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
