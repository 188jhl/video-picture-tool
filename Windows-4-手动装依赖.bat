@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 手动装依赖（只用 cmd，不用 PowerShell）
rem 带括号的环境变量在括号块里会解析出错，先转存成普通变量
set "PF86=%ProgramFiles(x86)%"

echo ==============================================
echo   视频解析工具箱 · 手动装依赖
echo   全程只用 cmd，不需要 PowerShell
echo ==============================================
echo.

rem ---------- 1. 找 Python ----------
set "PY="
rem 优先 3.11，再退到 py -3 和 PATH 上的 python；子过程只做可用性测试
call :try_py "py -3.11"
if defined PY goto :found_py
call :try_py "py -3"
if defined PY goto :found_py
call :try_py "python"
if defined PY goto :found_py
echo [失败] 这台电脑没找到能用的 Python。
echo        先装 Python 3.11，安装时勾选 Add python.exe to PATH，
echo        装完关掉本窗口，再重新双击本文件。
goto :the_end

:found_py
echo [1/5] 用的 Python：
%PY% -V
%PY% -c "import sys;print('      位置：'+sys.executable)"
rem 精简安装可能没带 pip，用 ensurepip 补上
%PY% -m pip -V >nul 2>&1
if errorlevel 1 (
  echo      pip 不在，先补上
  %PY% -m ensurepip --upgrade
)

rem ---------- 2. 依赖库 ----------
echo.
echo [2/5] 装依赖库（一个源不行就自动换下一个）
rem 五个依赖齐全就跳过安装；PIL 来自 Pillow，保存图片要用
%PY% -c "import fastapi,uvicorn,yt_dlp,playwright,PIL" >nul 2>&1
if not errorlevel 1 (
  echo      依赖已经齐全，跳过
  goto :ffmpeg
)
rem 不加 -q：装失败时窗口里要能看到真正的原因
set "PKGS=fastapi uvicorn yt-dlp playwright Pillow"
echo      试清华源...
%PY% -m pip install --disable-pip-version-check --timeout 30 --retries 2 -U %PKGS% -i https://pypi.tuna.tsinghua.edu.cn/simple
if not errorlevel 1 goto :deps_ok
echo      清华源没成功，换阿里云...
rem 换源时清缓存并信任主机名，避开上次失败的缓存和被替换的证书
%PY% -m pip install --disable-pip-version-check --timeout 30 --retries 2 --no-cache-dir --trusted-host mirrors.aliyun.com -U %PKGS% -i https://mirrors.aliyun.com/pypi/simple/
if not errorlevel 1 goto :deps_ok
echo      阿里云没成功，换腾讯云...
%PY% -m pip install --disable-pip-version-check --timeout 30 --retries 2 --no-cache-dir --trusted-host mirrors.cloud.tencent.com -U %PKGS% -i https://mirrors.cloud.tencent.com/pypi/simple
if not errorlevel 1 goto :deps_ok
echo      腾讯云没成功，换官方源（会慢一些）...
%PY% -m pip install --disable-pip-version-check --timeout 60 --retries 3 -U %PKGS% -i https://pypi.org/simple
if not errorlevel 1 goto :deps_ok
echo.
echo [失败] 四个源都没装上。把本窗口最后 20 行截图发回给维护者。
echo        常见原因：公司网络拦截、代理设置、或需要换手机热点试一次。
goto :the_end

:deps_ok
%PY% -c "import fastapi,uvicorn,yt_dlp,playwright,PIL;print('      五个依赖都可用了')"
if errorlevel 1 goto :deps_bad
goto :ffmpeg
:deps_bad
echo [失败] 装完还是导入不了，把本窗口内容截图发回。
goto :the_end

rem ---------- 3. ffmpeg ----------
:ffmpeg
echo.
echo [3/5] 检查 ffmpeg（哔哩哔哩高画质合并要用）
rem 先看工具自带的 bin，再看系统 PATH，都没有才下载
if exist "bin\ffmpeg.exe" if exist "bin\ffprobe.exe" goto :ff_have
where ffmpeg >nul 2>&1
if not errorlevel 1 goto :ff_sys
echo      正在下载 ffmpeg 和 ffprobe（各约 28MB，国内镜像）
rem 用 Python 下载并解压 gz，只落到工具目录的 bin，不改系统 PATH
%PY% -c "import urllib.request,gzip,pathlib;b=pathlib.Path('bin');b.mkdir(exist_ok=True);[(b/(n+'.exe')).write_bytes(gzip.decompress(urllib.request.urlopen('https://registry.npmmirror.com/-/binary/ffmpeg-static/b6.1.1/'+n+'-win32-x64.gz',timeout=180).read())) for n in ('ffmpeg','ffprobe')];print('      已放到工具目录的 bin 里')"
if errorlevel 1 goto :ff_bad
goto :ff_have
:ff_sys
echo      系统里已有 ffmpeg，直接用
goto :browser
:ff_have
echo      ffmpeg 就位
goto :browser
:ff_bad
echo      ffmpeg 没下下来。别的功能照常用，只有B站高画质合并会受影响，可以之后重跑本文件。

rem ---------- 4. 浏览器组件 ----------
:browser
echo.
echo [4/5] 检查浏览器（扫码登录和主页解析要用）
set "EDGE="
rem 三个常见安装位置都查：全局安装、旧版路径、当前用户安装
if exist "%ProgramFiles%\Microsoft\Edge\Application\msedge.exe" set "EDGE=1"
if exist "%PF86%\Microsoft\Edge\Application\msedge.exe" set "EDGE=1"
if exist "%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe" set "EDGE=1"
if defined EDGE goto :edge_yes
echo      没有 Edge，要下载浏览器组件，实测约 460MB，请耐心等
rem 镜像优先；失败后清空这个变量就会走官方源
set "PLAYWRIGHT_DOWNLOAD_HOST=https://registry.npmmirror.com/-/binary/playwright"
%PY% -m playwright install chromium
if not errorlevel 1 goto :browser_ok
echo      国内镜像没成功，改用官方源再试一次
set "PLAYWRIGHT_DOWNLOAD_HOST="
%PY% -m playwright install chromium
if not errorlevel 1 goto :browser_ok
echo      浏览器组件两次都没下下来。装个 Edge 浏览器最省事，或换网络后重跑本文件。
goto :envfile
:edge_yes
echo      本机有 Edge，不用下载
goto :envfile
:browser_ok
echo      浏览器组件就位

rem ---------- 5. 记录解释器 ----------
:envfile
echo.
echo [5/5] 记录 Python 位置，供启动脚本使用
rem 记下解释器绝对路径，启动脚本据此运行，避免 PATH 里多个 Python 混淆
%PY% -c "import sys;open('.env-python.txt','w',encoding='ascii').write(sys.executable);print('      已写入 .env-python.txt')"
echo.
echo ==============================================
echo   装好了。现在双击「Windows-2-启动工具.bat」即可使用
echo ==============================================
goto :the_end

rem 子过程：真能执行 import sys 才算数，只弹商店的假 python 会在这里被淘汰
:try_py
%~1 -c "import sys" >nul 2>&1
if errorlevel 1 exit /b 1
set "PY=%~1"
exit /b 0

:the_end
echo.
pause