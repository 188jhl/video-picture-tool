# Windows 环境安装：Python + ffmpeg + 依赖库 + 浏览器组件
# 由「Windows-1-安装环境.bat」调用，也可以单独右键用 PowerShell 运行。
# 只装给当前用户，不需要管理员；ffmpeg 放在工具目录的 bin 里，不改系统 PATH。

# 出错就停：前面没装成功还继续跑，只会给出一堆误导性的完成提示
$ErrorActionPreference = 'Stop'
# 关掉进度条：PowerShell 5.1 显示下载进度时会把下载拖得很慢
$ProgressPreference = 'SilentlyContinue'
# 老系统默认协议里没有 TLS 1.2，https 下载会直接失败，这里显式加上
try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 } catch {}
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch {}

# 工具根目录按脚本位置推出来，换机器、换盘符都不用改脚本
$Root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $Root

$PyVersion = '3.11.9'
$PyMirror  = "https://mirrors.huaweicloud.com/python/$PyVersion/python-$PyVersion-amd64.exe"
$PyOfficial = "https://www.python.org/ftp/python/$PyVersion/python-$PyVersion-amd64.exe"
$FfmpegBase = 'https://registry.npmmirror.com/-/binary/ffmpeg-static/b6.1.1'
$PipIndex = 'https://pypi.tuna.tsinghua.edu.cn/simple'

function Say($t)  { Write-Host $t }
function Step($t) { Write-Host ''; Write-Host "==> $t" }
function Ok($t)   { Write-Host "    [完成] $t" }
function Warn($t) { Write-Host "    [注意] $t" }
function Die($t)  { Write-Host ''; Write-Host "    [失败] $t"; Write-Host ''; Read-Host '按回车键关闭'; exit 1 }

# 三次重试，并要求文件大于 1KB：错误页面也会被写成文件，只看存在会误判成功
function Download($url, $dst) {
    for ($i = 1; $i -le 3; $i++) {
        try {
            Invoke-WebRequest -Uri $url -OutFile $dst -UseBasicParsing -TimeoutSec 600
            if ((Test-Path -LiteralPath $dst) -and (Get-Item -LiteralPath $dst).Length -gt 1024) { return $true }
        } catch {
            Warn "第 $i 次下载没成功：$($_.Exception.Message)"
        }
        Start-Sleep -Seconds 3
    }
    return $false
}

# 用 .NET 解压 gz，不依赖 tar/curl，老版本 Windows 也能跑
function Expand-Gz($src, $dst) {
    $in = [IO.File]::OpenRead($src)
    $gz = New-Object IO.Compression.GZipStream($in, [IO.Compression.CompressionMode]::Decompress)
    $out = [IO.File]::Create($dst)
    try { $gz.CopyTo($out) } finally { $out.Dispose(); $gz.Dispose(); $in.Dispose() }
}

