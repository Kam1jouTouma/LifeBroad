import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from project_paths import getPath

sys.path.insert(0, str(getPath("ui")))
import start
import records
from webview.event import Event

admin = start.admin_restart


class AdminRestartTests(unittest.TestCase):
    def test_default_and_already_elevated_do_not_request_permission(self):
        for enabled, elevated in [(False, False), (False, True), (True, True)]:
            with self.subTest(enabled=enabled, elevated=elevated), \
                 patch.object(start.startup_settings, "adminEnabled", return_value=enabled), \
                 patch.object(admin, "isAdmin", return_value=elevated), \
                 patch.object(admin, "requestRestart") as request, patch.object(start, "main") as main:
                self.assertEqual(start.launch([]), 0)
                request.assert_not_called()
                main.assert_called_once_with("")

    def test_saved_admin_preference_hands_over_before_opening_log(self):
        signal = Mock()
        with patch.object(start.startup_settings, "adminEnabled", return_value=True), \
             patch.object(admin, "isAdmin", return_value=False), \
             patch.object(admin, "requestRestart", return_value=signal) as request, \
             patch.object(start, "main") as main:
            self.assertEqual(start.launch([]), 0)
            request.assert_called_once_with(Path(start.__file__).resolve())
            signal.Set.assert_called_once()
            signal.Close.assert_called_once()
            main.assert_not_called()

    def test_cancel_and_launch_failure_fall_back_to_one_normal_instance(self):
        with patch.object(start.startup_settings, "adminEnabled", return_value=True), \
             patch.object(admin, "isAdmin", return_value=False), \
             patch.object(admin, "requestRestart", side_effect=[None, OSError("failed")]), \
             patch.object(start, "main") as main:
            self.assertEqual(start.launch([]), 0)
            main.assert_called_once()
            self.assertIn("取消授权", main.call_args.args[0])
            main.reset_mock()
            with self.assertLogs(level="ERROR"):
                self.assertEqual(start.launch([]), 0)
            main.assert_called_once()
            self.assertIn("启动失败", main.call_args.args[0])

    def test_admin_child_waits_for_parent_without_requesting_elevation_again(self):
        args = ["--admin-restart", "456", "abc"]
        with patch.object(admin, "waitForSave", side_effect=[False, True]) as wait, \
             patch.object(admin, "requestRestart") as request, patch.object(start, "main") as main:
            self.assertEqual(start.launch(args), 1)
            main.assert_not_called()
            self.assertEqual(start.launch(args), 0)
            wait.assert_called_with(456, "abc")
            request.assert_not_called()
            main.assert_called_once_with("")

    def test_launch_uses_current_interpreter_and_fixed_entry(self):
        entry = Path(__file__).resolve().parent / "test folder" / "start.py"
        with patch.object(admin, "Process") as process:
            admin.launch(entry, "abc")
        info = process.Start.call_args.args[0]
        self.assertTrue(info.UseShellExecute)
        self.assertEqual(info.Verb, "runas")
        self.assertEqual(info.FileName, sys.executable)
        self.assertEqual(info.Arguments, subprocess.list2cmdline(
            [str(entry), "--admin-restart", str(os.getpid()), "abc"]))
        self.assertEqual(info.WorkingDirectory, str(entry.parent))

    def test_frozen_launch_restarts_executable_without_python_entry(self):
        entry = Path(__file__).resolve().parent / "test folder" / "start.py"
        executable = entry.parent / "LifeBroad.exe"
        with patch.object(admin, "Process") as process, \
             patch.object(sys, "executable", str(executable)), \
             patch.object(sys, "frozen", True, create=True):
            admin.launch(entry, "abc")
        info = process.Start.call_args.args[0]
        self.assertEqual(info.FileName, str(executable))
        self.assertEqual(info.Arguments, subprocess.list2cmdline(
            ["--admin-restart", str(os.getpid()), "abc"]))
        self.assertEqual(info.WorkingDirectory, str(executable.parent))

    def test_cancel_or_failed_child_never_grants_handover(self):
        with patch.object(admin, "launch", side_effect=admin.Win32Exception(1223)):
            self.assertIsNone(admin.requestRestart(Path(start.__file__)))
        with patch.object(admin, "launch") as launch:
            launch.return_value.__enter__.return_value.HasExited = True
            with self.assertRaises(RuntimeError):
                admin.requestRestart(Path(start.__file__))
        with patch.object(admin, "isAdmin", return_value=False):
            self.assertFalse(admin.waitForSave(os.getpid(), "abc"))

    def test_admin_cache_grants_only_current_account_and_inherits_to_children(self):
        from System.IO import DirectoryInfo
        from System.Security.AccessControl import (AccessControlSections, AccessControlType, FileSystemRights,
                                                   InheritanceFlags)
        from System.Security.Principal import SecurityIdentifier, WindowsIdentity

        def access(path):
            return DirectoryInfo(path).GetAccessControl().GetSecurityDescriptorSddlForm(AccessControlSections.Access)

        def rules(path):
            return DirectoryInfo(path).GetAccessControl().GetAccessRules(True, False, SecurityIdentifier)

        getPath("build").mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=getPath("build")) as data, \
                tempfile.TemporaryDirectory(dir=data, prefix=".webview-") as cache, \
                WindowsIdentity.GetCurrent() as identity:
            parent = access(data)
            original = access(cache)
            before = {rule.IdentityReference.Value for rule in rules(cache)}
            with patch.object(admin, "isAdmin", return_value=False):
                start.allowWebViewCache(cache)
            self.assertEqual(access(cache), original)
            with patch.object(admin, "isAdmin", return_value=True):
                start.allowWebViewCache(cache)
            self.assertEqual(access(data), parent)
            updated = rules(cache)
            self.assertEqual({rule.IdentityReference.Value for rule in updated}, before | {identity.User.Value})
            account = [rule for rule in updated if rule.IdentityReference == identity.User]
            self.assertEqual(len(account), 1)
            self.assertEqual(account[0].AccessControlType, AccessControlType.Allow)
            inherit = InheritanceFlags.ContainerInherit | InheritanceFlags.ObjectInherit
            self.assertEqual(account[0].InheritanceFlags, inherit)
            self.assertEqual(account[0].FileSystemRights & FileSystemRights.Modify, FileSystemRights.Modify)

    def checkInterruptedStartup(self, reason, message=None):
        window = Mock()
        window.events.before_show = Event(window, should_lock=True)
        window.events.closing = Event(window, should_lock=True)
        control = window.native.webview
        control.CoreWebView2InitializationCompleted = Event(window, should_lock=True)
        window.events.loaded.wait.return_value = False

        def failed(code):
            args = Mock(IsSuccess=False, InitializationException=Mock(HResult=code))
            control.CoreWebView2InitializationCompleted.set(control, args)

        window.destroy.side_effect = lambda: failed(-2147467260)  # E_ABORT

        def fail(monitor, storage_path, icon):
            if reason == "backend":
                raise start.webview.WebViewException("后端启动失败")
            window.events.before_show.set()
            if reason == "controller":
                failed(-2147418113)  # E_UNEXPECTED
            elif reason == "close":
                self.assertTrue(window.events.closing.set())
            with patch.object(start.time, "monotonic", side_effect=[0, 61]):
                monitor()

        getPath("build").mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=getPath("build")) as data, \
             patch.object(start, "getPath", side_effect=lambda key: Path(data) if key == "data" else getPath(key)), \
             patch.object(records, "getPath", side_effect=lambda key: Path(data) / getPath(key).name), \
             patch.object(start.program, "getProcessTree") as sample, \
             patch.object(start.webview, "renderer", "edgechromium", create=True), \
             patch.object(start.webview, "create_window", return_value=window), \
             patch.object(start.webview, "start", side_effect=fail):
            try:
                start.main()
            except start.webview.WebViewException as error:
                # 错误框仍持有异常回溯时，存档锁就应当已经释放。
                self.assertFalse((Path(data) / "runs.lock").exists())
                self.assertIsNotNone(message)
                self.assertRegex(str(error), message)
            else:
                self.assertIsNone(message)
            self.assertFalse((Path(data) / "runs.lock").exists())
            self.assertFalse(list((Path(data) / "days").glob("*.zip")))
            self.assertFalse(list(Path(data).glob(".webview-*")))
        sample.assert_not_called()
        if reason == "backend":
            window.destroy.assert_not_called()
        else:
            window.destroy.assert_called_once()

    def test_failed_controller_stops_before_sampling_and_reports_hresult(self):
        self.checkInterruptedStartup("controller", "0x8000FFFF")

    def test_unresponsive_startup_releases_lock_and_reports_timeout(self):
        self.checkInterruptedStartup("timeout", "加载超时")

    def test_close_during_startup_skips_empty_archive_and_abort_error(self):
        self.checkInterruptedStartup("close")

    def test_backend_failure_before_monitor_releases_lock(self):
        self.checkInterruptedStartup("backend", "后端启动失败")

    def test_save_failure_holds_handover_until_retry(self):
        window = Mock()
        window.events.before_show = Event(window, should_lock=True)
        window.events.closing = Event(window, should_lock=True)
        api = {}
        window.expose.side_effect = lambda *funcs: api.update({f.__name__: f for f in funcs})
        log = Mock(finalRows=None)
        log.close.side_effect = [PermissionError("CSV busy"), None]
        signal = Mock()

        def retry(title):
            signal.Set.assert_not_called()
            window.destroy.assert_not_called()
            self.assertTrue(window.events.closing.set())

        window.set_title.side_effect = retry

        def run(monitor, storage_path, icon):
            self.assertNotEqual(Path(storage_path), getPath("data"))
            self.assertTrue(Path(storage_path).is_dir())
            self.assertTrue(Path(icon).is_file())
            self.assertEqual(api["restartAsAdmin"](), "cancelled")
            log.close.assert_not_called()
            self.assertEqual(api["restartAsAdmin"](), "restarting")
            self.assertEqual(api["restartAsAdmin"](), "busy")
            with self.assertLogs(level="ERROR"):
                monitor()
            self.assertEqual(log.close.call_count, 2)
            signal.Set.assert_called_once()
            signal.Close.assert_called_once()
            window.destroy.assert_called_once()

        getPath("build").mkdir(exist_ok=True)
        with patch.object(start, "getPath", side_effect=lambda key: getPath("build" if key == "data" else key)), \
             patch.object(start, "RunLog", return_value=log), \
             patch.object(start.webview, "create_window", return_value=window), \
             patch.object(start.webview, "start", side_effect=run), \
             patch.object(admin, "isAdmin", autospec=True, return_value=False), \
             patch.object(admin, "requestRestart", side_effect=[None, signal]):
            start.main()
