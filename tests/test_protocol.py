from __future__ import annotations

import base64
import json
import time

from app.connectors.protocol import (
    detect_paid_order_event,
    parse_incoming_envelope,
    parse_incoming_envelopes,
    text_send_message,
)
from app.models import IncomingMessage


def test_parse_plain_json_sync_payload():
    decoded = {
        "1": {
            "1": "message-123",
            "2": "conversation-1@goofish",
            "5": "1752818400000",
            "10": {
                "reminderTitle": "买家甲",
                "senderUserId": "buyer-1",
                "reminderContent": "还在吗",
                "reminderUrl": "https://www.goofish.com/item?itemId=item-9&foo=bar",
            },
        }
    }
    encoded = base64.b64encode(json.dumps(decoded).encode("utf-8")).decode("ascii")
    envelope = {"body": {"syncPushPackage": {"data": [{"data": encoded}]}}}
    message = parse_incoming_envelope(envelope, "seller-1")
    assert message is not None
    assert message.external_id == "message-123"
    assert message.conversation_id == "conversation-1"
    assert message.item_id == "item-9"
    assert message.text == "还在吗"
    assert message.is_self is False


def test_real_user_structure_is_not_used_as_message_id():
    decoded = {
        "1": {
            "1": {"1": "buyer-1@goofish"},
            "2": "conversation-1@goofish",
            "5": "1752818400000",
            "10": {
                "reminderTitle": "买家甲",
                "senderUserId": "buyer-1",
                "reminderContent": "你好",
            },
        }
    }
    encoded = base64.b64encode(json.dumps(decoded).encode("utf-8")).decode("ascii")
    envelope = {"body": {"syncPushPackage": {"data": [{"data": encoded}]}}}

    message = parse_incoming_envelope(envelope, "seller-1")

    assert message is not None
    assert message.external_id != "{'1': 'buyer-1@goofish'}"
    assert len(message.external_id) == 64


def test_parse_all_items_in_sync_package():
    first = base64.b64encode(json.dumps({"not": "a chat message"}).encode()).decode()
    second_payload = {
        "1": {
            "1": "message-456",
            "2": "conversation-1@goofish",
            "5": "1752818401000",
            "10": {
                "reminderTitle": "买家甲",
                "senderUserId": "buyer-1",
                "reminderContent": "还在吗",
            },
        }
    }
    second = base64.b64encode(json.dumps(second_payload).encode()).decode()
    envelope = {
        "body": {
            "syncPushPackage": {
                "data": [{"data": first}, {"data": second}],
            }
        }
    }

    messages = parse_incoming_envelopes(envelope, "seller-1")

    assert [message.external_id for message in messages] == ["message-456"]


def test_send_payload_contains_both_receivers():
    payload = text_send_message("c-1", "buyer-1", "seller-1", "你好")
    receivers = payload["body"][1]["actualReceivers"]
    assert receivers == ["buyer-1@goofish", "seller-1@goofish"]


def test_paid_event_requires_system_structure_and_order_id():
    order_id = "2026071900000001"
    raw = {
        "1": {
            "7": 1,
            "6": {"3": {"4": 6}},
            "10": {
                "reminderContent": "[我已付款，等待你发货]",
                "extJson": json.dumps({"updateKey": "TRADE_PAID_DONE_SELLER:" + order_id}),
            },
        }
    }
    message = IncomingMessage(
        external_id="paid-event-1",
        conversation_id="conversation-1",
        sender_id="system",
        sender_name="闲鱼系统",
        item_id="item-9",
        text="[我已付款，等待你发货]",
        created_at_ms=int(time.time() * 1000),
        raw=raw,
    )
    event = detect_paid_order_event(message)
    assert event is not None
    assert event.order_id == order_id
    assert event.item_id == "item-9"

    raw["1"]["7"] = 2
    raw["1"]["6"]["3"]["4"] = 1
    raw["1"]["10"].pop("bizTag", None)
    assert detect_paid_order_event(message) is None


def test_parse_system_payment_without_sender_id():
    decoded = {
        "1": {
            "1": "paid-message-1",
            "2": "conversation-1@goofish",
            "5": "1752818400000",
            "7": 1,
            "6": {"3": {"4": 6}},
            "10": {
                "reminderTitle": "闲鱼系统",
                "reminderContent": "[我已付款，等待你发货]",
                "reminderUrl": "https://www.goofish.com/item?itemId=item-9",
                "extJson": json.dumps(
                    {"updateKey": "TRADE_PAID_DONE_SELLER:2026071900000001"}
                ),
            },
        }
    }
    encoded = base64.b64encode(json.dumps(decoded).encode("utf-8")).decode("ascii")
    envelope = {"body": {"syncPushPackage": {"data": [{"data": encoded}]}}}
    message = parse_incoming_envelope(envelope, "seller-1")
    assert message is not None
    assert message.sender_id == "system"
    assert detect_paid_order_event(message) is not None
