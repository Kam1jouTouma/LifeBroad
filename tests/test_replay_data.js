const assert = require("node:assert/strict");
const fs = require("node:fs");
const test = require("node:test");
const vm = require("node:vm");
const {totalRate} = require("../src/ui/scope-data.js");
const {ReplayData} = require("../src/ui/replay-data.js");

function day(changes = {}) {
    return {
        start: 0,
        end: 86399.999,
        runs: [],
        activity: [],
        audio: [],
        audioInput: [],
        screen: [],
        ...changes
    };
}

test("scope frames use the current 60 seconds and preserve sample gaps", () => {
    const replay = new ReplayData(day({
        activity: [
            [40.25, 1, 0, 0, 0],
            [40.5, 3, 2, 4, 100],
            [99.75, 0, null, 0, 0],
            [100.25, 0, 0, 0, 0],
            [100.5, 3, 5, 0, 0]
        ],
        audio: [[40.25, 10, 20], [96, 0, 0], [99, null, null], [101, 100, 100]],
        audioInput: [[99, 20, 50], [100.25, null, null], [101, 100, 100]],
        screen: [
            [40.25, 10, "ok", 38],
            [91, null, "baseline", null],
            [95, 0, "ok", 91],
            [100.25, null, "error", null],
            [101, 56, "ok", 99]
        ]
    }));
    const frame = replay.frame(100.25);
    assert.equal(frame.start, 0);
    assert.equal(frame.timestamp, 100.25);
    const counts = {keys: 3, clicks: 2, wheel: 4, moves: 100};
    assert.deepEqual(frame.activity, [
        {timestamp: 40.5, ...counts, total: totalRate(counts)},
        {timestamp: 99.75, keys: 0, clicks: null, wheel: 0, moves: 0, total: null},
        {timestamp: 100.25, keys: 0, clicks: 0, wheel: 0, moves: 0, total: 0}
    ]);
    assert.deepEqual(frame.audio, [
        {timestamp: 96, active: 0, peak: 0},
        {timestamp: 99, active: null, peak: null}
    ]);
    assert.deepEqual(frame.audioInput, [
        {timestamp: 99, active: 20, peak: 50},
        {timestamp: 100.25, active: null, peak: null}
    ]);
    assert.deepEqual(frame.screenSamples, [
        {timestamp: 91, active: null, status: "baseline", start: null},
        {timestamp: 95, active: 0, status: "ok", start: 91},
        {timestamp: 100.25, active: null, status: "error", start: null}
    ]);
    assert.deepEqual(frame.screen, frame.screenSamples[2]);
    assert.equal(replay.frame(200).screen, null);
    assert.deepEqual(replay.frame(100.25), frame);
});

test("scope intervals retain their recorded fields and hide future ends", () => {
    const replay = new ReplayData(day({
        runs: [
            ["进程", "long.exe", "", 1, null, 0, 140, 139.5, "已退出"],
            ["进程", "boundary.exe", "", 2, null, 10, 40, 30, "已退出"],
            ["前台", "old.exe", "Old", 3, 10, 37, 42, 5, "已切换"],
            ["前台", "editor.exe", "Draft", 4, 11, 42, 101, 59, "已切换"],
            ["窗口", "editor.exe", "Notes", 4, 12, 64, 99, 34.5, "已关闭"],
            ["窗口", "editor.exe", "Draft", 4, 11, 80, 108, 28, "已关闭"],
            ["进程", "new.exe", "", 5, null, 100, 104, 4, "已退出"],
            ["进程", "future.exe", "", 6, null, 101, 110, 9, "已退出"]
        ]
    }));
    const frame = replay.frame(100);
    assert.deepEqual(frame.processes, [
        {pid: 1, name: "long.exe", start: 0, end: null, seconds: 100},
        {pid: 5, name: "new.exe", start: 100, end: null, seconds: 0}
    ]);
    assert.deepEqual(frame.windows, [
        {pid: 4, hwnd: 12, name: "Notes", owner: "editor.exe", start: 64, end: 99, seconds: 34.5},
        {pid: 4, hwnd: 11, name: "Draft", owner: "editor.exe", start: 80, end: null, seconds: 20}
    ]);
    assert.deepEqual(frame.foreground, [
        {pid: 3, hwnd: 10, name: "old.exe", title: "Old", start: 37, end: 42, seconds: 5},
        {pid: 4, hwnd: 11, name: "editor.exe", title: "Draft", start: 42, end: null, seconds: 58}
    ]);
    assert.deepEqual(replay.frame(140).processes.find(row => row.pid === 1),
        {pid: 1, name: "long.exe", start: 0, end: 140, seconds: 139.5});
});

