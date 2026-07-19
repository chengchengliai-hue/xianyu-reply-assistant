from __future__ import annotations

import asyncio
import json
import time
import uuid

from app.connectors.base import Connector, MessageHandler
from app.models import IncomingMessage


class MockConnector(Connector):
    def __init__(self) -> None:
        self._stop = asyncio.Event()
        self._handler: MessageHandler | None = None
        self._online = False
        self.sent: list[dict] = []

    async def run(self, handler: MessageHandler) -> None:
        self._handler = handler
        self._stop.clear()
        self._online = True
        await self._stop.wait()
        self._online = False

    async def stop(self) -> None:
        self._stop.set()

    async def send_message(self, conversation_id: str, recipient_id: str, text: str) -> str:
        if not self._online:
            raise RuntimeError("模拟连接器未运行")
        external_id = "mock-out-" + uuid.uuid4().hex
        self.sent.append(
            {
                "external_id": external_id,
                "conversation_id": conversation_id,
                "recipient_id": recipient_id,
                "text": text,
                "sent_at": time.time(),
            }
        )
        return external_id

    async def inject(
        self,
        text: str,
        conversation_id: str = "demo-conversation",
        sender_id: str = "demo-buyer",
        sender_name: str = "测试买家",
        item_id: str | None = "demo-item",
    ) -> IncomingMessage:
        if not self._handler:
            raise RuntimeError("模拟连接器尚未启动")
        message = IncomingMessage(
            external_id="mock-in-" + uuid.uuid4().hex,
            conversation_id=conversation_id,
            sender_id=sender_id,
            sender_name=sender_name,
            item_id=item_id,
            text=text,
            created_at_ms=int(time.time() * 1000),
        )
        await self._handler(message)
        return message

    async def inject_paid_order(
        self,
        order_id: str,
        conversation_id: str = "demo-conversation",
        item_id: str = "demo-item",
    ) -> IncomingMessage:
        if not self._handler:
            raise RuntimeError("模拟连接器尚未启动")
        external_id = "mock-paid-" + uuid.uuid4().hex
        raw = {
            "1": {
                "1": external_id,
                "2": conversation_id + "@goofish",
                "5": str(int(time.time() * 1000)),
                "7": 1,
                "6": {"3": {"4": 6}},
                "10": {
                    "reminderTitle": "闲鱼系统",
                    "senderUserId": "system",
                    "reminderContent": "[我已付款，等待你发货]",
                    "reminderUrl": "https://www.goofish.com/item?itemId=" + item_id,
                    "extJson": json.dumps(
                        {"updateKey": "TRADE_PAID_DONE_SELLER:" + order_id}
                    ),
                },
            }
        }
        message = IncomingMessage(
            external_id=external_id,
            conversation_id=conversation_id,
            sender_id="system",
            sender_name="闲鱼系统",
            item_id=item_id,
            text="[我已付款，等待你发货]",
            created_at_ms=int(time.time() * 1000),
            raw=raw,
        )
        await self._handler(message)
        return message

    def status(self) -> dict:
        return {"type": "mock", "online": self._online, "sent_count": len(self.sent)}
