# 1.0.6 — instant close and signed APT repository

Closing the window now exits immediately without a confirmation dialog, even while a discovery scan is still running. Native SADP discovery supports cooperative cancellation and stops cleanly within milliseconds so you can open the app, check a device, and close right away.

Dialog styling (`QMessageBox` / `QDialog`) now sets an explicit light surface and dark text color so warnings and status dialogs remain readable on dark desktop themes such as Ubuntu Yaru-dark.

This release also introduces a signed APT repository published to GitHub Pages (`gh-pages`). Debian packages built from this release onward bundle the repository public keyring (`/usr/share/keyrings/hikvision-sadp-gui.gpg`) and DEB822 source configuration (`/etc/apt/sources.list.d/hikvision-sadp-gui.sources`), enabling standard `sudo apt update && sudo apt upgrade` updates on Ubuntu/Debian amd64 and clean removal on `sudo apt remove hikvision-sadp-gui`.

Verified on Ubuntu 24.04.5 LTS: all 47 automated unit and offscreen GUI tests passed, live GNOME Wayland testing on a connected camera network closed mid-scan in ~22–33 ms with zero warnings, and a full local signed APT upgrade cycle (`1.0.5` -> `1.0.6` -> clean `apt remove`) succeeded.
