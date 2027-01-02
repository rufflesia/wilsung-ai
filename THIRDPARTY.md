# Third-Party Notices & Trademark Acknowledgments

Wirsung AI is an independent open-source desktop client (`GPL-3.0-or-later`) and relies on third-party libraries, build tools, and external service ecosystems. This document lists all applicable trademark notices, open-client boundaries, medical disclaimers, and third-party software licenses.

---

## 1. Open-Source Client Boundary & External Services

- **GPL-3.0 Desktop Client:** All source code distributed in this repository and compiled into `WirsungAI.exe` / `WirsungAI` is licensed under **GNU GPL v3.0 or later (`GPL-3.0-or-later`)** in full compliance with PyQt6.
- **Network Separation:** External and local sidecar services (such as Dexcom Share, Dexcom API v3, or an optional user-installed local loopback forecast daemon speaking `docs/LOCAL_DAEMON_PROTOCOL.md`) are independent processes accessed exclusively over standard HTTP/HTTPS + JSON protocols. No closed-source weights, proprietary inference libraries, or non-GPL binaries are embedded in or linked into Wirsung AI.

---

## 2. Dexcom Trademark & Non-Affiliation Notice

- **Independent Project:** Wirsung AI is an **unofficial, independent, community-developed** software project. It is **not affiliated with, endorsed by, sponsored by, maintained by, or officially supported by Dexcom, Inc.**
- **Trademarks:** **Dexcom**, **Dexcom G7**, **Dexcom G6**, **Dexcom ONE+**, **Dexcom Share**, **Dexcom Follow**, and **Dexcom CLARITY** are registered trademarks or trademarks of **Dexcom, Inc.** in the United States and/or other countries. All product names, logos, and brands mentioned in this project remain the property of their respective owners and are used solely to indicate technical compatibility.
- **Service Terms:** Users are responsible for complying with Dexcom's Terms of Use and Privacy Policy when connecting their own Dexcom Share account, importing personal Dexcom CLARITY CSV exports, or using developer credentials with the official Dexcom API v3.

---

## 3. Medical Safety Disclaimer

- **Not a Medical Device:** Wirsung AI is **not** a medical device and has **not** been cleared, approved, or certified by the U.S. Food and Drug Administration (FDA), the European Medicines Agency (EMA / CE MDR), or any other regulatory authority.
- **Informational Use Only:** All glucose readings, charts, trend arrows, event markers, and alerts displayed by Wirsung AI are provided strictly for personal convenience, visualization, and data logging.
- **No Treatment Decisions:** **Never** make insulin dosing, carbohydrate treatment, or medical care decisions based solely on data displayed in Wirsung AI. Always rely on your official Dexcom receiver/mobile application and confirm with a blood glucose meter whenever readings do not match your symptoms.

---

## 4. Third-Party Runtime Dependencies

| Component | Upstream Project / Author | License | Purpose in Wirsung AI |
|---|---|---|---|
| **PyQt6** | Riverbank Computing Limited (`https://riverbankcomputing.com/software/pyqt/`) | GNU GPL v3.0 | Native cross-platform desktop UI, system tray, custom QPainter charts & animations |
| **Qt 6** | The Qt Company Ltd. (`https://www.qt.io/`) | GNU LGPL v3.0 / GPL v3.0 | Underlying GUI and networking framework used by PyQt6 |
| **pydexcom** | Gage Benne & contributors (`https://github.com/gagebenne/pydexcom`) | MIT License | Python client for retrieving personal glucose readings via Dexcom Share |
| **cryptography** | Python Cryptographic Authority (`https://cryptography.io/`) | Apache-2.0 / BSD-3-Clause | AES-256-GCM authenticated encryption at rest for credentials, notes, and history files |
| **Requests** | Python Software Foundation / Kenneth Reitz (`https://requests.readthedocs.io/`) | Apache License 2.0 | HTTP client for Dexcom Share and optional Dexcom API v3 OAuth2 endpoints |
| **urllib3** | Andrey Petrov & contributors (`https://urllib3.readthedocs.io/`) | MIT License | HTTP connection pooling (dependency of `requests`) |
| **certifi** | Kenneth Reitz & contributors (`https://github.com/certifi/python-certifi`) | MPL-2.0 | Root TLS certificate bundle (dependency of `requests`) |
| **charset-normalizer** | Ahmed Tahri (`https://github.com/Ousret/charset_normalizer`) | MIT License | Character encoding detection (dependency of `requests`) |
| **idna** | Kim Davies (`https://github.com/kjd/idna`) | BSD-3-Clause | Internationalized Domain Names support (dependency of `requests`) |

---

## 5. Build, Signing, Packaging & Typography Tools

| Component | Upstream Project / Author | License | Purpose |
|---|---|---|---|
| **PyInstaller** | PyInstaller Development Team (`https://pyinstaller.org/`) | GPL v2.0 (with Bootloader Exception) | Packages standalone Windows `.exe` and Linux binaries in GitHub Actions |
| **Inno Setup** | Jordan Russell (`https://jrsoftware.org/isinfo.php`) | Inno Setup License (Modified BSD) | Builds the native Windows Setup wizard (`WirsungAI-Setup.exe`) in GitHub Actions |
| **SignPath.io / SignPath Foundation** | SignPath (`https://signpath.io`, `https://signpath.org`) | Free Open-Source Code Signing | Automated Authenticode code signing for verified GitHub Actions releases |
| **DM Sans** | Colophon Foundry / Google Fonts (`https://fonts.google.com/specimen/DM+Sans`) | SIL Open Font License 1.1 | Primary UI font family fallback |
| **pytest** | pytest-dev (`https://docs.pytest.org/`) | MIT License | Automated unit, concurrency, crypto, and security regression testing |
| **Bandit** | PyCQA (`https://bandit.readthedocs.io/`) | Apache-2.0 | Static Python security vulnerability analysis in GitHub Actions |
| **softprops/action-gh-release** | Doug Tangren (`https://github.com/softprops/action-gh-release`) | MIT License | Publishes compiled Windows and Linux binaries to GitHub Releases |

---

## 6. License Texts & Source Availability

Full license texts for each third-party package are available at their respective upstream repositories listed above and are also included inside the Python package metadata of installed distributions. In accordance with GNU GPL v3.0, the complete corresponding source code for Wirsung AI is publicly distributed in this repository.
