from __future__ import annotations

from app.database import Database
from app.models import MessageContext, ReplyDecision
from app.reply_providers.base import ReplyProvider
from app.rule_engine.engine import RuleEngine


class RuleReplyProvider(ReplyProvider):
    def __init__(self, database: Database):
        self.database = database
        self.engine = RuleEngine()

    def decide(self, context: MessageContext) -> ReplyDecision:
        return self.engine.evaluate(context, self.database.list_rules(enabled_only=True))
