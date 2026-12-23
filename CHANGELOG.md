# Changelog

## 1.0.9 — 2026-12-23

- Add a lightweight VLC-style RTSP live preview window (`rtsp_preview.py`) accessible from the **Preview** toolbar button and right-click context menu.
- Support switching between **Sub Stream** (`102`) and **Main Stream** (`101`) in one click, with generation-guarded frame delivery and clean FFmpeg subprocess teardown.
- Add **Snapshot** capture (`.jpg` / `.png`) directly from the live video feed.
- Add a compact, single-click scrollable **device selector dropdown** inside the preview window to switch between discovered cameras on the fly.
- Auto-hide the credentials bar once video is live and reopen it automatically on authentication errors (`401`).
- Recommend `ffmpeg` in the Debian package (`packaging/debian/control`) and bundle `rtsp_preview.py` in `.deb` and `.tar.gz` releases.

## 1.0.8 — 2026-12-17

- Start scanning automatically as soon as `sadp-gui` launches.
- Add a bilingual right-click context menu on device rows to copy IP, MAC, full Serial, Model, or Row Summary, and open the device in the default browser.
- Add keyboard shortcuts: `F5` / `Ctrl+R` (scan), `Ctrl+F` (focus filter), and `Ctrl+C` (copy selected table cell).
- Ensure `/etc/sysctl.d` exists before writing `60-hikvision-sadp.conf` in `network_setup.py`.

## 1.0.7 — 2026-12-16

- Support Ubuntu 22.04 LTS via a PyQt6/PyQt5 compatibility layer (`qt_compat.py`) and Debian dependency `python3-pyqt6 (>= 6.2) | python3-pyqt5 (>= 5.15)` (Ubuntu 22.04 ships `python3-pyqt5`, not `python3-pyqt6`).
- Run automated unit and offscreen GUI tests on both `ubuntu-22.04` (PyQt5) and `ubuntu-24.04` (PyQt6) in CI.
- Switch Ubuntu APT install instructions from `curl` to `wget` (preinstalled on Ubuntu Desktop).
- Replace the minimal GitHub Pages APT index with a full black-and-red product landing page with distro install tabs and ES/EN toggle.

## 1.0.6 — 2026-12-16

- Close the window immediately without prompting even while an SADP scan is still running, with cooperative scan cancellation.
- Fix `QMessageBox`/`QDialog` contrast so dialog text stays readable on dark Ubuntu desktop themes.
- Add a signed APT repository workflow on GitHub Pages (`gh-pages`) and bundle the APT keyring and DEB822 `.sources` entry in the `.deb` package for automatic `sudo apt update && sudo apt upgrade` updates.

## 1.0.5 — 2026-10-27

- Show each device as its SADP response arrives instead of waiting for the scan timeout; keep one row per MAC.
- Apply the active filter to newly discovered rows and update the count during the scan.
- Open a device's web interface immediately when its IP is double-clicked, without a confirmation dialog.

## 1.0.4 — 2026-10-21

- Introduce a charcoal and red workspace with a branded header, separate device actions and alternating table rows.
- Remove the icon's white exterior and supply transparent icons for launchers and windows.
- Move English/Spanish selection into the settings menu, with complete language names and the saved preference retained.
- Keep translated buttons at their required width and preserve readable table columns with horizontal scrolling beside the network panel.
- Set Qt's desktop identity to match the launcher, including Wayland app ID and X11 startup class.
- Install themed icons and refresh icon caches for tarball installations too.

## 1.0.3 — 2026-10-20

- Remove passwordless sudoers and privileged commands from launch and scanning.
- Configure only SADP network settings at installation; retain their original values across upgrades and restore owned settings on removal.
- Never activate UFW automatically; track new SADP rules and preserve existing rules.
- Require an explicit, matching device acknowledgement and a successful helper exit before reporting success. Do not automatically resend uncertain changes.
- Validate IPv4, contiguous netmasks, gateways, MAC addresses and SDK ports.
- Disable unsupported HTTP/IPv6/Hik-Connect settings; retain DHCP field state when selecting a device.
- Include device serial numbers in CSV reports; properly quote CLI CSV output.
- Prevent editing discovered device identities and closing during active network operations.
- Pin the Go helper commit and Go toolchain, include its license, and run tests before packaging a release.
- Align installation paths and document tested compatibility and remaining hardware validation.
