from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(slots=True)
class IncomingMessage:
    external_id: str
    conversation_id: str
    sender_id: str
    sender_name: str
    item_id: str | None
    text: str
    created_at_ms: int
    is_self: bool = False
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class PaidOrderEvent:
    event_id: str
    order_id: str
    item_id: str
    conversation_id: str
    evidence: str


@dataclass(slots=True)
class ProductContext:
    item_id: str | None = None
    title: str = ""
    price: float | None = None
    active: bool | None = None
    free_shipping: bool | None = None
    supports_pickup: bool | None = None
    dispatch_time: str = ""
    condition_note: str = ""
    repair_note: str = ""
    stock_note: str = ""
    custom_fields: dict[str, Any] = field(default_factory=dict)

    def template_values(self) -> dict[str, Any]:
        values: dict[str, Any] = {
            "商品ID": self.item_id or "",
            "商品名称": self.title,
            "商品价格": "" if self.price is None else f"{self.price:g}",
            "包邮说明": (
                "包邮" if self.free_shipping is True else "不包邮" if self.free_shipping is False else ""
            ),
            "发货时间": self.dispatch_time,
            "成色说明": self.condition_note,
            "维修说明": self.repair_note,
            "库存说明": self.stock_note,
            "自提说明": (
                "支持自提" if self.supports_pickup is True else "不支持自提" if self.supports_pickup is False else ""
            ),
        }
        values.update(self.custom_fields)
        return values


@dataclass(slots=True)
class MessageContext:
    message: IncomingMessage
    product: ProductContext
    is_first_contact: bool
    now_local: datetime


DecisionAction = Literal["reply", "manual", "ignore"]


@dataclass(slots=True)
class ReplyDecision:
    action: DecisionAction
    reply_text: str = ""
    rule_id: int | None = None
    rule_name: str = ""
    risk_level: Literal["low", "medium", "high"] = "low"
    delay_min_seconds: int = 0
    delay_max_seconds: int = 0
    cooldown_seconds: int = 0
    reason: str = ""
