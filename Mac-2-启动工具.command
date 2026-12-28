#!/bin/bash
# 视频解析工具箱 · Mac 启动
# 双击本文件即可，浏览器会自动打开工具页面。关闭本窗口就停止工具。

cd "$(dirname "$0")" || exit 1
export PYTHONUTF8=1
export PYTHONIOENCODING=utf-8

PY=""
[ -f ".env-python.txt" ] && PY="$(head -n 1 .env-python.txt)"
if [ -z "$PY" ] || [ ! -x "$PY" ]; then
  if [ -x ".venv/bin/python" ]; then PY=".venv/bin/python"; else PY="python3"; fi
fi

if ! "$PY" -c 'import fastapi,uvicorn,yt_dlp,playwright' 2>/dev/null; then
  printf '\n    [失败] 环境还没装好。请先双击「Mac-1-安装环境.command」。\n\n'
  read -r -p "按回车键关闭" _
  exit 1
fi

printf '\n'
"$PY" app.py
printf '\n'
read -r -p "按回车键关闭" _