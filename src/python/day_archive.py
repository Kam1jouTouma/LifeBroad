"""按本地日期保存独立 ZIP。包内仍是可以直接解压查看的 UTF-8 CSV。"""

import csv
import io
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

from csv_headers import HEADERS, LEGACY_ACTIVITY_HEADER


def csvBytes(key, rows, append=False):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    if not append:
        writer.writerow(HEADERS[key])
    writer.writerows(rows)
    return stream.getvalue().encode("utf-8" if append else "utf-8-sig")


def csvRows(key, content):
    reader = csv.reader(io.StringIO(content.decode("utf-8-sig"), newline=""), strict=True)
    header = next(reader, None)
    legacy = key == "activity" and header == LEGACY_ACTIVITY_HEADER
    if not legacy and header != HEADERS[key]:
        raise ValueError(f"{key}.csv 存档列不匹配")
    for row in reader:
        if not row:
            continue
        if len(row) != len(header):
            raise ValueError(f"{key}.csv 第 {reader.line_num} 行无效")
        # 旧版只记录总点击，无法反推其中的连点数。
        yield row + [""] if legacy else row


def splitRun(row, observed=None):
    """跨午夜时按墙钟区间分摊计时器秒数，舍入余量保留到最后一段。"""
    start = datetime.fromisoformat(row[5])
    seconds = Decimal(row[7])
    if not seconds.is_finite() or seconds < 0:
        raise ValueError("运行时长无效")
    end = datetime.fromisoformat(row[6]) if row[6] else None
    if end is None:
        if observed is not None and row[8] == "运行中":
            end = observed
        else:
            end = start + timedelta(seconds=float(seconds))
    if end.date() <= start.date():
        yield start.date().isoformat(), row
        return
    elapsed = Decimal(str((end - start).total_seconds()))
    remaining = seconds
    while start < end:
        midnight = datetime.combine(start.date() + timedelta(days=1), datetime.min.time())
        last = end <= midnight
        part = list(row)
        part[5] = start.isoformat(" ", timespec="milliseconds")
        if not last:
            segment = Decimal(str((midnight - start).total_seconds()))
            spent = min(remaining, round(seconds * segment / elapsed, 3))
            part[6] = midnight.isoformat(" ", timespec="milliseconds")
            part[7] = f"{spent:.3f}"
            part[8] = "跨日延续"
            remaining -= spent
        else:
            part[7] = f"{remaining:.3f}"
            if not row[6] and end == midnight:
                part[6] = midnight.isoformat(" ", timespec="milliseconds")
                part[8] = "跨日延续"
        yield start.date().isoformat(), part
        start = midnight


def runFiles(rows):
    totals = defaultdict(lambda: [0, Decimal(0)])
    for row in rows:
        total = totals[tuple(row[:3])]
        total[0] += 1
        total[1] += Decimal(row[7])
    return {"runs": csvBytes("runs", rows),
            "totals": csvBytes("totals", (key + tuple(value) for key, value in sorted(totals.items())))}


def validDay(day):
    try:
        return date.fromisoformat(day).isoformat() == day
    except (ValueError, TypeError):
        return False


