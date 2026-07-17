from __future__ import annotations

from app.models import MessageContext, ReplyDecision
from app.rule_engine.matcher import conditions_match, matches
from app.rule_engine.templates import MissingTemplateValue, render_template


class RuleEngine:
    def evaluate(self, context: MessageContext, rules: list[dict]) -> ReplyDecision:
        text = context.message.text.strip()
        if not text:
            return ReplyDecision(action="ignore", reason="空消息")

        for rule in rules:
            if not rule.get("enabled", True):
                continue
            scope_item_id = rule.get("scope_item_id")
            if scope_item_id and scope_item_id != context.message.item_id:
                continue
            if not matches(rule["match_type"], rule.get("patterns", []), text):
                continue
            if not conditions_match(rule.get("conditions", {}), context):
                continue

            action = rule["action"]
            reply_text = ""
            if action == "reply":
                try:
                    reply_text = render_template(rule.get("reply_template", ""), context.product)
                except MissingTemplateValue as exc:
                    return ReplyDecision(
                        action="manual",
                        rule_id=rule["id"],
                        rule_name=rule["name"],
                        risk_level="medium",
                        reason=str(exc),
                    )
                if not reply_text:
                    return ReplyDecision(
                        action="manual",
                        rule_id=rule["id"],
                        rule_name=rule["name"],
                        risk_level="medium",
                        reason="回复模板为空",
                    )

            return ReplyDecision(
                action=action,
                reply_text=reply_text,
                rule_id=rule["id"],
                rule_name=rule["name"],
                risk_level=rule.get("risk_level", "low"),
                delay_min_seconds=max(0, int(rule.get("delay_min_seconds", 0))),
                delay_max_seconds=max(0, int(rule.get("delay_max_seconds", 0))),
                cooldown_seconds=max(0, int(rule.get("cooldown_seconds", 0))),
                reason="命中规则",
            )

        return ReplyDecision(action="ignore", reason="未命中规则")
