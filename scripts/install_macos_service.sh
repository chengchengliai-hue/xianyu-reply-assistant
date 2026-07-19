#!/bin/zsh
set -euo pipefail

PROJECT_DIR="/Users/bizi/Documents/tool/xianyu-reply-assistant"
PYTHON_BIN="$PROJECT_DIR/.venv/bin/python"
SOURCE_PLIST="$PROJECT_DIR/deploy/com.codex.xianyu-reply-assistant.plist"
TARGET_PLIST="/Users/bizi/Library/LaunchAgents/com.codex.xianyu-reply-assistant.plist"
SERVICE_TARGET="gui/$(id -u)/com.codex.xianyu-reply-assistant"

if [[ ! -x "$PYTHON_BIN" ]]; then
  print -u2 "未找到项目虚拟环境：$PYTHON_BIN"
  exit 1
fi

COOKIE_STATUS="$($PYTHON_BIN -m app.cli cookie-status)"
if [[ "$COOKIE_STATUS" != "已保存 Cookie。" ]]; then
  print -u2 "尚未保存闲鱼 Cookie。请先运行："
  print -u2 "  cd $PROJECT_DIR && source .venv/bin/activate && python -m app.cli set-cookie"
  exit 2
fi

mkdir -p "$PROJECT_DIR/logs" "/Users/bizi/Library/LaunchAgents"
chmod 700 "$PROJECT_DIR/logs"
cp "$SOURCE_PLIST" "$TARGET_PLIST"
chmod 600 "$TARGET_PLIST"

launchctl bootout "$SERVICE_TARGET" >/dev/null 2>&1 || true
launchctl bootstrap "gui/$(id -u)" "$TARGET_PLIST"
launchctl enable "$SERVICE_TARGET"
launchctl kickstart -k "$SERVICE_TARGET"

print "闲鱼回复助手已启动。"
print "管理后台：http://127.0.0.1:8765"
print "首轮自动回复保持关闭，请先确认消息连接在线。"
