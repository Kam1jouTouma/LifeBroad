import sys
import time
from datetime import datetime
from threading import Event
from typing import Iterator, Optional

import program
from records import RunLog
from windows import getForegroundKey, getWindows, getWindowChanges


def printProcessTree(root: program.ProcessNode, durations: Optional[dict[int, float]] = None, output=print) -> None:
    lines = []
    stack = [(root, "", True)]
    while stack:
        node, prefix, last = stack.pop()
        if node is not root and node.pid is not None:
            branch = "└── " if last else "├── "
            duration = "" if durations is None else f"  存在 {durations[node.pid]:.2f} 秒"
            lines.append(f"{prefix}{branch}[{node.pid}] {node.name}{duration}")
            prefix += "    " if last else "│   "

        # 栈后进先出，倒序入栈以保持兄弟节点的原始顺序
        for i, child in enumerate(reversed(node.children)):
            stack.append((child, prefix, i == 0))

    if lines:
        output("\n".join(lines))


def getProcesses(root: program.ProcessNode) -> Iterator[program.ProcessNode]:
    stack = root.children.copy()
    while stack:
        node = stack.pop()
        if node.pid is not None:
            yield node
        stack.extend(node.children)


def getProcessPids(root: program.ProcessNode) -> Iterator[int]:
    for node in getProcesses(root):
        yield node.pid


def getProcessSnapshots(stopped) -> Iterator[program.ProcessNode]:
    nextSample = time.monotonic() + 1
    while not stopped.wait(max(0, nextSample - time.monotonic())):
        nextSample = time.monotonic() + 1
        yield program.getProcessTree()


def getProcessChanges(
    previous: program.ProcessNode, stopped
) -> Iterator[tuple[program.ProcessNode, program.ProcessNode, float]]:
    for current in getProcessSnapshots(stopped):
        added, timestamp = program.getProcessTreeDiff(previous, current)
        exited, _ = program.getProcessTreeDiff(current, previous)
        yield added, exited, timestamp
        previous = current


def getActivityChanges(previous: program.ProcessNode, stopped, log: RunLog):
    rules = log.blacklist
    previous = rules.filterTree(previous)
    names = {node.pid: node.name for node in getProcesses(previous)}
    previousWindows = rules.filterWindows(getWindows(), names)
    for tree in getProcessSnapshots(stopped):
        windows = getWindows()
        foreground = getForegroundKey()
        with log.guard:
            # 同一秒内先排除再恢复时，也要从新一轮开始计时。
            for rules in log.ruleChanges:
                previous = rules.filterTree(previous)
                names = {node.pid: node.name for node in getProcesses(previous)}
                previousWindows = rules.filterWindows(previousWindows, names)
            log.ruleChanges.clear()

            current = rules.filterTree(tree)
            names = {node.pid: node.name for node in getProcesses(current)}
            currentWindows = rules.filterWindows(windows, names)
            added, timestamp = program.getProcessTreeDiff(previous, current)
            exited, _ = program.getProcessTreeDiff(current, previous)
            changes = {
                "timestamp": timestamp,
                "processes": {
                    "added": sorted((node.pid, node.name) for node in getProcesses(added)),
                    "exited": list(getProcessPids(exited))
                },
                "windows": getWindowChanges(previousWindows, currentWindows)
            }
            # 前台独立于新增窗口列表，启动前就打开的窗口也能统计。
            focus = None
            if foreground in currentWindows:
                pid, hwnd = foreground
                focus = (pid, hwnd, names[pid], currentWindows[foreground])
            log.update(changes, names, focus)
            changes["owners"] = {pid: names[pid] for pid, _, _ in changes["windows"]["added"]}
        yield added, exited, changes
        previous = current
        previousWindows = currentWindows


def main(output=print, stopped=None) -> None:
    if stopped is None:
        stopped = Event()

    log = RunLog()
    try:
        previous = log.blacklist.filterTree(program.getProcessTree())
        started = dict.fromkeys(getProcessPids(previous), previous.timestamp)
        output(f"{datetime.fromtimestamp(previous.timestamp):%Y-%m-%d %H:%M:%S} 初始进程")
        printProcessTree(previous, output=output)

        log.startInput()
        log.startAudio()
        log.startScreen()
        if log.screenSettings["enabled"]:
            output(f"屏幕活跃度记录已开启，每 {log.screenSettings['interval']} 秒采样一次")
        output("正在统计前台时长、键鼠次数及音频活跃度，按 Ctrl+C 停止并保存")
        for added, exited, changes in getActivityChanges(previous, stopped, log):
            timestamp = changes["timestamp"]
            # 先结算退出的进程，避免同一轮中复用的 PID 覆盖原来的开始时间。
            if exited.children:
                durations = {pid: timestamp - started.pop(pid) for pid in getProcessPids(exited)}
                output(f"{datetime.fromtimestamp(timestamp):%Y-%m-%d %H:%M:%S} 退出进程")
                printProcessTree(exited, durations, output)

            if added.children:
                started.update(dict.fromkeys(getProcessPids(added), timestamp))
                output(f"{datetime.fromtimestamp(timestamp):%Y-%m-%d %H:%M:%S} 新增进程")
                printProcessTree(added, output=output)
    finally:
        while True:
            try:
                log.close()
                break
            except OSError as error:
                if not sys.stdin.isatty():
                    raise
                input(f"保存失败（{error}），请检查日期包后按回车重试。")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        main()
    except KeyboardInterrupt:
        pass
