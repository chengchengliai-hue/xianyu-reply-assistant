#!/bin/zsh
set -euo pipefail

SERVICE_TARGET="gui/$(id -u)/com.codex.xianyu-reply-assistant"

if launchctl print "$SERVICE_TARGET" >/dev/null 2>&1; then
  launchctl print "$SERVICE_TARGET" | sed -n '1,45p'
  print "管理后台：http://127.0.0.1:8765"
else
  print "服务尚未启动。"
  exit 1
fi
