# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A Python desktop app ("Virtual Location") that spoofs the GPS location of an iOS device connected over USB, by driving the device's developer-mode location-simulation services through `pymobiledevice3`. Two entry points share the same `virtual_location` package:

- `ui_main.py` — PySide6 GUI: pick a device, geocode a start/end place name (or "lat,lon"), plan a route via OSRM, then move the simulated location along it at a chosen speed. Shows the route on a Leaflet/OSM map (`virtual_location/ui/map_view.html`, loaded via `QWebEngineView`).
- `main.py` — minimal CLI (`list` / `set <lat> <lon>` / `reset`), iOS < 17 only (legacy protocol path).

Comments and log/UI strings are in Traditional Chinese; match that when editing.

## Setup & running

```
pip install -r requirements.txt          # pymobiledevice3, PySide6
pip install requests gpxpy               # used by routing/geocoder/GPX strategy but NOT in requirements.txt
python ui_main.py                        # GUI
python main.py list|set|reset            # CLI (iOS < 17 only)
```

The configured venv (see `.vscode/settings.json`) lives outside the repo at `C:\Users\jaffl\venvs\fakelocation`. There is no test suite, lint config, or build step in this repo.

Debugging: `.vscode/launch.json` has ready-made configs for the GUI and each CLI subcommand.

## Architecture

Layers depend inward only: `ui` → `services` → `core` (interfaces/models), with `devices` and `strategies` as pluggable implementations registered into `core`. Nothing outside `devices/` imports `pymobiledevice3` directly except `services/detector.py` and `services/developer_mode.py`.

- **`core/interfaces.py`** — the three abstractions everything else is built on: `ILocationDevice` (connect/set_location/reset_location/disconnect, usable as a context manager), `IMovementStrategy` (lazily yields `GeoPoint`s), `IDeviceDetector` (scan → `list[DeviceInfo]`).
- **`core/models.py`** — `GeoPoint` (validates lat/lon range) and `DeviceInfo`/`DeviceType` (`IOS_MODERN` iOS ≥17, `IOS_LEGACY` iOS <17, `UNKNOWN`).
- **`core/factory.py`** — `DeviceFactory`: a `DeviceType → ILocationDevice impl` registry populated by decorators (`@DeviceFactory.register(DeviceType.X)`) on the concrete classes in `devices/`. Adding a new device type means adding a new class there, not touching the factory. `virtual_location/devices/__init__.py` must be imported before `DeviceFactory.create()` is called anywhere (both entry points do this) — it's what triggers the registration side effects.
- **`core/async_bridge.py`** — `pymobiledevice3` (v9.x) is async-only; the rest of the app is sync. `AsyncBridge` runs a dedicated background event loop per device connection and exposes `run(coro)` for synchronous callers. A persistent loop (not `asyncio.run` per call) is required because device connections (lockdown socket / RSD tunnel) are stateful and bound to the loop that created them.
- **`core/geo_math.py`** — haversine distance / bearing / destination-point, used to interpolate intermediate points along a route at a constant speed.
- **`devices/ios_legacy.py`** (iOS <17) — talks to `com.apple.dt.simulatelocation` directly over the lockdown/USB connection via `DtSimulateLocation`. Requires the Developer Disk Image to be mounted.
- **`devices/ios_modern.py`** (iOS ≥17) — the old service was removed in iOS 17; this opens a userspace RSD tunnel (`UserspaceRsdTunnel`, pure-Python, no root/`tunneld` daemon needed) then a DVT `LocationSimulation` channel. Requires the device unlocked, computer trusted, and Developer Mode enabled.
- **`services/detector.py`** — `UsbmuxDeviceDetector.scan()` lists USB-attached devices via `pymobiledevice3`'s usbmux, classifying each into `DeviceType` by iOS major version (threshold 17). Devices that are attached but untrusted/locked still show up, tagged `UNKNOWN`.
- **`services/developer_mode.py`** — enables Developer Mode (iOS 16+) via the `com.apple.amfi.lockdown` service (`AmfiService`). Split into three standalone calls rather than using `AmfiService.enable_developer_mode(enable_post_restart=True)`'s built-in heartbeat-based blocking wait, because the flow spans a device reboot the UI needs to narrate: reveal the toggle + request enable (device reboots) → poll usbmux for disconnect then reconnect + a successful lockdown handshake (proxy for "unlocked and trusted again") → `enable_developer_mode_post_restart()` to answer the on-device confirmation prompt. `DeveloperModeSetupController` runs this on a background thread with cancellable polling and callbacks, mirroring `LocationController`'s callback pattern.
- **`services/controller.py`** — `LocationController` runs a strategy's point stream against a device on a background thread; exposes `on_point`/`on_error`/`on_finished` callbacks (fired off-thread — the GUI marshals them back via Qt signals, see below).
- **`services/routing.py`** — calls the public OSRM demo server to turn a start/end `GeoPoint` into a road-following point list. Also requests `steps=true` and extracts junctions (intersections with ≥3 bearings) from the response; `plan_route_with_stops` / `plan_route_segments_with_stops` roll the dice **at planning time** to pick which junctions get a red light (40% per junction, ≥80 m apart) and a random 20–40 s wait each, returned as `RouteStop`s (defined in `core/models.py`).
- **`services/geocoder.py`** — place name → `GeoPoint` via the public Nominatim API. Also accepts raw `"lat,lon"` input (no network). Has Taiwan-specific query normalization: strips common station suffixes (火車站/捷運站/車站/站) and reformats concatenated Taiwanese addresses (which OSM expects space-separated) before querying, then merges/dedupes candidates across variants so ambiguous place names can be disambiguated by the caller.
- **`strategies/route.py`** — `GpxRouteStrategy` walks a polyline (from a GPX file or, in the GUI, directly from `routing.plan_route`'s output) and yields interpolated points at a fixed time interval for a given speed; `loop=True` repeats indefinitely. `jitter_m > 0` overlays simulated GPS noise on every emitted point (AR(1) drift — errors are correlated across ticks like a real receiver, capped at 3× amplitude; GUI uses 3 m foot / 4 m bike, matching typical smartphone GPS error); `stops` (list of `RouteStop`) makes playback pause in place at matched route vertices (±15 m; start/end vertices and unmatched stops are ignored, which is what makes "resume from current position" safe), still emitting jittered points while waiting.
- **`ui/main_window.py`** / **`ui/signals.py`** — `LocationController` and detector/geocoder/router calls all run on plain `threading.Thread`s; `AppSignals` (a `QObject` with `Signal`s) is the only sanctioned way results cross back onto the Qt main thread — never touch widgets directly from a worker thread.

## Non-obvious gotchas

- `reset_location()` on both device implementations sleeps ~1.5s after sending the clear command before tearing down the connection: the underlying "stop simulation" message is fire-and-forget, and closing the tunnel/socket immediately can drop it in transit, leaving the device stuck in simulated location.
- The map view (`ui/map_view.html`) loads Leaflet and OSM tiles from remote hosts despite being opened via `file://`; `WebAttribute.LocalContentCanAccessRemoteUrls` must stay enabled or the map silently fails to render.
