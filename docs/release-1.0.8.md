# 1.0.8 — auto-scan on launch, right-click copy menu, and keyboard shortcuts

Built for even faster on-site workflows:

- **Auto-scan on launch:** opening `sadp-gui` now starts scanning immediately so discovered devices appear on screen right away without having to click *Scan network*.
- **Right-click context menu on the device table:** right-click any device row to copy its **IP**, **MAC**, **Serial**, **Model**, or a full **Row Summary** (`IP | MAC | Model | Serial`) to the clipboard, or open its web interface directly in your default browser.
- **Keyboard shortcuts:** `F5` / `Ctrl+R` to re-scan, `Ctrl+F` to jump straight to the filter bar, and `Ctrl+C` on the table to copy the active cell (or IP from the checkbox column).
- **Clean multi-distro packaging hardening:** ensures `/etc/sysctl.d` exists before writing kernel network settings on minimal Linux installs.

Verified on Ubuntu 24.04.5 LTS with all 50 automated unit and offscreen GUI tests passing, and compatible with both PyQt6 (Ubuntu 24.04+) and PyQt5 (Ubuntu 22.04 LTS).
