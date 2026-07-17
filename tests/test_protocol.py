from __future__ import annotations

import base64
import json

from app.connectors.protocol import parse_incoming_envelope, text_send_message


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


def test_send_payload_contains_both_receivers():
    payload = text_send_message("c-1", "buyer-1", "seller-1", "你好")
    receivers = payload["body"][1]["actualReceivers"]
    assert receivers == ["buyer-1@goofish", "seller-1@goofish"]
