"""在隔离目录中测试并生成 Windows x64 便携包、可重建的源码包和校验文件。"""

import hashlib
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from configparser import ConfigParser, ExtendedInterpolation
from importlib.metadata import distribution
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
NAME = f"LifeBroad-v{VERSION}"
UI = ("index.html", "LifeBroad.ico", "script.js", "style.css", "scope.js", "scope.css",
      "scope-data.js", "screen.js", "replay.js", "replay-data.js", "replay.css")
SOURCES = (".gitattributes", ".gitignore", ".path", "VERSION", "LICENSE", "README.md", "LifeBroad.cmd",
           "requirements.txt", "requirements-build.txt", "data/.gitignore",
           "src/project_paths.py", "src/ui/start.py", "src/c/ProcessTree.c", "src/c/AudioMeter.c",
           "src/python/*.py", "tests/test_*.py", "tests/test_*.js", "tests/archive_helpers.py",
           "scripts/build_release.py", "docs/使用说明.txt", "docs/GUIDE.md", "docs/RELEASE.md", "docs/replay.png",
           "docs/THIRD_PARTY_NOTICES.txt", "docs/licenses/*.txt", ".github/workflows/build.yml")
# pywebview 的 Edge 后端启动时逐一检查三个运行库目录，即使当前系统是 x64。
PORTABLE_FILES = (
    "LifeBroad.exe", "LICENSE", "_internal/.path", "_internal/bin/ProcessTree.dll", "_internal/bin/AudioMeter.dll",
    "_internal/webview/lib/Microsoft.Web.WebView2.Core.dll",
    "_internal/webview/lib/Microsoft.Web.WebView2.WinForms.dll",
    "_internal/webview/js/api.js", "_internal/pythonnet/runtime/Python.Runtime.dll",
    *(f"_internal/src/ui/{name}" for name in UI),
    *(f"_internal/webview/lib/runtimes/win-{arch}/native/WebView2Loader.dll"
      for arch in ("arm64", "x64", "x86")),
)


def run(folder, *args):
    subprocess.run(args, cwd=folder, check=True)


def stageSources(folder):
    # 从白名单生成干净源码树。即使本机曾经运行过，也不从 data、bin、build 复制记录或二进制。
    for pattern in (*SOURCES, *("src/ui/" + name for name in UI)):
        matches = sorted(ROOT.glob(pattern))
        if not matches:
            raise FileNotFoundError(pattern)
        for source in matches:
            if not source.is_file() or source.is_symlink():
                raise ValueError(f"发布清单中含非普通文件：{source}")
            target = folder / source.relative_to(ROOT)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)

    config = ConfigParser(interpolation=ExtendedInterpolation())
    config.read(folder / ".path", encoding="utf-8-sig")
    paths = config["paths"]
    if paths["data"] != "data" or paths["storage_settings"] != "LifeBroad.local.json":
        raise ValueError("请恢复 .path 中的发布默认值，本机自定义目录请在设置页配置")
    for path in map(Path, paths.values()):
        if path.anchor or ".." in path.parts:
            raise ValueError(f"发布路径必须在项目内：{path}")


