# 1.0.7 — Ubuntu 22.04 LTS support (PyQt5/PyQt6) and upgraded landing page

SADP for Linux now runs natively on **Ubuntu 22.04 LTS (Jammy)** in addition to **Ubuntu 24.04 LTS (Noble)** using pure system packages (`apt`), without requiring `pip` or a virtual environment:

- Added [qt_compat.py](https://github.com/Mnxx29/Hikvision-SADP-GUI-Linux/blob/main/qt_compat.py) supporting **PyQt6** (Ubuntu 24.04+, Debian 12+) with automatic fallback to **PyQt5** (Ubuntu 22.04 LTS, which does not ship `python3-pyqt6` in its repositories).
- Updated Debian package dependencies to `python3-pyqt6 (>= 6.2) | python3-pyqt5 (>= 5.15)` and `qt6-wayland | qtwayland5`, and updated the tarball installer and source setup script accordingly.
- Expanded CI (`test.yml`) to run all 47 automated tests on both `ubuntu-22.04` (PyQt5) and `ubuntu-24.04` (PyQt6).
- Upgraded the GitHub Pages APT repository site (`https://mnxx29.github.io/Hikvision-SADP-GUI-Linux/`) with a full black-and-red product landing page, distro-specific install tabs, bilingual ES/EN toggle, and `wget`-based Ubuntu install commands (no `curl` required on fresh Ubuntu Desktop installs).
