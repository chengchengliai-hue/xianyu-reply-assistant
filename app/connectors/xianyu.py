from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any

import httpx
from websockets.asyncio.client import ClientConnection, connect

from app.connectors.base import Connector, MessageHandler
from app.connectors.protocol import (
    generate_device_id,
    generate_mid,
    generate_sign,
    parse_cookie_string,
    parse_incoming_envelope,
    registration_message,
    sync_ack_message,
    text_send_message,
)


logger = logging.getLogger(__name__)


class XianyuAuthError(RuntimeError):
    pass


class XianyuTokenClient:
    TOKEN_URL = "https://h5api.m.goofish.com/h5/mtop.taobao.idlemessage.pc.login.token/1.0/"

    def __init__(self, cookie_string: str):
        self.initial_cookies = parse_cookie_string(cookie_string)
        self.user_id = self.initial_cookies.get("unb", "")
        if not self.user_id:
            raise XianyuAuthError("Cookie 中缺少 unb，无法识别账号")
        self.client = httpx.AsyncClient(
            headers={
                "accept": "application/json",
                "content-type": "application/x-www-form-urlencoded",
                "origin": "https://www.goofish.com",
                "referer": "https://www.goofish.com/",
                "user-agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/133.0.0.0 Safari/537.36",
            },
            cookies=self.initial_cookies,
            timeout=20,
            follow_redirects=True,
        )

    def _cookie_value(self, name: str) -> str:
        values = [cookie.value for cookie in self.client.cookies.jar if cookie.name == name]
        return values[-1] if values else self.initial_cookies.get(name, "")

    def cookie_header(self) -> str:
        latest: dict[str, str] = dict(self.initial_cookies)
        for cookie in self.client.cookies.jar:
            latest[cookie.name] = cookie.value
        return "; ".join(f"{key}={value}" for key, value in latest.items())

    async def get_access_token(self, device_id: str) -> str:
        timestamp = str(int(time.time() * 1000))
        data_value = json.dumps(
            {"appKey": "444e9908a51d1cb236a27862abc769c9", "deviceId": device_id},
            separators=(",", ":"),
        )
        token = self._cookie_value("_m_h5_tk").split("_")[0]
        if not token:
            raise XianyuAuthError("Cookie 中缺少 _m_h5_tk，请重新登录闲鱼网页版")
        params = {
            "jsv": "2.7.2",
            "appKey": "34839810",
            "t": timestamp,
            "sign": generate_sign(timestamp, token, data_value),
            "v": "1.0",
            "type": "originaljson",
            "accountSite": "xianyu",
            "dataType": "json",
            "timeout": "20000",
            "api": "mtop.taobao.idlemessage.pc.login.token",
            "sessionOption": "AutoLoginOnly",
            "spm_cnt": "a21ybx.im.0.0",
        }
        response = await self.client.post(self.TOKEN_URL, params=params, data={"data": data_value})
        response.raise_for_status()
        payload = response.json()
        if not any("SUCCESS::调用成功" in str(item) for item in payload.get("ret", [])):
            error = " | ".join(map(str, payload.get("ret", []))) or "未知错误"
            raise XianyuAuthError("获取闲鱼消息令牌失败：" + error)
        access_token = ((payload.get("data") or {}).get("accessToken"))
        if not access_token:
            raise XianyuAuthError("闲鱼令牌响应缺少 accessToken")
        return str(access_token)

    async def close(self) -> None:
        await self.client.aclose()


class XianyuConnector(Connector):
    BASE_URL = "wss://wss-goofish.dingtalk.com/"

    def __init__(self, cookie_string: str):
        self.auth = XianyuTokenClient(cookie_string)
        self.my_user_id = self.auth.user_id
        self.device_id = generate_device_id(self.my_user_id)
        self._stop = asyncio.Event()
        self._ws: ClientConnection | None = None
        self._online = False
        self._last_error = ""
        self._last_received_at: float | None = None
        self._connected_at: float | None = None

    async def run(self, handler: MessageHandler) -> None:
        self._stop.clear()
        try:
            while not self._stop.is_set():
                try:
                    await self._run_once(handler)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    self._online = False
                    self._last_error = str(exc)
                    logger.exception("闲鱼连接失败")
                    if not self._stop.is_set():
                        await asyncio.sleep(5)
        finally:
            self._online = False
            await self.auth.close()

    async def _run_once(self, handler: MessageHandler) -> None:
        token = await self.auth.get_access_token(self.device_id)
        headers = {
            "Cookie": self.auth.cookie_header(),
            "Pragma": "no-cache",
            "Cache-Control": "no-cache",
            "Accept-Language": "zh-CN,zh;q=0.9",
        }
        async with connect(
            self.BASE_URL,
            additional_headers=headers,
            origin="https://www.goofish.com",
            user_agent_header="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Chrome/133.0.0.0",
            ping_interval=None,
            close_timeout=5,
            max_size=4 * 1024 * 1024,
        ) as websocket:
            self._ws = websocket
            await websocket.send(json.dumps(registration_message(token, self.device_id)))
            await asyncio.sleep(1)
            await websocket.send(json.dumps(sync_ack_message()))
            self._online = True
            self._last_error = ""
            self._connected_at = time.time()
            self._last_received_at = time.time()
            last_heartbeat = 0.0

            while not self._stop.is_set():
                if time.time() - last_heartbeat >= 15:
                    await websocket.send(json.dumps({"lwp": "/!", "headers": {"mid": generate_mid()}}))
                    last_heartbeat = time.time()
                if self._connected_at and time.time() - self._connected_at > 3300:
                    return
                if self._last_received_at and time.time() - self._last_received_at > 75:
                    raise RuntimeError("闲鱼消息连接长时间无响应")
                try:
                    raw = await asyncio.wait_for(websocket.recv(), timeout=1)
                except asyncio.TimeoutError:
                    continue
                self._last_received_at = time.time()
                try:
                    envelope: dict[str, Any] = json.loads(raw)
                except (TypeError, json.JSONDecodeError):
                    continue

                incoming_headers = envelope.get("headers") or {}
                if incoming_headers.get("mid"):
                    ack_headers = {
                        "mid": incoming_headers["mid"],
                        "sid": incoming_headers.get("sid", ""),
                    }
                    for key in ("app-key", "ua", "dt"):
                        if key in incoming_headers:
                            ack_headers[key] = incoming_headers[key]
                    await websocket.send(json.dumps({"code": 200, "headers": ack_headers}))

                message = parse_incoming_envelope(envelope, self.my_user_id)
                if message:
                    await handler(message)

    async def stop(self) -> None:
        self._stop.set()
        if self._ws:
            await self._ws.close()

    async def send_message(self, conversation_id: str, recipient_id: str, text: str) -> str:
        if not self._online or not self._ws:
            raise RuntimeError("闲鱼消息连接当前不在线")
        payload = text_send_message(conversation_id, recipient_id, self.my_user_id, text)
        await self._ws.send(json.dumps(payload, ensure_ascii=False))
        return str(payload["body"][0]["uuid"])

    def status(self) -> dict:
        return {
            "type": "xianyu",
            "online": self._online,
            "user_id": self.my_user_id,
            "last_error": self._last_error,
            "last_received_at": self._last_received_at,
            "connected_at": self._connected_at,
        }