test("lists cap completed runs by end time while keeping every active run", () => {
    const runs = Array.from({length: 60}, (_, i) => [
        "进程", "short.exe", "", i, null, 1 + i, 2 + i, 1, "已退出"
    ]);
    runs.unshift(
        ["进程", "long.exe", "", 100, null, 0, 69, 69, "监测中断"],
        ["进程", "active.exe", "", 101, null, .25, 85, 84.75, "已退出"],
        ["进程", "active.exe", "", 102, null, .5, 85, 84.5, "已退出"]
    );
    const replay = new ReplayData(day({runs}));
    const {processes, windows, foreground} = replay.list(70);
    assert.deepEqual(windows, []);
    assert.deepEqual(foreground, []);
    assert.equal(processes.length, 52);
    assert.deepEqual(processes.slice(0, 4).map(({pid, end, status}) => [pid, end, status]), [
        [101, null, "运行中"], [102, null, "运行中"], [100, 69, "监测中断"], [59, 61, "已退出"]
    ]);
    assert.equal(processes.at(-1).pid, 11);
    assert.deepEqual(replay.list(100).processes.slice(0, 2).map(row => row.status), ["已退出", "已退出"]);
    assert.deepEqual(replay.list(70).processes, processes);
});

test("reused PIDs and handles stay idle between the recorded intervals", () => {
    const replay = new ReplayData(day({
        runs: [
            ["进程", "editor.exe", "", 1, null, 10, 15, 5, "监测中断"],
            ["窗口", "editor.exe", "Old", 1, 10, 10, 15, 5, "监测中断"],
            ["前台", "editor.exe", "Old", 1, 10, 10, 15, 5, "监测中断"],
            ["进程", "editor.exe", "", 1, null, 30, 31, 1, "已退出"],
            ["窗口", "editor.exe", "New", 1, 10, 30, 31, 1, "已关闭"],
            ["前台", "editor.exe", "New", 1, 10, 30, 31, 1, "已切换"]
        ]
    }));
    for (const rows of Object.values(replay.list(30))) {
        assert.deepEqual(rows.map(row => [row.end, row.status]), [[null, "运行中"], [15, "监测中断"]]);
    }
    for (const rows of Object.values(replay.list(15))) {
        assert.deepEqual(rows.map(row => [row.end, row.status]), [[15, "监测中断"]]);
    }
    for (const kind of ["processes", "windows", "foreground"]) {
        assert.deepEqual(replay.frame(9)[kind], []);
        assert.deepEqual(replay.frame(25)[kind].map(row => row.end), [15]);
    }
});

test("classic browser scripts can use ReplayData and the existing activity weights", () => {
    const context = vm.createContext({day: day({activity: [[1, 3, 2, 4, 100]]})});
    for (const script of ["scope-data.js", "replay-data.js"]) {
        vm.runInContext(fs.readFileSync(require.resolve("../src/ui/" + script), "utf8"), context);
    }
    assert.equal(vm.runInContext("new ReplayData(day).frame(1).activity[0].total", context), 10);
});

test("rapid clicks stored in new rows use the live weights without changing click totals", () => {
    const replay = new ReplayData(day({activity: [[1, 1, 3, 0, 0], [2, 1, 3, 0, 0, 2]]}));
    const [legacy, current] = replay.frame(2).activity;
    assert.equal(legacy.total, 7);
    assert.equal(current.total, 4);
    assert.equal(current.clicks, 3);
});
