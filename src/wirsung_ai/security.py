import base64
import ctypes
import os
import re
import secrets
import sys
import threading
from pathlib import Path
from typing import Optional

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


ENVELOPE_PREFIX = "WIRSUNG_ENC_V1:"
LEGACY_ENVELOPE_PREFIX = "WILSUNG_ENC_V1:"
FIELD_PREFIX = "enc:v1:"
DPAPI_HEADER = b"WDPAPI1:"
RAW_KEY_HEADER = b"WRAWK1:"
KEY_LENGTH = 32
NONCE_LENGTH = 12


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", ctypes.c_uint32),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def set_owner_only_permissions(path: Path) -> None:
    if sys.platform == "win32":
        return
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def write_restricted_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f"{path.name}.{secrets.token_hex(4)}.tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    fd = os.open(str(tmp_path), flags, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        set_owner_only_permissions(tmp_path)
        os.replace(tmp_path, path)
        set_owner_only_permissions(path)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def _dpapi_protect(raw: bytes) -> bytes:
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    buf = ctypes.create_string_buffer(raw, len(raw))
    in_blob = _DataBlob(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    out_blob = _DataBlob()
    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "WirsungAI",
        None,
        None,
        None,
        0x01,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise OSError("Windows DPAPI CryptProtectData failed.")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _dpapi_unprotect(protected: bytes) -> bytes:
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    buf = ctypes.create_string_buffer(protected, len(protected))
    in_blob = _DataBlob(len(protected), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    out_blob = _DataBlob()
    ok = crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        None,
        None,
        None,
        0x01,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise OSError("Windows DPAPI CryptUnprotectData failed.")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def sanitize_secret_text(message: str) -> str:
    if not message:
        return ""
    cleaned = re.sub(r"Bearer\s+[A-Za-z0-9\-._~+/]+=*", "Bearer [REDACTED]", message, flags=re.IGNORECASE)
    cleaned = re.sub(
        r"(password|client_secret|access_token|refresh_token|auth_token|daemon_token|authorization)\s*[:=]\s*[^\s,&\'\"]+",
        r"=[REDACTED]",
        cleaned,
        flags=re.IGNORECASE,
    )
    if len(cleaned) > 300:
        return cleaned[:297] + "..."
    return cleaned


def sanitize_user_note(text: str, max_len: int = 280) -> str:
    if not text:
        return ""
    filtered = "".join(ch for ch in str(text) if ch == "\n" or ord(ch) >= 32)
    stripped = filtered.strip()
    if len(stripped) > max_len:
        return stripped[:max_len]
    return stripped


class SecretBox:
    def __init__(self, key_path: Path):
        self.key_path = Path(key_path)
        self._lock = threading.RLock()
        self._key = self._load_or_create_key()
        self._aes = AESGCM(self._key)

    def _load_or_create_key(self) -> bytes:
        with self._lock:
            if not self.key_path.exists():
                legacy_key = self.key_path.with_name("wilsung_ai.key")
                if legacy_key.exists():
                    write_restricted_bytes(self.key_path, legacy_key.read_bytes())
            if self.key_path.exists():
                blob = self.key_path.read_bytes()
                if blob.startswith(DPAPI_HEADER):
                    if sys.platform != "win32":
                        raise RuntimeError("DPAPI-protected key cannot be unlocked on non-Windows OS.")
                    key = _dpapi_unprotect(blob[len(DPAPI_HEADER):])
                    if len(key) != KEY_LENGTH:
                        raise ValueError("Invalid unwrapped key length.")
                    return key
                if blob.startswith(RAW_KEY_HEADER):
                    key = base64.b64decode(blob[len(RAW_KEY_HEADER):])
                    if len(key) != KEY_LENGTH:
                        raise ValueError("Invalid stored key length.")
                    set_owner_only_permissions(self.key_path)
                    return key
                raise ValueError("Unrecognized key file header.")

            new_key = secrets.token_bytes(KEY_LENGTH)
            if sys.platform == "win32":
                try:
                    wrapped = DPAPI_HEADER + _dpapi_protect(new_key)
                except OSError:
                    wrapped = RAW_KEY_HEADER + base64.b64encode(new_key)
            else:
                wrapped = RAW_KEY_HEADER + base64.b64encode(new_key)
            write_restricted_bytes(self.key_path, wrapped)
            return new_key

    def encrypt_bytes(self, plaintext: bytes, aad: str = "") -> bytes:
        nonce = secrets.token_bytes(NONCE_LENGTH)
        aad_bytes = aad.encode("utf-8")
        ciphertext = self._aes.encrypt(nonce, plaintext, aad_bytes)
        token = base64.urlsafe_b64encode(nonce + ciphertext)
        return ENVELOPE_PREFIX.encode("ascii") + token

    def decrypt_bytes(self, payload: bytes, aad: str = "") -> bytes:
        prefix = ENVELOPE_PREFIX.encode("ascii")
        legacy_prefix = LEGACY_ENVELOPE_PREFIX.encode("ascii")
        if payload.startswith(prefix):
            body = payload[len(prefix):].strip()
        elif payload.startswith(legacy_prefix):
            body = payload[len(legacy_prefix):].strip()
        else:
            raise ValueError("Payload is not an encrypted Wirsung envelope.")
        raw = base64.urlsafe_b64decode(body)
        if len(raw) <= NONCE_LENGTH:
            raise ValueError("Encrypted payload is truncated.")
        nonce = raw[:NONCE_LENGTH]
        ciphertext = raw[NONCE_LENGTH:]
        aad_bytes = aad.encode("utf-8")
        try:
            return self._aes.decrypt(nonce, ciphertext, aad_bytes)
        except InvalidTag as exc:
            raise ValueError("Decryption failed: integrity check (GCM tag) mismatch.") from exc

    def is_encrypted_blob(self, payload: bytes) -> bool:
        if payload.startswith(ENVELOPE_PREFIX.encode("ascii")):
            return True
        return payload.startswith(LEGACY_ENVELOPE_PREFIX.encode("ascii"))

    def encrypt_field(self, plaintext: str, context: str) -> str:
        if not plaintext:
            return ""
        if plaintext.startswith(FIELD_PREFIX):
            return plaintext
        nonce = secrets.token_bytes(NONCE_LENGTH)
        ct = self._aes.encrypt(nonce, plaintext.encode("utf-8"), context.encode("utf-8"))
        encoded = base64.urlsafe_b64encode(nonce + ct).decode("ascii")
        return f"{FIELD_PREFIX}{encoded}"

    def decrypt_field(self, stored: str, context: str) -> str:
        if not stored:
            return ""
        if not stored.startswith(FIELD_PREFIX):
            return stored
        raw = base64.urlsafe_b64decode(stored[len(FIELD_PREFIX):].encode("ascii"))
        if len(raw) <= NONCE_LENGTH:
            return ""
        nonce = raw[:NONCE_LENGTH]
        ct = raw[NONCE_LENGTH:]
        plain = self._aes.decrypt(nonce, ct, context.encode("utf-8"))
        return plain.decode("utf-8")


def load_or_create_ipc_token(data_dir: Path) -> str:
    token_path = Path(data_dir) / ".ipc_token"
    if token_path.exists():
        try:
            existing = token_path.read_text(encoding="utf-8").strip()
            if len(existing) >= 32:
                set_owner_only_permissions(token_path)
                return existing
        except OSError:
            pass
    token = secrets.token_hex(24)
    write_restricted_bytes(token_path, token.encode("utf-8"))
    return token


def read_ipc_token(data_dir: Path) -> Optional[str]:
    token_path = Path(data_dir) / ".ipc_token"
    if not token_path.exists():
        return None
    try:
        val = token_path.read_text(encoding="utf-8").strip()
        if len(val) >= 32:
            return val
        return None
    except OSError:
        return None
