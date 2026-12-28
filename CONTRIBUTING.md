# 参与贡献

## 本地开发

1. 首次使用先运行安装脚本：Windows 双击 `Windows-1-安装环境.bat`，macOS 双击 `Mac-1-安装环境.command`。
2. 用 VS Code 打开项目文件夹，按右下角提示安装 `.vscode/extensions.json` 中推荐的扩展（主要是 Python 扩展和 EditorConfig）。
3. 按 `F5` 以调试模式启动工具，或在「终端 → 运行任务」里选择「启动工具」。
4. 启动后访问 `http://127.0.0.1:8765`。

## 提交前自查

- [ ] 推送或提 PR 前确认语法检查通过（`.github/workflows/check.yml` 会在 push / PR 时自动检查 Python、JS 语法和脚本编码）
- [ ] 没有把 `cookies*`、`config.json`、`history.db`、`logs/`、`.env-python.txt` 等本机文件提交上去（`.gitignore` 已忽略）
- [ ] 改动了 `.bat` / `.command` / `.ps1` 时，确认换行与编码没有被改坏（`.gitattributes` 和 `.editorconfig` 会按规则处理）
- [ ] 改动了某个平台的解析或界面功能时，在说明里写清楚用的什么系统和测试了哪些场景

## 提交信息

用一句中文说清楚改了什么，例如：

- `修复小红书主页解析漏视频`
- `README 补充 Mac 安装说明`