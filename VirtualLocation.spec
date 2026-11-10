# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包設定：python -m PyInstaller VirtualLocation.spec

採 onedir 模式（QtWebEngine 在 onefile 下啟動慢且易出問題），
輸出於 dist/VirtualLocation/VirtualLocation.exe。
"""
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

# pymobiledevice3 內部有動態匯入（服務類別、plist 資源等），靜態分析收不齊，全部收進來。
hiddenimports = collect_submodules("pymobiledevice3")
datas = [
    # 兩個地圖 HTML 以 Path(__file__).parent 定位，須放回套件內相同路徑。
    ("virtual_location/ui/map_view.html", "virtual_location/ui"),
    ("virtual_location/ui/point_picker_map.html", "virtual_location/ui"),
    # points_db.py 以 parents[2]（= _internal）定位資料庫，放在打包根目錄同名資料夾。
    ("台中皮克敏純點地圖2.0/points.sqlite3", "台中皮克敏純點地圖2.0"),
]
datas += collect_data_files("pymobiledevice3")
# pytun_pmd3 載入 wintun.dll 時以 Path(__file__).parent 相對路徑定位，靜態分析收不到這個二進位資源。
datas += collect_data_files("pytun_pmd3")

a = Analysis(
    ["ui_main.py"],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="VirtualLocation",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="VirtualLocation",
)
