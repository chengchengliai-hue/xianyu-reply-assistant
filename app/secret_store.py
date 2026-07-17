from __future__ import annotations

import os

import keyring


SERVICE_NAME = "xianyu-reply-assistant"
COOKIE_KEY = "xianyu-cookie"


def get_cookie() -> str:
    try:
        value = keyring.get_password(SERVICE_NAME, COOKIE_KEY)
    except Exception:
        value = None
    return (value or os.getenv("XIANYU_COOKIE", "")).strip()


def set_cookie(value: str) -> None:
    if not value.strip():
        raise ValueError("Cookie 不能为空")
    keyring.set_password(SERVICE_NAME, COOKIE_KEY, value.strip())


def clear_cookie() -> None:
    try:
        keyring.delete_password(SERVICE_NAME, COOKIE_KEY)
    except keyring.errors.PasswordDeleteError:
        pass
