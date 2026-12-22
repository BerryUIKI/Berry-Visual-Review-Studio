"""Local reviewer accounts and signed session cookies."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

USERNAME_RE = re.compile(r"^[\w.@-]{2,32}$", re.UNICODE)
PASSWORD_MIN_LENGTH = 6
SESSION_TTL_SECONDS = 7 * 24 * 60 * 60
PBKDF2_ITERATIONS = 120_000
COOKIE_NAME = "bvrs_session"


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64d(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode((text + padding).encode("ascii"))


class AccountError(ValueError):
    """Account validation or authentication failure."""


class AccountStore:
    """Persist local reviewer accounts and issue HMAC-signed session tokens."""

    def __init__(self, data_dir):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.data_dir / "accounts.json"
        self.secret_path = self.data_dir / "session-secret"
        self._lock = threading.RLock()
        self._data = self._load_accounts()
        self._secret = self._load_secret()

    def _load_accounts(self) -> dict:
        if self.path.is_file():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                data = {}
        else:
            data = {}
        if not isinstance(data, dict) or not isinstance(data.get("accounts"), list):
            data = {"version": 1, "accounts": []}
        return data

    def _save_accounts(self) -> None:
        temp = self.path.with_name(self.path.name + ".tmp")
        temp.write_text(
            json.dumps(self._data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(temp, self.path)

    def _load_secret(self) -> bytes:
        if self.secret_path.is_file():
            try:
                raw = self.secret_path.read_bytes()
                if len(raw) >= 32:
                    return raw
            except OSError:
                pass
        secret = secrets.token_bytes(32)
        self.secret_path.write_bytes(secret)
        return secret

    @staticmethod
    def public_account(account: dict) -> dict:
        return {
            "id": account["id"],
            "username": account["username"],
            "displayName": account["displayName"],
            "createdAt": account.get("createdAt"),
        }

    @staticmethod
    def _normalize_username(username: str) -> str:
        if not isinstance(username, str):
            raise AccountError("账号名格式不正确")
        normalized = username.strip().casefold()
        if not USERNAME_RE.fullmatch(normalized):
            raise AccountError("账号名需为 2–32 位字母、数字、中文或 . _ - @")
        return normalized

    @staticmethod
    def _hash_password(password: str, salt: bytes, iterations: int) -> bytes:
        return hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt,
            iterations,
        )

    def has_accounts(self) -> bool:
        with self._lock:
            return bool(self._data["accounts"])

    def get(self, account_id: str):
        with self._lock:
            for account in self._data["accounts"]:
                if account["id"] == account_id:
                    return self.public_account(account)
        return None

    def register(self, username: str, display_name: str, password: str) -> dict:
        normalized = self._normalize_username(username)
        if display_name is None:
            display_name = ""
        if not isinstance(display_name, str):
            raise AccountError("显示名称必须是字符串")
        display = display_name.strip() or normalized
        if len(display) > 32:
            raise AccountError("显示名称不能超过 32 个字符")
        if not isinstance(password, str) or len(password) < PASSWORD_MIN_LENGTH:
            raise AccountError(f"密码至少需要 {PASSWORD_MIN_LENGTH} 位")

        with self._lock:
            if any(a["username"].casefold() == normalized for a in self._data["accounts"]):
                raise AccountError("该账号名已被使用")
            salt = secrets.token_bytes(16)
            digest = self._hash_password(password, salt, PBKDF2_ITERATIONS)
            account = {
                "id": "usr-" + uuid.uuid4().hex[:12],
                "username": normalized,
                "displayName": display,
                "salt": base64.b64encode(salt).decode("ascii"),
                "passwordHash": base64.b64encode(digest).decode("ascii"),
                "iterations": PBKDF2_ITERATIONS,
                "createdAt": _now(),
            }
            self._data["accounts"].append(account)
            self._save_accounts()
            return self.public_account(account)

    def authenticate(self, username: str, password: str):
        try:
            normalized = self._normalize_username(username)
        except AccountError:
            return None
        if not isinstance(password, str) or not password:
            return None
        with self._lock:
            for account in self._data["accounts"]:
                if account["username"].casefold() != normalized:
                    continue
                salt = base64.b64decode(account["salt"])
                expected = base64.b64decode(account["passwordHash"])
                actual = self._hash_password(
                    password,
                    salt,
                    int(account.get("iterations", PBKDF2_ITERATIONS)),
                )
                if hmac.compare_digest(actual, expected):
                    return self.public_account(account)
        return None

    def issue_token(self, account_id: str) -> str:
        payload = {
            "sub": account_id,
            "iat": int(time.time()),
            "exp": int(time.time()) + SESSION_TTL_SECONDS,
        }
        raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        encoded = _b64e(raw)
        signature = hmac.new(self._secret, encoded.encode("ascii"), hashlib.sha256).digest()
        return f"{encoded}.{_b64e(signature)}"

    def account_for_token(self, token: str):
        if not isinstance(token, str) or "." not in token:
            return None
        try:
            encoded, signature_text = token.split(".", 1)
            expected = hmac.new(
                self._secret,
                encoded.encode("ascii"),
                hashlib.sha256,
            ).digest()
            if not hmac.compare_digest(expected, _b64d(signature_text)):
                return None
            payload = json.loads(_b64d(encoded).decode("utf-8"))
            if int(payload.get("exp", 0)) < int(time.time()):
                return None
            return self.get(payload.get("sub"))
        except (ValueError, TypeError, KeyError, json.JSONDecodeError, UnicodeDecodeError):
            return None

    @staticmethod
    def session_cookie(token: str) -> str:
        return (
            f"{COOKIE_NAME}={token}; HttpOnly; SameSite=Lax; Path=/; "
            f"Max-Age={SESSION_TTL_SECONDS}"
        )

    @staticmethod
    def clear_cookie() -> str:
        return f"{COOKIE_NAME}=; HttpOnly; SameSite=Lax; Path=/; Max-Age=0"
