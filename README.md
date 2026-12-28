# LifeBroad

在 Windows 上列出当前运行的进程名。C 代码通过 Windows API 获取进程列表，Python 通过 `ctypes` 调用 DLL，按名称去重并排序。

## 编译和运行

需要 Python 3.9 或更高版本和 MinGW-w64 GCC。请确保 Python 和 GCC 的目标架构一致。Python 端只使用标准库。

在项目根目录打开 PowerShell，执行以下命令。

```powershell
New-Item -ItemType Directory -Force -Path bin | Out-Null
gcc -shared -o bin/GetProcessName.dll src/c/GetProcessName.c
python src/python/main.py
```

修改 C 源码后，请重新编译 DLL。
