#!/bin/bash
# 视频解析工具箱 · Mac 环境安装
# 首次使用如果双击打不开，见同目录 README 的「Mac 第一次打开」一节。

# 切到脚本所在目录，双击时的工作目录不一定是工具目录
cd "$(dirname "$0")" || exit 1
ROOT="$(pwd)"
PY_VERSION="3.11.9"
PY_MIRROR="https://mirrors.huaweicloud.com/python/${PY_VERSION}/python-${PY_VERSION}-macos11.pkg"
FF_BASE="https://registry.npmmirror.com/-/binary/ffmpeg-static/b6.1.1"
PIP_INDEX="https://pypi.tuna.tsinghua.edu.cn/simple"

say()  { printf '%s\n' "$1"; }
step() { printf '\n==> %s\n' "$1"; }
ok()   { printf '    [完成] %s\n' "$1"; }
warn() { printf '    [注意] %s\n' "$1"; }
die()  { printf '\n    [失败] %s\n\n' "$1"; read -r -p "按回车键关闭" _; exit 1; }

# 三次重试，且要求文件非空：curl 失败时也可能留下一个空文件
fetch() {  # fetch 地址 目标文件
  local url="$1" dst="$2" i
  for i in 1 2 3; do
    if curl -fL --retry 2 --connect-timeout 20 --max-time 900 -o "$dst" "$url"; then
      [ -s "$dst" ] && return 0
    fi
    warn "第 $i 次下载没成功，重试"
    sleep 3
  done
  return 1
}

# 候选顺序：工具自己的 .venv 优先，其次新版本，最后系统自带的 python3
find_python() {
  local c
  for c in "$ROOT/.venv/bin/python" python3.12 python3.11 python3 \
           /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3; do
    command -v "$c" >/dev/null 2>&1 || [ -x "$c" ] || continue
    # 真正跑一次版本判断，光看命令存在不算数（系统自带的版本可能偏低）
    "$c" -c 'import sys;raise SystemExit(0 if sys.version_info[:2]>=(3,10) else 1)' 2>/dev/null || continue
    printf '%s' "$c"
    return 0
  done
  return 1
}

say ""
say "==============================================="
say "   视频解析工具箱  ·  Mac 环境安装"
say "==============================================="
say "工具目录：$ROOT"
say "将要检查并补齐：Python、ffmpeg、依赖库、浏览器组件"
say "依赖库装在工具目录内的 .venv 里，不动系统 Python；ffmpeg 只放在工具目录里。"
say ""
read -r -p "按回车开始，输入 q 后回车退出：" ANS
[ "$ANS" = "q" ] && exit 0

# ---------- 1. Python ----------
step "第 1 步 / 共 4 步：检查 Python"
SYS_PY="$(find_python)"
if [ -z "$SYS_PY" ]; then
  warn "没有找到 3.10 以上的 Python，开始下载官方安装包（约 40MB，国内镜像）"
  PKG="$HOME/Downloads/python-${PY_VERSION}-macos11.pkg"
  fetch "$PY_MIRROR" "$PKG" || die "Python 下载失败，请检查网络后重试。"
  ok "已下载到 $PKG，接下来会打开安装器，请一路点「继续」并输入开机密码"
  # pkg 安装要输开机密码，没法静默完成，只能打开安装器让用户点
  open "$PKG"
  read -r -p "安装完成后按回车继续..." _
  SYS_PY="$(find_python)"
  [ -z "$SYS_PY" ] && die "还是没找到 Python。请确认安装器已装完，再重新运行本脚本。"
fi
ok "使用 $("$SYS_PY" -V 2>&1)（$SYS_PY）"

# ---------- 2. 独立环境 + 依赖库 ----------
step "第 2 步 / 共 4 步：建立工具自己的运行环境并装依赖库"
# 依赖装进工具目录内的 .venv，不动系统 Python，删掉文件夹即可清干净
PY="$ROOT/.venv/bin/python"
if [ ! -x "$PY" ]; then
  "$SYS_PY" -m venv "$ROOT/.venv" || die "创建运行环境失败。"
  ok "已建立 .venv"
else
  ok "已有 .venv，跳过"
fi
if "$PY" -c 'import fastapi,uvicorn,yt_dlp,playwright,PIL' 2>/dev/null; then
  ok "依赖库已齐全，跳过"
