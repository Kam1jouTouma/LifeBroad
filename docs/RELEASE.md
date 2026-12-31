# LifeBroad v1.0.0

Windows x64 本地活动记录与每日回放工具。项目采用 [MIT 许可证](https://github.com/Kam1jouTouma/LifeBroad/blob/v1.0.0/LICENSE) 开源。

## 下载与启动

- 普通用户下载 `LifeBroad-v1.0.0-windows-x64.zip`，完整解压到有写入权限的文件夹，双击 `LifeBroad.exe`。请保留旁边的 `_internal` 目录。
- 需要 Windows 10/11 x64 和 [Microsoft Edge WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/)。便携版已包含 Python、界面和两份本地监测 DLL。
- 开发者下载 `LifeBroad-v1.0.0-source.zip`。下载后可用 PowerShell 的 `Get-FileHash` 对照 `SHA256SUMS.txt` 校验压缩包。

## 功能

- 列表、实时波形和置顶小窗，可分别显示进程、窗口、前台、键鼠频率、音频电平和屏幕分块活跃度。
- 按日归档，独立回放窗口提供进度条、倍速、每日摘要和单独的视图开关。
- 本地黑名单，支持按进程名或完整窗口标题排除。屏幕采样、开机启动和管理员启动默认关闭。

## 数据和升级

记录与设置默认放在程序旁的 `data` 文件夹。在“设置 → 本地存储”可选择专用目录，保存后重启生效。旧目录不会自动迁移。升级时先退出程序、备份数据，保留原有 `data` 和 `LifeBroad.local.json`，将新版解压到同一目录。若更换程序目录，请先关闭开机启动，再在新位置按需开启。

记录中含进程名和窗口标题，可能涉及隐私。键鼠仅存次数，音频仅存电平，屏幕仅存变化统计。系统可能显示麦克风使用提示。分享故障信息时请勿附上个人数据目录、日期包或本地配置。
