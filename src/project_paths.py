import json
import sys
from configparser import ConfigParser, ExtendedInterpolation
from pathlib import Path


class ProjectPaths:
    """资源来自源码目录或打包目录，本地路径始终以项目或 exe 所在目录为基准。"""

    def __init__(self, root: Path, assets: Path):
        self.root = root
        self.assets = assets
        config = ConfigParser(interpolation=ExtendedInterpolation())
        with (assets / ".path").open(encoding="utf-8-sig") as file:
            config.read_file(file)
        self.paths = config["paths"]
        self.settings = root / self.paths["storage_settings"]
        self.default = (root / self.paths["data"]).resolve()
        self.configured = ""
        self.notice = ""
        if self.settings.exists():
            try:
                with self.settings.open(encoding="utf-8-sig") as file:
                    value = json.load(file)["dataDirectory"]
                self.directory(value)
                self.configured = value.strip()
            except (ValueError, KeyError, TypeError, RecursionError):
                self.notice = "LifeBroad.local.json 格式无效，已使用默认数据目录。可在设置中重新指定。"
        # 仅在启动时定下本次会话的存储根，避免运行中路径和已获取的存档锁分离。
        self.current = self.directory(self.configured)
        self.paths["data"] = str(self.current).replace("$", "$$")

    def directory(self, value: str) -> Path:
        if not isinstance(value, str):
            raise ValueError("存储目录必须是字符串")
        value = value.strip()
        if not value:
            return self.default
        path = Path(value)
        if path.anchor and not path.is_absolute():
            raise ValueError("请填写完整的绝对路径或相对路径")
        return (self.root / path).resolve()

    def get(self, name: str) -> Path:
        if name == "storage_settings":
            return self.settings
        return self.assets / self.paths[name]


if getattr(sys, "frozen", False):
    paths = ProjectPaths(Path(sys.executable).resolve().parent, Path(sys._MEIPASS))
else:
    root = Path(__file__).resolve().parent.parent
    paths = ProjectPaths(root, root)


def getPath(name: str) -> Path:
    """按 .path 中的名称取得资源或本地数据的绝对路径。"""
    return paths.get(name)
