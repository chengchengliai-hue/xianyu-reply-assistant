from __future__ import annotations

from app.models import MessageContext, ReplyDecision
from app.reply_providers.base import ReplyProvider


class AIReplyProvider(ReplyProvider):
    """Reserved extension point. It is intentionally disabled in version one."""

    def decide(self, context: MessageContext) -> ReplyDecision:
        raise RuntimeError("第一版未启用 AI 回复模块")
