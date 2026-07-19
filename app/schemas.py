from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class ToggleInput(BaseModel):
    enabled: bool


class ManualInput(BaseModel):
    manual: bool


class SendInput(BaseModel):
    text: str = Field(min_length=1, max_length=1000)


class ProductInput(BaseModel):
    item_id: str = Field(min_length=1, max_length=128)
    title: str = Field(default="", max_length=500)
    price: float | None = Field(default=None, ge=0)
    active: bool | None = None
    free_shipping: bool | None = None
    supports_pickup: bool | None = None
    dispatch_time: str = Field(default="", max_length=200)
    condition_note: str = Field(default="", max_length=1000)
    repair_note: str = Field(default="", max_length=1000)
    stock_note: str = Field(default="", max_length=500)
    custom_fields: dict[str, Any] = Field(default_factory=dict)


class RuleInput(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    priority: int = Field(default=100, ge=-10000, le=10000)
    enabled: bool = True
    scope_item_id: str | None = Field(default=None, max_length=128)
    match_type: Literal["exact_any", "contains_any", "contains_all", "starts_with_any", "regex"]
    patterns: list[str] = Field(min_length=1, max_length=100)
    conditions: dict[str, Any] = Field(default_factory=dict)
    action: Literal["reply", "manual", "ignore"]
    reply_template: str = Field(default="", max_length=2000)
    risk_level: Literal["low", "medium", "high"] = "low"
    delay_min_seconds: int = Field(default=2, ge=0, le=300)
    delay_max_seconds: int = Field(default=5, ge=0, le=300)
    cooldown_seconds: int = Field(default=600, ge=0, le=86400)

    @field_validator("patterns")
    @classmethod
    def clean_patterns(cls, value: list[str]) -> list[str]:
        cleaned = [item.strip() for item in value if item.strip()]
        if not cleaned:
            raise ValueError("至少需要一个有效匹配词")
        return cleaned


class DeliveryRuleInput(BaseModel):
    item_id: str = Field(min_length=1, max_length=128)
    delivery_text: str = Field(min_length=1, max_length=4000)
    enabled: bool = False


class DebugPaidInput(BaseModel):
    order_id: str = Field(pattern=r"^\d{16,32}$")
    conversation_id: str = Field(default="demo-conversation", min_length=1, max_length=128)
    buyer_id: str = Field(default="demo-buyer", min_length=1, max_length=128)
    item_id: str = Field(default="demo-item", min_length=1, max_length=128)


class DebugInjectInput(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    conversation_id: str = "demo-conversation"
    sender_id: str = "demo-buyer"
    sender_name: str = "测试买家"
    item_id: str | None = "demo-item"
