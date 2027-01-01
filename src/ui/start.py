import json
import logging
import shutil
import sys
import tempfile
import time
from pathlib import Path
from threading import Event, Lock

import webview

if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from project_paths import getPath, paths

if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(getPath("python")))
import program
import admin_restart
import startup_settings
from main import getActivityChanges
from display_settings import getVisiblePanels, saveVisiblePanels, getReplayPanels, saveReplayPanels
from records import RunLog
from replay import loadReplay
from screen_grid import previewScreen
from storage_settings import getStorageSettings, saveStorageDirectory


def allowWebViewCache(cache: str) -> None:
    # 提权后临时目录的所有者可能是 Administrators，普通权限的 WebView2 无法使用 OWNER RIGHTS。
    # 只给当前账号补上本次缓存及其子项的修改权限，不改变存档目录的权限。
    if not admin_restart.isAdmin():
        return
    from System import NotSupportedException, UnauthorizedAccessException
    from System.IO import DirectoryInfo, IOException
    from System.Security.AccessControl import (AccessControlType, FileSystemAccessRule, FileSystemRights,
                                               InheritanceFlags, PropagationFlags)
    from System.Security.Principal import WindowsIdentity

    try:
        directory = DirectoryInfo(cache)
        security = directory.GetAccessControl()
        inherit = InheritanceFlags.ContainerInherit | InheritanceFlags.ObjectInherit
        with WindowsIdentity.GetCurrent() as identity:
            security.AddAccessRule(FileSystemAccessRule(
                identity.User, FileSystemRights.Modify, inherit, PropagationFlags(0), AccessControlType.Allow))
        directory.SetAccessControl(security)
    except (NotSupportedException, UnauthorizedAccessException, IOException) as error:
        # 部分便携存储不支持 Windows 文件权限，仍可直接启动 WebView2。
        logging.warning("无法设置 WebView2 临时目录权限：%s", error)


def retryCacheCleanup(cache: Path) -> None:
    # 退出时 WebView2 的子进程偶尔还占用日志文件。只重试清理本次创建的临时目录。
    for delay in (0.1, 0.3, 0.6, 1.0):
        if not cache.is_dir():
            return
        time.sleep(delay)
        shutil.rmtree(cache, ignore_errors=True)
    if cache.is_dir():
        logging.warning("WebView2 临时目录仍被占用：%s", cache)


