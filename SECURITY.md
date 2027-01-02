# Security Policy

## Reporting a Vulnerability

If you discover a security issue in Wirsung AI (credential handling, encryption, OAuth2 callback handling, or packaging integrity), please report it privately via **GitHub Security Advisories** (`https://github.com/rufflesia/wirsung-ai/security/advisories/new`) or open an issue without exposing sensitive credentials.

---

## Security Architecture

- **Encryption at Rest:** All credentials, OAuth2 tokens, JSON history backups, and SQLite free-text notes are encrypted with authenticated **AES-256-GCM** (`src/wirsung_ai/security.py`).
- **Key Protection:** Master keys are wrapped using **Windows DPAPI** on Windows and restricted to `0600` owner-only permissions on Linux.
- **Loopback-Only Local Daemon Client:** Optional forecast daemon integration strictly enforces loopback hosts (`127.0.0.1` / `localhost` / `::1`) on unprivileged ports (`1024–65535`), disables redirects and OS proxies, caps response size (`128 KB`), encrypts the shared Bearer token at rest, and never executes external binaries.
- **Hardened OAuth2 & TLS:** Random 256-bit CSRF `state` verification, loopback-only redirect enforcement, strict TLS certificate validation, disabled token redirects, and automatic secret redaction in logs/errors.
- **Clean Packaging & Reproducible CI:** All official binaries are built from public source on GitHub-hosted runners with `--noupx`, zero `subprocess`/`PowerShell` calls in `src/`, Bandit static security scanning, and published `SHA256SUMS.txt` checksums.

---

## Verifying Official Releases

1. Download `SHA256SUMS.txt` alongside your installer from [GitHub Releases](https://github.com/rufflesia/wirsung-ai/releases).
2. Verify the file hash on Windows (PowerShell):
   ```powershell
   Get-FileHash .\WirsungAI-v0.6.0-Windows-Setup.exe -Algorithm SHA256
   ```
3. On signed Windows releases, verify the Authenticode digital signature via **File Properties → Digital Signatures** (certificate issued by **SignPath Foundation**).