else
  say "    正在安装，首次约 1-3 分钟（一个源不行就换下一个）"
  DONE=0
  for SRC in "https://pypi.tuna.tsinghua.edu.cn/simple|" \
             "https://mirrors.aliyun.com/pypi/simple/|mirrors.aliyun.com" \
             "https://mirrors.cloud.tencent.com/pypi/simple|mirrors.cloud.tencent.com" \
             "https://pypi.org/simple|pypi.org"; do
    # 每个源写成「地址|主机名」，主机名为空表示不加 --trusted-host
    URL="${SRC%%|*}"; HOST="${SRC##*|}"
    say "    试这个源：$URL"
    if [ -n "$HOST" ]; then
      "$PY" -m pip install --disable-pip-version-check --timeout 30 --retries 2 \
        --trusted-host "$HOST" --no-cache-dir -r "$ROOT/requirements.txt" -i "$URL" && DONE=1
    else
      "$PY" -m pip install --disable-pip-version-check --timeout 30 --retries 2 \
        -r "$ROOT/requirements.txt" -i "$URL" && DONE=1
    fi
    [ "$DONE" = "1" ] && break
    warn "这个源没成功，换下一个"
  done
  [ "$DONE" = "1" ] || die "四个源都没装上。把终端最后 20 行截图反馈，或换个网络（比如手机热点）再跑一次。"
  "$PY" -c 'import fastapi,uvicorn,yt_dlp,playwright,PIL' 2>/dev/null \
    || die "依赖库装完仍不可用，请把本窗口内容截图反馈。"
  ok "依赖库安装完成"
fi
# 记下 .venv 里的解释器，启动脚本据此运行
printf '%s\n' "$PY" > "$ROOT/.env-python.txt"

# ---------- 3. ffmpeg ----------
step "第 3 步 / 共 4 步：检查 ffmpeg（哔哩哔哩高画质合并要用）"
mkdir -p "$ROOT/bin"
if [ -x "$ROOT/bin/ffmpeg" ] && [ -x "$ROOT/bin/ffprobe" ]; then
  ok "工具目录里已有 ffmpeg，跳过"
elif command -v ffmpeg >/dev/null 2>&1; then
  ok "系统里已有 ffmpeg，直接用它"
else
  # Apple 芯片和 Intel 的二进制不同，按架构选包
  case "$(uname -m)" in
    arm64) ARCH="darwin-arm64" ;;
    *)     ARCH="darwin-x64" ;;
  esac
  say "    正在下载 ffmpeg（$ARCH，约 20-25MB，国内镜像）"
  fetch "$FF_BASE/ffmpeg-$ARCH.gz" "$ROOT/bin/ffmpeg.gz" || die "ffmpeg 下载失败，请检查网络后重试。"
  gunzip -f "$ROOT/bin/ffmpeg.gz" || die "ffmpeg 解压失败，请重新运行本脚本。"
  say "    正在下载 ffprobe"
  fetch "$FF_BASE/ffprobe-$ARCH.gz" "$ROOT/bin/ffprobe.gz" || die "ffprobe 下载失败，请检查网络后重试。"
  gunzip -f "$ROOT/bin/ffprobe.gz" || die "ffprobe 解压失败，请重新运行本脚本。"
  chmod +x "$ROOT/bin/ffmpeg" "$ROOT/bin/ffprobe"
  # 去掉下载隔离标记，否则首次运行会被 Gatekeeper 拦下
  xattr -dr com.apple.quarantine "$ROOT/bin" 2>/dev/null
  "$ROOT/bin/ffmpeg" -version >/dev/null 2>&1 || die "ffmpeg 下载后无法运行，请重新运行本脚本。"
  ok "已放到工具目录的 bin 里"
fi

# ---------- 4. 浏览器组件 ----------
step "第 4 步 / 共 4 步：检查浏览器（扫码登录和主页解析要用）"
if [ -d "/Applications/Microsoft Edge.app" ] || [ -d "$HOME/Applications/Microsoft Edge.app" ]; then
  ok "本机已有 Edge，直接用，不额外下载"
else
  warn "本机没有 Edge，改为下载浏览器组件（实测约 400-460MB，网络慢时会久一些）"
  # 先探镜像是否可达，可达才切换下载地址；失败就保持官方源
  if curl -sSI -m 10 "https://registry.npmmirror.com/-/binary/playwright/builds/" 2>/dev/null | head -1 | grep -q "200"; then
    export PLAYWRIGHT_DOWNLOAD_HOST="https://registry.npmmirror.com/-/binary/playwright"
    ok "浏览器组件走国内镜像下载"
  fi
  if ! "$PY" -m playwright install chromium; then
    warn "这一步没成功，改用官方源再试一次"
    unset PLAYWRIGHT_DOWNLOAD_HOST
    "$PY" -m playwright install chromium || die "浏览器组件两次都没下下来。装一个 Edge 浏览器，或换个网络后重跑这个脚本。"
  fi
  ok "浏览器组件已就绪"
fi

# 压缩包解压后可能丢失可执行位，这里补上，下次才能直接双击
chmod +x "$ROOT/Mac-1-安装环境.command" "$ROOT/Mac-2-启动工具.command" 2>/dev/null

say ""
say "==============================================="
say "   环境准备完成"
say "==============================================="
say "下一步：双击「Mac-2-启动工具.command」"
say "提醒：视频号取回只能在 Windows 上用，其余功能 Mac 都正常。"
say ""
read -r -p "按回车键关闭" _