def compileAndTest(folder):
    (folder / "bin").mkdir()
    for name in ("ProcessTree", "AudioMeter"):
        libraries = ["-lole32"] if name == "AudioMeter" else []
        run(folder, "gcc", "-std=c11", "-O2", "-s", "-shared", "-Wl,--no-insert-timestamp",
            "-o", f"bin/{name}.dll", f"src/c/{name}.c", *libraries)
    run(folder, sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests")
    run(folder, "node", "--test", *(str(path) for path in sorted((folder / "tests").glob("test_*.js"))))


def freeze(folder, work):
    version = tuple(map(int, VERSION.split("."))) + (0,)
    versionFile = work / "version.txt"
    versionFile.write_text(f"""
VSVersionInfo(ffi=FixedFileInfo(filevers={version}, prodvers={version},
    mask=0x3f, flags=0, OS=0x40004, fileType=1, subtype=0, date=(0, 0)),
  kids=[StringFileInfo([StringTable('080404B0', [
    StringStruct('FileDescription', 'LifeBroad'),
    StringStruct('ProductName', 'LifeBroad'),
    StringStruct('ProductVersion', '{VERSION}'),
    StringStruct('FileVersion', '{VERSION}'),
    StringStruct('OriginalFilename', 'LifeBroad.exe')])]),
    VarFileInfo([VarStruct('Translation', [2052, 1200])])])
""", encoding="utf-8")
    opts = ["--add-data", ".path:.", "--add-binary", "bin/ProcessTree.dll:bin",
            "--add-binary", "bin/AudioMeter.dll:bin"]
    for name in UI:
        opts.extend(["--add-data", f"src/ui/{name}:src/ui"])
    run(folder, sys.executable, "-m", "PyInstaller", "--noconfirm", "--onedir", "--windowed",
        "--noupx", "--name", "LifeBroad", "--icon", "src/ui/LifeBroad.ico",
        "--version-file", versionFile, "--paths", "src", "--paths", "src/python",
        "--specpath", folder, "--workpath", work / "pyi", "--distpath", work / "bundle",
        "--log-level", "WARN", *opts, "src/ui/start.py")
    return work / "bundle" / "LifeBroad"


def notices(folder, app):
    shutil.copyfile(folder / "LICENSE", app / "LICENSE")
    for name in ("使用说明.txt", "THIRD_PARTY_NOTICES.txt"):
        shutil.copyfile(folder / "docs" / name, app / name)
    licenses = app / "licenses"
    shutil.copytree(folder / "docs/licenses", licenses)
    shutil.copyfile(Path(sys.base_prefix) / "LICENSE.txt", licenses / "Python.txt")
    for name in ("pywebview", "pythonnet", "clr_loader", "cffi", "pycparser", "bottle",
                 "typing_extensions", "pyinstaller"):
        dist = distribution(name)
        terms = [p for p in dist.files if ".dist-info/" in str(p)
                 and p.name.lower() in ("license", "license.txt", "copying.txt")]
        if not terms:
            raise FileNotFoundError(f"{name} 依赖声明缺失")
        shutil.copyfile(terms[0].locate(), licenses / f"{name}-{dist.version}.txt")


def pack(folder, destination, prefix, required=()):
    with ZipFile(destination, "w", ZIP_DEFLATED, compresslevel=9) as archive:
        for path in sorted(folder.rglob("*")):
            if path.is_file():
                member = path.relative_to(folder)
                if member.name == "pywebview-android.jar":
                    continue
                if ("data" in member.parts and member.as_posix() != "data/.gitignore"
                        or path.name == "LifeBroad.local.json" or path.suffix.lower() == ".csv"):
                    raise ValueError(f"意外的本地数据：{member}")
                archive.write(path, f"{prefix}/{member.as_posix()}")
    with ZipFile(destination) as archive:
        if archive.testzip() is not None:
            raise OSError(f"ZIP 校验失败：{destination.name}")
        for name in required:
            if f"{prefix}/{name}" not in archive.namelist():
                raise FileNotFoundError(f"{destination.name} 缺少 {name}")
    digest = hashlib.sha256(destination.read_bytes()).hexdigest()
    return f"{digest}  {destination.name}\n"


def main():
    if sys.platform != "win32" or platform.machine().upper() not in ("AMD64", "X86_64") or sys.maxsize < 2**32:
        raise SystemExit("请在 Windows x64 下使用 64 位 Python 构建")
    if not re.fullmatch(r"\d+\.\d+\.\d+", VERSION):
        raise ValueError("VERSION 应为三段数字")
    build = ROOT / "build"
    build.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=build, prefix="release-") as scratch:
        work = Path(scratch)
        folder = work / NAME
        os.environ.update(TMP=scratch, TEMP=scratch, PYTHONUTF8="1", PYINSTALLER_CONFIG_DIR=str(work / "cache"))
        stageSources(folder)
        srcZip = work / f"{NAME}-source.zip"
        appZip = work / f"{NAME}-windows-x64.zip"
        hashes = pack(folder, srcZip, NAME)
        compileAndTest(folder)
        app = freeze(folder, work)
        notices(folder, app)
        hashes += pack(app, appZip, "LifeBroad", PORTABLE_FILES)
        output = ROOT / "dist" / f"v{VERSION}"
        output.mkdir(parents=True, exist_ok=True)
        for package in (srcZip, appZip):
            package.replace(output / package.name)
        (output / "SHA256SUMS.txt").write_text(hashes, encoding="ascii", newline="\n")
        shutil.copyfile(folder / "docs/RELEASE.md", output / "RELEASE.md")
        print(output, hashes, sep="\n")


if __name__ == "__main__":
    main()
