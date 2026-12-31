import csv
import io
import zipfile
from datetime import datetime
from pathlib import Path


def read_day_csv(folder: Path, name: str, timestamp: float) -> list:
    """Read one CSV from the day archive used by RunLog tests."""
    day = datetime.fromtimestamp(timestamp).date().isoformat()
    archive = folder / "days" / f"{day}.zip"
    with zipfile.ZipFile(archive) as file:
        with io.TextIOWrapper(file.open(name), encoding="utf-8-sig", newline="") as stream:
            return list(csv.DictReader(stream))


def read_archived_csv(folder: Path, name: str) -> list:
    archives = list((folder / "days").glob("*.zip"))
    matches = []
    for archive in archives:
        with zipfile.ZipFile(archive) as file:
            if name in file.namelist():
                matches.append((archive, file.read(name)))
    if len(matches) != 1:
        raise AssertionError(f"expected one archived {name}, found {len(matches)}")
    return list(csv.DictReader(io.TextIOWrapper(io.BytesIO(matches[0][1]),
                                                encoding="utf-8-sig", newline="")))
