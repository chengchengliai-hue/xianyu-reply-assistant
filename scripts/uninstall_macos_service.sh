#!/bin/zsh
set -euo pipefail

TARGET_PLIST="/Users/bizi/Library/LaunchAgents/com.codex.xianyu-reply-assistant.plist"
SERVICE_TARGET="gui/$(id -u)/com.codex.xianyu-reply-assistant"

launchctl bootout "$SERVICE_TARGET" >/dev/null 2>&1 || true
if [[ -f "$TARGET_PLIST" ]]; then
  rm "$TARGET_PLIST"
fi

print "服务已停止并取消开机启动；项目、数据库和钥匙串 Cookie 均未删除。"
