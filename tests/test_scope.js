const assert = require("node:assert/strict");
const test = require("node:test");
const {ScopeData, totalRate, pairAudio, screenLabel, screenAt} = require("../src/ui/scope-data.js");

function snapshot(timestamp, changes = {}) {
    return {
        timestamp,
        processes: {added: [], exited: []},
        windows: {added: [], exited: [], renamed: []},
        owners: {},
        foreground: [],
        activity: [],
        ...changes
    };
}

test("screen samples span the measured interval without duplicating readings on refresh", () => {
    const model = new ScopeData();
    const baseline = {timestamp: 100, start: null, status: "baseline", active: null};
    const still = {timestamp: 105, start: 100, status: "ok", active: 0};
    const moving = {timestamp: 110, start: 105, status: "ok", active: 18.5};
    const missing = {timestamp: 115, start: null, status: "error", active: null};
    const screenSamples = [baseline, still, moving, missing];
    for (const tick of [115, 116]) {
        model.update(snapshot(tick, {screen: missing, screenSamples}));
        assert.deepEqual(model.screenSamples, screenSamples);
        assert.equal(screenLabel(model.screen), "未获取");
    }
    assert.equal(screenLabel(screenAt(model.screenSamples, 100)), "建立基准");
    assert.equal(screenLabel(screenAt(model.screenSamples, 105)), "0%");
    assert.equal(screenLabel(screenAt(model.screenSamples, 107)), "18.5%");
    assert.equal(screenAt(model.screenSamples, 113), undefined);
    model.update(snapshot(165, {screen: null, screenSamples}));
    assert.equal(screenLabel(model.screen), "已关闭");
    assert.deepEqual(model.screenSamples, [moving, missing]);
    model.update(snapshot(176, {screen: null, screenSamples}));
    assert.deepEqual(model.screenSamples, []);
});

test("running instances move ahead of shorter completed instances as time advances", () => {
    const model = new ScopeData();
    model.update(snapshot(100, {
        processes: {added: [[1, "editor.exe"]], exited: []},
        windows: {added: [[1, "Draft", 10]], exited: [], renamed: []},
        owners: {1: "editor.exe"}
    }));
    model.update(snapshot(102, {
        processes: {added: [[2, "browser.exe"]], exited: []},
        windows: {added: [[2, "Browser", 20]], exited: [], renamed: [[10, "Notes"]]},
        owners: {2: "browser.exe"}
    }));
    assert.deepEqual(model.windows.map(({name, start}) => [name, start]), [
        ["Notes", 100], ["Browser", 102]
    ]);

    model.update(snapshot(104, {
        processes: {added: [], exited: [1]},
        windows: {added: [], exited: [10], renamed: []}
    }));
    assert.deepEqual(model.processes.map(({pid}) => pid), [1, 2]);
    assert.deepEqual(model.windows.map(({hwnd}) => hwnd), [10, 20]);

    model.update(snapshot(109));
    assert.deepEqual(model.processes.map(({pid, seconds, end}) => [pid, seconds, end]), [
        [2, 7, null], [1, 4, 104]
    ]);
    assert.deepEqual(model.windows.map(({hwnd, seconds, end}) => [hwnd, seconds, end]), [
        [20, 7, null], [10, 4, 104]
    ]);
});

test("reused process IDs and window handles get separate runs", () => {
    const model = new ScopeData();
    model.update(snapshot(10, {
        processes: {added: [[1, "editor.exe"]], exited: []},
        windows: {added: [[1, "Notes", 10]], exited: [], renamed: []},
        owners: {1: "editor.exe"}
    }));
    model.update(snapshot(18, {
        processes: {added: [], exited: [1]},
        windows: {added: [], exited: [10], renamed: []}
    }));
    model.update(snapshot(20, {
        processes: {added: [[1, "editor.exe"]], exited: []},
        windows: {added: [[1, "Notes", 10]], exited: [], renamed: []},
        owners: {1: "editor.exe"}
    }));
    model.update(snapshot(22));

    assert.deepEqual(model.processes.map(({pid, start, end, seconds}) => [pid, start, end, seconds]), [
        [1, 10, 18, 8], [1, 20, null, 2]
    ]);
    assert.deepEqual(model.windows.map(({hwnd, owner, start, end, seconds}) => [hwnd, owner, start, end, seconds]), [
        [10, "editor.exe", 10, 18, 8], [10, "editor.exe", 20, null, 2]
    ]);
});

test("blacklist immediately removes matching process, owned windows and foreground", () => {
    const model = new ScopeData();
    model.update(snapshot(50, {
        processes: {added: [[1, "Editor.exe"], [2, "Browser.exe"]], exited: []},
        windows: {
            added: [[1, "Notes", 10], [2, " Overlay ", 20], [2, "Home", 21]],
            exited: [],
            renamed: []
        },
        owners: {1: "Editor.exe", 2: "Browser.exe"}
    }));
    model.update(snapshot(55, {
        windows: {added: [], exited: [20], renamed: []},
        foreground: [
            {pid: 2, hwnd: 21, name: "Browser.exe", title: "Home", start: 54, end: null, seconds: 1},
            {pid: 2, hwnd: 20, name: "Browser.exe", title: " Overlay ", start: 53, end: 54, seconds: 1},
            {pid: 1, hwnd: 10, name: "Editor.exe", title: "Notes", start: 50, end: 53, seconds: 3}
        ]
    }));

    model.prune({processes: [" EDITOR.EXE "], windows: ["overlay"]});

    assert.deepEqual(model.processes.map(({pid}) => pid), [2]);
    assert.deepEqual(model.windows.map(({hwnd}) => hwnd), [21]);
    assert.deepEqual(model.foreground.map(({hwnd}) => hwnd), [21]);
});

