from __future__ import annotations

import base64
import hashlib
import json
import random
import re
import time
import uuid
from typing import Any
from urllib.parse import parse_qs, urlparse

import msgpack

from app.models import IncomingMessage


def parse_cookie_string(cookie_string: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for part in cookie_string.split(";"):
        if "=" not in part:
            continue
        key, value = part.strip().split("=", 1)
        if key:
            result[key] = value
    return result


def generate_mid() -> str:
    return f"{random.randint(100, 999)}{int(time.time() * 1000)} 0"


def generate_message_uuid() -> str:
    return f"-{int(time.time() * 1000)}{random.randint(10, 99)}"


def generate_device_id(user_id: str) -> str:
    return f"{uuid.uuid4()}-{user_id}"


def generate_sign(timestamp: str, token: str, data: str) -> str:
    payload = f"{token}&{timestamp}&34839810&{data}"
    return hashlib.md5(payload.encode("utf-8"), usedforsecurity=False).hexdigest()


def normalize_keys(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): normalize_keys(item) for key, item in value.items()}
    if isinstance(value, list):
        return [normalize_keys(item) for item in value]
    if isinstance(value, bytes):
        try:
            return value.decode("utf-8")
        except UnicodeDecodeError:
            return base64.b64encode(value).decode("ascii")
    return value


def decode_sync_payload(value: str) -> dict[str, Any] | None:
    cleaned = re.sub(r"[^A-Za-z0-9+/=]", "", value)
    cleaned += "=" * (-len(cleaned) % 4)
    try:
        raw = base64.b64decode(cleaned)
    except Exception:
        return None

    try:
        decoded = json.loads(raw.decode("utf-8"))
        return normalize_keys(decoded) if isinstance(decoded, dict) else None
    except Exception:
        pass

    try:
        decoded = msgpack.unpackb(raw, raw=False, strict_map_key=False)
        decoded = normalize_keys(decoded)
        return decoded if isinstance(decoded, dict) else None
    except Exception:
        return None


def extract_item_id(reminder_url: str) -> str | None:
    try:
        query = parse_qs(urlparse(reminder_url).query)
        values = query.get("itemId") or query.get("item_id") or query.get("id")
        return str(values[0]) if values else None
    except Exception:
        match = re.search(r"(?:itemId|item_id|id)=([^&]+)", reminder_url)
        return match.group(1) if match else None


def parse_incoming_envelope(envelope: dict[str, Any], my_user_id: str) -> IncomingMessage | None:
    try:
        sync_data = envelope["body"]["syncPushPackage"]["data"][0]
        encoded = sync_data["data"]
    except (KeyError, IndexError, TypeError):
        return None

    message = decode_sync_payload(str(encoded))
    if not message:
        return None

    root = message.get("1")
    if not isinstance(root, dict):
        return None
    reminder = root.get("10")
    if not isinstance(reminder, dict) or "reminderContent" not in reminder:
        return None

    text = str(reminder.get("reminderContent", "")).strip()
    sender_id = str(reminder.get("senderUserId", ""))
    sender_name = str(reminder.get("reminderTitle", ""))
    conversation_id = str(root.get("2", "")).split("@")[0]
    if not text or not sender_id or not conversation_id:
        return None

    try:
        created_at_ms = int(root.get("5") or time.time() * 1000)
    except (TypeError, ValueError):
        created_at_ms = int(time.time() * 1000)
    item_id = extract_item_id(str(reminder.get("reminderUrl", "")))
    raw_message_id = root.get("1") or reminder.get("messageId")
    if raw_message_id:
        external_id = str(raw_message_id)
    else:
        identity = f"{conversation_id}|{sender_id}|{created_at_ms}|{text}"
        external_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()

    return IncomingMessage(
        external_id=external_id,
        conversation_id=conversation_id,
        sender_id=sender_id,
        sender_name=sender_name,
        item_id=item_id,
        text=text,
        created_at_ms=created_at_ms,
        is_self=sender_id == my_user_id,
        raw=message,
    )


def registration_message(access_token: str, device_id: str) -> dict[str, Any]:
    return {
        "lwp": "/reg",
        "headers": {
            "cache-header": "app-key token ua wv",
            "app-key": "444e9908a51d1cb236a27862abc769c9",
            "token": access_token,
            "ua": "Mozilla/5.0 Chrome/133.0.0.0 DingTalk(2.1.5) OS(macOS) Browser(Chrome/133.0.0.0)",
            "dt": "j",
            "wv": "im:3,au:3,sy:6",
            "sync": "0,0;0;0;",
            "did": device_id,
            "mid": generate_mid(),
        },
    }


def sync_ack_message() -> dict[str, Any]:
    now_ms = int(time.time() * 1000)
    return {
        "lwp": "/r/SyncStatus/ackDiff",
        "headers": {"mid": generate_mid()},
        "body": [{
            "pipeline": "sync",
            "tooLong2Tag": "PNM,1",
            "channel": "sync",
            "topic": "sync",
            "highPts": 0,
            "pts": now_ms * 1000,
            "seq": 0,
            "timestamp": now_ms,
        }],
    }


def text_send_message(
    conversation_id: str, recipient_id: str, my_user_id: str, text: str
) -> dict[str, Any]:
    content = {
        "contentType": 1,
        "text": {"text": text},
    }
    encoded = base64.b64encode(
        json.dumps(content, ensure_ascii=False).encode("utf-8")
    ).decode("ascii")
    return {
        "lwp": "/r/MessageSend/sendByReceiverScope",
        "headers": {"mid": generate_mid()},
        "body": [
            {
                "uuid": generate_message_uuid(),
                "cid": f"{conversation_id}@goofish",
                "conversationType": 1,
                "content": {
                    "contentType": 101,
                    "custom": {"type": 1, "data": encoded},
                },
                "redPointPolicy": 0,
                "extension": {"extJson": "{}"},
                "ctx": {"appVersion": "1.0", "platform": "web"},
                "mtags": {},
                "msgReadStatusSetting": 1,
            },
            {"actualReceivers": [f"{recipient_id}@goofish", f"{my_user_id}@goofish"]},
        ],
    }
