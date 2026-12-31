"""把已保存的日记录转换为回放时间线。"""

import csv
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from io import BytesIO, TextIOWrapper
from math import isfinite
from operator import itemgetter

from csv_headers import ACTIVITY_HEADER, AUDIO_HEADER, RUN_HEADER, SCREEN_HEADER, LEGACY_ACTIVITY_HEADER

SCREEN_STATUS = {"正常": "ok", "建立基准": "baseline", "未获取": "error"}


def timestamp(value: str) -> float:
    parsed = datetime.fromisoformat(value)
    if len(value) < 19 or parsed.tzinfo is not None:
        raise ValueError
    return parsed.timestamp()


def nonnegative(value: str) -> float:
    number = float(value)
    if not isfinite(number) or number < 0:
        raise ValueError
    return number


def count(value: str) -> int:
    number = int(value)
    if number < 0:
        raise ValueError
    return number


def percent(value: str):
    if not value:
        return None
    number = nonnegative(value)
    if number > 100:
        raise ValueError
    return number


def runRow(row, dayStart, dayEnd):
    kind, name, title, pid, hwnd, began, ended, duration, status = row
    if kind not in ("进程", "窗口", "前台") or not status:
        raise ValueError
    start = timestamp(began)
    seconds = nonnegative(duration)
    if ended:
        end = timestamp(ended)
    elif status in ("运行中", "监测中断"):
        end = start + seconds
    else:
        raise ValueError
    if end < start:
        raise ValueError
    if start >= dayEnd or end < dayStart or (start < dayStart and end == dayStart):
        return None

    clippedStart, clippedEnd = max(start, dayStart), min(end, dayEnd)
    if clippedStart != start or clippedEnd != end:
        seconds = round(seconds * ((clippedEnd - clippedStart) / (end - start)), 3)
    return [kind, name, title, count(pid), count(hwnd) if hwnd else None,
            clippedStart, clippedEnd, seconds, status]


def sampleTime(row, dayStart, dayEnd):
    ended = timestamp(row[0])
    return ended if dayStart <= ended < dayEnd else None


def activityRow(row, dayStart, dayEnd):
    end = sampleTime(row, dayStart, dayEnd)
    if end is None:
        return None
    seconds = nonnegative(row[1])
    counts = [count(value) if value else None for value in row[2:]]
    # 采样秒数写入时精确到毫秒。舍入为零的时长无法换算非零计数的速率。
    rates = []
    for value in counts:
        if value is None or (value and not seconds):
            rates.append(None)
        else:
            rate = value / seconds if seconds else 0
            if not isfinite(rate):
                raise ValueError
            rates.append(round(rate, 1))
    if len(rates) == 5 and rates[-1] is None:
        rates.pop()
    return [end, *rates], counts[:4]


def audioRow(row, dayStart, dayEnd):
    end = sampleTime(row, dayStart, dayEnd)
    if end is None:
        return None
    valid = count(row[2])
    active, peak = (percent(row[4]), percent(row[5])) if valid else (None, None)
    return [end, active, peak]


def screenRow(row, dayStart, dayEnd):
    end = sampleTime(row, dayStart, dayEnd)
    if end is None:
        return None
    seconds = nonnegative(row[1])
    status = SCREEN_STATUS[row[2]]
    active = percent(row[8]) if status == "ok" else None
    start = max(dayStart, end - seconds) if status == "ok" else None
    return [end, active, status, start]


def readRows(content, header, parse, dayStart, dayEnd):
    rows = []
    skipped = 0
    if content:
        with TextIOWrapper(BytesIO(content), encoding="utf-8-sig", newline="") as file:
            reader = csv.reader(file, strict=True)
            try:
                actual = next(reader, header)
                matching = actual == header or (header == ACTIVITY_HEADER and actual == LEGACY_ACTIVITY_HEADER)
                for row in reader:
                    if not row:
                        continue
                    try:
                        if not matching or len(row) != len(actual):
                            raise ValueError
                        point = parse(row, dayStart, dayEnd)
                        if point is not None:
                            rows.append(point)
                    except (KeyError, ValueError, OverflowError, OSError):
                        skipped += 1
            except (csv.Error, UnicodeError):
                skipped += 1
    return rows, skipped


def unionSeconds(intervals) -> float:
    total = 0.0
    end = float("-inf")
    for start, stop in intervals:
        if stop > end:
            total += stop - max(start, end)
            end = stop
    return round(total, 3)


def summarize(runs, activity) -> dict:
    foreground = []
    apps = defaultdict(list)
    for kind, name, _, _, _, start, end, _, _ in runs:
        if kind == "前台":
            foreground.append((start, end))
            if name and start < end:
                apps[name].append((start, end))
    topApps = [[name, unionSeconds(intervals)] for name, intervals in apps.items()]
    topApps.sort(key=lambda app: (-app[1], app[0].casefold(), app[0]))

    keys = clicks = None
    unknown = 0
    for _, counts in activity:
        keysDown, clicked, _, _ = counts
        if keysDown is not None:
            keys = (keys or 0) + keysDown
        if clicked is not None:
            clicks = (clicks or 0) + clicked
        unknown += None in counts
    return {"foregroundSeconds": unionSeconds(foreground), "topApps": topApps[:3],
            "keys": keys, "clicks": clicks, "switches": len(foreground), "unknown": unknown}


def loadReplay(day: str, files: dict) -> dict:
    selected = date.fromisoformat(day)
    if selected.isoformat() != day:
        raise ValueError("日期应为 YYYY-MM-DD")

    sources = (
        ("runs", "runs", RUN_HEADER, runRow, 5),
        ("activity", "activity", ACTIVITY_HEADER, activityRow, None),
        ("audio", "audio", AUDIO_HEADER, audioRow, 0),
        ("audio_input", "audioInput", AUDIO_HEADER, audioRow, 0),
        ("screen", "screen", SCREEN_HEADER, screenRow, 0),
    )
    result = {"day": day, "start": None, "end": None}
    skipped = 0
    if any(files.get(source[0]) for source in sources):
        dayStart = datetime.combine(selected, time.min).timestamp()
        dayEnd = datetime.combine(selected + timedelta(days=1), time.min).timestamp()
    else:
        dayStart = dayEnd = None
    for file, key, header, parser, order in sources:
        rows, errors = readRows(files.get(file), header, parser, dayStart, dayEnd)
        if order is not None:
            rows.sort(key=itemgetter(order))
        result[key] = rows
        skipped += errors

    activity = result["activity"]
    result["summary"] = summarize(result["runs"], activity)
    result["activity"] = sorted((point for point, _ in activity), key=itemgetter(0))
    result["skipped"] = skipped

    starts = [series[0][0] for key in ("activity", "audio", "audioInput") if (series := result[key])]
    ends = [series[-1][0] for key in ("activity", "audio", "audioInput") if (series := result[key])]
    if result["runs"]:
        starts.append(result["runs"][0][5])
        ends.append(max(run[6] for run in result["runs"]))
    if result["screen"]:
        starts.append(min(row[0] if row[3] is None else row[3] for row in result["screen"]))
        ends.append(result["screen"][-1][0])
    if starts:
        result.update(start=min(starts), end=max(ends))
    return result
