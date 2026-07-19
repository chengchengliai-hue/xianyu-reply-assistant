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

from app.models import IncomingMessage, PaidOrderEvent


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


def _json_dict(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if not isinstance(value, str) or not value.strip():
        return {}
    try:
        parsed = json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _find_long_numeric(value: Any, preferred_key: bool = False, depth: int = 0) -> str | None:
    if depth > 8:
        return None
    if isinstance(value, dict):
        preferred_names = {"orderid", "order_id", "bizorderid", "mainorderid", "tradeid"}
        for key, nested in value.items():
            if str(key).lower() in preferred_names:
                found = _find_long_numeric(nested, True, depth + 1)
                if found:
                    return found
            if str(key).lower() == "updatekey":
                found = _find_long_numeric(nested, True, depth + 1)
                if found:
                    return found
        for key, nested in value.items():
            if str(key).lower() in {"itemid", "item_id", "userid", "user_id"}:
                continue
            found = _find_long_numeric(nested, preferred_key, depth + 1)
            if found:
                return found
        return None
    if isinstance(value, list):
        for nested in value[:50]:
            found = _find_long_numeric(nested, preferred_key, depth + 1)
            if found:
                return found
        return None
    text = str(value or "")
    if preferred_key:
        match = re.search(r"\d{16,}", text)
        return match.group(0) if match else None
    if "updateKey" in text or "orderId" in text or "bizOrder" in text:
        match = re.search(r"\d{16,}", text)
        return match.group(0) if match else None
    return None


def detect_paid_order_event(message: IncomingMessage) -> PaidOrderEvent | None:
    """只接受带系统消息结构、商品 ID 和订单 ID 的已付款事件。"""
    raw = message.raw
    root = raw.get("1") if isinstance(raw, dict) else None
    if not isinstance(root, dict):
        return None
    reminder = root.get("10")
    content = root.get("6")
    content_3 = content.get("3") if isinstance(content, dict) else None
    if not isinstance(reminder, dict):
        return None

    biz_tag_raw = str(reminder.get("bizTag", "") or "")
    biz_tag = _json_dict(biz_tag_raw)
    ext_json = _json_dict(reminder.get("extJson", ""))
    try:
        message_direction = int(root.get("7") or 0)
    except (TypeError, ValueError):
        message_direction = 0
    try:
        content_type = int(content_3.get("4") or 0) if isinstance(content_3, dict) else 0
    except (TypeError, ValueError):
        content_type = 0
    task_name = str(biz_tag.get("taskName", "") or "")
    is_system = (
        message_direction == 1
        or content_type == 6
        or bool(task_name)
        or "SECURITY" in biz_tag_raw
        or "taskId" in biz_tag_raw
    )
    if not is_system:
        return None

    texts = [
        message.text,
        str(reminder.get("reminderContent", "") or ""),
        str(reminder.get("detailNotice", "") or ""),
        str(reminder.get("reminderNotice", "") or ""),
        str(reminder.get("redReminder", "") or ""),
        str((raw.get("3") or {}).get("redReminder", "") if isinstance(raw.get("3"), dict) else ""),
        task_name,
        str(ext_json.get("updateKey", "") or ""),
    ]
    payment_markers = (
        "[我已付款，等待你发货]",
        "[已付款，待发货]",
        "[买家已付款]",
        "付款完成待发货",
        "TRADE_PAID_DONE_SELLER",
    )
    evidence = next(
        (marker for marker in payment_markers if any(marker.lower() in text.lower() for text in texts)),
        "",
    )
    if not evidence:
        return None

    order_id = _find_long_numeric(ext_json) or _find_long_numeric(raw)
    item_id = message.item_id
    if not order_id or not item_id:
        return None
    return PaidOrderEvent(
        event_id=message.external_id,
        order_id=order_id,
        item_id=item_id,
        conversation_id=message.conversation_id,
        evidence=evidence,
    )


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
    content = root.get("6")
    content_3 = content.get("3") if isinstance(content, dict) else None
    biz_tag_raw = str(reminder.get("bizTag", "") or "")
    try:
        is_system_message = (
            int(root.get("7") or 0) == 1
            or (isinstance(content_3, dict) and int(content_3.get("4") or 0) == 6)
            or "taskId" in biz_tag_raw
            or "SECURITY" in biz_tag_raw
        )
    except (TypeError, ValueError):
        is_system_message = False
    if not sender_id and is_system_message:
        sender_id = "system"
        sender_name = sender_name or "闲鱼系统"
    if not text or not sender_id or not conversation_id:
        return None

    try:
        created_at_ms = int(root.get("5") or time.time() * 1000)
    except (TypeError, ValueError):
        created_at_ms = int(time.time() * 1000)
    item_id = extract_item_id(str(reminder.get("reminderUrl", "")))
    raw_message_id = (
        reminder.get("messageId")
        or reminder.get("message_id")
        or root.get("messageId")
        or root.get("message_id")
        or root.get("1")
    )
    # 真实推送中 root["1"] 可能是用户结构，例如
    # {"1": "buyer-id@goofish"}。它不是消息 ID，若直接转为字符串，
    # 同一买家的所有后续消息都会被数据库误判为重复消息。
    if isinstance(raw_message_id, (str, int)) and str(raw_message_id).strip():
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


def parse_incoming_envelopes(
    envelope: dict[str, Any], my_user_id: str
) -> list[IncomingMessage]:
    """解析一个同步包中的全部消息，而不是只读取 data[0]。"""
    try:
        sync_items = envelope["body"]["syncPushPackage"]["data"]
    except (KeyError, TypeError):
        return []
    if not isinstance(sync_items, list):
        return []

    messages: list[IncomingMessage] = []
    for sync_item in sync_items:
        if not isinstance(sync_item, dict):
            continue
        single_envelope = {
            "body": {"syncPushPackage": {"data": [sync_item]}}
        }
        parsed = parse_incoming_envelope(single_envelope, my_user_id)
        if parsed:
            messages.append(parsed)
    return messages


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
