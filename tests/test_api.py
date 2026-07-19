from __future__ import annotations

from dataclasses import replace

from fastapi.testclient import TestClient

from app.config import settings
from app.main import create_app


def test_status_and_product_api(tmp_path):
    config = replace(settings, database_path=tmp_path / "api.db", connector="mock")
    app = create_app(config)
    with TestClient(app) as client:
        status = client.get("/api/status")
        assert status.status_code == 200
        assert status.json()["runtime"]["connector"]["type"] == "mock"

        response = client.post(
            "/api/products",
            json={
                "item_id": "p-1",
                "title": "测试商品",
                "price": 99.5,
                "active": True,
                "free_shipping": True,
                "supports_pickup": False,
            },
        )
        assert response.status_code == 200
        products = client.get("/api/products").json()
        assert products[0]["item_id"] == "p-1"
        assert products[0]["free_shipping"] is True


def test_auto_reply_requires_online_connector(tmp_path):
    config = replace(
        settings,
        database_path=tmp_path / "disabled.db",
        connector="xianyu",
        xianyu_enabled=False,
    )
    app = create_app(config)
    with TestClient(app) as client:
        response = client.put("/api/settings/auto-reply", json={"enabled": True})
        assert response.status_code == 409


def test_delivery_rule_requires_known_product(tmp_path):
    config = replace(settings, database_path=tmp_path / "delivery-api.db", connector="mock")
    app = create_app(config)
    with TestClient(app) as client:
        missing = client.post(
            "/api/delivery-rules",
            json={"item_id": "missing", "delivery_text": "网盘链接", "enabled": True},
        )
        assert missing.status_code == 409

        client.post(
            "/api/products",
            json={"item_id": "digital-item", "title": "电子资料", "active": True},
        )
        saved = client.post(
            "/api/delivery-rules",
            json={
                "item_id": "digital-item",
                "delivery_text": "网盘：https://example.test/file\n提取码：1234",
                "enabled": True,
            },
        )
        assert saved.status_code == 200
        assert saved.json()["enabled"] is True
        enabled = client.put("/api/settings/auto-delivery", json={"enabled": True})
        assert enabled.status_code == 200
