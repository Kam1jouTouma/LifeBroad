import ctypes
import sys
import time
from ctypes import wintypes
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Optional

src = str(Path(__file__).resolve().parents[1])
if not getattr(sys, "frozen", False) and src not in sys.path:
    sys.path.insert(0, src)
from project_paths import getPath


class _ProcessInfo(ctypes.Structure):
    _fields_ = [
        ("pid", wintypes.DWORD),
        ("ppid", wintypes.DWORD),
        ("name", wintypes.WCHAR * wintypes.MAX_PATH)
    ]


class _TreeNode(ctypes.Structure):
    pass


_TreeNodePtr = ctypes.POINTER(_TreeNode)
_TreeNode._fields_ = [
    ("Info", _ProcessInfo),
    ("parent", _TreeNodePtr),
    ("firstChild", _TreeNodePtr),
    ("nextSibling", _TreeNodePtr)
]

dll = ctypes.CDLL(str(getPath("process_tree_dll")), use_last_error=True)
dll.GetProcessTree.argtypes = []
dll.GetProcessTree.restype = _TreeNodePtr
dll.FreeProcessTree.argtypes = [_TreeNodePtr]
dll.FreeProcessTree.restype = None


@dataclass
class ProcessNode:
    pid: Optional[int]
    ppid: Optional[int]
    name: str
    children: list["ProcessNode"] = field(default_factory=list)
    timestamp: float = field(default_factory=time.time, compare=False, repr=False)


def getProcessTree() -> ProcessNode:
    """返回独立的 Python 进程树，虚拟根的 pid 和 ppid 为 None。"""
    tree = dll.GetProcessTree()
    if not tree:
        raise ctypes.WinError(ctypes.get_last_error())

    try:
        # DLL 返回快照后记录采样时间，同一棵树的节点共用这个时间戳。
        result = ProcessNode(None, None, "")
        stack = [(tree, result)]
        while stack:
            pointer, parent = stack.pop()
            child = pointer.contents.firstChild
            while child:
                info = child.contents.Info
                node = ProcessNode(info.pid, info.ppid, info.name, timestamp=result.timestamp)
                parent.children.append(node)
                stack.append((child, node))
                child = child.contents.nextSibling
        return result
    finally:
        dll.FreeProcessTree(tree)


def getProcessTreeDiff(previous: ProcessNode, current: ProcessNode) -> tuple[ProcessNode, float]:
    """返回后一次快照中新增的进程子树和后一次采样的 Unix 时间戳（秒）。"""
    existing = set()
    stack = previous.children.copy()
    while stack:
        node = stack.pop()
        existing.add((node.pid, node.ppid, node.name))
        stack.extend(node.children)

    result = replace(current, children=[])
    pending = [(child, result) for child in reversed(current.children)]
    while pending:
        node, parent = pending.pop()
        if (node.pid, node.ppid, node.name) in existing:
            # 已存在的进程不复制，它的新增子进程直接挂到虚拟根。
            target = result
        else:
            target = replace(node, children=[])
            parent.children.append(target)

        for child in reversed(node.children):
            pending.append((child, target))

    return result, current.timestamp
