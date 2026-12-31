"""屏幕采样独立配置。无有效配置时保持关闭。"""

import json
from pathlib import Path

from settings_file import writeSettings


DEFAULTS = {
    "enabled": False,
    "blocks": 64,
    "mode": "center",
    "strength": 2.2,
    "interval": 2,
    "color": "gray",
    "baseline": 60,
}


def normalizeSettings(data) -> dict:
    if not isinstance(data, dict) or set(data) != set(DEFAULTS):
        raise ValueError("屏幕设置字段不完整或未知")
    if type(data["enabled"]) is not bool:
        raise ValueError("屏幕记录开关需要布尔值")
    for key, low, high in (("blocks", 4, 256), ("interval", 1, 3600), ("baseline", 1, 86400)):
        if type(data[key]) is not int or not low <= data[key] <= high:
            raise ValueError(f"{key} 必须为 {low} 到 {high} 之间的整数")
    if data["mode"] not in ("uniform", "center", "cursor"):
        raise ValueError("未知的分块方式")
    if data["color"] not in ("gray", "rgb"):
        raise ValueError("未知的颜色模式")
    strength = data["strength"]
    if type(strength) not in (int, float) or not 1.1 <= strength <= 3:
        raise ValueError("聚集指数应在 1.1 到 3 之间")
    return dict(data, strength=float(strength))


def loadSettings(path: Path) -> dict:
    try:
        with path.open(encoding="utf-8") as file:
            return normalizeSettings(json.load(file))
    except (OSError, ValueError, RecursionError):
        return dict(DEFAULTS)


def saveSettings(path: Path, data) -> dict:
    normalized = normalizeSettings(data)
    writeSettings(path, normalized)
    return normalized
