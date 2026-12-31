"""在配置文件所在目录写入临时文件，完整写入后替换。"""

import json
from pathlib import Path
from tempfile import NamedTemporaryFile


def writeSettings(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    file = NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False)
    temp = Path(file.name)
    try:
        with file:
            json.dump(data, file, ensure_ascii=False, indent=4)
            file.write("\n")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
