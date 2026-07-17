from __future__ import annotations

from datetime import datetime

from app.database import Database
from app.models import IncomingMessage, MessageContext
from app.reply_providers.rule_provider import RuleReplyProvider


def context(text: str, product, item_id: str = "item-1") -> MessageContext:
    return MessageContext(
        message=IncomingMessage(
            external_id="m-1",
            conversation_id="c-1",
            sender_id="buyer-1",
            sender_name="买家",
            item_id=item_id,
            text=text,
            created_at_ms=1,
        ),
        product=product,
        is_first_contact=True,
        now_local=datetime(2026, 7, 18, 14, 0, 0),
    )


def test_default_product_rules_and_priority(tmp_path):
    database = Database(tmp_path / "test.db")
    database.initialize()
    database.upsert_product(
        {
            "item_id": "item-1",
            "title": "测试手机",
            "price": 1200,
            "active": True,
            "free_shipping": True,
            "supports_pickup": False,
            "dispatch_time": "付款后24小时内",
        }
    )
    provider = RuleReplyProvider(database)
    product = database.get_product("item-1")

    shipping = provider.decide(context("包邮吗", product))
    assert shipping.action == "reply"
    assert shipping.reply_text == "这个商品目前是包邮的。"

    greeting = provider.decide(context("还在吗", product))
    assert greeting.action == "reply"
    assert "测试手机" in greeting.reply_text

    bargaining = provider.decide(context("最低多少，便宜点出吗", product))
    assert bargaining.action == "manual"
    assert bargaining.rule_name == "议价转人工"


def test_unknown_message_is_ignored(tmp_path):
    database = Database(tmp_path / "test.db")
    database.initialize()
    decision = RuleReplyProvider(database).decide(
        context("一段完全没有规则覆盖的内容", database.get_product("missing"), "missing")
    )
    assert decision.action == "ignore"


def test_missing_template_value_goes_manual(tmp_path):
    database = Database(tmp_path / "test.db")
    database.initialize()
    database.save_rule(
        {
            "name": "缺少资料测试",
            "priority": 2000,
            "enabled": True,
            "match_type": "exact_any",
            "patterns": ["测试字段"],
            "conditions": {},
            "action": "reply",
            "reply_template": "维修情况：{维修说明}",
            "risk_level": "low",
            "delay_min_seconds": 0,
            "delay_max_seconds": 0,
            "cooldown_seconds": 0,
        }
    )
    decision = RuleReplyProvider(database).decide(
        context("测试字段", database.get_product("missing"), "missing")
    )
    assert decision.action == "manual"
    assert "维修说明" in decision.reason
