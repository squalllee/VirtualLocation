# 全家 台中市 分店走訪（Eel 版）

這是 `README-eel.md` 所述 CoCo 版本的複刻，資料來源換成 OpenStreetMap 上的台中市全家便利商店。原本的 `eel_main.py` 與 `data/coco_*.json` 維持原樣不動。

## 安裝與啟動

CoCo 版已安裝的依賴（`requirements-eel.txt`）可直接沿用，無需額外安裝：

```powershell
python familymart_main.py
```

預設使用 Google Chrome 開啟應用程式視窗，本機連接埠為 **8766**（與 CoCo 版的 8765 不同，兩者可同時運行）。`--browser edge` 可改用 Microsoft Edge。
若無 iPhone，可用 `python familymart_main.py --demo` 驗證畫面與操作；此模式不會改變真實裝置定位。

## 資料

`data/familymart_taichung.json` 由 Overpass API 抓取（`brand=全家便利商店`，台中市行政區），共 509 筆，欄位與 CoCo 版相同：`number`、`name`、`address`、`latitude`、`longitude`、`note`、`district`。
出發點沿用 CoCo 版的敦富路住家參考座標 `24.19564,120.70676`。

## 操作

與 CoCo 版一致：

1. 解鎖 iPhone、信任電腦並啟用開發者模式，按「掃描」選擇裝置。
2. 按「連線至出發點」，將模擬座標設至敦富路出發點。
3. 在「分店編號」輸入 1～509 按「前往指定分店」，透過 OSRM 規劃道路路線後依速度播放。
4. 抵達後跳出到站視窗，可選下一號繼續；按「恢復真實定位並結束」會清除模擬定位並斷線。

## 注意事項

- OSM 資料為社群維護，可能遺漏新開或已歇業分店；如需更新資料，重新抓取 Overpass 並重建 `data/familymart_taichung.json` 即可。
- 部分資料缺少 `address`／`district`，顯示時僅能顯示店名。
- 509 個編號標記同時顯示在地圖上會非常擁擠，屬正常現象。
