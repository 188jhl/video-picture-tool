# 环境自检：把这台机器的真实情况写成一份报告，方便远程定位问题
# 由「Windows-3-自检.bat」调用。只读检查 + 试启动一次，不改任何设置。

# 自检要把每一项都查完，单项出错不中断，所以用 Continue
$ErrorActionPreference = 'Continue'
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch {}

$Root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $Root
$Lines = New-Object System.Collections.ArrayList
$Problems = New-Object System.Collections.ArrayList

# 每行同时进报告数组和屏幕，最后一次性写成文件
function Put($t) { [void]$Lines.Add($t); Write-Host $t }
function Bad($t) { [void]$Problems.Add($t); Put ("  ！{0}" -f $t) }
function Head($t) { Put ''; Put "== $t ==" }
# 把可能抛错的检查包起来，出错也记进报告继续往下走
function Try-Do($label, $block) {
    try { & $block } catch { Put ("  {0}：出错 {1}" -f $label, $_.Exception.Message) }
}

Put '==============================================='
Put '   视频解析工具箱 · 环境自检报告'
Put '==============================================='
Put ("时间：{0}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'))
Put ("工具目录：{0}" -f $Root)
Try-Do '系统' { Put ("系统：{0}" -f (Get-CimInstance Win32_OperatingSystem).Caption) }
Put ("PowerShell：{0}" -f $PSVersionTable.PSVersion)
Put ("当前用户：{0}" -f $env:USERNAME)
# 常见坑：没解压就在压缩包里双击、或只在临时目录里跑，关掉窗口文件就没了
if ($Root -match '\\Temp\\|\\Rar\$|\\7z|\.zip\\|\\INetCache\\') {
    Bad '工具目录在临时/压缩包路径下。请先把压缩包完整解压到一个普通文件夹（比如 D:\工具\），再双击里面的脚本'
}
if (-not (Test-Path -LiteralPath (Join-Path $Root 'app.py'))) {
    Bad '这个文件夹里没有 app.py，文件没解压全。请重新完整解压压缩包'
}

Head '1. 用哪个 Python'
$note = Join-Path $Root '.env-python.txt'
$py = $null
if (Test-Path -LiteralPath $note) {
    $py = (Get-Content -LiteralPath $note -TotalCount 1).Trim()
    Put ("  .env-python.txt：{0}" -f $py)
    if ($py -and -not (Test-Path -LiteralPath $py)) {
        Bad '记录里的 Python 已经不在了（换过盘或删过），启动会退回 PATH 上的 python'
        $py = $null
    }
} else {
    Put '  没有 .env-python.txt（安装脚本没跑完，或点过「恢复默认状态」）'
}
if (-not $py) {
    $c = Get-Command python -ErrorAction SilentlyContinue
    if ($c) { $py = $c.Source; Put ("  退回 PATH：{0}" -f $py) }
}
if (-not $py) {
    Bad '这台机器找不到 Python，请先双击「Windows-1-安装环境.bat」'
} else {
    Try-Do 'Python 版本' { Put ("  版本：{0}" -f (& $py -V 2>&1)) }
    Try-Do 'tkinter' {
        & $py -c "import tkinter" 2>$null
        if ($LASTEXITCODE -eq 0) { Put '  tkinter：正常（选文件夹要用）' } else { Bad 'tkinter 缺失，选下载目录会失败' }
    }
    Head '2. 依赖库'
    foreach ($m in @('fastapi', 'uvicorn', 'yt_dlp', 'playwright', 'PIL')) {
        # 一次拿到能否导入和版本号，失败就说明这个库没装好
        $v = & $py -c "import $m,importlib.metadata as md;print(md.version('$m'))" 2>$null
        if ($LASTEXITCODE -eq 0 -and $v) { Put ("  {0}：{1}" -f $m, $v.Trim()) }
        else { Bad ("{0} 没装好，请重跑「Windows-1-安装环境.bat」" -f $m) }
    }
}

Head '3. ffmpeg（B站高画质合并要用）'
$binff = Join-Path $Root 'bin\ffmpeg.exe'
if (Test-Path -LiteralPath $binff) {
    Put ("  工具自带：{0}" -f $binff)
    Try-Do '版本' { Put ("  版本：{0}" -f ((& $binff -version 2>&1) | Select-Object -First 1)) }
} else {
    Put '  工具目录 bin 里没有 ffmpeg'
}
$sysff = Get-Command ffmpeg -ErrorAction SilentlyContinue
if ($sysff) { Put ("  系统里的：{0}" -f $sysff.Source) } else { Put '  系统 PATH 里也没有 ffmpeg' }
if (-not (Test-Path -LiteralPath $binff) -and -not $sysff) { Bad '两处都没有 ffmpeg，B站高画质合并会失败，请重跑安装脚本' }

Head '4. 浏览器（扫码登录和主页解析要用）'
$edge = @(
    "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe",
    "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe",
    "$env:LOCALAPPDATA\Microsoft\Edge\Application\msedge.exe"
) | Where-Object { $_ -and (Test-Path -LiteralPath $_) }
if ($edge) { $edge | ForEach-Object { Put ("  Edge：{0}" -f $_) } } else { Put '  常规位置没找到 Edge，再查注册表登记的位置' }
if (-not $edge) {
    foreach ($hive in @('HKLM:', 'HKCU:')) {
        $key = "$hive\SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe"
        try {
            $v = (Get-ItemProperty -Path $key -ErrorAction SilentlyContinue).'(default)'
            if ($v -and (Test-Path -LiteralPath $v)) { $edge = @($v); Put ("  Edge（注册表）：{0}" -f $v); break }
        } catch {}
    }
}
if (-not $edge) { Put '  确认这台机器没有 Edge' }
$cache = Join-Path $env:LOCALAPPDATA 'ms-playwright'
$hasChromium = $false
if (Test-Path -LiteralPath $cache) {
    $items = @(Get-ChildItem -LiteralPath $cache -Directory | Select-Object -ExpandProperty Name)
    if ($items.Count) { Put ("  浏览器组件缓存：{0}" -f ($items -join ', ')) }
    else { Put '  浏览器组件缓存目录是空的（还没下载过 Chromium）' }
    # 只认 chromium 开头的目录，其它内核不算数
    $hasChromium = @($items | Where-Object { $_ -like 'chromium*' }).Count -gt 0
} else {
    Put '  没有浏览器组件缓存（ms-playwright）'
}
if (-not $edge -and -not $hasChromium) {
    Bad 'Edge 和 Chromium 都没有，扫码登录与主页解析会用不了，请重跑「Windows-1-安装环境.bat」第 4 步'
}

Head '5. 端口与目录'
# 端口被占用不算问题：工具会自己顺延，这里只是说明现象
foreach ($p in @(8765, 8766)) {
    $c = Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue
    if ($c) { Put ("  端口 {0}：已被占用（进程 {1}），工具会自动顺延到下一个端口" -f $p, $c.OwningProcess) }
    else { Put ("  端口 {0}：空闲" -f $p) }
}
Try-Do '目录可写' {
    # 写一个临时文件再删掉，确认目录真可写：只读目录会让日志和凭证都存不下
    $t = Join-Path $Root '_write_test.tmp'
    Set-Content -LiteralPath $t -Value 'ok' -Encoding ASCII
    Remove-Item -LiteralPath $t -Force
    Put '  工具目录可写：是'
}
Try-Do '磁盘' {
    $d = Get-PSDrive -Name ($Root.Substring(0, 1))
    Put ("  所在盘剩余：{0:N1} GB" -f ($d.Free / 1GB))
}

Head '6. 试启动一次'
if ($py) {
    $out = Join-Path $env:TEMP 'vt-diag-out.txt'
    $err = Join-Path $env:TEMP 'vt-diag-err.txt'
    Remove-Item $out, $err -Force -ErrorAction SilentlyContinue
    # 隐藏窗口起一次服务，标准输出和错误分别重定向，便于原样贴进报告
    $proc = Start-Process -FilePath $py -ArgumentList 'app.py' -WorkingDirectory $Root `
        -RedirectStandardOutput $out -RedirectStandardError $err -WindowStyle Hidden -PassThru
    # 给 14 秒启动时间：首次导入依赖库比较慢
    Start-Sleep -Seconds 14
    $alive = -not $proc.HasExited
    Put ("  进程还活着：{0}" -f $alive)
    $ok = $false
    # 端口可能顺延，三个都试一遍
    foreach ($p in @(8765, 8766, 8767)) {
        try {
            $r = Invoke-WebRequest -Uri "http://127.0.0.1:$p/" -UseBasicParsing -TimeoutSec 8
            if ($r.StatusCode -eq 200) { Put ("  页面可访问：http://127.0.0.1:{0}" -f $p); $ok = $true; break }
        } catch {}
    }
    if (-not $ok) { Bad '试启动后页面打不开，原因见上面的输出与日志' }
    # 必须按 UTF-8 读子进程输出，否则报告里的中文会变成乱码
    if (Test-Path -LiteralPath $out) { Get-Content -LiteralPath $out -Tail 20 -Encoding UTF8 | ForEach-Object { Put ("  [输出] " + $_) } }
    if (Test-Path -LiteralPath $err) { Get-Content -LiteralPath $err -Tail 25 -Encoding UTF8 | ForEach-Object { Put ("  [日志] " + $_) } }
    # 自检不留后台进程，查完就关掉
    if ($alive) { Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue; Put '  已关闭这次试启动' }
}

Head '7. 最近的运行日志（末 25 行）'
$log = Join-Path $Root 'logs\app.log'
if (Test-Path -LiteralPath $log) {
    Get-Content -LiteralPath $log -Tail 25 -Encoding UTF8 | ForEach-Object { Put ('  ' + $_) }
} else {
    Put '  还没有日志文件'
}

Head '8. 结论'
if ($Problems.Count -eq 0) {
    Put '  环境检查没发现问题。如果还是用不了，把这份报告连同「点了哪个文件、屏幕上出现什么」一起发回。'
} else {
    Put ("  发现 {0} 处问题：" -f $Problems.Count)
    $i = 0
    foreach ($p in $Problems) { $i++; Put ("  {0}) {1}" -f $i, $p) }
}

$report = Join-Path $Root '自检报告.txt'
# 带 BOM 的 UTF-8：用记事本打开也不乱码
[IO.File]::WriteAllLines($report, $Lines, (New-Object Text.UTF8Encoding $true))
Write-Host ''
Write-Host ("报告已存到：{0}" -f $report)
Write-Host '把这个 txt 发回给维护者即可定位问题。'
Write-Host ''
Read-Host '按回车键关闭'