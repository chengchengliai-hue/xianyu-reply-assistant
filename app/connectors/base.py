from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable

from app.models import IncomingMessage


MessageHandler = Callable[[IncomingMessage], Awaitable[None]]


class Connector(ABC):
    @abstractmethod
    async def run(self, handler: MessageHandler) -> None:
        raise NotImplementedError

    @abstractmethod
    async def stop(self) -> None:
        raise NotImplementedError

    @abstractmethod
    async def send_message(self, conversation_id: str, recipient_id: str, text: str) -> str:
        raise NotImplementedError

    @abstractmethod
    def status(self) -> dict:
        raise NotImplementedError


class DisabledConnector(Connector):
    async def run(self, handler: MessageHandler) -> None:
        return None

    async def stop(self) -> None:
        return None

    async def send_message(self, conversation_id: str, recipient_id: str, text: str) -> str:
        raise RuntimeError("闲鱼连接尚未启用")

    def status(self) -> dict:
        return {"type": "disabled", "online": False}
