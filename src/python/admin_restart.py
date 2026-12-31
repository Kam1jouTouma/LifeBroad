"""通过 Windows 的授权提示重启界面，两个实例在存档完成后交接。"""

import os
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4

import clr  # 加载 Windows 版 pywebview 使用的 .NET 运行时
from System.ComponentModel import Win32Exception
from System.Diagnostics import Process, ProcessStartInfo
from System.Security.Principal import WindowsBuiltInRole, WindowsIdentity, WindowsPrincipal
from System.Threading import EventResetMode, EventWaitHandle


def isAdmin() -> bool:
    with WindowsIdentity.GetCurrent() as identity:
        return WindowsPrincipal(identity).IsInRole(WindowsBuiltInRole.Administrator)


def launch(entry: Path, token: str):
    # 仅运行当前解释器和固定的界面入口，不接受来自网页的命令或路径。
    info = ProcessStartInfo()
    info.FileName = sys.executable
    if getattr(sys, "frozen", False):
        arguments = ["--admin-restart", str(os.getpid()), token]
        working_directory = Path(sys.executable).parent
    else:
        arguments = [str(entry), "--admin-restart", str(os.getpid()), token]
        working_directory = entry.parent
    info.Arguments = subprocess.list2cmdline(arguments)
    info.WorkingDirectory = str(working_directory)
    info.UseShellExecute = True
    info.Verb = "runas"
    return Process.Start(info)


def requestRestart(entry: Path):
    token = uuid4().hex
    name = "Local\\LifeBroad." + token
    saved = EventWaitHandle(False, EventResetMode.ManualReset, name + ".saved")
    try:
        with EventWaitHandle(False, EventResetMode.ManualReset, name + ".ready") as ready:
            with launch(entry, token) as child:
                deadline = time.monotonic() + 30
                while not ready.WaitOne(100):
                    if child.HasExited or time.monotonic() >= deadline:
                        raise RuntimeError("管理员实例未能就绪")
        return saved
    except Win32Exception as error:
        saved.Close()
        if error.NativeErrorCode == 1223:  # ERROR_CANCELLED
            return None
        raise
    except Exception:
        saved.Close()
        raise


def waitForSave(parentPid: int, token: str) -> bool:
    # 先完成导入和权限检查，不能在旧实例放开存档锁前创建 RunLog。
    if not isAdmin():
        return False
    name = "Local\\LifeBroad." + token
    with Process.GetProcessById(parentPid) as parent, \
            EventWaitHandle.OpenExisting(name + ".saved") as saved, \
            EventWaitHandle.OpenExisting(name + ".ready") as ready:
        ready.Set()
        while not saved.WaitOne(500):
            if parent.HasExited:
                return saved.WaitOne(0)
        return True
