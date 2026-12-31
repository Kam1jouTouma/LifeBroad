const SCOPE_SECONDS = 60;
const WEIGHTS = {keys: 1, clicks: 2, rapidClicks: 0.5, wheel: 0.5, moves: 0.01};

function totalRate(sample) {
    const {keys, clicks, rapidClicks = 0, wheel, moves} = sample;
    if ([keys, clicks, rapidClicks, wheel, moves].some(value => value == null)) return null;
    return keys * WEIGHTS.keys + (clicks - rapidClicks) * WEIGHTS.clicks
        + rapidClicks * WEIGHTS.rapidClicks + wheel * WEIGHTS.wheel + moves * WEIGHTS.moves;
}

// 两路设备共用采样结束时间。任意一路缺失时另一侧仍按原来的秒数对齐。
function pairAudio(output, input) {
    const rows = new Map();
    for (const point of output || []) rows.set(point.timestamp, {timestamp: point.timestamp, output: point});
    for (const point of input || []) {
        const row = rows.get(point.timestamp) || {timestamp: point.timestamp};
        row.input = point;
        rows.set(point.timestamp, row);
    }
    return [...rows.values()].sort((a, b) => b.timestamp - a.timestamp).slice(0, SCOPE_SECONDS);
}

function screenLabel(sample) {
    if (!sample) return "已关闭";
    if (sample.status === "waiting") return "等待采样";
    if (sample.status === "baseline") return "建立基准";
    return Number.isFinite(sample.active) ? sample.active + "%" : "未获取";
}

function screenAt(samples, time) {
    return samples.find(point => point.start != null && point.start < time && time <= point.timestamp)
        ?? samples.find(point => point.start == null && Math.abs(point.timestamp - time) < .5);
}

// 同名实例各占一行。先结算退出，再处理本轮复用的 PID 或 HWND。
function updateRuns(rows, changes, owners, timestamp) {
    const exited = new Set(changes.exited);
    const renamed = new Map(changes.renamed);
    const visible = rows.filter(row => row.end === null || row.end > timestamp - SCOPE_SECONDS);
    for (const row of visible) {
        if (row.end !== null) continue;
        const key = row.hwnd ?? row.pid;
        row.seconds = Math.max(0, timestamp - row.start);
        if (exited.has(key)) row.end = timestamp;
        else if (renamed.has(key)) row.name = renamed.get(key);
    }
    for (const [pid, name, hwnd] of changes.added) {
        const owner = hwnd === undefined ? name : owners[pid] || "";
        visible.push({pid, hwnd, name, owner, start: timestamp, end: null, seconds: 0});
    }
    return visible.sort((a, b) => b.seconds - a.seconds || a.start - b.start);
}

class ScopeData {
    constructor() {
        this.start = null;
        this.timestamp = null;
        this.processes = [];
        this.windows = [];
        this.foreground = [];
        this.activity = [];
        this.audio = [];
        this.audioInput = [];
        this.screen = null;
        this.screenSamples = [];
    }

    update({timestamp, processes, windows, owners = {}, foreground = [], activity = [], audio = [], audioInput = [],
            screen = null, screenSamples = []}) {
        const cutoff = timestamp - SCOPE_SECONDS;
        this.timestamp = timestamp;
        this.processes = updateRuns(this.processes, processes, owners, timestamp);
        this.windows = updateRuns(this.windows, windows, owners, timestamp);
        // 后端只发最新 50 段。频繁切换时，补留本地已有且仍在视野内的旧段。
        const earlier = this.foreground.filter(item =>
            item.end > cutoff && item.start < foreground[foreground.length - 1]?.start);
        this.foreground = earlier.concat(foreground.filter(item =>
            item.end === null || item.end > cutoff).reverse());
        this.activity = activity === null ? null : activity
            .filter(item => item.timestamp > cutoff && item.timestamp <= timestamp)
            .map(item => ({timestamp: item.timestamp, total: totalRate(item)}));
        const recentAudio = samples => samples === null ? null : samples
            .filter(item => item.timestamp > cutoff && item.timestamp <= timestamp);
        this.audio = recentAudio(audio);
        this.audioInput = recentAudio(audioInput);
        this.screen = screen;
        this.screenSamples = screenSamples.filter(point => point.timestamp > cutoff && point.timestamp <= timestamp);
        if (this.start === null) {
            this.start = Math.min(timestamp, this.foreground[0]?.start ?? timestamp,
                this.activity?.[0]?.timestamp ?? timestamp, this.audio?.[0]?.timestamp ?? timestamp,
                this.audioInput?.[0]?.timestamp ?? timestamp, this.screenSamples[0]?.timestamp ?? timestamp);
        }
    }

    prune(rules) {
        const normalize = name => name.trim().toLowerCase();
        const processes = new Set(rules.processes.map(normalize));
        const windows = new Set(rules.windows.map(normalize));
        this.processes = this.processes.filter(row => !processes.has(normalize(row.name)));
        this.windows = this.windows.filter(row =>
            !processes.has(normalize(row.owner)) && !windows.has(normalize(row.name)));
        this.foreground = this.foreground.filter(row =>
            !processes.has(normalize(row.name)) && !windows.has(normalize(row.title)));
    }
}

if (typeof module !== "undefined") module.exports = {ScopeData, totalRate, pairAudio, screenLabel, screenAt};
