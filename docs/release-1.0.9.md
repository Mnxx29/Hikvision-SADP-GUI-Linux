# 1.0.9 — RTSP live preview, Sub/Main stream toggle, snapshots, and camera switcher

Built for quick visual verification of Hikvision cameras directly from the discovery list:

- **Minimal RTSP live preview window:** select any discovered device and click **Preview** (or right-click → **Live Preview (RTSP)**) to open a clean dark preview window powered by `ffmpeg` over TCP.
- **Auto-hiding credentials bar:** enter camera credentials once (or pre-fill automatically from the security panel); the login bar hides automatically as soon as live video starts and reopens on `401 Unauthorized` errors.
- **Sub Stream / Main Stream switch:** toggle seamlessly between Sub Stream (`102`, default for fast startup) and Main Stream (`101`) with a single click and zero stale frames across switches.
- **Snapshot capture:** save the current live video frame to `.jpg` or `.png` with a timestamped filename (`snapshot_<ip>_<timestamp>.jpg`).
- **In-window camera selector:** switch between any discovered cameras directly from a compact scrollable dropdown inside the preview window without closing it.
- **Zero Python dependency bloat:** `ffmpeg` is added to Debian `Recommends:` (auto-installed via `apt`, with a clear install hint if missing on minimal or tarball setups), preserving full PyQt6 and PyQt5 compatibility.

Verified on Ubuntu 24.04 LTS against a live Hikvision 5MP camera (Sub Stream `640×360` and Main Stream `3072×1728` scaled to `1280×720`) with all 64 automated unit and offscreen GUI tests passing.
