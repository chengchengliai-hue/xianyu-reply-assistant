from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api import router
from app.config import PROJECT_ROOT, Settings, settings
from app.connectors.base import DisabledConnector
from app.connectors.mock import MockConnector
from app.connectors.xianyu import XianyuConnector
from app.database import Database
from app.secret_store import get_cookie
from app.services.runtime import BotRuntime


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)


def create_app(config: Settings = settings) -> FastAPI:
    database = Database(config.database_path)
    database.initialize(config.auto_reply_default)

    if config.connector == "mock":
        connector = MockConnector()
        connect_enabled = True
    elif config.connector == "xianyu" and config.xianyu_enabled:
        cookie = get_cookie()
        if not cookie:
            raise RuntimeError(
                "已启用闲鱼连接，但本机钥匙串中没有 Cookie。请运行：python -m app.cli set-cookie"
            )
        connector = XianyuConnector(cookie)
        connect_enabled = True
    else:
        connector = DisabledConnector()
        connect_enabled = False

    runtime = BotRuntime(config, database, connector, connect_enabled)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await runtime.start()
        try:
            yield
        finally:
            await runtime.stop()

    application = FastAPI(
        title="闲鱼判断式自动回复助手",
        version="0.1.0",
        lifespan=lifespan,
    )
    application.state.database = database
    application.state.runtime = runtime
    application.include_router(router)
    static_dir = PROJECT_ROOT / "app" / "static"
    application.mount("/static", StaticFiles(directory=static_dir), name="static")

    @application.get("/", include_in_schema=False)
    def index():
        return FileResponse(static_dir / "index.html")

    return application


app = create_app()