test("foreground intervals and weighted input samples roll through sixty seconds", () => {
    const model = new ScopeData();
    const counts = {keys: 3, clicks: 2, wheel: 4, moves: 100};
    assert.equal(totalRate(counts), 10);
    assert.equal(totalRate({...counts, rapidClicks: 0}), 10);
    assert.equal(totalRate({...counts, rapidClicks: 1}), 8.5);
    assert.equal(totalRate({...counts, rapidClicks: 2}), 7);

    const foreground = [
        {pid: 3, hwnd: 30, name: "terminal.exe", title: "Terminal", start: 133, end: null, seconds: 1},
        {pid: 2, hwnd: 20, name: "browser.exe", title: "Browser", start: 69, end: 133, seconds: 64},
        {pid: 1, hwnd: 10, name: "editor.exe", title: "Notes", start: 60, end: 69, seconds: 9}
    ];
    const activity = [70, 72, 133, 135].map(timestamp => ({timestamp, ...counts}));
    activity[3].rapidClicks = 1;

    model.update(snapshot(134, {foreground, activity: activity.slice(0, 3)}));
    assert.deepEqual(model.foreground.map(({hwnd}) => hwnd), [20, 30]);
    assert.deepEqual(model.activity, [{timestamp: 133, total: 10}]);

    model.update(snapshot(135, {foreground, activity}));
    assert.deepEqual(model.foreground.map(({hwnd}) => hwnd), [20, 30]);
    assert.deepEqual(model.activity, [{timestamp: 133, total: 10}, {timestamp: 135, total: 8.5}]);

    model.update(snapshot(194, {foreground, activity}));
    assert.deepEqual(model.foreground.map(({hwnd}) => hwnd), [30]);
    assert.deepEqual(model.activity, [{timestamp: 135, total: 8.5}]);

    model.update(snapshot(196, {foreground, activity}));
    assert.deepEqual(model.activity, []);

    model.update(snapshot(197, {foreground, activity: null}));
    assert.equal(model.activity, null);
});

test("unobserved input stays distinct from idle and counting resumes", () => {
    const model = new ScopeData();
    const idle = {keys: 0, clicks: 0, wheel: 0, moves: 0};
    model.update(snapshot(53, {activity: [
        {timestamp: 51, ...idle},
        {timestamp: 52, keys: null, clicks: null, wheel: null, moves: null, rapidClicks: null},
        {timestamp: 53, ...idle, keys: 1, clicks: 2, rapidClicks: 1}
    ]}));
    assert.deepEqual(model.activity.map(point => point.total), [0, null, 3.5]);
});

test("audio uses the same rolling window and distinguishes silence, gaps and no meter", () => {
    const model = new ScopeData();
    const audio = [
        {timestamp: 40, active: 100, peak: 60},
        {timestamp: 41, active: 0, peak: 0},
        {timestamp: 99, active: null, peak: null},
        {timestamp: 100, active: 25, peak: 50},
        {timestamp: 101, active: 80, peak: 60}
    ];
    model.update(snapshot(100, {audio, activity: null}));
    assert.deepEqual(model.audio, audio.slice(1, 4));
    assert.equal(model.start, 41);
    assert.equal(model.activity, null);
    model.update(snapshot(101, {audio: null}));
    assert.equal(model.audio, null);
    model.update(snapshot(102));
    assert.deepEqual(model.audio, []);
});

test("audio rows match exact end times and keep missing channels separate from silence", () => {
    const output = [
        {timestamp: 12, active: 25, peak: 70},
        {timestamp: 13, active: null, peak: null}
    ];
    const input = [
        {timestamp: 11, active: 30, peak: 5},
        {timestamp: 13, active: 0, peak: 0}
    ];
    assert.deepEqual(pairAudio(output, input), [
        {timestamp: 13, output: output[1], input: input[1]},
        {timestamp: 12, output: output[0]},
        {timestamp: 11, input: input[0]}
    ]);
    assert.deepEqual(pairAudio(null, input).map(row => row.input), input.slice().reverse());
    assert.deepEqual(pairAudio(output, null).map(row => row.output), output.slice().reverse());
    assert.deepEqual(pairAudio(null, null), []);
});

test("the input meter can set the start and roll over even without an output meter", () => {
    const model = new ScopeData();
    const audioInput = Array.from({length: 62}, (_, timestamp) => ({timestamp, active: 50, peak: 22}));
    model.update(snapshot(60, {audio: null, audioInput}));
    assert.equal(model.start, 1);
    assert.equal(model.audio, null);
    assert.deepEqual(model.audioInput, audioInput.slice(1, 61));
    assert.deepEqual(pairAudio(null, audioInput).map(row => row.timestamp),
        audioInput.slice(2).reverse().map(row => row.timestamp));
    model.update(snapshot(61, {audio: [audioInput[61]], audioInput: null}));
    assert.equal(model.audioInput, null);
    assert.deepEqual(model.audio, [audioInput[61]]);
});
