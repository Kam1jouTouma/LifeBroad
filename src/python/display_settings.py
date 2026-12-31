import json

from project_paths import getPath
from settings_file import writeSettings


_PANELS = ("processes", "windows", "foreground", "activity", "audio", "screen")


def _normalize(panels) -> list[str]:
    if (not isinstance(panels, list) or not panels
            or any(not isinstance(panel, str) or panel not in _PANELS for panel in panels)
            or len(set(panels)) != len(panels)):
        raise ValueError("visiblePanels must be a nonempty list of unique panel ids")
    return [panel for panel in _PANELS if panel in panels]


def _readPanels(path) -> list[str]:
    try:
        with path.open(encoding="utf-8") as file:
            data = json.load(file)
        if not isinstance(data, dict):
            return list(_PANELS)
        panels = _normalize(data["visiblePanels"])
        # 旧版没有屏幕栏。首次加载时保留自选项，后续保存才写入新版格式。
        if "version" not in data and "screen" not in panels:
            panels.append("screen")
        return panels
    except (OSError, UnicodeError, ValueError, KeyError):
        return list(_PANELS)


def getVisiblePanels() -> list[str]:
    return _readPanels(getPath("display_settings"))


def getReplayPanels() -> list[str]:
    path = getPath("replay_settings")
    return _readPanels(path) if path.exists() else getVisiblePanels()


def _savePanels(path, panels):
    panels = _normalize(panels)
    writeSettings(path, {"version": 2, "visiblePanels": panels})
    return panels


def saveVisiblePanels(panels) -> list[str]:
    return _savePanels(getPath("display_settings"), panels)


def saveReplayPanels(panels) -> list[str]:
    return _savePanels(getPath("replay_settings"), panels)
