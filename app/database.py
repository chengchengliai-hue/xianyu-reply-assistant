from __future__ import annotations

import json
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from app.models import IncomingMessage, ProductContext, utc_now_iso


SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS products (
    item_id TEXT PRIMARY KEY,
    title TEXT NOT NULL DEFAULT '',
    price REAL,
    active INTEGER,
    free_shipping INTEGER,
    supports_pickup INTEGER,
    dispatch_time TEXT NOT NULL DEFAULT '',
    condition_note TEXT NOT NULL DEFAULT '',
    repair_note TEXT NOT NULL DEFAULT '',
    stock_note TEXT NOT NULL DEFAULT '',
    custom_fields_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    priority INTEGER NOT NULL DEFAULT 100,
    enabled INTEGER NOT NULL DEFAULT 1,
    scope_item_id TEXT,
    match_type TEXT NOT NULL,
    patterns_json TEXT NOT NULL DEFAULT '[]',
    conditions_json TEXT NOT NULL DEFAULT '{}',
    action TEXT NOT NULL,
    reply_template TEXT NOT NULL DEFAULT '',
    risk_level TEXT NOT NULL DEFAULT 'low',
    delay_min_seconds INTEGER NOT NULL DEFAULT 2,
    delay_max_seconds INTEGER NOT NULL DEFAULT 5,
    cooldown_seconds INTEGER NOT NULL DEFAULT 600,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY,
    buyer_id TEXT NOT NULL,
    buyer_name TEXT NOT NULL DEFAULT '',
    item_id TEXT,
    last_message TEXT NOT NULL DEFAULT '',
    last_message_at TEXT NOT NULL,
    unread_count INTEGER NOT NULL DEFAULT 0,
    manual_until REAL,
    needs_attention INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    external_id TEXT UNIQUE,
    conversation_id TEXT NOT NULL,
    sender_id TEXT NOT NULL,
    sender_name TEXT NOT NULL DEFAULT '',
    item_id TEXT,
    direction TEXT NOT NULL,
    text TEXT NOT NULL,
    rule_id INTEGER,
    status TEXT NOT NULL DEFAULT 'received',
    created_at TEXT NOT NULL,
    FOREIGN KEY(conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_messages_conversation ON messages(conversation_id, id);
CREATE INDEX IF NOT EXISTS idx_messages_created ON messages(created_at);

CREATE TABLE IF NOT EXISTS send_tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id TEXT NOT NULL,
    recipient_id TEXT NOT NULL,
    item_id TEXT,
    text TEXT NOT NULL,
    rule_id INTEGER,
    rule_name TEXT NOT NULL DEFAULT '',
    scheduled_at REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT NOT NULL DEFAULT '',
    task_type TEXT NOT NULL DEFAULT 'reply',
    source_ref TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY(conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_send_tasks_due ON send_tasks(status, scheduled_at);

CREATE TABLE IF NOT EXISTS delivery_rules (
    item_id TEXT PRIMARY KEY,
    enabled INTEGER NOT NULL DEFAULT 0,
    delivery_text TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS delivery_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT NOT NULL UNIQUE,
    order_id TEXT NOT NULL UNIQUE,
    conversation_id TEXT NOT NULL,
    buyer_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    detail TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_delivery_logs_created ON delivery_logs(created_at);

CREATE TABLE IF NOT EXISTS risk_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    level TEXT NOT NULL,
    event_type TEXT NOT NULL,
    conversation_id TEXT,
    detail TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    action TEXT NOT NULL,
    detail TEXT NOT NULL,
    conversation_id TEXT,
    created_at TEXT NOT NULL
);
"""


DEFAULT_RULES = [
    {
        "name": "系统消息忽略",
        "priority": 1100,
        "match_type": "regex",
        "patterns": [r"^\s*\[.*\]\s*$"],
        "action": "ignore",
        "risk_level": "low",
        "cooldown_seconds": 0,
    },
    {
        "name": "平台外交易转人工",
        "priority": 1000,
        "match_type": "contains_any",
        "patterns": ["微信", "加v", "加V", "支付宝转账", "线下交易", "脱离平台", "私下交易"],
        "action": "manual",
        "risk_level": "high",
        "cooldown_seconds": 0,
    },
    {
        "name": "售后争议转人工",
        "priority": 900,
        "match_type": "contains_any",
        "patterns": ["退款", "退货", "投诉", "举报", "坏了", "故障", "货不对板"],
        "action": "manual",
        "risk_level": "high",
        "cooldown_seconds": 0,
    },
    {
        "name": "议价转人工",
        "priority": 800,
        "match_type": "contains_any",
        "patterns": ["最低", "便宜", "少点", "能刀", "刀吗", "出吗", "优惠"],
        "action": "manual",
        "risk_level": "medium",
        "cooldown_seconds": 0,
    },
    {
        "name": "包邮商品回复",
        "priority": 620,
        "match_type": "contains_any",
        "patterns": ["包邮", "邮费", "运费"],
        "conditions": {"product_fields": {"free_shipping": True}},
        "action": "reply",
        "reply_template": "这个商品目前是包邮的。",
    },
    {
        "name": "不包邮商品回复",
        "priority": 619,
        "match_type": "contains_any",
        "patterns": ["包邮", "邮费", "运费"],
        "conditions": {"product_fields": {"free_shipping": False}},
        "action": "reply",
        "reply_template": "这个商品暂时不包邮，运费需要根据收货地区计算。",
    },
    {
        "name": "发货时间回复",
        "priority": 610,
        "match_type": "contains_any",
        "patterns": ["发货", "什么时候寄", "多久寄"],
        "conditions": {"product_not_empty": ["dispatch_time"]},
        "action": "reply",
        "reply_template": "正常情况下会在{发货时间}发出。",
    },
    {
        "name": "支持自提回复",
        "priority": 600,
        "match_type": "contains_any",
        "patterns": ["自提", "面交"],
        "conditions": {"product_fields": {"supports_pickup": True}},
        "action": "reply",
        "reply_template": "这个商品支持自提，具体时间和地点可以再确认。",
    },
    {
        "name": "不支持自提回复",
        "priority": 599,
        "match_type": "contains_any",
        "patterns": ["自提", "面交"],
        "conditions": {"product_fields": {"supports_pickup": False}},
        "action": "reply",
        "reply_template": "这个商品暂时不支持自提，只走闲鱼平台交易。",
    },
    {
        "name": "在售状态回复",
        "priority": 500,
        "match_type": "exact_any",
        "patterns": ["在吗", "还在吗", "东西还在吗", "商品还在吗", "你好"],
        "conditions": {"product_fields": {"active": True}},
        "action": "reply",
        "reply_template": "在的，{商品名称}目前还在，可以直接咨询。",
    },
    {
        "name": "通用问候回复",
        "priority": 100,
        "match_type": "exact_any",
        "patterns": ["在吗", "还在吗", "你好", "您好"],
        "action": "reply",
        "reply_template": "在的，请问想了解商品的哪方面？",
    },
]


def _decode_json(value: str | None, default: Any) -> Any:
    if not value:
        return default
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return default


def _row_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return dict(row)


class Database:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            conn = sqlite3.connect(self.path, timeout=10, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def initialize(self, auto_reply_default: bool = False) -> None:
        with self.connect() as conn:
            conn.executescript(SCHEMA)
            columns = {
                row[1] for row in conn.execute("PRAGMA table_info(send_tasks)").fetchall()
            }
            if "task_type" not in columns:
                conn.execute(
                    "ALTER TABLE send_tasks ADD COLUMN task_type TEXT NOT NULL DEFAULT 'reply'"
                )
            if "source_ref" not in columns:
                conn.execute("ALTER TABLE send_tasks ADD COLUMN source_ref TEXT")
            conn.execute(
                "INSERT OR IGNORE INTO settings(key, value, updated_at) VALUES (?, ?, ?)",
                ("auto_reply_enabled", json.dumps(auto_reply_default), utc_now_iso()),
            )
            conn.execute(
                "INSERT OR IGNORE INTO settings(key, value, updated_at) VALUES (?, ?, ?)",
                ("auto_delivery_enabled", json.dumps(False), utc_now_iso()),
            )
            count = conn.execute("SELECT COUNT(*) FROM rules").fetchone()[0]
            if count == 0:
                for rule in DEFAULT_RULES:
                    self._insert_rule(conn, rule)

    def _insert_rule(self, conn: sqlite3.Connection, rule: dict[str, Any]) -> int:
        now = utc_now_iso()
        cursor = conn.execute(
            """
            INSERT INTO rules(
                name, priority, enabled, scope_item_id, match_type, patterns_json,
                conditions_json, action, reply_template, risk_level,
                delay_min_seconds, delay_max_seconds, cooldown_seconds, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                rule["name"], int(rule.get("priority", 100)), int(rule.get("enabled", True)),
                rule.get("scope_item_id"), rule["match_type"],
                json.dumps(rule.get("patterns", []), ensure_ascii=False),
                json.dumps(rule.get("conditions", {}), ensure_ascii=False),
                rule["action"], rule.get("reply_template", ""), rule.get("risk_level", "low"),
                int(rule.get("delay_min_seconds", 2)), int(rule.get("delay_max_seconds", 5)),
                int(rule.get("cooldown_seconds", 600)), now, now,
            ),
        )
        return int(cursor.lastrowid)

    def get_setting(self, key: str, default: Any = None) -> Any:
        with self.connect() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return _decode_json(row["value"], default) if row else default

    def set_setting(self, key: str, value: Any) -> None:
        now = utc_now_iso()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO settings(key, value, updated_at) VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at
                """,
                (key, json.dumps(value, ensure_ascii=False), now),
            )

    def list_products(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM products ORDER BY updated_at DESC").fetchall()
        return [self._product_row(row) for row in rows]

    def get_product(self, item_id: str | None) -> ProductContext:
        if not item_id:
            return ProductContext()
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM products WHERE item_id = ?", (item_id,)).fetchone()
        if not row:
            return ProductContext(item_id=item_id)
        data = self._product_row(row)
        return ProductContext(**{key: data[key] for key in ProductContext.__dataclass_fields__})

    def _product_row(self, row: sqlite3.Row) -> dict[str, Any]:
        data = dict(row)
        for key in ("active", "free_shipping", "supports_pickup"):
            data[key] = None if data[key] is None else bool(data[key])
        data["custom_fields"] = _decode_json(data.pop("custom_fields_json"), {})
        return data

    def upsert_product(self, product: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        item_id = str(product["item_id"]).strip()
        if not item_id:
            raise ValueError("商品ID不能为空")
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO products(
                    item_id, title, price, active, free_shipping, supports_pickup,
                    dispatch_time, condition_note, repair_note, stock_note,
                    custom_fields_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(item_id) DO UPDATE SET
                    title=excluded.title, price=excluded.price, active=excluded.active,
                    free_shipping=excluded.free_shipping, supports_pickup=excluded.supports_pickup,
                    dispatch_time=excluded.dispatch_time, condition_note=excluded.condition_note,
                    repair_note=excluded.repair_note, stock_note=excluded.stock_note,
                    custom_fields_json=excluded.custom_fields_json, updated_at=excluded.updated_at
                """,
                (
                    item_id, product.get("title", ""), product.get("price"),
                    self._optional_bool(product.get("active")),
                    self._optional_bool(product.get("free_shipping")),
                    self._optional_bool(product.get("supports_pickup")),
                    product.get("dispatch_time", ""), product.get("condition_note", ""),
                    product.get("repair_note", ""), product.get("stock_note", ""),
                    json.dumps(product.get("custom_fields", {}), ensure_ascii=False), now, now,
                ),
            )
        return self.product_dict(item_id)

    @staticmethod
    def _optional_bool(value: Any) -> int | None:
        return None if value is None else int(bool(value))

    def product_dict(self, item_id: str) -> dict[str, Any]:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM products WHERE item_id = ?", (item_id,)).fetchone()
        if not row:
            raise KeyError(item_id)
        return self._product_row(row)

    def delete_product(self, item_id: str) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM products WHERE item_id = ?", (item_id,))

    def list_delivery_rules(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM delivery_rules ORDER BY updated_at DESC"
            ).fetchall()
        result = []
        for row in rows:
            data = dict(row)
            data["enabled"] = bool(data["enabled"])
            result.append(data)
        return result

    def get_delivery_rule(self, item_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM delivery_rules WHERE item_id=?", (item_id,)
            ).fetchone()
        data = _row_dict(row)
        if data:
            data["enabled"] = bool(data["enabled"])
        return data

    def save_delivery_rule(self, item_id: str, delivery_text: str, enabled: bool) -> dict[str, Any]:
        now = utc_now_iso()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO delivery_rules(item_id, enabled, delivery_text, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(item_id) DO UPDATE SET enabled=excluded.enabled,
                    delivery_text=excluded.delivery_text, updated_at=excluded.updated_at
                """,
                (item_id, int(enabled), delivery_text, now, now),
            )
        rule = self.get_delivery_rule(item_id)
        if not rule:
            raise KeyError(item_id)
        return rule

    def delete_delivery_rule(self, item_id: str) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM delivery_rules WHERE item_id=?", (item_id,))

    def queue_delivery(
        self,
        event_id: str,
        order_id: str,
        conversation_id: str,
        buyer_id: str,
        item_id: str,
        text: str,
        scheduled_at: float,
    ) -> int | None:
        now = utc_now_iso()
        with self.connect() as conn:
            exists = conn.execute(
                "SELECT 1 FROM delivery_logs WHERE event_id=? OR order_id=?",
                (event_id, order_id),
            ).fetchone()
            if exists:
                return None
            cursor = conn.execute(
                """
                INSERT INTO delivery_logs(
                    event_id, order_id, conversation_id, buyer_id, item_id,
                    status, detail, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'pending', '', ?, ?)
                """,
                (event_id, order_id, conversation_id, buyer_id, item_id, now, now),
            )
            delivery_log_id = int(cursor.lastrowid)
            conn.execute(
                """
                INSERT INTO send_tasks(
                    conversation_id, recipient_id, item_id, text, rule_id, rule_name,
                    scheduled_at, task_type, source_ref, created_at, updated_at
                ) VALUES (?, ?, ?, ?, NULL, '自动交付', ?, 'delivery', ?, ?, ?)
                """,
                (
                    conversation_id, buyer_id, item_id, text, scheduled_at,
                    str(delivery_log_id), now, now,
                ),
            )
        return delivery_log_id

    def update_delivery_log(self, log_id: int, status: str, detail: str = "") -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE delivery_logs SET status=?, detail=?, updated_at=? WHERE id=?",
                (status, detail[:1000], utc_now_iso(), log_id),
            )

    def list_delivery_logs(self, limit: int = 100) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM delivery_logs ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(row) for row in rows]

    def list_rules(self, enabled_only: bool = False) -> list[dict[str, Any]]:
        sql = "SELECT * FROM rules"
        if enabled_only:
            sql += " WHERE enabled = 1"
        sql += " ORDER BY priority DESC, id ASC"
        with self.connect() as conn:
            rows = conn.execute(sql).fetchall()
        return [self._rule_row(row) for row in rows]

    def _rule_row(self, row: sqlite3.Row) -> dict[str, Any]:
        data = dict(row)
        data["enabled"] = bool(data["enabled"])
        data["patterns"] = _decode_json(data.pop("patterns_json"), [])
        data["conditions"] = _decode_json(data.pop("conditions_json"), {})
        return data

    def save_rule(self, rule: dict[str, Any], rule_id: int | None = None) -> dict[str, Any]:
        now = utc_now_iso()
        with self.connect() as conn:
            if rule_id is None:
                rule_id = self._insert_rule(conn, rule)
            else:
                conn.execute(
                    """
                    UPDATE rules SET name=?, priority=?, enabled=?, scope_item_id=?, match_type=?,
                        patterns_json=?, conditions_json=?, action=?, reply_template=?, risk_level=?,
                        delay_min_seconds=?, delay_max_seconds=?, cooldown_seconds=?, updated_at=?
                    WHERE id=?
                    """,
                    (
                        rule["name"], int(rule.get("priority", 100)), int(rule.get("enabled", True)),
                        rule.get("scope_item_id"), rule["match_type"],
                        json.dumps(rule.get("patterns", []), ensure_ascii=False),
                        json.dumps(rule.get("conditions", {}), ensure_ascii=False), rule["action"],
                        rule.get("reply_template", ""), rule.get("risk_level", "low"),
                        int(rule.get("delay_min_seconds", 2)), int(rule.get("delay_max_seconds", 5)),
                        int(rule.get("cooldown_seconds", 600)), now, int(rule_id),
                    ),
                )
            row = conn.execute("SELECT * FROM rules WHERE id = ?", (rule_id,)).fetchone()
        if not row:
            raise KeyError(rule_id)
        return self._rule_row(row)

    def delete_rule(self, rule_id: int) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM rules WHERE id = ?", (rule_id,))

    def insert_incoming(self, message: IncomingMessage) -> bool:
        now = utc_now_iso()
        created = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(message.created_at_ms / 1000))
        with self.connect() as conn:
            exists = conn.execute(
                "SELECT 1 FROM messages WHERE external_id = ?", (message.external_id,)
            ).fetchone()
            if exists:
                return False
            conv = conn.execute("SELECT id FROM conversations WHERE id = ?", (message.conversation_id,)).fetchone()
            if conv:
                conn.execute(
                    """
                    UPDATE conversations SET buyer_id=?, buyer_name=?, item_id=COALESCE(?, item_id),
                        last_message=?, last_message_at=?, unread_count=unread_count+1, updated_at=?
                    WHERE id=?
                    """,
                    (
                        message.sender_id, message.sender_name, message.item_id, message.text,
                        created, now, message.conversation_id,
                    ),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO conversations(
                        id, buyer_id, buyer_name, item_id, last_message, last_message_at,
                        unread_count, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)
                    """,
                    (
                        message.conversation_id, message.sender_id, message.sender_name,
                        message.item_id, message.text, created, now, now,
                    ),
                )
            conn.execute(
                """
                INSERT INTO messages(
                    external_id, conversation_id, sender_id, sender_name, item_id,
                    direction, text, status, created_at
                ) VALUES (?, ?, ?, ?, ?, 'inbound', ?, 'received', ?)
                """,
                (
                    message.external_id, message.conversation_id, message.sender_id,
                    message.sender_name, message.item_id, message.text, created,
                ),
            )
        return True

    def count_inbound(self, conversation_id: str) -> int:
        with self.connect() as conn:
            return int(conn.execute(
                "SELECT COUNT(*) FROM messages WHERE conversation_id=? AND direction='inbound'",
                (conversation_id,),
            ).fetchone()[0])

    def list_conversations(self, limit: int = 100) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM conversations ORDER BY last_message_at DESC LIMIT ?", (limit,)
            ).fetchall()
        now = time.time()
        result = []
        for row in rows:
            data = dict(row)
            data["manual"] = bool(data["manual_until"] and data["manual_until"] > now)
            data["needs_attention"] = bool(data["needs_attention"])
            result.append(data)
        return result

    def get_conversation(self, conversation_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM conversations WHERE id=?", (conversation_id,)).fetchone()
        data = _row_dict(row)
        if data:
            data["manual"] = bool(data["manual_until"] and data["manual_until"] > time.time())
            data["needs_attention"] = bool(data["needs_attention"])
        return data

    def list_messages(self, conversation_id: str, limit: int = 200) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM messages WHERE conversation_id=? ORDER BY id ASC LIMIT ?",
                (conversation_id, limit),
            ).fetchall()
            conn.execute("UPDATE conversations SET unread_count=0 WHERE id=?", (conversation_id,))
        return [dict(row) for row in rows]

    def set_manual(self, conversation_id: str, until_epoch: float | None, needs_attention: bool | None = None) -> None:
        with self.connect() as conn:
            if needs_attention is None:
                conn.execute(
                    "UPDATE conversations SET manual_until=?, updated_at=? WHERE id=?",
                    (until_epoch, utc_now_iso(), conversation_id),
                )
            else:
                conn.execute(
                    "UPDATE conversations SET manual_until=?, needs_attention=?, updated_at=? WHERE id=?",
                    (until_epoch, int(needs_attention), utc_now_iso(), conversation_id),
                )

    def mark_attention(self, conversation_id: str, value: bool) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE conversations SET needs_attention=?, updated_at=? WHERE id=?",
                (int(value), utc_now_iso(), conversation_id),
            )

    def create_send_task(
        self, conversation_id: str, recipient_id: str, item_id: str | None, text: str,
        rule_id: int | None, rule_name: str, scheduled_at: float,
        task_type: str = "reply", source_ref: str | None = None,
    ) -> int:
        now = utc_now_iso()
        with self.connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO send_tasks(
                    conversation_id, recipient_id, item_id, text, rule_id, rule_name,
                    scheduled_at, task_type, source_ref, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    conversation_id, recipient_id, item_id, text, rule_id, rule_name,
                    scheduled_at, task_type, source_ref, now, now,
                ),
            )
        return int(cursor.lastrowid)

    def due_send_tasks(self, limit: int = 20) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM send_tasks
                WHERE status='pending' AND scheduled_at<=?
                ORDER BY scheduled_at ASC LIMIT ?
                """,
                (time.time(), limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def update_send_task(self, task_id: int, status: str, error: str = "", delay_seconds: int = 0) -> None:
        with self.connect() as conn:
            if delay_seconds:
                conn.execute(
                    """
                    UPDATE send_tasks SET status=?, last_error=?, attempts=attempts+1,
                        scheduled_at=?, updated_at=? WHERE id=?
                    """,
                    (status, error[:500], time.time() + delay_seconds, utc_now_iso(), task_id),
                )
            else:
                conn.execute(
                    """
                    UPDATE send_tasks SET status=?, last_error=?, attempts=attempts+1,
                        updated_at=? WHERE id=?
                    """,
                    (status, error[:500], utc_now_iso(), task_id),
                )

    def record_outgoing(
        self, conversation_id: str, sender_id: str, item_id: str | None, text: str,
        rule_id: int | None, status: str = "sent", external_id: str | None = None,
    ) -> None:
        now = utc_now_iso()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO messages(
                    external_id, conversation_id, sender_id, sender_name, item_id,
                    direction, text, rule_id, status, created_at
                ) VALUES (?, ?, ?, '我', ?, 'outbound', ?, ?, ?, ?)
                """,
                (external_id, conversation_id, sender_id, item_id, text, rule_id, status, now),
            )
            conn.execute(
                """
                UPDATE conversations SET last_message=?, last_message_at=?, needs_attention=0,
                    updated_at=? WHERE id=?
                """,
                (text, now, now, conversation_id),
            )

    def recent_rule_reply(self, conversation_id: str, rule_id: int, seconds: int) -> bool:
        cutoff = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - seconds))
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT 1 FROM messages WHERE conversation_id=? AND direction='outbound'
                    AND rule_id=? AND status='sent' AND created_at>=? LIMIT 1
                """,
                (conversation_id, rule_id, cutoff),
            ).fetchone()
        return row is not None

    def sent_count_since(self, seconds: int) -> int:
        cutoff = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - seconds))
        with self.connect() as conn:
            return int(conn.execute(
                "SELECT COUNT(*) FROM messages WHERE direction='outbound' AND status='sent' AND created_at>=?",
                (cutoff,),
            ).fetchone()[0])

    def add_audit(self, action: str, detail: str, conversation_id: str | None = None) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO audit_logs(action, detail, conversation_id, created_at) VALUES (?, ?, ?, ?)",
                (action, detail[:1000], conversation_id, utc_now_iso()),
            )

    def add_risk(self, level: str, event_type: str, detail: str, conversation_id: str | None = None) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO risk_events(level, event_type, conversation_id, detail, created_at) VALUES (?, ?, ?, ?, ?)",
                (level, event_type, conversation_id, detail[:1000], utc_now_iso()),
            )

    def list_logs(self, limit: int = 100) -> dict[str, list[dict[str, Any]]]:
        with self.connect() as conn:
            audit = conn.execute(
                "SELECT * FROM audit_logs ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            risks = conn.execute(
                "SELECT * FROM risk_events ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return {"audit": [dict(row) for row in audit], "risks": [dict(row) for row in risks]}

    def dashboard(self) -> dict[str, Any]:
        with self.connect() as conn:
            conversations = int(conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0])
            attention = int(conn.execute(
                "SELECT COUNT(*) FROM conversations WHERE needs_attention=1"
            ).fetchone()[0])
            pending = int(conn.execute(
                "SELECT COUNT(*) FROM send_tasks WHERE status='pending'"
            ).fetchone()[0])
            today = time.strftime("%Y-%m-%d", time.gmtime())
            sent_today = int(conn.execute(
                "SELECT COUNT(*) FROM messages WHERE direction='outbound' AND status='sent' AND created_at>=?",
                (today,),
            ).fetchone()[0])
        return {
            "conversations": conversations,
            "needs_attention": attention,
            "pending_sends": pending,
            "sent_today": sent_today,
        }