class DayArchive:
    def __init__(self, folder: Path):
        self.folder = folder
        self.folder.mkdir(parents=True, exist_ok=True)
        # 只缓存本次会话涉及日期的往次记录。重复存档时替换本次会话，不重复累计。
        self.previous = {}
        self.saved = {}

    def days(self):
        return sorted((p.stem for p in self.folder.glob("*.zip") if validDay(p.stem)), reverse=True)

    def path(self, day):
        if not validDay(day):
            raise ValueError("日期无效")
        return self.folder / f"{day}.zip"

    def read(self, day, runsOnly=False):
        path = self.path(day)
        try:
            with path.open("rb") as file, ZipFile(file) as archive:
                # 用户可以选择已有目录，不能用同名日期包覆盖无关文件。
                names = archive.namelist()
                if len(names) != len(set(names)) or set(names) - {name + ".csv" for name in HEADERS}:
                    raise OSError(f"日期包存在重名或不识别的文件，已保留原件：{path}")
                keys = ("runs",) if runsOnly else HEADERS
                return {key: archive.read(key + ".csv") for key in keys if key + ".csv" in names}
        except BadZipFile as error:
            raise OSError(f"无法读取日期包 {path}") from error

    def write(self, day, files):
        path = self.path(day)
        file = NamedTemporaryFile(dir=self.folder, delete=False)
        temp = Path(file.name)
        try:
            with file, ZipFile(file, "w", ZIP_DEFLATED, compresslevel=3) as archive:
                for key, content in files.items():
                    archive.writestr(key + ".csv", content)
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)

    def migrate(self, paths):
        """先验证所有日包，再移动原件。中途退出可从已写好的包和原件继续。"""
        if not any(path.exists() for path in paths.values()):
            return
        backup = self.folder / "original"
        backup.mkdir(exist_ok=True)
        grouped = defaultdict(lambda: defaultdict(list))
        for key, path in paths.items():
            original = backup / path.name
            if path.exists() and original.exists():
                raise FileExistsError(f"旧记录与备份同时存在，已保留两份文件：{path}")
            source = path if path.exists() else original
            if not source.exists():
                continue
            for row in csvRows(key, source.read_bytes()):
                if key == "totals":
                    # 汇总从明细重算，但移动旧文件前仍须确认表头和格式。
                    continue
                if key == "runs":
                    if row[8] == "运行中":
                        row[8] = "监测中断"
                    for day, part in splitRun(row):
                        grouped[day][key].append(part)
                else:
                    day = datetime.fromisoformat(row[0]).date().isoformat()
                    grouped[day][key].append(row)
        for day, entries in grouped.items():
            files = runFiles(entries.pop("runs", []))
            files.update((key, csvBytes(key, rows)) for key, rows in entries.items())
            if not self.path(day).exists():
                self.write(day, files)
            if self.read(day) != files:
                raise OSError(f"{day} 现有日包与旧记录不一致，未覆盖原件")
        for path in paths.values():
            if path.exists():
                path.rename(backup / path.name)

    def recover(self):
        days = self.days()
        if not days:
            return
        day = days[0]
        content = self.read(day, runsOnly=True).get("runs")
        if not content:
            return
        rows = list(csvRows("runs", content))
        if any(row[8] == "运行中" for row in rows):
            for row in rows:
                if row[8] == "运行中":
                    row[8] = "监测中断"
            files = self.read(day)
            files.update(runFiles(rows))
            self.write(day, files)

    def save(self, rows, logs, timestamp):
        observed = datetime.fromtimestamp(timestamp)
        grouped = defaultdict(list)
        for row in rows:
            for day, part in splitRun(row, observed):
                grouped[day].append(part)
        batches = defaultdict(dict)
        for key, log in logs.items():
            if log is not None:
                for day, batch in log.batches().items():
                    batches[day][key] = batch

        # 黑名单可清空已经保存过的当次记录，因此也要访问本次已写过的日期。
        days = set(grouped) | set(batches) | set(self.saved)
        for day in sorted(days or {observed.date().isoformat()}):
            current = grouped[day]
            if self.saved.get(day) == current and day not in batches:
                continue
            files = self.read(day) if self.path(day).exists() else {}
            if day not in self.previous:
                self.previous[day] = list(csvRows("runs", files["runs"])) if "runs" in files else []
            files.update(runFiles(self.previous[day] + current))
            for key, batch in batches[day].items():
                files[key] = files.get(key, b"") + csvBytes(key, batch, append=key in files)
            self.write(day, files)
            self.saved[day] = current
            # 一个包替换成功才消费这一日的样本，下一日失败重试也不会重复。
            for key, batch in batches[day].items():
                logs[key].discardBatch(day, len(batch))
