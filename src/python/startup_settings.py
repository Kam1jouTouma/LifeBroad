"""管理员启动偏好保存在项目中，开机启动状态以当前用户的 Windows 启动项为准。"""

import json
import subprocess
import sys
import winreg
from pathlib import Path

from project_paths import getPath
from settings_file import writeSettings


RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "LifeBroad"


def adminEnabled() -> bool:
    try:
        with getPath("startup_settings").open(encoding="utf-8") as file:
            data = json.load(file)
        return isinstance(data, dict) and data.get("runAsAdmin") is True
    except (OSError, ValueError):
        return False


def saveAdminEnabled(enabled: bool) -> bool:
    if not isinstance(enabled, bool):
        raise ValueError("管理员模式需要布尔值")
    writeSettings(getPath("startup_settings"), {"runAsAdmin": enabled})
    return enabled


def startupCommand() -> str:
    executable = Path(sys.executable)
    if getattr(sys, "frozen", False):
        return subprocess.list2cmdline([str(executable)])
    windowed = executable.with_name("pythonw.exe")
    return subprocess.list2cmdline([str(windowed if windowed.is_file() else executable), str(getPath("ui_start"))])


def isStartupEnabled() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_QUERY_VALUE) as key:
            value, kind = winreg.QueryValueEx(key, RUN_NAME)
        return kind == winreg.REG_SZ and value == startupCommand()
    except FileNotFoundError:
        return False


def saveStartupEnabled(enabled: bool) -> bool:
    if not isinstance(enabled, bool):
        raise ValueError("开机启动需要布尔值")
    command = startupCommand()
    if enabled and len(command) > 260:
        raise OSError("启动命令超过 Windows 的长度限制")
    access = winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, access) as key:
        try:
            value, kind = winreg.QueryValueEx(key, RUN_NAME)
        except FileNotFoundError:
            if enabled:
                winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ, command)
        else:
            # 不接管其他路径或其他程序使用的同名启动项。
            if kind != winreg.REG_SZ or value != command:
                raise FileExistsError("已存在其他 LifeBroad 启动项")
            if not enabled:
                winreg.DeleteValue(key, RUN_NAME)
    return enabled