def main(startupNotice: str = "") -> None:
    stopped = Event()
    saved = Event()
    # pywebview 可能在采样线程启动前就退出。只有抢到这把锁的一方负责关闭 RunLog。
    logOwner = Lock()
    window = webview.create_window("LifeBroad", str(getPath("ui_index")), width=1440, height=800, text_select=True)
    mini = None
    replay = None
    miniLock = Lock()
    replayLock = Lock()
    restartLock = Lock()
    restartSignal = None
    startupError = ""

    def onWebViewReady(sender, args) -> None:
        nonlocal startupError
        # 超时或手动关闭时控件还会回报 E_ABORT，保留最先触发退出的原因。
        if not args.IsSuccess and not stopped.is_set():
            code = args.InitializationException.HResult & 0xffffffff
            startupError = (f"WebView2 初始化失败（0x{code:08X}）。\n"
                            "请检查当前账号对缓存目录的读写权限和 WebView2 运行时。")
            stopped.set()

    def watchWebView() -> None:
        # pywebview 只打印初始化错误，不会触发 loaded。此时由采样线程正常释放存档锁并关闭空白窗口。
        if webview.renderer == "edgechromium":
            window.native.webview.CoreWebView2InitializationCompleted += onWebViewReady

    def getBlacklist() -> dict:
        return log.blacklist.entries()

    def saveBlacklist(processes, windows) -> dict:
        return log.setBlacklist(processes, windows)

    def getScreenSettings() -> dict:
        return log.screenSettings.copy()

    def chooseStorageDirectory():
        selected = window.create_file_dialog(webview.FileDialog.FOLDER, directory=str(getPath("data")))
        return selected[0] if selected else None

    def saveScreenSettings(settings) -> dict:
        return log.setScreenSettings(settings)

    def getStartupSettings() -> dict:
        try:
            autoStart = startup_settings.isStartupEnabled()
        except OSError:
            logging.exception("无法读取 Windows 启动项")
            autoStart = None
        return {"runAsAdmin": startup_settings.adminEnabled(), "autoStart": autoStart,
                "notice": startupNotice + paths.notice}

    def restartAsAdmin() -> str:
        nonlocal restartSignal
        if not restartLock.acquire(blocking=False):
            return "busy"
        try:
            if stopped.is_set() or log.finalRows is not None:
                return "busy"
            if admin_restart.isAdmin():
                return "admin"
            restartSignal = admin_restart.requestRestart(Path(__file__).resolve())
            if restartSignal is None:
                return "cancelled"
            stopped.set()
            return "restarting"
        except Exception:
            logging.exception("管理员模式启动失败")
            return "failed"
        finally:
            restartLock.release()

    class MiniControls:
        def fitHeight(self, pixels: int) -> None:
            from System import Action

            # 只调整小窗高度，保持当前位置和置顶状态。
            def resize():
                mini.native.Height = max(110, min(2000, int(pixels)))

            mini.native.Invoke(Action(resize))

        def setPinned(self, pinned: bool) -> bool:
            from System import Action

            # JS 接口在工作线程调用，WinForms 的 TopMost 要在窗口线程修改。
            def apply():
                mini.on_top = pinned

            mini.native.Invoke(Action(apply))
            return mini.on_top

        def hideMini(self) -> None:
            mini.hide()

    def openMini() -> None:
        nonlocal mini
        with miniLock:
            if stopped.is_set() or saved.is_set():
                return
            if mini is None or mini.events.closed.is_set():
                # 复用主窗本地服务器，两个页面通过同源通道共享过滤后的波形。
                mini = webview.create_window(
                    "LifeBroad", window.real_url + "#mini", js_api=MiniControls(),
                    width=460, height=394, frameless=True, easy_drag=False,
                    resizable=False, shadow=True, on_top=True,
                )
            else:
                mini.restore()
                mini.show()

    class ReplayControls:
        def getReplay(self, day: str) -> dict:
            return loadReplay(day, log.replayFiles(day))

        def getReplayDays(self) -> list:
            return log.replayDays()

        def getReplayPanels(self) -> list:
            return getReplayPanels()

        def saveReplayPanels(self, panels) -> list:
            return saveReplayPanels(panels)

    def openReplay() -> None:
        nonlocal replay
        with replayLock:
            if stopped.is_set() or saved.is_set():
                return
            if replay is None or replay.events.closed.is_set():
                replay = webview.create_window(
                    "LifeBroad · 每日回放", window.real_url + "#replay", js_api=ReplayControls(),
                    width=1440, height=880, min_size=(760, 540), text_select=True,
                )
            else:
                replay.restore()
                replay.show()

    window.expose(getBlacklist, saveBlacklist, openMini, openReplay, admin_restart.isAdmin, restartAsAdmin,
                  getVisiblePanels, saveVisiblePanels, getStartupSettings,
                  getStorageSettings, saveStorageDirectory, chooseStorageDirectory,
                  getScreenSettings, saveScreenSettings, previewScreen,
                  startup_settings.saveAdminEnabled, startup_settings.saveStartupEnabled)

    def onClosing() -> bool:
        # 先让采样线程完成当前一轮和存档，不能在界面线程等待 evaluate_js。
        if saved.is_set():
            return True
        # 授权期间不能在窗口线程等待。取消授权后仍可正常关闭。
        if restartLock.acquire(blocking=False):
            stopped.set()
            restartLock.release()
        return False

    def monitor() -> None:
        nonlocal startupError
        if not logOwner.acquire(blocking=False):
            return
        sampling = False
        try:
            deadline = time.monotonic() + 60
            while not stopped.is_set() and not window.events.loaded.wait(0.1):
                if time.monotonic() >= deadline and not stopped.is_set():
                    startupError = "LifeBroad 界面加载超时，未开始记录。请检查 WebView2 运行时和缓存目录权限。"
                    stopped.set()
            if not stopped.is_set():
                previous = program.getProcessTree()
                sampling = True
                log.startInput()
                log.startAudio()
                log.startScreen()
                for _, _, changes in getActivityChanges(previous, stopped, log):
                    if not stopped.is_set():
                        window.evaluate_js(f"updateTables({json.dumps(changes)})")
        finally:
            while True:
                try:
                    if sampling or restartSignal is not None:
                        log.close()
                    else:
                        log.cancelStartup()
                    break
                except OSError:
                    logging.exception("关闭前存档失败")
                    stopped.clear()
                    window.set_title("LifeBroad 存档失败，请检查日期包是否被占用，再次关闭以重试")
                    stopped.wait()
            saved.set()
            if restartSignal is not None:
                restartSignal.Set()
                restartSignal.Close()
            with miniLock:
                if mini is not None and not mini.events.closed.is_set():
                    mini.destroy()
            with replayLock:
                if replay is not None and not replay.events.closed.is_set():
                    replay.destroy()
            window.destroy()

    window.events.before_show += watchWebView
    window.events.closing += onClosing
    log = RunLog()
    try:
        # WebView2 退出时会清理整个私有缓存目录，这里必须传入独立的临时目录。
        with tempfile.TemporaryDirectory(prefix=".webview-", dir=getPath("data"), ignore_cleanup_errors=True) as cache:
            allowWebViewCache(cache)
            webview.start(monitor, storage_path=cache, icon=str(getPath("ui_icon")))
    finally:
        stopped.set()
        if logOwner.acquire(blocking=False):
            log.cancelStartup()
    retryCacheCleanup(Path(cache))
    if startupError:
        raise webview.WebViewException(startupError)


def launch(args: list[str]) -> int:
    notice = ""
    if args[:1] == ["--admin-restart"]:
        if len(args) != 3 or not admin_restart.waitForSave(int(args[1]), args[2]):
            return 1
    elif startup_settings.adminEnabled() and not admin_restart.isAdmin():
        # 在采样、打开 CSV 之前交接，启动阶段没有待保存的会话。
        try:
            signal = admin_restart.requestRestart(Path(__file__).resolve())
        except Exception:
            logging.exception("管理员启动失败")
            notice = "管理员模式启动失败，本次以普通权限运行。"
        else:
            if signal is not None:
                signal.Set()
                signal.Close()
                return 0
            notice = "已取消授权，本次以普通权限运行。"
    main(notice)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(launch(sys.argv[1:]))
    except webview.WebViewException as error:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, str(error), "LifeBroad 界面启动失败", 0x10)
        sys.exit(1)
    except (OSError, RuntimeError, ValueError) as error:
        if not getattr(sys, "frozen", False):
            raise
        import ctypes
        message = (f"{error}\n\n数据目录：{getPath('data')}\n"
                   "请确认没有其他实例占用存档，且目录可读写。若目录已不可用，可将程序旁的 "
                   "LifeBroad.local.json 改名后重启，以恢复默认目录。")
        ctypes.windll.user32.MessageBoxW(None, message, "LifeBroad 启动失败", 0x10)
        sys.exit(1)