function Find-Python {
    # 候选来源要全：只看 PATH 里第一个 python 会漏掉真正装好的那个
    $cands = New-Object System.Collections.ArrayList
    $note = Join-Path $Root '.env-python.txt'
    if (Test-Path -LiteralPath $note) {
        $p = (Get-Content -LiteralPath $note -TotalCount 1).Trim()
        if ($p) { [void]$cands.Add($p) }
    }
    # py 启动器能列出所有已安装的 Python
    $launcher = Get-Command py -ErrorAction SilentlyContinue
    if ($launcher) {
        try {
            foreach ($line in (& py -0p 2>$null)) {
                if ($line -match '([A-Za-z]:\\[^\r\n]*?python\.exe)\s*$') { [void]$cands.Add($Matches[1]) }
            }
        } catch {}
    }
    foreach ($name in @('python', 'python3')) {
        foreach ($c in (Get-Command $name -All -ErrorAction SilentlyContinue)) {
            if ($c.Source) { [void]$cands.Add($c.Source) }
        }
    }
    # 注册表里登记的安装位置
    foreach ($hive in @('HKCU:', 'HKLM:')) {
        $base = "$hive\Software\Python\PythonCore"
        if (Test-Path $base) {
            foreach ($k in (Get-ChildItem $base -ErrorAction SilentlyContinue)) {
                $ip = Join-Path $k.PSPath 'InstallPath'
                try {
                    $d = (Get-ItemProperty -Path $ip -ErrorAction SilentlyContinue).'(default)'
                    if ($d) { [void]$cands.Add((Join-Path $d 'python.exe')) }
                } catch {}
            }
        }
    }
    foreach ($v in @('Python311', 'Python312', 'Python313', 'Python310')) {
        [void]$cands.Add((Join-Path $env:LOCALAPPDATA "Programs\Python\$v\python.exe"))
        [void]$cands.Add("C:\$v\python.exe")
    }

    foreach ($p in $cands) {
        if (-not $p) { continue }
        if (-not (Test-Path -LiteralPath $p)) { continue }
        if ($p -like '*WindowsApps*') { continue }      # 应用商店的占位程序，不是真 Python
        if ($p -like '*sandbox_runtime*') { continue }  # 别的软件自带的临时 Python，升级就没了
        if ($p -like '*python_embeded*') { continue }   # 绿色精简版，缺组件
        try {
            # 顺带验 tkinter：选文件夹要用，缺它的精简版直接跳过
            $v = & $p -c "import sys,tkinter;print('%d.%d'%sys.version_info[:2])" 2>$null
            if ($LASTEXITCODE -ne 0 -or -not $v) { continue }
            $parts = $v.Trim().Split('.')
            # 只接受 3.10 及以上，更老的版本语法和依赖都不兼容
            if ([int]$parts[0] -ge 3 -and [int]$parts[1] -ge 10) { return $p }
        } catch {}
    }
    return $null
}

# 安装程序改的是注册表里的 PATH，当前进程读不到，这里重新拼一次
function Refresh-Path {
    $m = [Environment]::GetEnvironmentVariable('Path', 'Machine')
    $u = [Environment]::GetEnvironmentVariable('Path', 'User')
    $env:Path = ($u, $m -join ';')
}

Say ''
Say '==============================================='
Say '   视频解析工具箱  ·  Windows 环境安装'
Say '==============================================='
Say "工具目录：$Root"
Say '将要检查并补齐：Python、ffmpeg、依赖库、浏览器组件'
Say 'Python 只装给当前用户，不需要管理员权限；ffmpeg 只放在工具目录里。'
Say ''
$ans = Read-Host '按回车开始，输入 q 后回车退出'
if ($ans -eq 'q') { exit 0 }

# ---------- 1. Python ----------
Step '第 1 步 / 共 4 步：检查 Python'
$py = Find-Python
if ($py) {
    $ver = & $py -V 2>&1
    Ok "本机已有可用的 $ver（$py），直接复用，不重复安装"
    Say '    说明：这个路径是探测出来的，不是写死的。没有 Python 的电脑会自动装到'
    Say '    C:\Users\<用户名>\AppData\Local\Programs\Python\Python311，并加入 PATH。'
} else {
    Warn "没有找到可用的 Python，开始下载 Python $PyVersion（约 25MB，国内镜像）"
    $tmp = Join-Path $env:TEMP "python-$PyVersion-amd64.exe"
    if (-not (Download $PyMirror $tmp)) {
        Warn '国内镜像没下成功，改用官方地址，可能会慢一些'
        if (-not (Download $PyOfficial $tmp)) { Die 'Python 下载失败。请检查网络后重新运行本脚本。' }
    }
    Ok '下载完成，开始静默安装（约 1 分钟，请不要关闭本窗口）'
    # 只装当前用户、加入 PATH、带 py 启动器，全程不需要管理员权限
    $args = '/quiet InstallAllUsers=0 PrependPath=1 Include_test=0 Include_launcher=1 SimpleInstall=1'
    $p = Start-Process -FilePath $tmp -ArgumentList $args -Wait -PassThru
    if ($p.ExitCode -ne 0) { Die "Python 安装没有完成（代码 $($p.ExitCode)）。可以手动双击 $tmp 安装后重跑本脚本。" }
    Refresh-Path
    $py = Find-Python
    if (-not $py) { Die 'Python 装好了但没找到，请关闭本窗口重新运行一次。' }
    Ok "安装完成：$(& $py -V 2>&1)"
}
# 记下这次选中的解释器，启动脚本直接用，避免 PATH 里别的 Python 抢在前面
Set-Content -LiteralPath (Join-Path $Root '.env-python.txt') -Value $py -Encoding ASCII

