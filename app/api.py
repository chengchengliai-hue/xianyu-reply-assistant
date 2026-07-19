from __future__ import annotations

import time

from fastapi import APIRouter, HTTPException, Request

from app.schemas import (
    DebugInjectInput,
    DebugPaidInput,
    DeliveryRuleInput,
    ManualInput,
    ProductInput,
    RuleInput,
    SendInput,
    ToggleInput,
)


router = APIRouter(prefix="/api")


def _services(request: Request):
    return request.app.state.database, request.app.state.runtime


@router.get("/health")
def health() -> dict:
    return {"ok": True}


@router.get("/status")
def status(request: Request) -> dict:
    database, runtime = _services(request)
    return {"runtime": runtime.status(), "dashboard": database.dashboard()}


@router.put("/settings/auto-reply")
def set_auto_reply(payload: ToggleInput, request: Request) -> dict:
    database, runtime = _services(request)
    if payload.enabled and not runtime.status()["connector"].get("online"):
        raise HTTPException(409, "连接器当前不在线，不能开启自动回复")
    database.set_setting("auto_reply_enabled", payload.enabled)
    database.add_audit("auto_reply_toggle", "开启自动回复" if payload.enabled else "关闭自动回复")
    return {"enabled": payload.enabled}


@router.put("/settings/auto-delivery")
def set_auto_delivery(payload: ToggleInput, request: Request) -> dict:
    database, runtime = _services(request)
    if payload.enabled and not runtime.status()["connector"].get("online"):
        raise HTTPException(409, "连接器当前不在线，不能开启自动交付")
    if payload.enabled and not any(rule["enabled"] for rule in database.list_delivery_rules()):
        raise HTTPException(409, "至少需要启用一条商品交付规则")
    database.set_setting("auto_delivery_enabled", payload.enabled)
    database.add_audit(
        "auto_delivery_toggle", "开启自动交付" if payload.enabled else "关闭自动交付"
    )
    return {"enabled": payload.enabled}


@router.get("/products")
def list_products(request: Request) -> list[dict]:
    database, _ = _services(request)
    return database.list_products()


@router.post("/products")
def save_product(payload: ProductInput, request: Request) -> dict:
    database, _ = _services(request)
    product = database.upsert_product(payload.model_dump())
    database.add_audit("product_save", "保存商品资料：" + payload.item_id)
    return product


@router.delete("/products/{item_id}")
def delete_product(item_id: str, request: Request) -> dict:
    database, _ = _services(request)
    database.delete_product(item_id)
    database.add_audit("product_delete", "删除商品资料：" + item_id)
    return {"ok": True}


@router.get("/delivery-rules")
def list_delivery_rules(request: Request) -> list[dict]:
    database, _ = _services(request)
    return database.list_delivery_rules()


@router.post("/delivery-rules")
def save_delivery_rule(payload: DeliveryRuleInput, request: Request) -> dict:
    database, _ = _services(request)
    try:
        database.product_dict(payload.item_id)
    except KeyError:
        raise HTTPException(409, "请先在商品资料中保存这个商品ID") from None
    rule = database.save_delivery_rule(
        payload.item_id, payload.delivery_text.strip(), payload.enabled
    )
    database.add_audit("delivery_rule_save", "保存自动交付规则：" + payload.item_id)
    return rule


@router.delete("/delivery-rules/{item_id}")
def delete_delivery_rule(item_id: str, request: Request) -> dict:
    database, _ = _services(request)
    database.delete_delivery_rule(item_id)
    database.add_audit("delivery_rule_delete", "删除自动交付规则：" + item_id)
    return {"ok": True}


@router.get("/delivery-logs")
def list_delivery_logs(request: Request, limit: int = 100) -> list[dict]:
    database, _ = _services(request)
    return database.list_delivery_logs(max(1, min(limit, 500)))


@router.get("/rules")
def list_rules(request: Request) -> list[dict]:
    database, _ = _services(request)
    return database.list_rules()


@router.post("/rules")
def create_rule(payload: RuleInput, request: Request) -> dict:
    database, _ = _services(request)
    rule = database.save_rule(payload.model_dump())
    database.add_audit("rule_create", "创建规则：" + payload.name)
    return rule


@router.put("/rules/{rule_id}")
def update_rule(rule_id: int, payload: RuleInput, request: Request) -> dict:
    database, _ = _services(request)
    try:
        rule = database.save_rule(payload.model_dump(), rule_id)
    except KeyError:
        raise HTTPException(404, "规则不存在") from None
    database.add_audit("rule_update", "更新规则：" + payload.name)
    return rule


@router.delete("/rules/{rule_id}")
def delete_rule(rule_id: int, request: Request) -> dict:
    database, _ = _services(request)
    database.delete_rule(rule_id)
    database.add_audit("rule_delete", f"删除规则：{rule_id}")
    return {"ok": True}


@router.get("/conversations")
def list_conversations(request: Request) -> list[dict]:
    database, _ = _services(request)
    return database.list_conversations()


@router.get("/conversations/{conversation_id}/messages")
def list_messages(conversation_id: str, request: Request) -> list[dict]:
    database, _ = _services(request)
    if not database.get_conversation(conversation_id):
        raise HTTPException(404, "会话不存在")
    return database.list_messages(conversation_id)


@router.put("/conversations/{conversation_id}/manual")
def set_manual(conversation_id: str, payload: ManualInput, request: Request) -> dict:
    database, runtime = _services(request)
    if not database.get_conversation(conversation_id):
        raise HTTPException(404, "会话不存在")
    until = time.time() + runtime.config.manual_takeover_minutes * 60 if payload.manual else None
    database.set_manual(conversation_id, until, needs_attention=False if not payload.manual else None)
    database.add_audit(
        "manual_toggle", "人工接管会话" if payload.manual else "恢复自动判断", conversation_id
    )
    return {"manual": payload.manual, "manual_until": until}


@router.post("/conversations/{conversation_id}/send")
async def send_manual(conversation_id: str, payload: SendInput, request: Request) -> dict:
    _, runtime = _services(request)
    try:
        external_id = await runtime.send_manual(conversation_id, payload.text)
    except KeyError:
        raise HTTPException(404, "会话不存在") from None
    except Exception as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"ok": True, "external_id": external_id}


@router.get("/logs")
def list_logs(request: Request, limit: int = 100) -> dict:
    database, _ = _services(request)
    return database.list_logs(max(1, min(limit, 500)))


@router.post("/debug/inject")
async def debug_inject(payload: DebugInjectInput, request: Request) -> dict:
    _, runtime = _services(request)
    connector = runtime.mock_connector()
    if not connector:
        raise HTTPException(404, "仅模拟模式支持测试消息")
    try:
        message = await connector.inject(**payload.model_dump())
    except Exception as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"ok": True, "external_id": message.external_id}


@router.post("/debug/paid-order")
async def debug_paid_order(payload: DebugPaidInput, request: Request) -> dict:
    database, runtime = _services(request)
    connector = runtime.mock_connector()
    if not connector:
        raise HTTPException(404, "仅模拟模式支持测试付款事件")
    try:
        if not database.get_conversation(payload.conversation_id):
            await connector.inject(
                text="你好",
                conversation_id=payload.conversation_id,
                sender_id=payload.buyer_id,
                sender_name="测试买家",
                item_id=payload.item_id,
            )
        message = await connector.inject_paid_order(
            order_id=payload.order_id,
            conversation_id=payload.conversation_id,
            item_id=payload.item_id,
        )
    except Exception as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"ok": True, "external_id": message.external_id}
