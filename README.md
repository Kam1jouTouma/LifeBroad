# LifeBroad

**在自己的电脑上回看一天。** LifeBroad 是一个 Windows 桌面工具，把前台窗口、进程、键鼠频率、音频电平和屏幕变化放在同一条时间轴上。打开“回放”，就能查看某一天的摘要，拖动进度条回到当时的活动。

[下载发布版](https://github.com/Kam1jouTouma/LifeBroad/releases) · [使用指南](docs/GUIDE.md) · [版本说明](docs/RELEASE.md)

![每日回放窗口，展示按日期选择、摘要、进度条和活动波形。图中使用模拟数据。](docs/replay.png)

## 开始使用

1. 从 Releases 下载 `LifeBroad-v1.0.1-windows-x64.zip`，完整解压到有写入权限的目录。
2. 双击 `LifeBroad.exe`。保留旁边的 `_internal` 文件夹。便携版已包含 Python 和两份监测 DLL。
3. 在“列表”和“波形”间切换，或打开置顶小窗。点击“回放”选择日期，查看前台时长排名、按键与点击次数，支持 1 至 300 倍速播放。

运行环境为 Windows 10/11 x64 和 [Microsoft Edge WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/)。程序每五分钟存档，正常关闭主窗口时会再保存一次。

## 数据保存在哪里

| 内容 | 默认位置 |
| --- | --- |
| 每日记录和统计 | `data/days/YYYY-MM-DD.zip`，解压后是 CSV |
| 黑名单、显示、启动和屏幕设置 | `data/` 下的 JSON 文件 |
| 本机存储路径选择 | 程序或项目根目录下的 `LifeBroad.local.json` |

便携版默认使用 `LifeBroad.exe` 旁的 `data`，源码版默认使用项目下的 `data`。在 **设置 → 本地存储** 中可选择专用文件夹或输入相对路径。保存后重启生效，旧数据保留在原目录。迁移、恢复默认和旧版 CSV 升级见[本地数据与项目路径](docs/GUIDE.md#本地数据与项目路径)。

## 隐私和默认行为

- 启动后记录新出现的进程和窗口、前台窗口时段、全局键鼠次数及默认音频设备电平。已有进程和窗口作为启动基准。
- 窗口标题可能包含文件名和网页标题。可按进程名或完整窗口标题设置黑名单。隐藏显示栏仅改变界面，键鼠和音频统计仍会继续。
- 键鼠不记录键值或输入内容。音频不保存录音，系统可能显示麦克风使用提示。屏幕活跃度默认关闭，开启后仅保留分块变化统计。
- 开机启动和管理员启动默认关闭。登录启动使用当前 Windows 用户的启动项。
- 分享时请使用干净的发布包，不要上传自己的数据目录、配置或日期包。

## 从源码运行

发布构建使用 Windows x64、Python 3.14 和 MinGW-w64 GCC。确保 `gcc` 在 PATH 中。在项目根目录用 PowerShell 执行以下命令。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
New-Item -ItemType Directory -Force -Path bin | Out-Null
gcc -std=c11 -O2 -shared -o bin/ProcessTree.dll src/c/ProcessTree.c
gcc -std=c11 -O2 -shared -o bin/AudioMeter.dll src/c/AudioMeter.c -lole32
.\LifeBroad.cmd
```

[LifeBroad.cmd](LifeBroad.cmd) 优先使用项目的虚拟环境。控制台入口为 `.\.venv\Scripts\python.exe src/python/main.py`，按 Ctrl+C 存档并退出。两个入口使用相同的数据目录，同一目录只允许一个实例记录。

## 测试与发布

另需 Node.js 24 运行界面数据测试。以下发布命令会在 `build/` 中创建干净的源码副本，编译 DLL，运行 Python 和 Node.js 测试，再用 PyInstaller 生成 Windows 便携版。

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv\Scripts\python.exe scripts/build_release.py
```

结果位于 `dist/v1.0.1/`，包括便携版、源码压缩包、`SHA256SUMS.txt` 和发布说明。可用 `Get-FileHash .\dist\v1.0.1\*.zip -Algorithm SHA256` 核对。项目的 [GitHub Actions 工作流](.github/workflows/build.yml) 支持手动构建、拉取请求检查和版本标签构建，仅上传构建产物。

## 开源许可

LifeBroad 采用 [MIT 许可证](LICENSE)。第三方组件沿用各自的许可证，详见 [THIRD_PARTY_NOTICES.txt](docs/THIRD_PARTY_NOTICES.txt) 和便携包中的 `licenses/`。