# ---------- 2. ffmpeg ----------
Step '第 2 步 / 共 4 步：检查 ffmpeg（哔哩哔哩高画质合并要用）'
$bin = Join-Path $Root 'bin'
$ff = Join-Path $bin 'ffmpeg.exe'
$fp = Join-Path $bin 'ffprobe.exe'
if ((Test-Path -LiteralPath $ff) -and (Test-Path -LiteralPath $fp)) {
    Ok '工具目录里已有 ffmpeg，跳过下载'
} elseif (Get-Command ffmpeg -ErrorAction SilentlyContinue) {
    Ok '系统里已有 ffmpeg，直接用它'
} else {
    if (-not (Test-Path -LiteralPath $bin)) { New-Item -ItemType Directory -Path $bin | Out-Null }
    Say '    正在下载 ffmpeg（约 28MB，国内镜像）'
    $g1 = Join-Path $env:TEMP 'vt-ffmpeg.gz'
    if (-not (Download "$FfmpegBase/ffmpeg-win32-x64.gz" $g1)) { Die 'ffmpeg 下载失败，请检查网络后重试。' }
    Expand-Gz $g1 $ff
    Remove-Item -LiteralPath $g1 -Force -ErrorAction SilentlyContinue
    Say '    正在下载 ffprobe（约 28MB）'
    $g2 = Join-Path $env:TEMP 'vt-ffprobe.gz'
    if (-not (Download "$FfmpegBase/ffprobe-win32-x64.gz" $g2)) { Die 'ffprobe 下载失败，请检查网络后重试。' }
    Expand-Gz $g2 $fp
    Remove-Item -LiteralPath $g2 -Force -ErrorAction SilentlyContinue
    $v = & $ff -version 2>&1 | Select-Object -First 1
    if ($LASTEXITCODE -ne 0) { Die 'ffmpeg 下载后无法运行，请重新运行本脚本。' }
    Ok "已放到工具目录：$v"
}

# ---------- 3. 依赖库 ----------
Step '第 3 步 / 共 4 步：安装依赖库（国内镜像，一个不行换下一个）'
# 先试导入，齐全就不折腾网络；PIL 由 Pillow 提供，保存图片要用
$need = & $py -c "import fastapi,uvicorn,yt_dlp,playwright,PIL" 2>$null
if ($LASTEXITCODE -eq 0) {
    Ok '依赖库已齐全，跳过'
} else {
    Say '    正在安装，首次约 1-3 分钟'
    $req = Join-Path $Root 'requirements.txt'
    # 单一镜像经常因为网络或证书问题装不上，这里按顺序换源重试。
    # 后面几个源带 --trusted-host，用来绕开公司网络替换证书导致的 SSL 报错。
    $sources = @(
        @{ Name = '清华';   Url = 'https://pypi.tuna.tsinghua.edu.cn/simple';      Host = '' },
        @{ Name = '阿里云'; Url = 'https://mirrors.aliyun.com/pypi/simple/';       Host = 'mirrors.aliyun.com' },
        @{ Name = '腾讯云'; Url = 'https://mirrors.cloud.tencent.com/pypi/simple'; Host = 'mirrors.cloud.tencent.com' },
        @{ Name = '官方';   Url = 'https://pypi.org/simple';                       Host = 'pypi.org' }
    )
    $done = $false
    foreach ($s in $sources) {
        Say ("    试 {0} 源：{1}" -f $s.Name, $s.Url)
        $extra = @()
        # 换源时清缓存并信任主机名，避开上次失败的缓存和被替换的证书
        if ($s.Host) { $extra = @('--trusted-host', $s.Host, '--no-cache-dir') }
        & $py -m pip install --disable-pip-version-check --timeout 30 --retries 2 -r $req -i $s.Url @extra
        if ($LASTEXITCODE -eq 0) { $done = $true; Ok ("依赖库安装完成（{0} 源）" -f $s.Name); break }
        Warn ("{0} 源没成功，换下一个" -f $s.Name)
    }
    if (-not $done) {
        Die '四个源都没装上。把本窗口最后 20 行截图反馈；也可以双击「Windows-4-手动装依赖.bat」，它不用 PowerShell，会把真实报错打出来。'
    }
    & $py -c "import fastapi,uvicorn,yt_dlp,playwright,PIL" 2>$null
    if ($LASTEXITCODE -ne 0) { Die '依赖库装完仍不可用，请把本窗口的内容截图反馈。' }
}

