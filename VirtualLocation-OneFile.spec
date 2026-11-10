# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 單檔打包設定。

執行：python -m PyInstaller --noconfirm --clean VirtualLocation-OneFile.spec
輸出：dist/VirtualLocation.exe
"""
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

# pymobiledevice3 內部有動態匯入，須明確收集所有子模組與資料檔。
hiddenimports = collect_submodules("pymobiledevice3")
datas = [
    ("virtual_location/ui/map_view.html", "virtual_location/ui"),
    ("virtual_location/ui/point_picker_map.html", "virtual_location/ui"),
    ("台中皮克敏純點地圖2.0/points.sqlite3", "台中皮克敏純點地圖2.0"),
]
datas += collect_data_files("pymobiledevice3")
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

# Codex 的工具執行環境會把 Poppler/libheif 的 DLL 目錄加入搜尋路徑；
# 這些 DLL 並非應用程式依賴，且會覆蓋 Windows 系統 DLL，造成 QtWidgets 載入失敗。
a.binaries = [
    entry for entry in a.binaries
    if "\\.cache\\codex-runtimes\\" not in entry[1].lower()
]
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="VirtualLocation",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
)
