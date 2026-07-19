from __future__ import annotations

import asyncio
from dataclasses import replace

from app.config import settings
from app.connectors.mock import MockConnector
from app.database import Database
from app.services.runtime import BotRuntime


async def wait_until(predicate, timeout: float = 2.5) -> None:
    end = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < end:
        if predicate():
            return
        await asyncio.sleep(0.05)
    raise AssertionError("condition was not met before timeout")


async def test_mock_connector_end_to_end(tmp_path):
    config = replace(
        settings,
        database_path=tmp_path / "runtime.db",
        connector="mock",
        xianyu_enabled=False,
        message_max_age_seconds=300,
    )
    database = Database(config.database_path)
    database.initialize()
    database.upsert_product({"item_id": "demo-item", "title": "测试商品", "active": True})
    database.save_rule(
        {
            "name": "零延迟测试",
            "priority": 3000,
            "enabled": True,
            "match_type": "exact_any",
            "patterns": ["测试自动回复"],
            "conditions": {},
            "action": "reply",
            "reply_template": "测试成功",
            "risk_level": "low",
            "delay_min_seconds": 0,
            "delay_max_seconds": 0,
            "cooldown_seconds": 60,
        }
    )
    database.set_setting("auto_reply_enabled", True)
    connector = MockConnector()
    runtime = BotRuntime(config, database, connector, connect_enabled=True)
    await runtime.start()
    try:
        await wait_until(lambda: connector.status()["online"])
        await connector.inject("测试自动回复", item_id="demo-item")
        await wait_until(lambda: len(connector.sent) == 1)
        assert connector.sent[0]["text"] == "测试成功"
        messages = database.list_messages("demo-conversation")
        assert [message["direction"] for message in messages] == ["inbound", "outbound"]
    finally:
        await runtime.stop()


async def test_manual_rule_never_sends(tmp_path):
    config = replace(settings, database_path=tmp_path / "manual.db", connector="mock")
    database = Database(config.database_path)
    database.initialize()
    database.set_setting("auto_reply_enabled", True)
    connector = MockConnector()
    runtime = BotRuntime(config, database, connector, connect_enabled=True)
    await runtime.start()
    try:
        await wait_until(lambda: connector.status()["online"])
        await connector.inject("最低多少")
        await asyncio.sleep(0.2)
        conversation = database.get_conversation("demo-conversation")
        assert conversation is not None
        assert conversation["manual"] is True
        assert conversation["needs_attention"] is True
        assert connector.sent == []
    finally:
        await runtime.stop()


async def test_paid_order_auto_delivery_is_item_scoped_and_deduplicated(tmp_path):
    config = replace(settings, database_path=tmp_path / "delivery.db", connector="mock")
    database = Database(config.database_path)
    database.initialize()
    database.upsert_product({"item_id": "digital-item", "title": "电子资料", "active": True})
    database.save_delivery_rule(
        "digital-item", "网盘：https://example.test/file\n提取码：1234", True
    )
    database.set_setting("auto_delivery_enabled", True)
    connector = MockConnector()
    runtime = BotRuntime(config, database, connector, connect_enabled=True)
    await runtime.start()
    try:
        await wait_until(lambda: connector.status()["online"])
        await connector.inject(
            "你好", conversation_id="delivery-conversation", item_id="digital-item"
        )
        order_id = "2026071900000001"
        await connector.inject_paid_order(
            order_id, conversation_id="delivery-conversation", item_id="digital-item"
        )
        await wait_until(lambda: len(connector.sent) == 1)
        assert "提取码：1234" in connector.sent[0]["text"]
        assert database.list_delivery_logs()[0]["status"] == "sent"

        await connector.inject_paid_order(
            order_id, conversation_id="delivery-conversation", item_id="digital-item"
        )
        await asyncio.sleep(0.2)
        assert len(connector.sent) == 1
        assert len(database.list_delivery_logs()) == 1
    finally:
        await runtime.stop()
