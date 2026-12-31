"""预览和采样共用的主屏分块。矩形不包含右边和下边。"""

from math import sqrt

import screen_capture
from screen_settings import normalizeSettings


def _edges(length, fractions, center, strength):
    if center is None:
        return [round(length * t) for t in fractions]

    # 左右两侧分别做幂变换，端点和焦点不动。混入少量均匀间距，
    # 让高指数下最小的块也尽可能容纳 8 个不同的采样点。
    step = min(b - a for a, b in zip(fractions, fractions[1:]))
    uniform = min(1.0, 8 / (length * step))
    edges = []
    for t in fractions:
        side = center if t < center else 1 - center
        distance = t - center
        curved = center + distance * (abs(distance) / side) ** (strength - 1) if side else center
        edges.append(round(length * (uniform * t + (1 - uniform) * curved)))
    return edges


def screenGrid(settings: dict, size: tuple, cursor=None) -> dict:
    width, height = size
    count = settings["blocks"]
    rows = round(sqrt(count))
    if width < (count + rows - 1) // rows or height < rows:
        raise ValueError("屏幕尺寸不足以容纳分块")
    focus = None
    cx = cy = None
    if settings["mode"] == "center":
        cx = cy = 0.5
    elif settings["mode"] == "cursor":
        x, y = cursor
        cx = min(1, max(0, x / width))
        cy = min(1, max(0, y / height))
    if cx is not None:
        focus = (round(cx * width), round(cy * height))

    # 非平方数时，每行块数最多相差 1。按块数分配行高，均匀模式下各块等面积。
    offsets = [round(i * count / rows) for i in range(rows + 1)]
    strength = settings["strength"]
    ys = _edges(height, [i / count for i in offsets], cy, strength)
    columns = {}
    blocks = []
    for i in range(rows):
        n = offsets[i + 1] - offsets[i]
        if n not in columns:
            columns[n] = _edges(width, [j / n for j in range(n + 1)], cx, strength)
        xs = columns[n]
        blocks.extend((xs[j], ys[i], xs[j + 1], ys[i + 1]) for j in range(n))
    return {"width": width, "height": height, "blocks": blocks, "focus": focus}


def previewScreen(settings, x, y) -> dict:
    """只用预览区坐标模拟指针，既不取像素也不查真实指针。"""
    settings = normalizeSettings(settings)
    if any(type(v) not in (int, float) or not 0 <= v <= 1 for v in (x, y)):
        raise ValueError("预览位置超出范围")
    width, height = screen_capture.getScreenSize()
    return screenGrid(settings, (width, height), (x * width, y * height))
