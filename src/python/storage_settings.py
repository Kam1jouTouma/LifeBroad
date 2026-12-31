"""下次启动使用的本地数据目录。设置文件与数据目录分开，避免循环查找。"""

from tempfile import NamedTemporaryFile

from project_paths import paths
from settings_file import writeSettings


def getStorageSettings() -> dict:
    return {"current": str(paths.current), "configured": paths.configured,
            "target": str(paths.directory(paths.configured)), "defaultPath": str(paths.default)}


def saveStorageDirectory(directory: str) -> dict:
    target = paths.directory(directory)
    target.mkdir(parents=True, exist_ok=True)
    # 在保存设置前验证目标可写。旧记录仍由当前会话在原目录结算。
    with NamedTemporaryFile(dir=target):
        pass
    value = directory.strip()
    writeSettings(paths.settings, {"dataDirectory": value})
    paths.configured = value
    return getStorageSettings()
