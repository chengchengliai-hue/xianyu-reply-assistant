from __future__ import annotations

import asyncio
import logging
import random
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from app.config import Settings
from app.connectors.base import Connector
from app.connectors.mock import MockConnector
from app.connectors.protocol import detect_paid_order_event
from app.database import Database
from app.models import IncomingMessage, MessageContext, PaidOrderEvent
from app.reply_providers.rule_provider import RuleReplyProvider


logger = logging.getLogger(__name__)
SHANGHAI = ZoneInfo("Asia/Shanghai")


class BotRuntime:
    def __init__(self, config: Settings, database: Database, connector: Connector, connect_enabled: bool):
        self.config = config
        self.database = database
        self.connector = connector
        self.connect_enabled = connect_enabled
        self.provider = RuleReplyProvider(database)
        self._connector_task: asyncio.Task | None = None
        self._sender_task: asyncio.Task | None = None
        self._stop = asyncio.Event()
        self._failure_streak = 0

    async def start(self) -> None:
        self._stop.clear()
        if self.connect_enabled:
            self._connector_task = asyncio.create_task(self.connector.run(self.handle_message))
        self._sender_task = asyncio.create_task(self._sender_loop())
        self.database.add_audit("runtime_start", "机器人服务已启动")

    async def stop(self) -> None:
        self._stop.set()
        await self.connector.stop()
        tasks = [task for task in (self._connector_task, self._sender_task) if task]
        for task in tasks:
            task.cancel()
        for task in tasks:
            try:
                await task
            except asyncio.CancelledError:
                pass
        self.database.add_audit("runtime_stop", "机器人服务已停止")

    async def handle_message(self, message: IncomingMessage) -> None:
        paid_event = detect_paid_order_event(message)
        if paid_event:
            await self._handle_paid_order_event(paid_event)
            return

        if message.is_self:
            conversation = self.database.get_conversation(message.conversation_id)
            if conversation:
                until = time.time() + self.config.manual_takeover_minutes * 60
                self.database.set_manual(message.conversation_id, until, needs_attention=False)
                self.database.record_outgoing(
                    message.conversation_id,
                    message.sender_id,
                    message.item_id,
                    message.text,
                    rule_id=None,
                    external_id=message.external_id,
                )
                self.database.add_audit(
                    "manual_takeover",
                    f"检测到卖家人工回复，暂停自动回复 {self.config.manual_takeover_minutes} 分钟",
                    message.conversation_id,
                )
            return

        if not self.database.insert_incoming(message):
            return

        age_seconds = time.time() - message.created_at_ms / 1000
        if age_seconds > self.config.message_max_age_seconds:
            self.database.add_audit(
                "stale_message",
                f"消息已超过 {self.config.message_max_age_seconds} 秒，仅保存不回复",
                message.conversation_id,
            )
            return

        if not bool(self.database.get_setting("auto_reply_enabled", False)):
            return

        conversation = self.database.get_conversation(message.conversation_id)
        if not conversation:
            return
        if conversation.get("manual"):
            self.database.add_audit("skip_manual", "会话处于人工接管状态", message.conversation_id)
            return

        product = self.database.get_product(message.item_id)
        context = MessageContext(
            message=message,
            product=product,
            is_first_contact=self.database.count_inbound(message.conversation_id) == 1,
            now_local=datetime.now(SHANGHAI),
        )
        decision = self.provider.decide(context)

        if decision.action == "manual":
            until = time.time() + self.config.manual_takeover_minutes * 60
            self.database.set_manual(message.conversation_id, until, needs_attention=True)
            self.database.add_risk(
                decision.risk_level,
                "manual_required",
                f"{decision.rule_name}: {decision.reason}",
                message.conversation_id,
            )
            return

        if decision.action != "reply" or not decision.reply_text:
            return

        if decision.rule_id and decision.cooldown_seconds:
            if self.database.recent_rule_reply(
                message.conversation_id, decision.rule_id, decision.cooldown_seconds
            ):
                self.database.add_audit(
                    "cooldown_skip",
                    f"规则“{decision.rule_name}”仍在冷却期",
                    message.conversation_id,
                )
                return

        low = min(decision.delay_min_seconds, decision.delay_max_seconds)
        high = max(decision.delay_min_seconds, decision.delay_max_seconds)
        delay = random.uniform(low, high) if high else 0
        self.database.create_send_task(
            message.conversation_id,
            message.sender_id,
            message.item_id,
            decision.reply_text,
            decision.rule_id,
            decision.rule_name,
            time.time() + delay,
        )
        self.database.add_audit(
            "reply_queued",
            f"命中规则“{decision.rule_name}”，延迟 {delay:.1f} 秒发送",
            message.conversation_id,
        )

    async def _handle_paid_order_event(self, event: PaidOrderEvent) -> None:
        conversation = self.database.get_conversation(event.conversation_id)
        if not conversation:
            self.database.add_risk(
                "high",
                "delivery_missing_conversation",
                f"检测到已付款事件，但找不到对应会话；订单 {event.order_id}",
                event.conversation_id,
            )
            return
        if conversation.get("item_id") and conversation["item_id"] != event.item_id:
            self.database.mark_attention(event.conversation_id, True)
            self.database.add_risk(
                "high",
                "delivery_item_mismatch",
                f"付款事件商品 {event.item_id} 与会话商品 {conversation['item_id']} 不一致",
                event.conversation_id,
            )
            return

        rule = self.database.get_delivery_rule(event.item_id)
        if not rule or not rule.get("enabled"):
            self.database.mark_attention(event.conversation_id, True)
            self.database.add_risk(
                "medium",
                "delivery_rule_missing",
                f"订单 {event.order_id} 已付款，但商品 {event.item_id} 未启用自动交付",
                event.conversation_id,
            )
            return
        if not bool(self.database.get_setting("auto_delivery_enabled", False)):
            self.database.mark_attention(event.conversation_id, True)
            self.database.add_risk(
                "medium",
                "auto_delivery_disabled",
                f"订单 {event.order_id} 已付款；全局自动交付未开启，已转人工",
                event.conversation_id,
            )
            return

        delivery_log_id = self.database.queue_delivery(
            event_id=event.event_id,
            order_id=event.order_id,
            conversation_id=event.conversation_id,
            buyer_id=conversation["buyer_id"],
            item_id=event.item_id,
            text=rule["delivery_text"],
            scheduled_at=time.time() + (0 if isinstance(self.connector, MockConnector) else 2),
        )
        if delivery_log_id is None:
            self.database.add_audit(
                "delivery_duplicate_skip",
                f"订单 {event.order_id} 已处理，跳过重复付款事件",
                event.conversation_id,
            )
            return
        self.database.add_audit(
            "delivery_queued",
            f"订单 {event.order_id} 已确认付款，自动交付已进入发送队列",
            event.conversation_id,
        )

    async def send_manual(self, conversation_id: str, text: str) -> str:
        conversation = self.database.get_conversation(conversation_id)
        if not conversation:
            raise KeyError(conversation_id)
        external_id = await self.connector.send_message(
            conversation_id, conversation["buyer_id"], text.strip()
        )
        sender_id = self.connector.status().get("user_id", "me")
        self.database.record_outgoing(
            conversation_id, sender_id, conversation.get("item_id"), text.strip(), None,
            external_id=external_id,
        )
        until = time.time() + self.config.manual_takeover_minutes * 60
        self.database.set_manual(conversation_id, until, needs_attention=False)
        self.database.add_audit("manual_send", "卖家从后台发送消息", conversation_id)
        return external_id

    async def _sender_loop(self) -> None:
        while not self._stop.is_set():
            try:
                for task in self.database.due_send_tasks():
                    await self._process_send_task(task)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("发送队列循环异常")
            await asyncio.sleep(0.5)

    async def _process_send_task(self, task: dict) -> None:
        task_type = task.get("task_type") or "reply"
        enabled_setting = "auto_delivery_enabled" if task_type == "delivery" else "auto_reply_enabled"
        if not bool(self.database.get_setting(enabled_setting, False)):
            reason = "自动交付已关闭" if task_type == "delivery" else "自动回复已关闭"
            self.database.update_send_task(task["id"], "cancelled", reason)
            self._update_delivery_from_task(task, "cancelled", reason)
            return
        conversation = self.database.get_conversation(task["conversation_id"])
        if not conversation:
            self.database.update_send_task(task["id"], "cancelled", "会话不存在")
            return
        if conversation.get("manual") and task_type != "delivery":
            self.database.update_send_task(task["id"], "cancelled", "会话已由人工接管")
            self._update_delivery_from_task(task, "cancelled", "会话已由人工接管")
            return
        if self.database.sent_count_since(60) >= self.config.max_sends_per_minute:
            self.database.update_send_task(task["id"], "pending", "达到每分钟上限", 15)
            return
        if self.database.sent_count_since(3600) >= self.config.max_sends_per_hour:
            self.database.update_send_task(task["id"], "pending", "达到每小时上限", 60)
            return

        try:
            external_id = await self.connector.send_message(
                task["conversation_id"], task["recipient_id"], task["text"]
            )
            sender_id = self.connector.status().get("user_id", "bot")
            self.database.record_outgoing(
                task["conversation_id"], sender_id, task.get("item_id"), task["text"],
                task.get("rule_id"), external_id=external_id,
            )
            self.database.update_send_task(task["id"], "sent")
            self._update_delivery_from_task(task, "sent")
            self.database.add_audit(
                "auto_delivery_sent" if task_type == "delivery" else "auto_reply_sent",
                (
                    "网盘交付信息发送成功"
                    if task_type == "delivery"
                    else f"规则“{task['rule_name']}”回复发送成功"
                ),
                task["conversation_id"],
            )
            self._failure_streak = 0
        except Exception as exc:
            self._failure_streak += 1
            attempts_after = int(task.get("attempts", 0)) + 1
            if attempts_after >= 3 or self._failure_streak >= 3:
                self.database.update_send_task(task["id"], "failed", str(exc))
                self.database.set_setting(enabled_setting, False)
                self._update_delivery_from_task(task, "failed", str(exc))
                self.database.add_risk(
                    "high", "send_circuit_breaker",
                    "连续发送失败，已自动关闭对应发送功能：" + str(exc), task["conversation_id"],
                )
            else:
                self.database.update_send_task(task["id"], "pending", str(exc), 10 * attempts_after)
                self._update_delivery_from_task(task, "pending", str(exc))

    def _update_delivery_from_task(self, task: dict, status: str, detail: str = "") -> None:
        if (task.get("task_type") or "reply") != "delivery" or not task.get("source_ref"):
            return
        try:
            log_id = int(task["source_ref"])
        except (TypeError, ValueError):
            return
        self.database.update_delivery_log(log_id, status, detail)

    def status(self) -> dict:
        return {
            "connector": self.connector.status(),
            "connect_enabled": self.connect_enabled,
            "auto_reply_enabled": bool(self.database.get_setting("auto_reply_enabled", False)),
            "auto_delivery_enabled": bool(
                self.database.get_setting("auto_delivery_enabled", False)
            ),
            "failure_streak": self._failure_streak,
        }

    def mock_connector(self) -> MockConnector | None:
        return self.connector if isinstance(self.connector, MockConnector) else None
