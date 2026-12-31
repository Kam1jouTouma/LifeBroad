import json
from dataclasses import replace
from pathlib import Path
from tempfile import NamedTemporaryFile


DEFAULTS = {
    "processes": [
        "svchost.exe", "conhost.exe", "RuntimeBroker.exe", "backgroundTaskHost.exe",
        "taskhostw.exe", "SearchProtocolHost.exe", "SearchFilterHost.exe",
        "SearchIndexer.exe", "msedgewebview2.exe", "FileCoAuth.exe", "where.exe",
        "360zipUpdate.exe", "NVIDIA Overlay.exe"
    ],
    "windows": ["NVIDIA GeForce Overlay DT", "Program Manager", "LifeBroad"]
}


def normalize(names: list) -> dict:
    if not isinstance(names, list) or any(not isinstance(name, str) for name in names):
        raise ValueError("黑名单必须是名称列表")
    result = {}
    for name in names:
        name = name.strip()
        if name:
            result.setdefault(name.lower(), name)
    return result


class Blacklist:
    def __init__(self, processes: list, windows: list):
        self.processes = normalize(processes)
        self.windows = normalize(windows)

    def entries(self) -> dict:
        return {"processes": list(self.processes.values()), "windows": list(self.windows.values())}

    @classmethod
    def load(cls, path: Path):
        if not path.exists():
            rules = cls(**DEFAULTS)
            rules.save(path)
            return rules
        with path.open(encoding="utf-8-sig") as file:
            data = json.load(file)
        return cls(data["processes"], data["windows"])

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        file = NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False)
        temp = Path(file.name)
        try:
            with file:
                json.dump(self.entries(), file, ensure_ascii=False, indent=4)
                file.write("\n")
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)

    def blocks(self, name: str, title: str = "") -> bool:
        return name.strip().lower() in self.processes or title.strip().lower() in self.windows

    def filterTree(self, root):
        # 只跳过命中的节点，把未命中的子进程接到最近的可见祖先。
        result = replace(root, children=[])
        stack = [(root, result)]
        while stack:
            node, parent = stack.pop()
            for child in node.children:
                target = parent
                if not self.blocks(child.name):
                    target = replace(child, children=[])
                    parent.children.append(target)
                stack.append((child, target))
        return result

    def filterWindows(self, windows: dict, names: dict) -> dict:
        # 窗口可能比所属进程早一轮被采到，等进程名已知且允许显示后再记录。
        return {(pid, hwnd): title for (pid, hwnd), title in windows.items()
                if pid in names and not self.blocks(names[pid], title)}
