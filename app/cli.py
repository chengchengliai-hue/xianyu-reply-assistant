from __future__ import annotations

import argparse
import getpass
import subprocess

import uvicorn

from app.config import settings
from app.secret_store import clear_cookie, get_cookie, set_cookie


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="闲鱼判断式自动回复助手")
    sub = parser.add_subparsers(dest="command")
    serve = sub.add_parser("serve", help="启动本地管理后台")
    serve.add_argument("--reload", action="store_true", help="开发模式自动重载")
    sub.add_parser("set-cookie", help="将闲鱼 Cookie 写入本机钥匙串")
    sub.add_parser("set-cookie-clipboard", help="从 macOS 剪贴板读取 Cookie 并写入本机钥匙串")
    sub.add_parser("clear-cookie", help="从本机钥匙串删除闲鱼 Cookie")
    sub.add_parser("cookie-status", help="检查本机是否已保存 Cookie")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    command = args.command or "serve"
    if command == "set-cookie":
        value = getpass.getpass("请粘贴闲鱼网页版 Cookie（输入内容不会显示）：").strip()
        set_cookie(value)
        print("Cookie 已保存到本机钥匙串。")
        return
    if command == "set-cookie-clipboard":
        result = subprocess.run(
            ["pbpaste"],
            check=True,
            capture_output=True,
            text=True,
        )
        set_cookie(result.stdout)
        print("Cookie 已从剪贴板保存到本机钥匙串。")
        return
    if command == "clear-cookie":
        clear_cookie()
        print("Cookie 已从本机钥匙串删除。")
        return
    if command == "cookie-status":
        print("已保存 Cookie。" if get_cookie() else "尚未保存 Cookie。")
        return
    uvicorn.run(
        "app.main:app",
        host=settings.host,
        port=settings.port,
        reload=bool(getattr(args, "reload", False)),
    )


if __name__ == "__main__":
    main()