# ---------- 4. 浏览器组件 ----------
Step '第 4 步 / 共 4 步：检查浏览器（扫码登录和主页解析要用）'
# Edge 有的机器是按用户装的，或装在别的盘，只看 Program Files 会漏判
$edge = @(
    "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe",
    "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe",
    "$env:LOCALAPPDATA\Microsoft\Edge\Application\msedge.exe"
) | Where-Object { $_ -and (Test-Path -LiteralPath $_) } | Select-Object -First 1
if (-not $edge) {
    foreach ($hive in @('HKLM:', 'HKCU:')) {
        $key = "$hive\SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe"
        try {
            $v = (Get-ItemProperty -Path $key -ErrorAction SilentlyContinue).'(default)'
            if ($v -and (Test-Path -LiteralPath $v)) { $edge = $v; break }
        } catch {}
    }
}
if ($edge) {
    Ok "本机已有 Edge，直接用，不额外下载（$edge）"
} else {
    Warn '本机没有 Edge，改为下载浏览器组件（实测约 460MB，请耐心等，国内镜像优先）'
    # 官方源在国内有时很慢。镜像可用就先用镜像，失败再自动退回官方源。
    # 先存原值，结束时还原，不改用户自己的环境变量
    $host0 = $env:PLAYWRIGHT_DOWNLOAD_HOST
    $mirror = 'https://registry.npmmirror.com/-/binary/playwright'
    try {
        # 先探镜像目录能否打开，能打开才把下载地址切过去
        $r = Invoke-WebRequest -Uri "$mirror/builds/" -UseBasicParsing -TimeoutSec 25
        if ($r.StatusCode -eq 200) { $env:PLAYWRIGHT_DOWNLOAD_HOST = $mirror; Say '    走国内镜像下载' }
    } catch { Say '    国内镜像连不上，走官方源，可能会慢一些' }
    & $py -m playwright install chromium
    $code = $LASTEXITCODE
    if ($code -ne 0 -and $env:PLAYWRIGHT_DOWNLOAD_HOST) {
        Warn '镜像下载没成功，改用官方源再试一次'
        $env:PLAYWRIGHT_DOWNLOAD_HOST = $host0
        & $py -m playwright install chromium
        $code = $LASTEXITCODE
    }
    $env:PLAYWRIGHT_DOWNLOAD_HOST = $host0
    if ($code -ne 0) {
        Die '浏览器组件下载失败。最省事的办法是装一个 Edge 浏览器（Windows 一般自带），装完重跑本脚本；也可以检查网络后再试。'
    }
    Ok '浏览器组件已就绪'
}

Say ''
Say '==============================================='
Say '   环境准备完成'
Say '==============================================='
Say '下一步：双击「Windows-2-启动工具.bat」'
Say '浏览器会自动打开工具页面；以后每次用只需双击启动那个文件。'
Say ''
Read-Host '按回车键关闭'