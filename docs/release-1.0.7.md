# 1.0.7 — Ubuntu 22.04 LTS support and upgraded project landing page

SADP for Linux now supports **Ubuntu 22.04 LTS (Jammy)** in addition to Ubuntu 24.04 LTS (Noble):

- Lowered the minimum PyQt6 dependency from `6.4` to `6.2` across the Debian package (`python3-pyqt6 (>= 6.2)`), tarball installer, and `requirements.txt`, matching Ubuntu 22.04's system `python3-pyqt6` (`6.2.3`).
- Fixed `Qt.SortOrder` integer restoration to use `.value` for clean compatibility across PyQt6 6.2 and 6.6+.
- Added `ubuntu-22.04` alongside `ubuntu-24.04` in the automated CI test matrix.
- Upgraded the GitHub Pages APT repository site (`https://mnxx29.github.io/Hikvision-SADP-GUI-Linux/`) with a full product landing page, distro-specific install tabs, one-click copy buttons, bilingual ES/EN switcher, and `wget`-based Ubuntu install commands (no `curl` required on fresh Ubuntu Desktop installs).
