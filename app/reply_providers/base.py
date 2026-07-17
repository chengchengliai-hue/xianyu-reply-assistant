from __future__ import annotations

from abc import ABC, abstractmethod

from app.models import MessageContext, ReplyDecision


class ReplyProvider(ABC):
    @abstractmethod
    def decide(self, context: MessageContext) -> ReplyDecision:
        raise NotImplementedError
